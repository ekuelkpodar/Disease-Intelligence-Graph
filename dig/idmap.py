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


BRIDGE = PROCESSED / "xref_bridge_ot.parquet"


def build_ot_bridge(ot_disease: pl.DataFrame, version: str) -> dict:
    """EFO -> MONDO bridge from the Open Targets disease index, used *after* MONDO's own xrefs.

    Two routes: EFO ids OT has retired into a MONDO class (MONDO_x.obsoleteTerms), and EFO
    classes whose dbXRefs name a MONDO class. Kept only when one-to-one, only for EFO ids the
    MONDO index doesn't already cover, and only when the target is a current human disease.
    """
    xidx = pl.read_parquet(PROCESSED / "xref_index.parquet")
    human = set(pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id"])["id"])
    a = (ot_disease.filter(pl.col("id").str.starts_with("MONDO_")).select("id", "obsoleteTerms")
         .explode("obsoleteTerms").drop_nulls()
         .filter(pl.col("obsoleteTerms").str.starts_with("EFO_"))
         .select(pl.col("obsoleteTerms").str.replace("_", ":").alias("xref"),
                 pl.col("id").str.replace("_", ":").alias("mondo_id"), pl.lit("ot_obsolete_term").alias("route")))
    b = (ot_disease.filter(pl.col("id").str.starts_with("EFO_")).select("id", "dbXRefs").explode("dbXRefs")
         .drop_nulls().filter(pl.col("dbXRefs").str.starts_with("MONDO:"))
         .select(pl.col("id").str.replace("_", ":").alias("xref"), pl.col("dbXRefs").alias("mondo_id"),
                 pl.lit("ot_efo_dbxref").alias("route")))
    br = pl.concat([a, b]).unique(["xref", "mondo_id"])
    br = br.filter(pl.col("mondo_id").is_in(list(human)) & ~pl.col("xref").is_in(xidx["xref"].implode()))
    br = br.filter(pl.col("mondo_id").n_unique().over("xref") == 1)
    br = br.with_columns(pl.lit("EFO").alias("prefix"), pl.lit(version).alias("ot_version"))
    br.write_parquet(BRIDGE)
    _tables.cache_clear()
    return {"rows": br.height, "by_route": dict(br.group_by("route").len().iter_rows())}


@lru_cache(maxsize=1)
def _tables() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    xidx = pl.read_parquet(PROCESSED / "xref_index.parquet")
    if BRIDGE.exists():
        xidx = pl.concat([xidx, pl.read_parquet(BRIDGE).select("prefix", "xref", "mondo_id")])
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


@lru_cache(maxsize=1)
def _ancestors() -> dict[str, set[str]]:
    e = pl.read_parquet(PROCESSED / "edges_isa.parquet", columns=["subject", "object"])
    par: dict[str, list[str]] = {}
    for c, p in e.iter_rows():
        par.setdefault(c, []).append(p)
    memo: dict[str, set[str]] = {}

    def anc(x: str) -> set[str]:
        if x not in memo:
            out: set[str] = set()
            for p in par.get(x, ()):
                out.add(p)
                out |= anc(p)
            memo[x] = out
        return memo[x]
    import sys
    sys.setrecursionlimit(10000)
    for x in par:
        anc(x)
    return memo


def drop_ancestors(df: pl.DataFrame, group: str, col: str = "mondo_id") -> pl.DataFrame:
    """Within each `group`, drop MONDO ids that are ancestors of another id in the same group."""
    anc = _ancestors()
    keep = []
    for g, sub in df.group_by(group):
        ids = set(sub[col].drop_nulls())
        redundant = set().union(*(anc.get(i, set()) for i in ids)) & ids if ids else set()
        keep.append(sub.filter(~pl.col(col).is_in(list(redundant))))
    return pl.concat(keep) if keep else df
