"""EWAS Catalog (MRC-IEU) -> CPG_ASSOCIATED (disease -> CpG site), statistical only.

* Associations kept at p < 1e-7 (the catalogue's own reporting threshold is 1e-4).
* Study traits map to MONDO by (1) the study's EFO/MONDO annotations through the xref index,
  then (2) exact match of the trait text to a MONDO label or EXACT synonym (case-insensitive).
  Most EWAS traits are exposures or quantitative traits (smoking, BMI, age), not diseases, so
  they won't map. That is expected; every unmapped trait is logged with its study count.
* One edge per (disease, CpG): score = -log10(min p); qualifiers list the supporting studies.

Citation required: Battram et al., Wellcome Open Res 2022 (7:41), plus the original studies.
"""
from __future__ import annotations

import json

import polars as pl

from ..config import PROCESSED, source
from ..download import get
from ..idmap import drop_ancestors, to_mondo
from .common import save_report, write_edges

P_MAX = 1e-7


def _label_index() -> dict[str, str]:
    n = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name", "synonyms"])
    idx: dict[str, set[str]] = {}
    for i, name, syns in n.iter_rows():
        for s in [name, *syns]:
            idx.setdefault(s.lower().strip(), set()).add(i)
    return {k: next(iter(v)) for k, v in idx.items() if len(v) == 1}


def run() -> dict:
    v = source("ewas_catalog")["version"]
    studies = pl.read_csv(get("ewas_catalog", "ewascatalog-studies.txt.gz"), separator="\t",
                          infer_schema_length=0, quote_char=None)
    # (1) EFO / MONDO annotations
    s = studies.select("study_id", "trait", pl.col("efo").fill_null("").str.split(",").alias("efo"))
    s = s.explode("efo").with_columns(pl.col("efo").str.strip_chars())
    s = s.filter(pl.col("efo").str.len_chars() > 0)
    s, efo_stats = to_mondo(s, "efo")
    by_efo = s.filter(pl.col("mondo_id").is_not_null()).select("study_id", "mondo_id", pl.lit("efo_xref").alias("how"))
    # (2) exact label / synonym match for studies with no EFO hit
    lab = _label_index()
    rest = studies.filter(~pl.col("study_id").is_in(by_efo["study_id"].implode()))
    by_label = rest.select("study_id", pl.col("trait").str.to_lowercase().str.strip_chars()
                           .replace_strict(lab, default=None).alias("mondo_id")) \
        .filter(pl.col("mondo_id").is_not_null()).with_columns(pl.lit("exact_label").alias("how"))
    study2d = pl.concat([by_efo, by_label]).unique(["study_id", "mondo_id"])
    # a study annotated with both a disease and its parent (e.g. RCC + clear-cell RCC) keeps the specific one
    n_before = study2d.height
    study2d = drop_ancestors(study2d, "study_id")
    n_ancestor_dropped = n_before - study2d.height

    mapped_ids = set(study2d["study_id"])
    unmapped = (studies.filter(~pl.col("study_id").is_in(list(mapped_ids)))
                .group_by("trait").agg(pl.len().alias("studies"), pl.col("efo").first())
                .sort("studies", descending=True))
    unmapped.write_csv("reports/ingest/ewas_unmapped_traits.tsv", separator="\t")

    res = pl.read_csv(get("ewas_catalog", "ewascatalog-results.txt.gz"), separator="\t", quote_char=None,
                      columns=["cpg", "beta", "p", "study_id", "gene"],
                      schema_overrides={"p": pl.Float64, "beta": pl.Utf8})
    n_all = res.height
    res = res.filter(pl.col("p") < P_MAX)
    n_sig = res.height
    j = res.join(study2d, on="study_id", how="inner")
    agg = j.group_by("mondo_id", "cpg").agg(
        pl.col("p").min().alias("min_p"),
        pl.col("study_id").unique().sort().alias("studies"),
        pl.col("gene").drop_nulls().first().alias("gene"),
        pl.col("how").unique().sort().alias("trait_mapping"),
    )
    edges = agg.select(
        pl.col("mondo_id").alias("subject"), pl.lit("CPG_ASSOCIATED").alias("predicate"),
        ("CPG:" + pl.col("cpg")).alias("object"), pl.lit("EWAS Catalog").alias("source"),
        pl.lit(v).alias("source_version"), pl.lit("statistical").alias("evidence_type"),
        (-pl.col("min_p").clip(lower_bound=1e-300).log10()).alias("score"),
        pl.struct("min_p", "studies", "gene", "trait_mapping").map_elements(
            lambda r: json.dumps({"min_p": r["min_p"], "studies": list(r["studies"]),
                                  "annotated_gene": r["gene"], "trait_mapping": list(r["trait_mapping"])}),
            return_dtype=pl.Utf8).alias("qualifiers"))
    edges = write_edges(edges, "cpg_associated")
    # CpG nodes (minimal: id + annotated gene)
    cpg_nodes = j.group_by("cpg").agg(pl.col("gene").drop_nulls().first()).select(
        ("CPG:" + pl.col("cpg")).alias("id"), pl.col("cpg").alias("name"), pl.col("gene").alias("annotated_gene"),
        pl.lit("biolink:GenomicEntity").alias("category"), pl.lit("EWAS Catalog").alias("source"),
        pl.lit(v).alias("source_version"))
    cpg_nodes.write_parquet(PROCESSED / "nodes_cpg.parquet")

    stats = {
        "source_version": v, "studies": studies.height,
        "studies_mapped_to_mondo": len(mapped_ids),
        "study_disease_pairs_dropped_as_ancestor": n_ancestor_dropped,
        "studies_mapped_by": dict(study2d.unique("study_id").group_by("how").len().iter_rows()),
        "distinct_traits": studies["trait"].n_unique(), "unmapped_traits": unmapped.height,
        "efo_id_mapping": efo_stats,
        "result_rows": n_all, f"rows_p_lt_{P_MAX}": n_sig,
        "CPG_ASSOCIATED": {"edges": edges.height, "diseases": edges["subject"].n_unique(),
                           "cpgs": edges["object"].n_unique()},
        "top_diseases_by_cpgs": dict(edges.group_by("subject").len().sort("len", descending=True)
                                     .head(10).iter_rows()),
    }
    save_report("ewas", stats)
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
