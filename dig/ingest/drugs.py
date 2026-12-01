"""Drug layer: TREATED_BY, INVESTIGATED_FOR, CONTRAINDICATED_FOR, OFF_LABEL, DRUG_TARGETS.

Sources, each kept as its own `source` value:
  Open Targets clinical_indication (26.09)  approved (APPROVAL) -> TREATED_BY, curated;
                                             any other stage   -> INVESTIGATED_FOR, curated
  ChEMBL drug_indication (37, REST API)      max_phase_for_ind 4 -> TREATED_BY; < 4 -> INVESTIGATED_FOR
  MeDIC v2.0.0 (drug labels: DailyMed, EMA, PMDA, CDSCO)
        biolink:treats / preventative_for_condition -> TREATED_BY, text_mined
        biolink:contraindicated_in                  -> CONTRAINDICATED_FOR, text_mined
        (MeDIC reliability LOW is dropped and counted; score = MeDIC pair confidence)
  CURE ID via Monarch (FDA/NCATS case reports) biolink:applied_to_treat -> OFF_LABEL, curated
  Open Targets drug_mechanism_of_action      -> DRUG_TARGETS (drug -> ENSG), curated

`max_clinical_stage` and `approved` are separate qualifier fields on every indication edge.
Drug ids are ChEMBL parent molecules (salt forms -> parent via OT drug_molecule.parentId).
MeDIC/CURE ID use ChEBI; they map to ChEMBL through MeDIC's own CHEMBL.COMPOUND node xrefs,
then UniChem (one-to-one only).
"""
from __future__ import annotations

import json

import polars as pl

from ..config import RAW, source
from ..download import get
from ..idmap import to_mondo
from ..schema import conform
from .chembl_api import fetch as chembl_fetch
from .common import OT_VERSION, save_report, write_edges, write_nodes

CHEMBL_PHASE = {4.0: "APPROVAL", 3.0: "PHASE_3", 2.0: "PHASE_2", 1.0: "PHASE_1", 0.5: "EARLY_PHASE_1",
                -1.0: "UNKNOWN"}
MEDIC_MIN_RELIABILITY = {"HIGH", "MEDIUM"}


def _j(**kw) -> str:
    return json.dumps({k: v for k, v in kw.items() if v is not None})


def _parent_map() -> tuple[dict, pl.DataFrame]:
    mol = pl.read_parquet(str(RAW / "open_targets/drug_molecule/*.parquet"))
    mol = mol.with_columns(pl.when(pl.col("parentId").is_in(["None", ""])).then(None)
                           .otherwise(pl.col("parentId")).alias("parentId"))
    parent = {c: p for c, p in zip(mol["id"], mol["parentId"]) if p}
    return parent, mol


def _chebi_to_chembl(parent: dict) -> tuple[dict, dict]:
    """CHEBI -> ChEMBL parent. MeDIC's own node xrefs (CHEMBL.COMPOUND) first, UniChem as fallback;
    each route one-to-one after collapsing salts to their parent."""
    pairs = []
    with open(get("medic", "medic_nodes.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            d = json.loads(line)
            if d["id"].startswith("CHEBI:"):
                pairs += [(d["id"], x.split(":", 1)[1], "medic_xref") for x in d.get("xref", [])
                          if x.startswith("CHEMBL.COMPOUND:")]
    u = pl.read_csv(get("unichem", "src1src7.txt.gz"), separator="\t", skip_rows=1, has_header=False,
                    new_columns=["chembl", "chebi"])
    pairs += [(b, a, "unichem") for a, b in u.iter_rows()]
    df = pl.DataFrame(pairs, schema=["chebi", "chembl", "route"], orient="row")
    # MeDIC sometimes lists several ChEMBL ids in one xref ("CHEMBL1336,CHEMBL3928540"). Checked
    # 2026-12-01: these are ambiguous mappings (e.g. nimesulide + NS-398), not combination products,
    # so they are dropped; UniChem's one-to-one mapping is used for those ChEBI ids when it has one.
    n_ambiguous = df.filter(pl.col("chembl").str.contains(",")).height
    df = df.filter(~pl.col("chembl").str.contains(","))
    df = df.with_columns(pl.col("chembl").replace(parent)).unique(["chebi", "chembl", "route"])
    out, routes = {}, {"medic_xref": 0, "unichem": 0}
    for route in ("medic_xref", "unichem"):
        r = df.filter(pl.col("route") == route)
        r = r.filter(pl.col("chembl").n_unique().over("chebi") == 1)
        for chebi, chembl in zip(r["chebi"], r["chembl"]):
            if chebi not in out:
                out[chebi] = chembl
                routes[route] += 1
    routes["medic_xref_ambiguous_dropped"] = n_ambiguous
    return out, routes


def ot_indications(parent: dict) -> tuple[pl.DataFrame, dict]:
    ci = pl.read_parquet(str(RAW / "open_targets/clinical_indication/*.parquet"))
    n0 = ci.height
    ci, ms = to_mondo(ci, "diseaseId")
    ci = ci.filter(pl.col("mondo_id").is_not_null()).with_columns(
        pl.col("drugId").replace(parent).alias("drug"),
        (pl.col("maxClinicalStage") == "APPROVAL").alias("approved"))
    e = ci.select(
        pl.when(pl.col("approved")).then(pl.col("mondo_id")).otherwise(pl.col("drug")).alias("subject"),
        pl.when(pl.col("approved")).then(pl.lit("TREATED_BY")).otherwise(pl.lit("INVESTIGATED_FOR")).alias("predicate"),
        pl.when(pl.col("approved")).then(pl.col("drug")).otherwise(pl.col("mondo_id")).alias("object"),
        pl.lit("OpenTargets:clinical_indication").alias("source"), pl.lit(OT_VERSION).alias("source_version"),
        pl.lit("curated").alias("evidence_type"), pl.lit(None, dtype=pl.Float64).alias("score"),
        pl.struct("maxClinicalStage", "approved", "diseaseId", pl.col("clinicalReportIds").list.len().alias("n"))
        .map_elements(lambda r: _j(max_clinical_stage=r["maxClinicalStage"], approved=r["approved"],
                                   disease_id_source=r["diseaseId"], n_clinical_reports=r["n"]),
                      return_dtype=pl.Utf8).alias("qualifiers"))
    return e, {"rows": n0, "disease_mapping": ms, "edges": e.height}


def chembl_indications(parent: dict) -> tuple[pl.DataFrame, dict]:
    di = chembl_fetch("drug_indication")
    n0 = di.height
    di = di.with_columns(pl.coalesce("parent_molecule_chembl_id", "molecule_chembl_id").replace(parent).alias("drug"),
                         pl.col("max_phase_for_ind").cast(pl.Float64))
    a, ms_efo = to_mondo(di.with_columns(pl.col("efo_id").alias("_d")), "_d", out="m_efo")
    a = a.with_columns(("MESH:" + pl.col("mesh_id")).alias("_m"))
    a, ms_mesh = to_mondo(a, "_m", out="m_mesh")
    a = a.with_columns(pl.coalesce("m_efo", "m_mesh").alias("mondo_id")).filter(pl.col("mondo_id").is_not_null())
    a = a.with_columns((pl.col("max_phase_for_ind") == 4).alias("approved"),
                       pl.col("max_phase_for_ind").replace_strict(CHEMBL_PHASE, default="UNKNOWN").alias("stage"))
    e = a.select(
        pl.when(pl.col("approved")).then(pl.col("mondo_id")).otherwise(pl.col("drug")).alias("subject"),
        pl.when(pl.col("approved")).then(pl.lit("TREATED_BY")).otherwise(pl.lit("INVESTIGATED_FOR")).alias("predicate"),
        pl.when(pl.col("approved")).then(pl.col("drug")).otherwise(pl.col("mondo_id")).alias("object"),
        pl.lit("ChEMBL").alias("source"), pl.lit(source("chembl")["version"]).alias("source_version"),
        pl.lit("curated").alias("evidence_type"), pl.lit(None, dtype=pl.Float64).alias("score"),
        pl.struct("stage", "approved", "max_phase_for_ind", "efo_id", "mesh_id", "drugind_id")
        .map_elements(lambda r: _j(max_clinical_stage=r["stage"], approved=r["approved"],
                                   max_phase_for_ind=r["max_phase_for_ind"], efo_id=r["efo_id"],
                                   mesh_id=r["mesh_id"], drugind_id=r["drugind_id"]),
                      return_dtype=pl.Utf8).alias("qualifiers"))
    # keep the highest-phase row per (drug, disease)
    e = e.with_columns(pl.col("qualifiers").str.json_path_match("$.max_phase_for_ind").cast(pl.Float64).alias("_p"))
    e = e.sort("_p", descending=True).unique(["subject", "predicate", "object"], keep="first").drop("_p")
    return e, {"rows": n0, "efo_mapping": ms_efo, "mesh_mapping": ms_mesh, "edges": e.height}


def medic(chebi2chembl: dict) -> tuple[pl.DataFrame, dict]:
    rows, dropped = [], {"low_reliability": 0, "non_chebi_drug": 0, "chebi_unmapped": 0, "phenotype_object": 0,
                         "other_predicate": 0}
    pred_map = {"biolink:treats": "TREATED_BY", "biolink:preventative_for_condition": "TREATED_BY",
                "biolink:contraindicated_in": "CONTRAINDICATED_FOR"}
    with open(get("medic", "medic_edges.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            d = json.loads(line)
            p = pred_map.get(d["predicate"])
            if p is None:
                dropped["other_predicate"] += 1
                continue
            if d.get("medic_pair_reliability", d.get("medic_reliability")) not in MEDIC_MIN_RELIABILITY:
                dropped["low_reliability"] += 1
                continue
            if not d["subject"].startswith("CHEBI:"):
                dropped["non_chebi_drug"] += 1
                continue
            if d["object"].startswith("HP:"):
                dropped["phenotype_object"] += 1
                continue
            drug = chebi2chembl.get(d["subject"])
            if drug is None:
                dropped["chebi_unmapped"] += 1
                continue
            rows.append({"drug": drug, "disease": d["object"], "predicate": p, "medic_predicate": d["predicate"],
                         "score": d.get("medic_pair_confidence", d.get("has_confidence_score")),
                         "reliability": d.get("medic_pair_reliability"), "jurisdiction": d.get("medic_jurisdiction"),
                         "label_source": d.get("medic_source"), "chebi": d["subject"],
                         "n_assertions": d.get("medic_pair_n_assertions")})
    df = pl.DataFrame(rows, infer_schema_length=None)
    df, ms = to_mondo(df, "disease")
    n_mapped_before = df.height
    df = df.filter(pl.col("mondo_id").is_not_null())
    dropped["disease_unmapped"] = n_mapped_before - df.height
    agg = df.group_by("drug", "mondo_id", "predicate").agg(
        pl.col("score").max(), pl.col("reliability").unique().sort(), pl.col("jurisdiction").unique().sort(),
        pl.col("label_source").unique().sort(), pl.col("medic_predicate").unique().sort(), pl.col("chebi").first())
    treat = pl.col("predicate") == "TREATED_BY"
    e = agg.select(
        pl.when(treat).then(pl.col("mondo_id")).otherwise(pl.col("drug")).alias("subject"), "predicate",
        pl.when(treat).then(pl.col("drug")).otherwise(pl.col("mondo_id")).alias("object"),
        pl.lit("MeDIC").alias("source"), pl.lit(source("medic")["version"]).alias("source_version"),
        pl.lit("text_mined").alias("evidence_type"), pl.col("score").cast(pl.Float64),
        pl.struct("reliability", "jurisdiction", "label_source", "medic_predicate", "chebi")
        .map_elements(
            lambda r: _j(reliability=list(r["reliability"]), jurisdictions=list(r["jurisdiction"]),
                         label_sources=list(r["label_source"]), medic_predicates=list(r["medic_predicate"]),
                         approved=True, chebi=r["chebi"],
                         basis="text-mined from regulatory drug labels"),
            return_dtype=pl.Utf8).alias("qualifiers"))
    return e, {"kept_rows": len(rows), "dropped": dropped, "disease_mapping": ms, "edges": e.height}


def cureid(chebi2chembl: dict) -> tuple[pl.DataFrame, dict]:
    c = pl.read_csv(RAW / "monarch_kg/cureid_edges.tsv", separator="\t", quote_char=None, infer_schema_length=0)
    c = c.filter(pl.col("predicate") == "biolink:applied_to_treat")
    n0 = c.height
    c = c.with_columns(pl.col("subject").replace_strict(chebi2chembl, default=None).alias("drug"))
    c, ms = to_mondo(c, "object")
    c = c.filter(pl.col("drug").is_not_null() & pl.col("mondo_id").is_not_null())
    e = c.select(pl.col("drug").alias("subject"), pl.lit("OFF_LABEL").alias("predicate"),
                 pl.col("mondo_id").alias("object"), pl.lit("CURE ID").alias("source"),
                 pl.lit(source("monarch_kg")["version"]).alias("source_version"), pl.lit("curated").alias("evidence_type"),
                 pl.struct("subject", "publications").map_elements(
                     lambda r: _j(chebi=r["subject"], publications=r["publications"],
                                  basis="FDA/NCATS CURE ID case report (via Monarch)"), return_dtype=pl.Utf8)
                 .alias("qualifiers"))
    return e, {"applied_to_treat_rows": n0, "disease_mapping": ms, "edges": e.height}


def targets(parent: dict) -> tuple[pl.DataFrame, dict]:
    m = pl.read_parquet(str(RAW / "open_targets/drug_mechanism_of_action/*.parquet"))
    m = m.explode("chemblIds").explode("targets").drop_nulls(["chemblIds", "targets"])
    m = m.with_columns(pl.col("chemblIds").replace(parent).alias("drug"))
    agg = m.group_by("drug", "targets").agg(pl.col("actionType").unique().sort(),
                                            pl.col("mechanismOfAction").unique().sort())
    e = agg.select(pl.col("drug").alias("subject"), pl.lit("DRUG_TARGETS").alias("predicate"),
                   pl.col("targets").alias("object"), pl.lit("OpenTargets:drug_mechanism_of_action").alias("source"),
                   pl.lit(OT_VERSION).alias("source_version"), pl.lit("curated").alias("evidence_type"),
                   pl.struct("actionType", "mechanismOfAction").map_elements(
                       lambda r: json.dumps({"action_type": list(r["actionType"]),
                                             "mechanism": list(r["mechanismOfAction"])}),
                       return_dtype=pl.Utf8).alias("qualifiers"))
    return e, {"edges": e.height, "drugs": e["subject"].n_unique(), "targets": e["object"].n_unique()}


def run() -> dict:
    parent, mol = _parent_map()
    c2c, routes = _chebi_to_chembl(parent)
    parts, stats = [], {"chebi_to_chembl_one_to_one": len(c2c), "chebi_to_chembl_by_route": routes}
    for name, fn, arg in (("ot_clinical_indication", ot_indications, parent), ("chembl", chembl_indications, parent),
                          ("medic", medic, c2c), ("cureid", cureid, c2c)):
        e, s = fn(arg)
        parts.append(conform(e))
        stats[name] = s
    allx = pl.concat(parts)
    out = {}
    for pred, rel in (("TREATED_BY", "treated_by"), ("INVESTIGATED_FOR", "investigated_for"),
                      ("CONTRAINDICATED_FOR", "contraindicated_for"), ("OFF_LABEL", "off_label")):
        e = write_edges(allx.filter(pl.col("predicate") == pred), rel)
        dis = e["subject"] if pred == "TREATED_BY" else e["object"]
        drug = e["object"] if pred == "TREATED_BY" else e["subject"]
        out[pred] = {"edges": e.height, "diseases": dis.n_unique(), "drugs": drug.n_unique(),
                     "by_source": dict(e.group_by("source").len().sort("source").iter_rows())}
    t, stats["DRUG_TARGETS"] = targets(parent)
    write_edges(t, "drug_targets")
    stats.update(out)

    # drug nodes: every drug id used anywhere; names from OT drug_molecule
    used = set(t["subject"])
    for rel in ("treated_by", "investigated_for", "contraindicated_for", "off_label"):
        e = pl.read_parquet(f"data/processed/edges_{rel}.parquet", columns=["subject", "object"])
        used |= {x for x in pl.concat([e["subject"], e["object"]]) if x.startswith("CHEMBL")}
    mol = mol.select("id", "name", "drugType", "maximumClinicalStage", "inchiKey")
    nodes = pl.DataFrame({"id": sorted(used)}).join(mol, on="id", how="left").with_columns(
        pl.col("name").fill_null(pl.col("id")), pl.lit("biolink:Drug").alias("category"),
        pl.lit("Open Targets drug_molecule / ChEMBL").alias("source"), pl.lit(OT_VERSION).alias("source_version"))
    write_nodes(nodes, "drug")
    stats["drug_nodes"] = nodes.height
    stats["drug_nodes_without_ot_record"] = int(nodes["drugType"].is_null().sum())
    save_report("drugs", stats)
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
