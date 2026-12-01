"""Open Targets Platform 26.09 -> ASSOCIATED_WITH_GENE, GWAS_LOCUS, cancer-biomarker diagnostic signals.

ASSOCIATED_WITH_GENE  association_by_datasource_direct: one edge per (disease, gene, datasource).
                      score = OT datasource-level association score (0-1). Each datasource keeps
                      its own `source` ("OpenTargets:<datasourceId>") and its own evidence_type
                      (DATASOURCE_EVIDENCE below), so association and causation never blur.
                      Curated sources (Monarch, GenCC) go in alongside them from genes_curated.py.
GWAS_LOCUS            evidence_gwas_credible_sets: one edge per (disease, gene); score = max
                      locus-to-gene (L2G) score over that disease's credible sets; qualifiers keep
                      the number of loci and up to 25 studyLocusIds. Only traits that map to a
                      MONDO disease are kept (many GWAS traits are measurements, not diseases).
HAS_DIAGNOSTIC_SIGNAL evidence_cancer_biomarkers: disease -> biomarker gene (curated, with the
                      biomarker name, drug-response context and confidence).

Disease ids use diseaseFromSourceMappedId where present (the direct trait mapping), else diseaseId.
"""
from __future__ import annotations

import json

import polars as pl

from ..config import PROCESSED
from ..idmap import build_ot_bridge, to_mondo
from .common import OT_VERSION, ot_dataset, ot_scan, save_report, write_edges

# Datasources left out of ASSOCIATED_WITH_GENE (counted in the report):
EXCLUDED_DATASOURCES = {
    "clinical_precedence": "gene is the target of a drug tried in the disease; not genetic evidence, and already "
                           "represented by INVESTIGATED_FOR/TREATED_BY + DRUG_TARGETS (e.g. it linked cystic "
                           "fibrosis to ribosomal proteins via aminoglycoside antibiotics)",
    "cancer_biomarkers": "ingested separately as HAS_DIAGNOSTIC_SIGNAL",
}

DATASOURCE_EVIDENCE = {
    "gwas_credible_sets": "statistical", "gene_burden": "statistical", "expression_atlas": "statistical",
    "intogen": "statistical", "crispr_screen": "statistical", "crispr": "statistical",
    "eva": "curated", "eva_somatic": "curated", "clingen": "curated", "gene2phenotype": "curated",
    "orphanet": "curated", "uniprot_literature": "curated", "uniprot_variants": "curated",
    "genomics_england": "curated", "cancer_gene_census": "curated", "reactome": "curated",
    "clinical_precedence": "curated", "cancer_biomarkers": "curated",
    "europepmc": "text_mined",
    "impc": "predicted",
}


def _mondo_lookup(ids: pl.Series) -> tuple[dict, dict]:
    df, stats = to_mondo(pl.DataFrame({"d": ids.unique()}), "d")
    return dict(zip(df["d"], df["mondo_id"])), stats


def associations() -> tuple[pl.DataFrame, dict]:
    # OT 26.x schema: one row per (disease, target, aggregationType=datasourceId, aggregationValue)
    lf = ot_scan("association_by_datasource_direct").filter(pl.col("aggregationType") == "datasourceId")
    a = lf.select("diseaseId", "targetId", pl.col("aggregationValue").alias("datasourceId"),
                  pl.col("associationScore").alias("score"), "evidenceCount").collect()
    cols = a.columns
    n0 = a.height
    m, ms = _mondo_lookup(a["diseaseId"])
    a = a.with_columns(pl.col("diseaseId").replace_strict(m, default=None).alias("mondo_id"))
    unknown_ds = set(a["datasourceId"].unique()) - set(DATASOURCE_EVIDENCE)
    excluded = dict(a.filter(pl.col("datasourceId").is_in(list(EXCLUDED_DATASOURCES)))
                    .group_by("datasourceId").len().iter_rows())
    a = a.filter(pl.col("mondo_id").is_not_null() & ~pl.col("datasourceId").is_in(list(EXCLUDED_DATASOURCES)))
    ec = pl.col("evidenceCount").cast(pl.Utf8) if "evidenceCount" in cols else pl.lit("null")
    e = a.select(
        pl.col("mondo_id").alias("subject"), pl.lit("ASSOCIATED_WITH_GENE").alias("predicate"),
        pl.col("targetId").alias("object"), ("OpenTargets:" + pl.col("datasourceId")).alias("source"),
        pl.lit(OT_VERSION).alias("source_version"),
        pl.col("datasourceId").replace_strict(DATASOURCE_EVIDENCE, default="statistical").alias("evidence_type"),
        pl.col("score").cast(pl.Float64),
        pl.concat_str([pl.lit('{"datasource": "'), pl.col("datasourceId"), pl.lit('", "evidence_count": '), ec,
                       pl.lit(', "disease_id_source": "'), pl.col("diseaseId"), pl.lit('"}')]).alias("qualifiers"))
    stats = {"rows": n0, "rows_mapped": a.height, "disease_mapping_summary": {
        k: v for k, v in ms.items() if v["distinct_ids"] >= 50}, "unknown_datasources": sorted(unknown_ds),
        "excluded_datasources": {k: {"rows": excluded.get(k, 0), "reason": v} for k, v in EXCLUDED_DATASOURCES.items()},
        "by_datasource": dict(a.group_by("datasourceId").len().sort("len", descending=True).iter_rows())}
    return e, stats


def gwas() -> tuple[pl.DataFrame, dict]:
    g = ot_scan("evidence_gwas_credible_sets").select(
        pl.coalesce("diseaseFromSourceMappedId", "diseaseId").alias("d"), "targetId", "score",
        "studyLocusId").collect()
    n0 = g.height
    m, ms = _mondo_lookup(g["d"])
    g = g.with_columns(pl.col("d").replace_strict(m, default=None).alias("mondo_id")).filter(
        pl.col("mondo_id").is_not_null())
    agg = g.group_by("mondo_id", "targetId").agg(
        pl.col("score").max().alias("l2g_max"), pl.col("studyLocusId").n_unique().alias("n_loci"),
        pl.col("studyLocusId").unique().sort().head(25).alias("loci"))
    e = agg.select(
        pl.col("mondo_id").alias("subject"), pl.lit("GWAS_LOCUS").alias("predicate"),
        pl.col("targetId").alias("object"), pl.lit("OpenTargets:gwas_credible_sets").alias("source"),
        pl.lit(OT_VERSION).alias("source_version"), pl.lit("statistical").alias("evidence_type"),
        pl.col("l2g_max").alias("score"),
        pl.struct("n_loci", "loci").map_elements(
            lambda r: json.dumps({"n_loci": r["n_loci"], "study_locus_ids": list(r["loci"]),
                                  "score": "max locus-to-gene (L2G)"}), return_dtype=pl.Utf8).alias("qualifiers"))
    traits = g["d"].n_unique()
    return e, {"evidence_rows": n0, "rows_mapped": g.height, "distinct_traits_mapped": traits,
               "distinct_traits_total": len(m), "trait_mapping_summary": {
                   k: v for k, v in ms.items() if v["distinct_ids"] >= 20},
               "edges": e.height, "diseases": e["subject"].n_unique(), "genes": e["object"].n_unique(),
               "edges_l2g_ge_0.5": int((e["score"] >= 0.5).sum())}


def biomarkers() -> tuple[pl.DataFrame, dict]:
    b = ot_scan("evidence_cancer_biomarkers").collect()
    n0 = b.height
    m, _ms = _mondo_lookup(b["diseaseId"])
    b = b.with_columns(pl.col("diseaseId").replace_strict(m, default=None).alias("mondo_id")).filter(
        pl.col("mondo_id").is_not_null() & pl.col("targetId").is_not_null())
    agg = b.group_by("mondo_id", "targetId").agg(
        pl.col("score").max(), pl.col("biomarkerName").unique().sort(), pl.col("drugId").drop_nulls().unique().sort(),
        pl.col("confidence").unique().sort(), pl.col("drugResponse").drop_nulls().unique().sort())
    e = agg.select(
        pl.col("mondo_id").alias("subject"), pl.lit("HAS_DIAGNOSTIC_SIGNAL").alias("predicate"),
        pl.col("targetId").alias("object"), pl.lit("OpenTargets:cancer_biomarkers").alias("source"),
        pl.lit(OT_VERSION).alias("source_version"), pl.lit("curated").alias("evidence_type"),
        pl.col("score").cast(pl.Float64),
        pl.struct("biomarkerName", "drugId", "confidence", "drugResponse").map_elements(
            lambda r: json.dumps({"signal_class": "cancer_biomarker", "biomarkers": list(r["biomarkerName"]),
                                  "drug_context": list(r["drugId"]), "confidence": list(r["confidence"]),
                                  "drug_response": list(r["drugResponse"]),
                                  "basis": "Cancer Genome Interpreter biomarker (via Open Targets)"}),
            return_dtype=pl.Utf8).alias("qualifiers"))
    return e, {"rows": n0, "edges": e.height, "diseases": e["subject"].n_unique()}


def run() -> dict:
    bridge = build_ot_bridge(pl.read_parquet(str(ot_dataset("disease") / "*.parquet")), OT_VERSION)
    stats = {"ot_version": OT_VERSION, "efo_bridge": bridge}
    a, stats["associations"] = associations()
    cur = pl.read_parquet(PROCESSED / "_assoc_gene_curated.parquet")
    assoc = write_edges(pl.concat([a, cur.select(a.columns)]), "associated_with_gene")
    stats["ASSOCIATED_WITH_GENE"] = {
        "edges": assoc.height, "diseases": assoc["subject"].n_unique(), "genes": assoc["object"].n_unique(),
        "by_evidence_type": dict(assoc.group_by("evidence_type").len().sort("evidence_type").iter_rows())}
    g, stats["GWAS_LOCUS"] = gwas()
    write_edges(g, "gwas_locus")
    b, stats["cancer_biomarkers"] = biomarkers()
    b.write_parquet(PROCESSED / "_diag_ot.parquet")
    save_report("open_targets", stats)
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
