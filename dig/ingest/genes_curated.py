"""Curated gene -> disease links: Monarch (OMIM, Orphanet, ClinGen) + GenCC.

Gene ids become unversioned Ensembl (ENSG) through HGNC (Monarch's hgnc_gene_nodes.tsv carries
ENSEMBL and OMIM-gene xrefs). Disease ids go through the MONDO xref index.

Predicate rules (all evidence_type 'curated'):
  CAUSED_BY_GENE        biolink:causes (OMIM, Orphanet, ClinGen);
                        GenCC Definitive (1.0), Strong (0.8), Moderate (0.6)
  ASSOCIATED_WITH_GENE  biolink:contributes_to / gene_associated_with_condition /
                        associated_with_increased_likelihood_of (susceptibility, modifiers);
                        GenCC Supportive (0.5), Limited (0.3)

GenCC "Supportive" is Orphanet's ungraded submission and carries no association type, so it
mixes disease-causing and modifier genes (e.g. 18 CF modifier genes such as TGFB1 and MIF next to
CFTR). Orphanet's *typed* associations come in directly through Monarch, so Supportive stays a
curated association and never asserts causation on its own.
  dropped               GenCC Disputed / Refuted / No Known Disease Relationship (counted)
"""
from __future__ import annotations

import json

import polars as pl

from ..config import source
from ..download import get
from ..idmap import to_mondo
from .common import save_report, write_edges

GENCC_SCORE = {"Definitive": 1.0, "Strong": 0.8, "Moderate": 0.6, "Supportive": 0.5, "Limited": 0.3}
CAUSAL_MIN = 0.6  # GenCC Moderate or stronger
GENCC_DROP = {"Disputed Evidence", "Refuted Evidence", "No Known Disease Relationship"}
CAUSAL = {"biolink:causes"}


def hgnc_maps() -> tuple[dict, dict]:
    h = pl.read_csv(get("monarch_kg", "hgnc_gene_nodes.tsv"), separator="\t", quote_char=None,
                    infer_schema_length=0)
    h = h.with_columns(pl.col("xref").fill_null("").str.split("|"))
    hg2e, omim2e = {}, {}
    for hid, xs in zip(h["id"], h["xref"]):
        ens = [x.split(":", 1)[1] for x in xs if x.startswith("ENSEMBL:ENSG")]
        if len(ens) != 1:
            continue
        hg2e[hid] = ens[0]
        for x in xs:
            if x.startswith("OMIM:"):
                omim2e.setdefault(x, set()).add(ens[0])
    omim2e = {k: next(iter(v)) for k, v in omim2e.items() if len(v) == 1}
    return hg2e, omim2e


def monarch() -> tuple[pl.DataFrame, dict]:
    v = source("monarch_kg")["version"]
    hg2e, omim2e = hgnc_maps()
    frames, stats = [], {}
    for name, gene_col in (("omim", "subject"), ("orphanet", "original_subject"), ("clingen", "subject")):
        fn = f"{name}_gene_to_disease_edges.tsv" if name != "clingen" else "clingen_gene_disease_edges.tsv"
        df = pl.read_csv(get("monarch_kg", fn), separator="\t", quote_char=None, infer_schema_length=0)
        n0 = df.height
        gmap = omim2e if name == "omim" else hg2e
        df = df.with_columns(pl.col(gene_col).replace_strict(gmap, default=None).alias("gene"))
        df, mstats = to_mondo(df, "object")
        ok = df.filter(pl.col("gene").is_not_null() & pl.col("mondo_id").is_not_null())
        pubs = pl.col("publications") if "publications" in df.columns else pl.lit(None, dtype=pl.Utf8)
        ok = ok.with_columns(pubs.alias("pubs"))
        frames.append(ok.select(
            pl.col("mondo_id").alias("subject"),
            pl.when(pl.col("predicate").is_in(list(CAUSAL))).then(pl.lit("CAUSED_BY_GENE"))
            .otherwise(pl.lit("ASSOCIATED_WITH_GENE")).alias("predicate"),
            pl.col("gene").alias("object"),
            pl.lit(f"Monarch:{name}").alias("source"), pl.lit(v).alias("source_version"),
            pl.lit("curated").alias("evidence_type"), pl.lit(None, dtype=pl.Float64).alias("score"),
            pl.struct(pl.col("predicate").alias("biolink_predicate"), pl.col("object").alias("disease_id"),
                      pl.col(gene_col).alias("gene_id"), "pubs")
            .map_elements(lambda r: json.dumps({k: x for k, x in r.items() if x}), return_dtype=pl.Utf8)
            .alias("qualifiers")))
        stats[name] = {"rows": n0, "gene_mapped": int(df["gene"].is_not_null().sum()),
                       "disease_mapping": mstats, "edges": ok.height}
    return pl.concat(frames), stats


def gencc() -> tuple[pl.DataFrame, dict]:
    df = pl.read_csv(get("gencc", "gencc-submissions.tsv"), separator="\t", infer_schema_length=0,
                     quote_char='"')
    v = source("gencc")["version"]
    hg2e, _ = hgnc_maps()
    n0 = df.height
    dropped = df.filter(pl.col("classification_title").is_in(list(GENCC_DROP))).height
    df = df.filter(pl.col("classification_title").is_in(list(GENCC_SCORE)))
    df = df.with_columns(pl.col("gene_curie").replace_strict(hg2e, default=None).alias("gene"))
    df, mstats = to_mondo(df, "disease_curie")
    ok = df.filter(pl.col("gene").is_not_null() & pl.col("mondo_id").is_not_null())
    ok = ok.with_columns(pl.col("classification_title").replace_strict(GENCC_SCORE).alias("cls_score"))
    agg = ok.group_by("mondo_id", "gene").agg(
        pl.col("cls_score").max().alias("score"),
        pl.col("classification_title").unique().sort().alias("classifications"),
        pl.col("submitter_title").unique().sort().alias("submitters"),
        pl.col("moi_title").unique().sort().alias("moi"),
    )
    edges = agg.select(
        pl.col("mondo_id").alias("subject"),
        pl.when(pl.col("score") >= CAUSAL_MIN).then(pl.lit("CAUSED_BY_GENE")).otherwise(pl.lit("ASSOCIATED_WITH_GENE"))
        .alias("predicate"),
        pl.col("gene").alias("object"), pl.lit("GenCC").alias("source"), pl.lit(v).alias("source_version"),
        pl.lit("curated").alias("evidence_type"), "score",
        pl.struct("classifications", "submitters", "moi").map_elements(
            lambda r: json.dumps({k: list(x) for k, x in r.items()}), return_dtype=pl.Utf8).alias("qualifiers"))
    return edges, {"rows": n0, "dropped_disputed_refuted_none": dropped, "disease_mapping": mstats,
                   "gene_mapped_rows": int(df["gene"].is_not_null().sum()), "edges": edges.height}


def run() -> dict:
    m, ms = monarch()
    g, gs = gencc()
    allc = pl.concat([m, g])
    caused = write_edges(allc.filter(pl.col("predicate") == "CAUSED_BY_GENE"), "caused_by_gene")
    assoc = allc.filter(pl.col("predicate") == "ASSOCIATED_WITH_GENE")
    assoc.write_parquet("data/processed/_assoc_gene_curated.parquet")  # merged with OT in ot.py
    pairs = caused.select("subject", "object").unique()
    stats = {"monarch": ms, "gencc": gs,
             "CAUSED_BY_GENE": {"edges": caused.height, "distinct_pairs": pairs.height,
                                "diseases": pairs["subject"].n_unique(), "genes": pairs["object"].n_unique(),
                                "by_source": dict(caused.group_by("source").len().sort("source").iter_rows())},
             "ASSOCIATED_WITH_GENE_curated": {"edges": assoc.height,
                                              "by_source": dict(assoc.group_by("source").len().sort("source")
                                                                .iter_rows())}}
    save_report("genes_curated", stats)
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
