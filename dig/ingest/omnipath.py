"""Roadmap R3: OmniPath and CollecTRI signed, directed edges with a per-edge licence tier (LOCAL ONLY output).

`python -m dig.ingest.omnipath` writes data/processed/networks/omnipath_signed.parquet and collectri_signed.parquet
(source, target, sign, n_resources, tier, resources), which dig.v3.signed_r3 picks up, and the counts in
data/processed/omnipath_filter.json.

Why the tier is computed here: on 2026-12-04 the web service returned the same rows for license=commercial and
license=academic, so its own filter cannot be relied on. Each interaction lists the resources that support it, and
/resources gives every resource a licence record (purpose, sharing). An edge's tier is the most restrictive of its
resources:

  free         every resource allows commercial use with no share-alike condition
  alike        every resource allows commercial use; at least one is share-alike
  restricted   at least one resource is academic, non-profit, no-derivatives or composite
  unknown      at least one resource has no licence record

A resource written "A_B" (A as obtained through B) needs both A and B to qualify, unless "A_B" is itself a resource
name. Approval (Ekue, 2026-12-04) is for local analysis only: the tier is recorded so that the counts can be shown
before anything ships. Nothing in this module exports to the graph, the store or the web bundle.

Sign: an edge is kept when the service's consensus says it is directed and exactly one of stimulation / inhibition.
Proteins map to genes through the UniProt accession (dig.ingest.networks_v3._acc_map); complexes and unmapped
accessions are dropped, as Phase 2 did for SIGNOR; this removes most rows (the count is reported). Ekue chose on
2026-12-04 to keep dropping complexes and to keep both tables local-only. If two rows for the same gene pair disagree on the sign, the pair is dropped.
"""
from __future__ import annotations

import json

import polars as pl

from ..config import PROCESSED, RAW

RAW_DIR = RAW / "omnipath"
OUT_DIR = PROCESSED / "networks"
DATASETS = ("omnipath", "collectri")
TIERS = ("free", "alike", "restricted", "unknown")          # least to most restrictive
NEED = ("source", "target", "is_directed", "consensus_direction", "consensus_stimulation", "consensus_inhibition", "sources")


def resource_tiers(resources: dict) -> dict[str, str]:
    """Resource name -> tier, from the /resources licence records."""
    out = {}
    for name, rec in resources.items():
        lic = (rec or {}).get("license") or {}
        purpose, sharing = lic.get("purpose"), lic.get("sharing")
        if purpose != "commercial" or sharing not in ("free", "alike"):
            out[name] = "restricted" if purpose or sharing else "unknown"
        else:
            out[name] = sharing
    return out


def _one(name: str, tiers: dict[str, str]) -> str:
    if name in tiers:
        return tiers[name]
    if "_" in name:
        a, b = name.rsplit("_", 1)
        return max(_one(a, tiers), _one(b, tiers), key=TIERS.index)
    return "unknown"


def edge_tier(resources: str, tiers: dict[str, str]) -> str:
    """Most restrictive tier among the ';'-separated resources of one interaction."""
    names = [r for r in (resources or "").split(";") if r]
    return max((_one(r, tiers) for r in names), key=TIERS.index) if names else "unknown"


def best_tier(resources: str, tiers: dict[str, str]) -> str:
    """Least restrictive tier among the resources: whether at least one permissive resource reports the edge."""
    names = [r for r in (resources or "").split(";") if r]
    return min((_one(r, tiers) for r in names), key=TIERS.index) if names else "unknown"


def signed_edges(raw: pl.DataFrame, accessions: dict[str, str], tiers: dict[str, str]) -> tuple[pl.DataFrame, dict]:
    missing = [c for c in NEED if c not in raw.columns]
    if missing:
        raise ValueError(f"OmniPath interactions: columns {missing} not found; the file has {raw.columns}")
    def t(c: str) -> pl.Expr:
        return pl.col(c).cast(pl.Utf8).str.to_lowercase() == "true"
    df = raw.filter(t("is_directed") & t("consensus_direction") & (t("consensus_stimulation") != t("consensus_inhibition")))
    n_signed = df.height
    n_complex = df.filter(pl.col("source").str.starts_with("COMPLEX") | pl.col("target").str.starts_with("COMPLEX")).height
    df = df.with_columns(pl.when(t("consensus_stimulation")).then(1).otherwise(-1).cast(pl.Int8).alias("sign"),
                         pl.col("source").replace_strict(accessions, default=None).alias("s"),
                         pl.col("target").replace_strict(accessions, default=None).alias("t"))
    mapped = df.drop_nulls(["s", "t"]).filter(pl.col("s") != pl.col("t"))
    g = mapped.group_by("s", "t").agg(pl.col("sign").min().alias("lo"), pl.col("sign").max().alias("hi"),
                                     pl.col("sources").str.join(";").alias("joined"))
    g = g.with_columns(pl.col("joined").map_elements(lambda x: sorted({r for r in x.split(";") if r}),
                                                     return_dtype=pl.List(pl.Utf8)).alias("res"))
    conflict = int((g["lo"] != g["hi"]).sum())
    g = g.filter(pl.col("lo") == pl.col("hi")).with_columns(pl.col("res").list.join(";").alias("resources"))
    g = g.with_columns(pl.col("resources").map_elements(lambda r: edge_tier(r, tiers), return_dtype=pl.Utf8).alias("tier"),
                       pl.col("resources").map_elements(lambda r: best_tier(r, tiers), return_dtype=pl.Utf8).alias("best"))
    out = g.select(pl.col("s").alias("source"), pl.col("t").alias("target"), pl.col("lo").alias("sign"),
                   pl.col("res").list.len().alias("n_resources"), "tier", "resources").sort("source", "target")
    names = {r for rs in g["res"].to_list() for r in rs}
    stats = {"rows": raw.height, "signed_directed_rows": n_signed,
             "signed_directed_rows_with_a_complex": n_complex, "rows_with_both_genes": mapped.height,
             "edges": out.height, "conflicting_pairs_dropped": conflict,
             "edges_by_tier_all_resources": {k: int((g["tier"] == k).sum()) for k in TIERS},
             "edges_by_tier_best_resource": {k: int((g["best"] == k).sum()) for k in TIERS},
             "resources_without_licence_record": sorted(r for r in names if _one(r, tiers) == "unknown")[:40],
             "positive": int((out["sign"] > 0).sum()), "negative": int((out["sign"] < 0).sum())}
    return out, stats


def run() -> dict:
    from .networks_v3 import _acc_map
    acc = _acc_map()
    tiers = resource_tiers(json.loads((RAW_DIR / "resources.json").read_text()))
    out = {"local_only": True, "resources": {k: sum(1 for v in tiers.values() if v == k) for k in TIERS}}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for ds in DATASETS:
        path = RAW_DIR / f"interactions_{ds}.tsv"
        if not path.exists():
            out[ds] = "skipped: raw file missing (run `make fetch-r3`)"
            continue
        edges, st = signed_edges(pl.read_csv(path, separator="\t", infer_schema=False, quote_char=None), acc, tiers)
        edges.write_parquet(OUT_DIR / f"{ds}_signed.parquet")
        out[ds] = st
    (PROCESSED / "omnipath_filter.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
