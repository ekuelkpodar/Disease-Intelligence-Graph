"""v3 Phase 1a: additional human interactomes as separate INTERACTS_WITH edge sets.

Written to data/processed/networks/<name>.parquet with the graph's edge schema (subject, predicate, object, source,
source_version, evidence_type, score, qualifiers). They are NOT merged into the core graph: nc.interactome()
stays STRING unless a network is selected with nc.use_network(name). BioPlex has no stated licence and is
local-only (never exported, never bundled).

  string     STRING 12.5 physical, combined score >= 700 (the existing interactome; copied from the graph)
             method_class: integrated_literature (curated databases + experiments + text mining)
  huri       HuRI (Luck et al. 2020) as curated by IntAct (PSICQUIC pubid:32296183), human-human, isoforms collapsed
             to genes; method_class: binary_Y2H
  bioplex    BioPlex 3.0 293T + HCT116 high-confidence networks (union); method_class: APMS
  consensus  STRING/HuRI/BioPlex edges supported by >= 2 method classes
Identifiers: UniProt (isoform suffix stripped) -> Ensembl gene via Open Targets 26.09 target proteinIds
(Swiss-Prot first, then TrEMBL); an accession mapping to more than one gene is dropped.
"""
from __future__ import annotations

import glob
import json
import time

import polars as pl

from ..config import PROCESSED, RAW

OUT = PROCESSED / "networks"
SCHEMA = ["subject", "predicate", "object", "source", "source_version", "evidence_type", "score", "qualifiers"]


def _acc_map() -> dict[str, str]:
    t = pl.read_parquet(RAW / "open_targets" / "target" / "*.parquet", columns=["id", "proteinIds"]).rename({"id": "gene"})
    t = t.explode("proteinIds").unnest("proteinIds").rename({"id": "acc"})
    t = t.filter(pl.col("source").is_in(["uniprot_swissprot", "uniprot_trembl"]))
    out: dict[str, str] = {}
    for src in ("uniprot_swissprot", "uniprot_trembl"):
        s = t.filter(pl.col("source") == src).group_by("acc").agg(pl.col("gene").unique())
        for acc, genes in s.iter_rows():
            if acc in out:
                continue
            out[acc] = genes[0] if len(genes) == 1 else ""   # ambiguous -> dropped
    return {k: v for k, v in out.items() if v}


def _edges(pairs: pl.DataFrame, source: str, version: str, method_class: str, network: str, evidence: str,
           score: str | None = None) -> pl.DataFrame:
    df = (pairs.filter(pl.col("a") != pl.col("b"))
          .with_columns(pl.min_horizontal("a", "b").alias("subject"), pl.max_horizontal("a", "b").alias("object")))
    agg = [pl.col(score).max().alias("score")] if score else [pl.lit(None, pl.Float64).alias("score")]
    df = df.group_by("subject", "object").agg(*agg).sort("subject", "object")
    q = json.dumps({"network": network, "method_class": method_class})
    return df.select("subject", pl.lit("INTERACTS_WITH").alias("predicate"), "object", pl.lit(source).alias("source"),
                     pl.lit(version).alias("source_version"), pl.lit(evidence).alias("evidence_type"),
                     pl.col("score").cast(pl.Float64), pl.lit(q).alias("qualifiers"))


def huri(acc: dict[str, str]) -> pl.DataFrame:
    rows = []
    for p in sorted(glob.glob(str(RAW / "huri" / "huri_intact_mitab25_*.txt"))):
        df = pl.read_csv(p, separator="\t", has_header=False, quote_char=None, infer_schema=False)
        rows.append(df.select(df.columns[0], df.columns[1], df.columns[9], df.columns[10])
                    .rename(dict(zip(df.columns[:2] + df.columns[9:11], ["A", "B", "taxA", "taxB"]))))
    df = pl.concat(rows).filter(pl.col("taxA").str.contains("taxid:9606") & pl.col("taxB").str.contains("taxid:9606"))
    clean = lambda c: pl.col(c).str.extract(r"uniprotkb:([A-Z0-9]+)", 1)
    df = df.select(clean("A").replace_strict(acc, default=None).alias("a"),
                   clean("B").replace_strict(acc, default=None).alias("b")).drop_nulls()
    return _edges(df, "HuRI (IntAct)", "HI-III-20 / IntAct 2026-11-20", "binary_Y2H", "huri", "curated")


def bioplex(acc: dict[str, str]) -> pl.DataFrame:
    parts = []
    for f, cell in (("BioPlex_293T_Network_10K_Dec_2019.tsv", "293T"), ("BioPlex_HCT116_Network_5.5K_Dec_2019.tsv", "HCT116")):
        d = pl.read_csv(RAW / "bioplex" / f, separator="\t", infer_schema=False)
        parts.append(d.select(pl.col("UniprotA").str.replace(r"-\d+$", "").replace_strict(acc, default=None).alias("a"),
                              pl.col("UniprotB").str.replace(r"-\d+$", "").replace_strict(acc, default=None).alias("b"),
                              pl.col("pInt").cast(pl.Float64)))
    return _edges(pl.concat(parts).drop_nulls(["a", "b"]), "BioPlex", "3.0 (Dec 2019 networks)", "APMS", "bioplex",
                  "statistical", score="pInt")


def string() -> pl.DataFrame:
    e = pl.read_parquet(PROCESSED / "edges_interacts_with.parquet").select(SCHEMA)
    q = json.dumps({"network": "string", "method_class": "integrated_literature", "min_combined_score": 700})
    return e.with_columns(pl.min_horizontal("subject", "object").alias("s"), pl.max_horizontal("subject", "object").alias("o")) \
        .drop("subject", "object").rename({"s": "subject", "o": "object"}).unique(["subject", "object"], keep="first") \
        .with_columns(pl.lit(q).alias("qualifiers")).select(SCHEMA).sort("subject", "object")


def consensus(nets: dict[str, pl.DataFrame]) -> pl.DataFrame:
    cls = {"string": "integrated_literature", "huri": "binary_Y2H", "bioplex": "APMS"}
    allp = pl.concat([n.select("subject", "object", pl.lit(cls[k]).alias("cls")) for k, n in nets.items()])
    c = allp.group_by("subject", "object").agg(pl.col("cls").n_unique().alias("n"), pl.col("cls").sort().str.join("+").alias("classes"))
    c = c.filter(pl.col("n") >= 2).sort("subject", "object")
    return c.select("subject", pl.lit("INTERACTS_WITH").alias("predicate"), "object", pl.lit("DIG consensus").alias("source"),
                    pl.lit("v3").alias("source_version"), pl.lit("statistical").alias("evidence_type"),
                    pl.col("n").cast(pl.Float64).alias("score"),
                    pl.format('{{"network": "consensus", "method_class": "consensus", "classes": "{}"}}', "classes").alias("qualifiers"))


def run() -> dict:
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    acc = _acc_map()
    nets = {"string": string(), "huri": huri(acc), "bioplex": bioplex(acc)}
    nets["consensus"] = consensus(nets)
    stats = {}
    for k, df in nets.items():
        df.write_parquet(OUT / f"{k}.parquet")
        genes = set(df["subject"]) | set(df["object"])
        stats[k] = {"edges": df.height, "genes": len(genes)}
    stats["uniprot_accessions_mapped"] = len(acc)
    stats["seconds"] = round(time.time() - t0, 1)
    (OUT / "_stats.json").write_text(json.dumps(stats, indent=2))
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
