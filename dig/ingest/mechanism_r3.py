"""Roadmap R3: ingest of DepMap, SynLethDB and the Drug Repurposing Hub (`python -m dig.ingest.mechanism_r3`).

  depmap            24Q4 CRISPR gene effect (Chronos), CC BY 4.0, shippable      -> data/processed/gene_dependency.parquet
  synlethdb         3.0 human synthetic-lethal pairs, CC BY 4.0, shippable        -> data/processed/synthetic_lethality.parquet
                                                                                    data/processed/synthetic_lethality_predicted.parquet
  repurposing_hub   drug annotations, non-commercial: LOCAL ONLY                  -> data/processed/repurposing_hub/drugs.parquet

Nothing here adds a graph edge or a predicate. Column names were read from the real files on 2026-12-04; every reader
checks the columns it needs and raises with the names it found.

DepMap. The matrix is cell lines x genes, with columns written "SYMBOL (Entrez id)". Per gene: the number of lines
screened, the median effect, and the share of lines with effect below DEPENDENT (-0.5, the usual cut for "this line
depends on the gene"; -1 is the median effect of known essential genes). `common_essential` is DepMap's own list.
These are cancer cell lines: a dependency is evidence about cell survival in culture, and a common-essential gene
is a safety flag for a drug target, not a disease association.

SynLethDB. Every row is a gene pair with the kind of evidence in `rel_source`. The "curated" file mixes small
experiments, genome-wide screens, text mining and computational predictions, so each kind is mapped to one of DIG's
evidence types, and pairs supported ONLY by computational prediction go to a separate file, never the main table:
  Low Throughput                                             -> curated      (a targeted experiment on the pair)
  CRISPR/CRISPRi, GenomeRNAi, RNAi Screen, High Throughput,
  Drug Screen, Decipher                                      -> statistical  (a hit called from a screen)
  Text Mining, Synlethality                                  -> text_mined
  Computational Prediction, Daisy                            -> predicted
"Synlethality" rows were imported from the older Syn-Lethality database, which mixes literature-curated and predicted
pairs without saying which is which, so they get the weakest non-predicted type. A pair's evidence type is the
strongest it has (curated > statistical > text_mined > predicted); `methods` keeps every kind. An unknown kind raises.
Synthetic lethality is measured in specific cell lines; a pair is a hypothesis for a cancer, not a general fact.

Repurposing Hub. Drug name, clinical phase, mechanism, targets and indication text as of 2020-03-24. Drugs are matched
to DIG by exact name (case-insensitive); unmatched drugs are kept without an id. The file is from 2020, so its phases
are older than the 21.09 training release and are not a leak on the time split, but they are also out of date.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
from pathlib import Path

import numpy as np
import polars as pl

from ..config import PROCESSED, RAW, source

DEPMAP_DIR, SL_FILE = RAW / "depmap", RAW / "synlethdb" / "Human.SL.detailed.tsv"
HUB_FILE = RAW / "repurposing_hub" / "repurposing_drugs_20200324.txt"
HUB_OUT = PROCESSED / "repurposing_hub"
DEPENDENT = -0.5
EVIDENCE = {"Low Throughput": "curated",
            "CRISPR/CRISPRi": "statistical", "GenomeRNAi": "statistical", "RNAi Screen": "statistical",
            "High Throughput": "statistical", "Drug Screen": "statistical", "Decipher": "statistical",
            "Text Mining": "text_mined", "Synlethality": "text_mined",
            "Computational Prediction": "predicted", "Daisy": "predicted"}
RANK = {"curated": 0, "statistical": 1, "text_mined": 2, "predicted": 3}
PHASE = {"Launched": 4.0, "Withdrawn": 4.0, "Phase 3": 3.0, "Phase 2/Phase 3": 2.5, "Phase 2": 2.0, "Phase 1/Phase 2": 1.5,
         "Phase 1": 1.0, "Preclinical": 0.0}
COLUMN = re.compile(r"^(?P<symbol>.+?) \((?P<entrez>\d+)\)$")


def entrez_map() -> dict[str, str]:
    """NCBI Gene id -> Ensembl gene, from the Ensembl cross-reference in gene_info (already a project source)."""
    with gzip.open(RAW / "ncbi_gene" / "Homo_sapiens.gene_info.gz", "rt") as fh:
        info = pl.read_csv(fh.read().encode(), separator="\t", columns=["GeneID", "dbXrefs"], infer_schema=False)
    out = {}
    for gid, xr in info.iter_rows():
        m = re.search(r"Ensembl:(ENSG\d+)", xr or "")
        if m:
            out[gid] = m.group(1)
    return out


# ---------------------------------------------------------------- DepMap
def read_gene_effect(path: Path) -> tuple[list[str], np.ndarray]:
    """(column names, lines x genes float32 matrix with NaN for missing), read row by row to keep memory low."""
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        head = next(rd)[1:]
        rows = [np.array([float(v) if v else np.nan for v in r[1:]], dtype=np.float32) for r in rd if r]
    return head, (np.vstack(rows) if rows else np.zeros((0, len(head)), dtype=np.float32))


def dependency(columns: list[str], X: np.ndarray, entrez: dict[str, str], essential: set[str], version: str) -> pl.DataFrame:
    """One row per Ensembl gene. `essential` holds DepMap's common-essential column labels."""
    bad = [c for c in columns[:50] if not COLUMN.match(c)]
    if bad or not columns:
        raise ValueError(f"DepMap gene effect: columns are not 'SYMBOL (entrez)': {bad[:5] or 'no columns'}")
    ok = np.isfinite(X)
    n = ok.sum(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        med = np.where(n > 0, np.nanmedian(np.where(ok, X, np.nan), axis=0), np.nan) if X.size else np.full(len(columns), np.nan)
        share = np.where(n > 0, ((X < DEPENDENT) & ok).sum(0) / np.maximum(n, 1), np.nan)
    rows = []
    for j, c in enumerate(columns):
        m = COLUMN.match(c)
        gene = entrez.get(m["entrez"]) if m else None
        if gene and n[j]:
            rows.append((gene, m["symbol"], int(n[j]), float(med[j]), float(share[j]), c in essential))
    df = pl.DataFrame(rows, schema={"gene": pl.Utf8, "symbol": pl.Utf8, "n_lines": pl.Int64, "median_effect": pl.Float64,
                                    "share_dependent": pl.Float64, "common_essential": pl.Boolean}, orient="row")
    # two Entrez genes on one Ensembl gene: keep the one screened in more lines, then the stronger effect
    df = df.sort(["gene", "n_lines", "median_effect"], descending=[False, True, False]).unique("gene", keep="first", maintain_order=True)
    return df.with_columns(pl.lit("DepMap").alias("source"), pl.lit(version).alias("source_version")).sort("gene")


def read_essentials(path: Path) -> set[str]:
    with open(path, newline="", encoding="utf-8") as fh:
        return {r[0].strip() for r in list(csv.reader(fh))[1:] if r and r[0].strip()}


# ---------------------------------------------------------------- SynLethDB
def _kinds(value: str | None) -> set[str]:
    """Evidence kinds in one `rel_source` cell; the file joins them with ";" and, in a few rows, "|"."""
    return {t.strip() for t in re.split(r"[;|]", value or "") if t.strip()}


def synthetic_lethality(raw: pl.DataFrame, entrez: dict[str, str], version: str) -> tuple[pl.DataFrame, pl.DataFrame, dict]:
    """(pairs with experimental or text-mined support, pairs supported only by prediction, counts)."""
    # rows whose two ids map to no Ensembl gene, or to the same one, are counted and dropped
    need = ["x:START_ID", "y:END_ID", "x_name", "y_name", "rel_source", "cell_line", "pubmed_id", "cancer"]
    missing = [c for c in need if c not in raw.columns]
    if missing:
        raise ValueError(f"SynLethDB: columns {missing} not found; the file has {raw.columns}")
    tokens = {t for v in raw["rel_source"].drop_nulls().unique().to_list() for t in _kinds(v)}
    unknown = sorted(tokens - set(EVIDENCE))
    if unknown:
        raise ValueError(f"SynLethDB: evidence kinds without a mapping: {unknown}")
    by: dict[tuple[str, str], dict] = {}
    unmapped = 0
    for x, y, xn, yn, src, cell, pm, cancer in raw.select(need).iter_rows():
        a, b = entrez.get(x), entrez.get(y)
        if not a or not b or a == b:
            unmapped += 1
            continue
        (a, an), (b, bn) = sorted([(a, xn), (b, yn)])
        r = by.setdefault((a, b), {"sa": an, "sb": bn, "methods": set(), "pm": set(), "cells": set(), "cancers": set()})
        r["methods"] |= _kinds(src)
        for key, val in (("pm", pm), ("cells", cell), ("cancers", cancer)):
            r[key] |= {t.strip() for t in (val or "").strip('"').split(";") if t.strip()}
    rows = []
    for (a, b), r in sorted(by.items()):
        ev = min((EVIDENCE[m] for m in r["methods"]), key=RANK.get) if r["methods"] else "predicted"
        rows.append((a, b, r["sa"], r["sb"], ev, ";".join(sorted(r["methods"])), len(r["pm"]), len(r["cells"]),
                     ";".join(sorted(r["cancers"])) or None))
    df = pl.DataFrame(rows, schema={"gene_a": pl.Utf8, "gene_b": pl.Utf8, "symbol_a": pl.Utf8, "symbol_b": pl.Utf8,
                                    "evidence_type": pl.Utf8, "methods": pl.Utf8, "n_pubmed": pl.Int64,
                                    "n_cell_lines": pl.Int64, "cancers": pl.Utf8}, orient="row")
    df = df.with_columns(pl.lit("SynLethDB").alias("source"), pl.lit(version).alias("source_version"))
    main, pred = df.filter(pl.col("evidence_type") != "predicted"), df.filter(pl.col("evidence_type") == "predicted")
    stats = {"rows": raw.height, "rows_without_both_genes": unmapped, "pairs": df.height,
             "pairs_by_evidence": {k: int((df["evidence_type"] == k).sum()) for k in RANK},
             "pairs_with_a_cancer": int(main["cancers"].is_not_null().sum())}
    return main, pred, stats


# ---------------------------------------------------------------- Repurposing Hub (local only)
def repurposing_hub(raw: pl.DataFrame, drug_ids: dict[str, str], symbols: dict[str, str]) -> tuple[pl.DataFrame, dict]:
    """One row per Hub drug. `drug_ids` maps a lower-case drug name to a DIG drug id."""
    need = ["pert_iname", "clinical_phase", "moa", "target", "disease_area", "indication"]
    missing = [c for c in need if c not in raw.columns]
    if missing:
        raise ValueError(f"Repurposing Hub: columns {missing} not found; the file has {raw.columns}")
    unknown = sorted(set(raw["clinical_phase"].drop_nulls().unique().to_list()) - set(PHASE))
    if unknown:
        raise ValueError(f"Repurposing Hub: clinical phases without a mapping: {unknown}")
    rows = []
    for name, phase, moa, target, area, ind in raw.select(need).iter_rows():
        name = name.strip('"')
        syms = [t for t in (target or "").split("|") if t]
        genes = sorted({symbols[t] for t in syms if t in symbols})
        rows.append((name, drug_ids.get(name.lower()), phase, PHASE.get(phase), phase == "Withdrawn", moa or None, genes,
                     len(syms), area or None, ind or None))
    df = pl.DataFrame(rows, schema={"name": pl.Utf8, "drug": pl.Utf8, "clinical_phase": pl.Utf8, "phase": pl.Float64,
                                    "withdrawn": pl.Boolean, "moa": pl.Utf8, "targets": pl.List(pl.Utf8),
                                    "n_target_symbols": pl.Int64, "disease_area": pl.Utf8, "indication": pl.Utf8}, orient="row")
    stats = {"local_only": True, "drugs": df.height, "matched_to_a_dig_drug": int(df["drug"].is_not_null().sum()),
             "launched": int((df["clinical_phase"] == "Launched").sum()), "with_a_mechanism": int(df["moa"].is_not_null().sum()),
             "with_a_mapped_target": int((df["targets"].list.len() > 0).sum())}
    return df, stats


def run() -> dict:
    """Ingest whatever has been fetched; a source whose raw file is missing is reported as skipped."""
    out: dict = {}
    ge, ce = DEPMAP_DIR / "CRISPRGeneEffect.csv", DEPMAP_DIR / "CRISPRInferredCommonEssentials.csv"
    need_entrez = ge.exists() or SL_FILE.exists()
    entrez = entrez_map() if need_entrez else {}
    if ge.exists() and ce.exists():
        cols, X = read_gene_effect(ge)
        d = dependency(cols, X, entrez, read_essentials(ce), str(source("depmap")["version"]))
        d.write_parquet(PROCESSED / "gene_dependency.parquet")
        out["depmap"] = {"cell_lines": int(X.shape[0]), "genes_in_file": len(cols), "genes": d.height,
                         "common_essential": int(d["common_essential"].sum()),
                         "dependent_in_at_least_half_of_lines": int((d["share_dependent"] >= 0.5).sum()),
                         "dependent_threshold": DEPENDENT}
    else:
        out["depmap"] = "skipped: raw files missing"
    if SL_FILE.exists():
        raw = pl.read_csv(SL_FILE, separator="\t", infer_schema=False, quote_char=None)
        main, pred, st = synthetic_lethality(raw, entrez, str(source("synlethdb")["version"]))
        main.write_parquet(PROCESSED / "synthetic_lethality.parquet")
        pred.write_parquet(PROCESSED / "synthetic_lethality_predicted.parquet")
        out["synlethdb"] = st
    else:
        out["synlethdb"] = "skipped: raw file missing"
    if HUB_FILE.exists():
        from .genetics_r2 import symbol_map
        names = pl.read_parquet(PROCESSED / "nodes_drug.parquet", columns=["id", "name"])
        ids = {n.lower(): i for i, n in names.iter_rows() if n}
        raw = pl.read_csv(HUB_FILE, separator="\t", comment_prefix="!", infer_schema=False, quote_char=None)
        h, st = repurposing_hub(raw, ids, symbol_map())
        HUB_OUT.mkdir(parents=True, exist_ok=True)
        h.write_parquet(HUB_OUT / "drugs.parquet")
        out["repurposing_hub"] = st
    else:
        out["repurposing_hub"] = "skipped: raw file missing"
    (PROCESSED / "mechanism_r3.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
