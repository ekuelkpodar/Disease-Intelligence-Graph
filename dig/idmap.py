"""Map external disease identifiers onto MONDO through the Phase 1 xref index.

Every ingest module calls `to_mondo(df, col)`. It
  1. normalises the CURIE (MONDO_0005148 -> MONDO:0005148, Orphanet:/ORPHANET: -> ORPHA:,
     MeSH: -> MESH:, OMIM 'MIM:' -> OMIM:, EFO_ -> EFO:)
  2. resolves MONDO ids directly (with obsolete/alt ids redirected to the current class)
  3. resolves everything else through the one-to-one xref index
and returns the frame with a `mondo_id` column plus per-prefix mapping statistics.
"""
from __future__ import annotations

from functools import lru_cache

import polars as pl

from .config import PROCESSED

_PREFIX_FIX = {
    "MONDO": "MONDO", "OMIM": "OMIM", "MIM": "OMIM", "OMIMPS": "OMIMPS",
    "ORPHA": "ORPHA", "ORPHANET": "ORPHA", "Orphanet": "ORPHA", "orphanet": "ORPHA",
    "DOID": "DOID", "EFO": "EFO", "MESH": "MESH", "MeSH": "MESH", "MSH": "MESH",
    "UMLS": "UMLS", "UMLS_CUI": "UMLS", "ICD10CM": "ICD10CM", "ICD10": "ICD10WHO", "ICD10WHO": "ICD10WHO",
    "NCIT": "NCIT", "NCI": "NCIT", "MEDGEN": "MEDGEN", "MedGen": "MEDGEN", "SCTID": "SCTID",
    "SNOMEDCT": "SCTID", "SNOMEDCT_US": "SCTID", "GARD": "GARD",
}


def normalise_curie(expr: pl.Expr) -> pl.Expr:
    """Polars expression: canonical PREFIX:LOCAL for a disease CURIE (handles '_' separators)."""
    s = expr.cast(pl.Utf8).str.strip_chars()
    # OT style MONDO_0001 / EFO_0001 / Orphanet_123 -> colon form (only when there is no colon)
    s = pl.when(~s.str.contains(":") & s.str.contains(r"^[A-Za-z]+_"))\
        .then(s.str.replace(r"_", ":", literal=True)).otherwise(s)
    prefix = s.str.extract(r"^([^:]+):", 1)
    local = s.str.extract(r"^[^:]+:(.*)$", 1)
    fixed = prefix.replace_strict(_PREFIX_FIX, default=prefix)
    return pl.when(prefix.is_null()).then(None).otherwise(pl.concat_str([fixed, pl.lit(":"), local]))


@lru_cache(maxsize=1)
def _tables() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    xidx = pl.read_parquet(PROCESSED / "xref_index.parquet")
    alt = pl.read_parquet(PROCESSED / "mondo_alt_ids.parquet")
    nodes = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "tier"])
    return xidx, alt, nodes


def to_mondo(df: pl.DataFrame, col: str, out: str = "mondo_id") -> tuple[pl.DataFrame, dict]:
    """Add `out` (MONDO id or null) for the disease identifiers in `col`. Returns (df, stats)."""
    xidx, alt, nodes = _tables()
    human = nodes["id"]
    d = df.with_columns(normalise_curie(pl.col(col)).alias("_curie"))
    d = d.with_columns(pl.col("_curie").str.extract(r"^([^:]+):", 1).alias("_prefix"))
    # MONDO: direct, or via obsolete/alt redirect
    alt_map = dict(zip(alt["old_id"], alt["mondo_id"]))
    d = d.with_columns(
        pl.when(pl.col("_prefix") == "MONDO")
        .then(pl.when(pl.col("_curie").is_in(human.implode())).then(pl.col("_curie"))
              .otherwise(pl.col("_curie").replace_strict(alt_map, default=None)))
        .otherwise(None).alias("_direct")
    )
    d = d.join(xidx.select(pl.col("xref").alias("_curie"), pl.col("mondo_id").alias("_via_xref")),
               on="_curie", how="left")
    d = d.with_columns(pl.coalesce("_direct", "_via_xref").alias(out))

    ids = d.select("_prefix", "_curie", out).unique()
    stats = {}
    for pre, g in ids.group_by("_prefix"):
        p = pre[0] if isinstance(pre, tuple) else pre
        n = g.height
        m = int(g[out].is_not_null().sum())
        stats[str(p)] = {"distinct_ids": n, "mapped": m, "rate": round(m / n, 4) if n else None}
    stats = dict(sorted(stats.items(), key=lambda kv: -kv[1]["distinct_ids"]))
    return d.drop("_curie", "_prefix", "_direct", "_via_xref"), stats


def core_ids() -> set[str]:
    _, _, nodes = _tables()
    return set(nodes.filter(pl.col("tier") == "core")["id"])
