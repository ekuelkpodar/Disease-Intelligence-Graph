"""Phase 3: assemble one heterogeneous graph, validate it, export it.

Inputs   data/processed/nodes_*.parquet, data/processed/edges_*.parquet (Phase 2)
Outputs  data/graph/nodes.parquet, data/graph/edges.parquet     collapsed, validated graph
         data/export/kgx/dig_kgx.tar.gz                         KGX TSV (biolink categories/predicates)
         data/export/neo4j/                                     neo4j-admin bulk-import CSVs + schema.cypher
         reports/validation.json, reports/graph_stats.json

Duplicate collapse: edges sharing (subject, predicate, object, evidence_type) become one edge.
`score` = max over sources; `sources`, `source_versions`, `source_scores` keep every source;
`qualifiers` becomes a JSON object keyed by source. Evidence types are never merged: a curated
and a statistical gene-disease link stay two edges.

Hard errors (build fails): dangling edges, missing provenance, domain/range violations,
evidence types a predicate doesn't allow, self-loops or cycles in IS_A / PHENOTYPE_IS_A /
SUBPATHWAY_OF, duplicate node ids.
"""
from __future__ import annotations

import glob
import gzip
import json
import shutil
import sys
import tarfile
import time
from pathlib import Path

import networkx as nx
import polars as pl

from ..config import DATA, PROCESSED, REPORTS, sources
from ..schema import EDGE_SCHEMA, NODE_TYPES, PREDICATES, node_type

GRAPH = DATA / "graph"
EXPORT = DATA / "export"
HIERARCHIES = ("IS_A", "PHENOTYPE_IS_A", "SUBPATHWAY_OF")

# Strict id grammar per node type: catches joined ids ("CHEMBL1,CHEMBL2"), stray whitespace, versions.
ID_PATTERN = {
    "disease": r"^MONDO:\d{7}$", "gene": r"^ENSG\d{11}$", "phenotype": r"^HP:\d{7}$", "drug": r"^CHEMBL\d+$",
    "organism": r"^NCBITaxon:\d+$", "anatomy": r"^UBERON:\d{7}$", "tissue": r"^(GTEX|HPA):[A-Za-z0-9_(),\-]+$",
    "pathway": r"^REACT:R-HSA-\d+$", "metabolite": r"^(CHEBI:\d+|HMDB:HMDB\d{7})$", "cpg": r"^CPG:(cg|ch\.)[\w.]+$",
}

# primary knowledge source -> Biolink Information Resource Registry id (checked 2026-12-01).
# not_in_registry: ids the source itself publishes (MeDIC, CURE ID) or a local placeholder.
INFORES = {
    "MONDO": "infores:mondo", "HPO": "infores:hpo-annotations", "STRING": "infores:string",
    "Reactome": "infores:reactome", "GTEx": "infores:gtex", "HPA": "infores:hpa", "GenCC": "infores:gencc",
    "Monarch:omim": "infores:omim", "Monarch:orphanet": "infores:orphanet", "Monarch:clingen": "infores:clingen",
    "ChEMBL": "infores:chembl", "MeDIC": "infores:medic", "CURE ID": "infores:cureid",
    "EWAS Catalog": "infores:ewas-catalog", "OpenTargets:cancer_biomarkers": "infores:cgi",
}
NOT_IN_REGISTRY = {"infores:medic", "infores:cureid", "infores:ewas-catalog"}
AGGREGATOR = {"Monarch:omim": "infores:monarchinitiative", "Monarch:orphanet": "infores:monarchinitiative",
              "Monarch:clingen": "infores:monarchinitiative", "CURE ID": "infores:monarchinitiative",
              "OpenTargets:cancer_biomarkers": "infores:open-targets"}
KNOWLEDGE = {  # evidence_type -> (biolink knowledge_level, agent_type)
    "curated": ("knowledge_assertion", "manual_agent"),
    "statistical": ("statistical_association", "data_analysis_pipeline"),
    "text_mined": ("knowledge_assertion", "text_mining_agent"),
    "predicted": ("prediction", "computational_model"),
}


def _infores(src: str) -> str:
    if src in INFORES:
        return INFORES[src]
    if src.startswith("OpenTargets:"):
        return "infores:open-targets"
    return "infores:" + src.lower().replace(" ", "-")


# ---------------------------------------------------------------- load
def load_nodes() -> pl.DataFrame:
    frames = []
    for p in sorted(glob.glob(str(PROCESSED / "nodes_*.parquet"))):
        t = Path(p).stem.removeprefix("nodes_")
        if t not in NODE_TYPES:          # e.g. nodes_gene_direction.parquet (v3 Phase 2 annotations, not a node table)
            continue
        df = pl.read_parquet(p)
        extra = [c for c in df.columns if c not in ("id", "name", "category", "source", "source_version")]
        attrs = pl.struct(extra).struct.json_encode() if extra else pl.lit("{}")
        frames.append(df.select(
            "id", pl.col("name").cast(pl.Utf8), pl.col("category").cast(pl.Utf8), pl.lit(t).alias("node_type"),
            pl.col("source").cast(pl.Utf8), pl.col("source_version").cast(pl.Utf8), attrs.alias("attributes")))
    return pl.concat(frames)


def load_edges() -> pl.DataFrame:
    files = [p for p in sorted(glob.glob(str(PROCESSED / "edges_*.parquet")))]
    return pl.concat([pl.read_parquet(p).select(list(EDGE_SCHEMA)) for p in files])


# ---------------------------------------------------------------- collapse
def collapse(e: pl.DataFrame) -> pl.DataFrame:
    key = ["subject", "predicate", "object", "evidence_type"]
    e = e.with_columns(
        pl.concat_str([pl.lit('"'), pl.col("source"), pl.lit('": '), pl.col("qualifiers").fill_null("null")])
        .alias("_q"))
    return (e.sort(key + ["source"]).group_by(key, maintain_order=True).agg(
        pl.col("score").max(),
        pl.col("source").alias("sources"),
        pl.col("source_version").alias("source_versions"),
        pl.col("score").alias("source_scores"),
        pl.concat_str([pl.lit("{"), pl.col("_q").str.join(", "), pl.lit("}")]).alias("qualifiers"),
    ).with_columns(pl.col("sources").list.len().alias("n_sources")))


# ---------------------------------------------------------------- validate
def validate(nodes: pl.DataFrame, raw: pl.DataFrame, edges: pl.DataFrame) -> dict:
    errors, warnings, checks = [], [], {}

    dup_nodes = nodes.filter(pl.col("id").is_duplicated())
    checks["duplicate_node_ids"] = dup_nodes["id"].n_unique()
    if dup_nodes.height:
        errors.append(f"{checks['duplicate_node_ids']} node ids appear in more than one node table: "
                      f"{dup_nodes['id'].unique().head(5).to_list()}")

    ids = nodes["id"].implode()
    dang = raw.filter(~pl.col("subject").is_in(ids) | ~pl.col("object").is_in(ids))
    checks["dangling_edges"] = dang.height
    if dang.height:
        by = dang.group_by("predicate").len().sort("len", descending=True)
        errors.append(f"{dang.height} dangling edges: {dict(by.iter_rows())}")

    prov = raw.filter(pl.any_horizontal(pl.col(c).is_null() | (pl.col(c).cast(pl.Utf8) == "")
                                        for c in ("source", "source_version", "evidence_type")))
    checks["edges_missing_provenance"] = prov.height
    if prov.height:
        errors.append(f"{prov.height} edges lack source/source_version/evidence_type")

    unknown_pred = set(raw["predicate"].unique()) - set(PREDICATES)
    checks["unknown_predicates"] = sorted(unknown_pred)
    if unknown_pred:
        errors.append(f"unknown predicates {sorted(unknown_pred)}")

    type_of = dict(zip(nodes["id"], nodes["node_type"]))
    dr = {}
    for (pred,), sub in raw.group_by("predicate"):
        if pred not in PREDICATES:
            continue
        dom, rng, _, evs = PREDICATES[pred]
        st = sub.select(pl.col("subject").replace_strict(type_of, default=None).alias("t"))["t"]
        ot = sub.select(pl.col("object").replace_strict(type_of, default=None).alias("t"))["t"]
        bad_s = int((~st.is_in(list(dom))).sum())
        bad_o = int((~ot.is_in(list(rng))).sum())
        bad_ev = sub.filter(~pl.col("evidence_type").is_in(list(evs))).height
        dr[pred] = {"edges": sub.height, "bad_domain": bad_s, "bad_range": bad_o, "bad_evidence_type": bad_ev}
        if bad_s or bad_o or bad_ev:
            errors.append(f"{pred}: {bad_s} domain, {bad_o} range, {bad_ev} evidence-type violations")
    checks["domain_range"] = dr

    bad_ids = {}
    for t, pat in ID_PATTERN.items():
        sub = nodes.filter((pl.col("node_type") == t) & ~pl.col("id").str.contains(pat))
        if sub.height:
            bad_ids[t] = {"count": sub.height, "examples": sub["id"].head(5).to_list()}
    checks["malformed_node_ids"] = bad_ids
    if bad_ids:
        errors.append(f"malformed node ids: {bad_ids}")

    # prefix sanity: node table type must agree with the id prefix rule
    mism = nodes.with_columns(pl.col("id").map_elements(node_type, return_dtype=pl.Utf8).alias("_t"))
    mism = mism.filter(pl.col("_t") != pl.col("node_type"))
    checks["node_type_prefix_mismatches"] = mism.height
    if mism.height:
        errors.append(f"{mism.height} nodes whose id prefix disagrees with their table, e.g. "
                      f"{mism.select('id', 'node_type', '_t').head(3).to_dicts()}")

    hier = {}
    for pred in HIERARCHIES:
        h = raw.filter(pl.col("predicate") == pred).select("subject", "object").unique()
        loops = h.filter(pl.col("subject") == pl.col("object")).height
        g = nx.DiGraph(h.iter_rows())
        acyclic = nx.is_directed_acyclic_graph(g)
        cyc = [] if acyclic else nx.find_cycle(g)[:10]
        hier[pred] = {"edges": h.height, "self_loops": loops, "acyclic": acyclic, "example_cycle": cyc}
        if loops:
            errors.append(f"{pred}: {loops} self-loops")
        if not acyclic:
            errors.append(f"{pred}: cycle found {cyc}")
    checks["hierarchies"] = hier

    # soft checks
    sc = raw.filter(pl.col("score").is_not_null())
    out_of_unit = sc.filter((pl.col("score") < 0) | (pl.col("score") > 1)).group_by("predicate", "source").len()
    checks["scores_outside_0_1_by_predicate_source"] = [
        {"predicate": a, "source": b, "edges": c} for a, b, c in out_of_unit.iter_rows()]
    if out_of_unit.height:
        warnings.append("some scores are not on a 0-1 scale (TPM, -log10 p, log10 concentration); "
                        "they are documented per source in qualifiers and must not be compared across sources")
    self_loops_other = raw.filter((pl.col("subject") == pl.col("object"))
                                  & ~pl.col("predicate").is_in(list(HIERARCHIES))).height
    checks["self_loops_non_hierarchy"] = self_loops_other
    if self_loops_other:
        warnings.append(f"{self_loops_other} self-loops outside hierarchies")

    used = pl.concat([edges["subject"], edges["object"]]).unique()
    iso = nodes.filter(~pl.col("id").is_in(used.implode()))
    checks["isolated_nodes_by_type"] = dict(iso.group_by("node_type").len().sort("node_type").iter_rows())
    dis = nodes.filter(pl.col("node_type") == "disease")["id"]
    non_isa = edges.filter(~pl.col("predicate").is_in(list(HIERARCHIES)))
    dis_with = pl.concat([non_isa["subject"], non_isa["object"]]).unique()
    checks["diseases_with_no_non_hierarchy_edge"] = int((~dis.is_in(dis_with.implode())).sum())
    warnings.append(f"{checks['diseases_with_no_non_hierarchy_edge']} of {dis.len()} diseases have no edge "
                    "besides IS_A (mostly grouping classes and poorly annotated rare entities)")
    checks["duplicate_rows_collapsed"] = raw.height - edges.height
    checks["edges_multi_source"] = int((edges["n_sources"] > 1).sum())
    return {"ok": not errors, "hard_errors": errors, "warnings": warnings, "checks": checks}


# ---------------------------------------------------------------- export
def export_kgx(nodes: pl.DataFrame, edges: pl.DataFrame) -> Path:
    out = EXPORT / "kgx"
    out.mkdir(parents=True, exist_ok=True)
    nodes.select("id", "category", "name", pl.col("source").alias("provided_by"),
                 "source_version", "node_type", "attributes") \
        .write_csv(out / "dig_nodes.tsv", separator="\t")
    biolink = {p: v[2] for p, v in PREDICATES.items()}
    kl = {k: v[0] for k, v in KNOWLEDGE.items()}
    ag = {k: v[1] for k, v in KNOWLEDGE.items()}
    first = pl.col("sources").list.first()
    e = edges.with_columns(
        pl.concat_str([pl.lit("dig:"), pl.col("subject"), pl.lit("|"), pl.col("predicate"), pl.lit("|"),
                       pl.col("object"), pl.lit("|"), pl.col("evidence_type")]).alias("id"),
        pl.col("predicate").replace_strict(biolink).alias("biolink_predicate"),
        first.map_elements(_infores, return_dtype=pl.Utf8).alias("primary_knowledge_source"),
        pl.col("sources").list.eval(pl.element().map_elements(_infores, return_dtype=pl.Utf8))
        .list.unique().list.sort().list.join("|").alias("supporting_knowledge_sources"),
        pl.col("evidence_type").replace_strict(kl).alias("knowledge_level"),
        pl.col("evidence_type").replace_strict(ag).alias("agent_type"),
        pl.col("sources").list.join("|").alias("dig_sources"),
        pl.col("source_versions").list.join("|").alias("dig_source_versions"),
    )
    e.select("id", "subject", pl.col("biolink_predicate").alias("predicate"), "object",
             pl.col("predicate").alias("original_predicate"), "primary_knowledge_source",
             "supporting_knowledge_sources", pl.lit("infores:disease-intelligence-graph").alias("aggregator_knowledge_source"),
             "knowledge_level", "agent_type", "evidence_type", "score", "dig_sources", "dig_source_versions",
             "qualifiers") \
        .write_csv(out / "dig_edges.tsv", separator="\t")
    tar = out / "dig_kgx.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        for f in ("dig_nodes.tsv", "dig_edges.tsv"):
            t.add(out / f, arcname=f)
    for f in ("dig_nodes.tsv", "dig_edges.tsv"):
        (out / f).unlink()
    return tar


def _write_gz(df: pl.DataFrame, path: Path) -> None:
    with gzip.open(path, "wb", compresslevel=5) as fh:
        df.write_csv(fh)


NEO4J_LABEL = {t: c.split(":")[1] for t, c in NODE_TYPES.items()}
NEO4J_LABEL.update({"tissue": "Tissue", "anatomy": "AnatomicalEntity", "cpg": "CpGSite"})


def export_neo4j(nodes: pl.DataFrame, edges: pl.DataFrame) -> Path:
    out = EXPORT / "neo4j"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for (t,), sub in nodes.group_by("node_type"):
        sub.select(pl.col("id").alias("id:ID"), "name", pl.col("category").alias("category"),
                   pl.col("source").alias("source"), "source_version", "attributes",
                   pl.lit(f"{NEO4J_LABEL[t]};Entity").alias(":LABEL")) \
            .pipe(_write_gz, out / f"nodes_{t}.csv.gz")
    for (p,), sub in edges.group_by("predicate"):
        sub.select(pl.col("subject").alias(":START_ID"), pl.col("object").alias(":END_ID"),
                   pl.col("predicate").alias(":TYPE"), "evidence_type", pl.col("score").alias("score:float"),
                   pl.col("sources").list.join(";").alias("sources:string[]"),
                   pl.col("source_versions").list.join(";").alias("source_versions:string[]"),
                   "qualifiers") \
            .pipe(_write_gz, out / f"edges_{p}.csv.gz")
    labels = sorted({NEO4J_LABEL[t] for t in nodes["node_type"].unique()})
    cy = ["// Run after `neo4j-admin database import` (see import.sh).",
          "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE;"]
    for lab in labels:
        cy.append(f"CREATE INDEX {lab.lower()}_name IF NOT EXISTS FOR (n:{lab}) ON (n.name);")
    for p in sorted(edges["predicate"].unique()):
        cy.append(f"CREATE INDEX rel_{p.lower()}_evidence IF NOT EXISTS FOR ()-[r:{p}]-() ON (r.evidence_type);")
    (out / "schema.cypher").write_text("\n".join(cy) + "\n")
    node_args = " \\\n  ".join(f"--nodes=import/{Path(f).name}" for f in sorted(glob.glob(str(out / 'nodes_*.csv.gz'))))
    rel_args = " \\\n  ".join(f"--relationships=import/{Path(f).name}"
                              for f in sorted(glob.glob(str(out / 'edges_*.csv.gz'))))
    (out / "import.sh").write_text(
        "#!/usr/bin/env bash\n# Copy this directory into $NEO4J_HOME/import, stop Neo4j, then run this script.\n"
        "# DB defaults to 'neo4j' (Community edition supports only the default database).\n"
        "set -euo pipefail\nDB=${1:-neo4j}\n"
        "neo4j-admin database import full \"$DB\" --overwrite-destination \\\n  --array-delimiter=';' "
        "--multiline-fields=true \\\n  " + node_args + " \\\n  " + rel_args +
        "\n# then start Neo4j and run: cypher-shell -d \"$DB\" -f import/schema.cypher\n")
    return out


# ---------------------------------------------------------------- stats
def stats(nodes: pl.DataFrame, edges: pl.DataFrame) -> dict:
    return {
        "nodes": nodes.height,
        "nodes_by_type": dict(nodes.group_by("node_type").len().sort("node_type").iter_rows()),
        "edges": edges.height,
        "edges_by_predicate": dict(edges.group_by("predicate").len().sort("predicate").iter_rows()),
        "edges_by_evidence_type": dict(edges.group_by("evidence_type").len().sort("evidence_type").iter_rows()),
        "edges_by_predicate_evidence": [
            {"predicate": a, "evidence_type": b, "edges": c}
            for a, b, c in edges.group_by("predicate", "evidence_type").len().sort("predicate", "evidence_type")
            .iter_rows()],
        "infores_not_in_registry": sorted(NOT_IN_REGISTRY),
        "source_versions": {k: v.get("version") for k, v in sources().items() if isinstance(v, dict)},
    }


def run(export: bool = True) -> dict:
    t0 = time.time()
    nodes = load_nodes()
    raw = load_edges()
    edges = collapse(raw)
    v = validate(nodes, raw, edges)
    v["raw_edge_rows"] = raw.height
    v["collapsed_edges"] = edges.height
    (REPORTS / "validation.json").write_text(json.dumps(v, indent=2, default=str))
    if not v["ok"]:
        print("VALIDATION FAILED:\n  " + "\n  ".join(v["hard_errors"]), file=sys.stderr)
        sys.exit(1)
    GRAPH.mkdir(parents=True, exist_ok=True)
    nodes.write_parquet(GRAPH / "nodes.parquet")
    edges.write_parquet(GRAPH / "edges.parquet")
    s = stats(nodes, edges)
    if export:
        t = time.time()
        s["kgx"] = str(export_kgx(nodes, edges).relative_to(DATA.parent))
        s["neo4j"] = str(export_neo4j(nodes, edges).relative_to(DATA.parent))
        s["export_seconds"] = round(time.time() - t, 1)
    s["seconds"] = round(time.time() - t0, 1)
    (REPORTS / "graph_stats.json").write_text(json.dumps(s, indent=2, default=str))
    return {"validation": v, "stats": s}


if __name__ == "__main__":
    r = run(export="--no-export" not in sys.argv)
    print(json.dumps({"ok": r["validation"]["ok"], "warnings": r["validation"]["warnings"],
                      "raw_edge_rows": r["validation"]["raw_edge_rows"],
                      "collapsed_edges": r["validation"]["collapsed_edges"],
                      **{k: r["stats"][k] for k in ("nodes_by_type", "edges_by_evidence_type", "seconds")}}, indent=2))
