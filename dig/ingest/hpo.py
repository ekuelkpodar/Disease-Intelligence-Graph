"""HPO phenotype annotations -> HAS_PHENOTYPE / NOT_HAS_PHENOTYPE, plus the HPO-derived parts of
HAS_DIAGNOSTIC_SIGNAL (laboratory-measurable phenotypes) and ION_ASSOCIATED (ion-level phenotypes).

* Only aspect 'P' (phenotypic abnormality) rows become phenotype edges. Inheritance, onset and
  clinical-course aspects are kept out of the symptom layer.
* OMIM / ORPHA / DECIPHER ids map to MONDO through the one-to-one xref index. When OMIM and
  Orphanet annotations land on the same MONDO class they collapse into one edge that keeps both
  original ids, the maximum frequency, and every evidence code.
* evidence_type: PCS/TAS -> curated; IEA (parsed from OMIM clinical synopses) -> text_mined.
* score = frequency as a fraction when HPO gives one (HP:00402xx class midpoints, n/m, or x%).

Diagnostic signals are *signals*: HPO abnormalities a laboratory measurement can detect (selected
lab branches of HPO, or any HPO term with a LOINC2HPO mapping). They are not ordered tests.
"""
from __future__ import annotations

import json
from collections import defaultdict

import polars as pl

from ..download import get
from ..idmap import to_mondo
from ..obo import parse
from .common import save_report, write_edges, write_nodes

FREQ_CLASS = {  # HPO frequency classes -> representative fraction (midpoint of the class range)
    "HP:0040280": 1.0, "HP:0040281": 0.895, "HP:0040282": 0.545, "HP:0040283": 0.17,
    "HP:0040284": 0.025, "HP:0040285": 0.0,
}

# Laboratory-measurable branches of HPO (checked against hp.obo v2026-09-01; see module docstring)
LAB_ROOTS = {
    "hematology": ["HP:0001872", "HP:0001877", "HP:0001881", "HP:0001928", "HP:0005561", "HP:0020054",
                   "HP:0033796"],
    "circulating_metabolite": ["HP:0032180", "HP:0011015"],
    "electrolyte": ["HP:0003111"],
    "hormone": ["HP:0003117"],
    "protein": ["HP:0010876", "HP:0010701"],
    "enzyme": ["HP:0012379"],
    "autoantibody": ["HP:0030057"],
    "urine": ["HP:0003110"],
    "csf": ["HP:0012229", "HP:0025454", "HP:0025456", "HP:0030981", "HP:0034747", "HP:0034822", "HP:0410310",
            "HP:6000202", "HP:6001477"],
}

# HPO ion branch (by exact label) -> ChEBI ion (ids verified against ChEBI via EBI OLS, 2026-12-01)
ION_BRANCHES = {
    "Abnormal circulating potassium concentration": ("CHEBI:29103", "potassium(1+)"),
    "Abnormal circulating sodium concentration": ("CHEBI:29101", "sodium(1+)"),
    "Abnormal circulating calcium concentration": ("CHEBI:29108", "calcium(2+)"),
    "Abnormal circulating magnesium concentration": ("CHEBI:18420", "magnesium(2+)"),
    "Abnormal circulating chloride concentration": ("CHEBI:17996", "chloride"),
    "Abnormal circulating bicarbonate concentration": ("CHEBI:17544", "hydrogencarbonate"),
    "Abnormal circulating phosphate ion concentration": ("CHEBI:18367", "phosphate(3-)"),
    "Abnormal circulating copper concentration": ("CHEBI:29036", "copper(2+)"),
    "Abnormal circulating zinc concentration": ("CHEBI:29105", "zinc(2+)"),
    "Abnormal circulating manganese concentration": ("CHEBI:29035", "manganese(2+)"),
    "Abnormality of iron homeostasis": ("CHEBI:24875", "iron cation"),
    "Decreased circulating sulfate concentration": ("CHEBI:16189", "sulfate"),
}


def _freq(v: str | None) -> float | None:
    if not v:
        return None
    if v in FREQ_CLASS:
        return FREQ_CLASS[v]
    try:
        if "/" in v:
            n, m = v.split("/")
            return int(n) / int(m) if int(m) else None
        if v.endswith("%"):
            return float(v[:-1]) / 100
    except ValueError:
        return None
    return None


def _descendants(kids: dict[str, list[str]], root: str) -> set[str]:
    out, st = {root}, [root]
    while st:
        for c in kids[st.pop()]:
            if c not in out:
                out.add(c)
                st.append(c)
    return out


def run() -> dict:
    hp = parse(get("hpo", "hp.obo"))
    hpoa_path = get("hpo", "phenotype.hpoa")
    v = hp.version
    T = {i: t for i, t in hp.terms.items() if i.startswith("HP:") and not t.is_obsolete}
    kids: dict[str, list[str]] = defaultdict(list)
    for i, t in T.items():
        for p in t.is_a:
            kids[p].append(i)
    # obsolete HPO ids in annotations -> replacement
    replaced = {i: t.replaced_by[0] for i, t in hp.terms.items() if t.is_obsolete and len(t.replaced_by) == 1}

    lab_class: dict[str, str] = {}
    for cls, roots in LAB_ROOTS.items():
        for r in roots:
            for d in _descendants(kids, r):
                lab_class.setdefault(d, cls)
    loinc = pl.read_csv(get("monarch_kg", "loinc_phenotype_edges.tsv"), separator="\t", quote_char=None)
    loinc_by_hp = loinc.group_by("object").agg(pl.col("subject").unique().sort().alias("loinc"))
    loinc_map = dict(zip(loinc_by_hp["object"], loinc_by_hp["loinc"].to_list()))

    by_label = {t.name: i for i, t in T.items()}
    ion_of: dict[str, tuple[str, str]] = {}
    for label, ion in ION_BRANCHES.items():
        if label not in by_label:
            raise KeyError(f"HPO ion branch not found: {label}")
        for d in _descendants(kids, by_label[label]):
            ion_of.setdefault(d, ion)

    # ---- phenotype nodes + HPO hierarchy ----
    nodes = pl.DataFrame([{
        "id": i, "name": t.name, "definition": t.definition, "category": "biolink:PhenotypicFeature",
        "lab_class": lab_class.get(i), "loinc": loinc_map.get(i, []), "ion": ion_of.get(i, (None,))[0],
        "source": "HPO", "source_version": v,
    } for i, t in sorted(T.items())], infer_schema_length=None)
    write_nodes(nodes, "phenotype")
    isa = pl.DataFrame([{"subject": i, "predicate": "PHENOTYPE_IS_A", "object": p} for i, t in T.items()
                        for p in t.is_a if p in T]).with_columns(
        source=pl.lit("HPO"), source_version=pl.lit(v), evidence_type=pl.lit("curated"))
    write_edges(isa, "phenotype_isa")

    # ---- annotations ----
    ann = pl.read_csv(hpoa_path, separator="\t", comment_prefix="#", quote_char=None,
                      infer_schema_length=0)
    n_raw = ann.height
    ann = ann.with_columns(pl.col("hpo_id").replace(replaced))
    ann, map_stats = to_mondo(ann, "database_id")
    p = ann.filter(pl.col("aspect") == "P")
    p = p.with_columns(
        pl.col("frequency").map_elements(_freq, return_dtype=pl.Float64).alias("freq"),
        pl.when(pl.col("qualifier") == "NOT").then(pl.lit("NOT_HAS_PHENOTYPE"))
        .otherwise(pl.lit("HAS_PHENOTYPE")).alias("predicate"),
        pl.when(pl.col("evidence") == "IEA").then(pl.lit("text_mined")).otherwise(pl.lit("curated"))
        .alias("ev"),
    )
    mapped = p.filter(pl.col("mondo_id").is_not_null() & pl.col("hpo_id").is_in(list(T)))
    agg = mapped.group_by("mondo_id", "predicate", "hpo_id").agg(
        pl.col("database_id").unique().sort().alias("source_ids"),
        pl.col("freq").max().alias("score"),
        pl.col("frequency").drop_nulls().unique().sort().alias("frequency_raw"),
        pl.col("onset").drop_nulls().unique().sort().alias("onset"),
        pl.col("sex").drop_nulls().unique().sort().alias("sex"),
        pl.col("modifier").drop_nulls().unique().sort().alias("modifier"),
        pl.col("evidence").unique().sort().alias("evidence_codes"),
        # curated wins if any supporting row is curated
        pl.when((pl.col("ev") == "curated").any()).then(pl.lit("curated")).otherwise(pl.lit("text_mined"))
        .first().alias("evidence_type"),
    )
    pheno = agg.select(
        pl.col("mondo_id").alias("subject"), "predicate", pl.col("hpo_id").alias("object"),
        pl.lit("HPO").alias("source"), pl.lit(v).alias("source_version"), "evidence_type", "score",
        pl.struct("source_ids", "frequency_raw", "onset", "sex", "modifier", "evidence_codes")
        .map_elements(lambda r: json.dumps({k: x for k, x in r.items() if x}), return_dtype=pl.Utf8)
        .alias("qualifiers"),
    )
    # NOT_HAS_PHENOTYPE edges are curated assertions of absence (HPO 'NOT' qualifier)
    pheno = pheno.with_columns(
        pl.when(pl.col("predicate") == "NOT_HAS_PHENOTYPE").then(pl.lit("curated"))
        .otherwise(pl.col("evidence_type")).alias("evidence_type"))
    has = write_edges(pheno.filter(pl.col("predicate") == "HAS_PHENOTYPE"), "has_phenotype")
    nothas = write_edges(pheno.filter(pl.col("predicate") == "NOT_HAS_PHENOTYPE"), "not_has_phenotype")

    # ---- diagnostic signals from lab-measurable phenotypes ----
    lab_ids = set(lab_class) | set(loinc_map)
    diag = has.filter(pl.col("object").is_in(list(lab_ids))).with_columns(
        pl.lit("HAS_DIAGNOSTIC_SIGNAL").alias("predicate"),
        pl.lit("HPO").alias("source"),
        pl.lit("curated").alias("evidence_type"),
        pl.struct(pl.col("object").replace_strict(lab_class, default=None).alias("signal_class"),
                  pl.col("object").replace_strict({k: json.dumps(v) for k, v in loinc_map.items()},
                                                  default=None).alias("loinc"),
                  pl.col("qualifiers").alias("hpo_qualifiers"))
        .map_elements(lambda r: json.dumps({"signal_class": r["signal_class"] or "loinc_mapped",
                                            "loinc": json.loads(r["loinc"]) if r["loinc"] else [],
                                            "phenotype_annotation": json.loads(r["hpo_qualifiers"]),
                                            "basis": "HPO laboratory-abnormality phenotype"}),
                      return_dtype=pl.Utf8).alias("qualifiers"),
    )
    diag.write_parquet("data/processed/_diag_hpo.parquet")  # merged with other signal sources later

    # ---- ion-level phenotypes -> ION_ASSOCIATED (disease -> ChEBI ion) ----
    ion_map = {k: v[0] for k, v in ion_of.items()}
    ions = has.filter(pl.col("object").is_in(list(ion_of))).with_columns(
        pl.col("object").alias("hpo_id"), pl.col("object").replace_strict(ion_map).alias("ion"))
    ions = ions.group_by("subject", "ion").agg(
        pl.col("hpo_id").unique().sort().alias("hpo_terms"),
        pl.col("score").max(),
        pl.when((pl.col("evidence_type") == "curated").any()).then(pl.lit("curated"))
        .otherwise(pl.lit("text_mined")).first().alias("ev0"),
    ).select(
        "subject", pl.lit("ION_ASSOCIATED").alias("predicate"), pl.col("ion").alias("object"),
        pl.lit("HPO").alias("source"), pl.lit(v).alias("source_version"),
        # ION_ASSOCIATED allows curated|statistical; an HPO ion phenotype is a curated clinical observation
        pl.lit("curated").alias("evidence_type"), "score",
        pl.col("hpo_terms").map_elements(lambda x: json.dumps({"hpo_terms": list(x),
                                                                "basis": "HPO ion-level phenotype"}),
                                         return_dtype=pl.Utf8).alias("qualifiers"),
    )
    ions.write_parquet("data/processed/_ion_hpo.parquet")
    ion_nodes = pl.DataFrame([{"id": c, "name": n, "category": "biolink:SmallMolecule", "class": "ion",
                               "source": "ChEBI (via HPO ion branches)", "source_version": v}
                              for c, n in {v_ for v_ in ion_of.values()}])
    ion_nodes.write_parquet("data/processed/_nodes_ion_hpo.parquet")

    unmapped = (ann.filter(pl.col("mondo_id").is_null()).select("database_id", "disease_name").unique()
                .sort("database_id"))
    unmapped.write_csv("reports/ingest/hpo_unmapped_diseases.tsv", separator="\t")
    stats = {
        "source_version": v,
        "annotation_rows": n_raw,
        "aspect_P_rows": p.height,
        "id_mapping": map_stats,
        "rows_mapped_rate": round(p.filter(pl.col("mondo_id").is_not_null()).height / p.height, 4),
        "HAS_PHENOTYPE": {"edges": has.height, "diseases": has["subject"].n_unique(),
                          "phenotypes": has["object"].n_unique(),
                          "by_evidence_type": dict(has.group_by("evidence_type").len().iter_rows()),
                          "with_frequency": int(has["score"].is_not_null().sum())},
        "NOT_HAS_PHENOTYPE": {"edges": nothas.height, "diseases": nothas["subject"].n_unique()},
        "HAS_DIAGNOSTIC_SIGNAL_hpo": {"edges": diag.height, "diseases": diag["subject"].n_unique(),
                                      "hpo_terms": diag["object"].n_unique(),
                                      "lab_terms_available": len(lab_ids),
                                      "loinc_mapped_hpo_terms": len(loinc_map)},
        "ION_ASSOCIATED_hpo": {"edges": ions.height, "diseases": ions["subject"].n_unique(),
                               "ions": ions["object"].n_unique()},
        "phenotype_nodes": nodes.height,
    }
    save_report("hpo", stats)
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
