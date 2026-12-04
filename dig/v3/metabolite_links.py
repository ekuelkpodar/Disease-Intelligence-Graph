"""Roadmap R4, step 1: specific metabolite -> disease links from metabolite-GWAS colocalisation (`make r4-links`).

Phase 4b found that colocalisation between metabolite GWAS and disease GWAS (Open Targets credible sets, CC0) is a
usable open source of metabolite-disease links, but too dense to ship: a trait such as glucose colocalises with
hundreds of diseases, mostly because it has many GWAS loci and large disease GWAS have many too. This module keeps a
trait-disease pair only when it shares more loci than those two totals explain.

Method (all constants fixed here, before any real run; do not change them after seeing results)
  * unit: a REGION of the genome (chromosome, lead-variant position // REGION_BP), so the same locus found by many
    studies of one trait or one disease counts once;
  * universe: the N regions where any metabolite trait colocalises with any disease;
    K = regions where the trait colocalises with any disease, n = regions where the disease colocalises with any
    trait, k = regions where the two colocalise with each other;
  * p = P(X >= k), X ~ Hypergeometric(N, K, n); Benjamini-Hochberg q over all pairs with k >= 1;
  * a pair is kept when k >= MIN_REGIONS and q <= Q_MAX;
  * direction: +1 when the alleles that raise the metabolite raise disease risk in the region (majority of the
    region's colocalisations), then the share of the pair's regions that agree with the majority. A pair is
    labelled only when at least DIRECTION_SHARE of its regions agree; otherwise direction is 0 ("mixed").

Evidence type is `statistical`. A kept pair says "shared genetic signal beyond chance overlap", not that the
metabolite causes the disease: this is not Mendelian randomisation, pleiotropic regions (GCKR, FADS, APOE) carry many
traits at once, and regions of 1 Mb can hold more than one signal.

Nothing here is written to the graph. Output: reports/v3/metabolite_links.json (aggregates and the textbook check) and
data/processed/v3_metabolite_links.parquet (pairs, keyed by EFO trait: a trait -> ChEBI map is needed before they can
join the metabolite nodes, and that map is behind the R4 licence gate).
"""
from __future__ import annotations

import numpy as np
import polars as pl
from scipy.stats import hypergeom

from ..config import PROCESSED
from ..netsci.common import bh_fdr

REGION_BP = 1_000_000
MIN_REGIONS = 2
Q_MAX = 0.05
DIRECTION_SHARE = 0.8
OUT = PROCESSED / "v3_metabolite_links.parquet"


def regions(pairs: pl.DataFrame, lead: pl.DataFrame) -> pl.DataFrame:
    """Add `region` to colocalisation pairs from the disease locus's lead variant (`studyLocusId`, `variantId`
    written chromosome_position_ref_alt). Pairs whose lead variant has no numeric position are dropped."""
    v = pl.col("variantId").str.split("_")
    pos = v.list.get(1, null_on_oob=True).cast(pl.Int64, strict=False)
    key = lead.select("studyLocusId", (v.list.get(0, null_on_oob=True) + pl.lit(":") + (pos // REGION_BP).cast(pl.Utf8)).alias("region"))
    return pairs.join(key.drop_nulls("region").unique("studyLocusId"), on="studyLocusId")


def specific_pairs(pairs: pl.DataFrame) -> pl.DataFrame:
    """One row per (trait, disease) from colocalisation rows with columns trait, disease, region, vote.

    Columns: k, K, n, N, expected, p, q, direction, direction_share, keep.
    """
    cols = ["trait", "disease", "k", "K", "n", "N", "expected", "p", "q", "direction", "direction_share", "keep"]
    if pairs.is_empty():
        return pl.DataFrame(schema=dict(zip(cols, [pl.Utf8, pl.Utf8, *[pl.Int64] * 4, *[pl.Float64] * 3, pl.Int8, pl.Float64, pl.Boolean],
                                            strict=True)))
    # one vote per (trait, disease, region): the sign most of that region's colocalisations have
    reg = (pairs.group_by("trait", "disease", "region").agg(pl.col("vote").cast(pl.Int64).sum().sign().alias("s")))
    N = reg["region"].n_unique()
    K = reg.group_by("trait").agg(pl.col("region").n_unique().alias("K"))
    n = reg.group_by("disease").agg(pl.col("region").n_unique().alias("n"))
    td = (reg.group_by("trait", "disease")
             .agg(pl.len().alias("k"), (pl.col("s") > 0).sum().alias("up"), (pl.col("s") < 0).sum().alias("down"))
             .join(K, on="trait").join(n, on="disease").sort("trait", "disease"))
    k, Kt, nd = td["k"].to_numpy(), td["K"].to_numpy(), td["n"].to_numpy()
    p = hypergeom.sf(k - 1, N, Kt, nd)
    q = bh_fdr(p)
    up, down = td["up"].to_numpy().astype(np.int64), td["down"].to_numpy().astype(np.int64)
    share = np.maximum(up, down) / k
    direction = np.where((share >= DIRECTION_SHARE) & (up != down), np.sign(up - down), 0).astype(np.int8)
    return td.select("trait", "disease", "k", "K", "n").with_columns(
        pl.lit(N, dtype=pl.Int64).alias("N"), pl.Series("expected", Kt * nd / N), pl.Series("p", p), pl.Series("q", q),
        pl.Series("direction", direction), pl.Series("direction_share", share),
        pl.Series("keep", (k >= MIN_REGIONS) & (q <= Q_MAX))).select(cols)


def textbook(sp: pl.DataFrame, names: dict[str, str], pairs: list[tuple[str, str, str, int]]) -> list[dict]:
    """For each (trait name, disease id, disease name, expected direction): is the pair kept, its rank among the
    trait's diseases by p, and whether the direction is the expected one."""
    out = []
    for tn, d, dn, want in pairs:
        ids = [t for t, nm in names.items() if nm == tn]
        x = sp.filter(pl.col("trait").is_in(ids)).sort(["p", "k"], descending=[False, True]).with_row_index("rank", offset=1)
        hit = x.filter(pl.col("disease") == d)
        r = hit.row(0, named=True) if hit.height else None
        out.append({"trait": tn, "disease": dn, "found": r is not None, "kept": bool(r and r["keep"]),
                    "rank": r and int(r["rank"]), "diseases_tested": x.height, "diseases_kept": int(x["keep"].sum()),
                    "k": r and int(r["k"]), "expected": r and float(r["expected"]), "q": r and float(r["q"]),
                    "direction": r and int(r["direction"]), "expected_direction": want,
                    "direction_matches": bool(r and r["direction"] == want)})
    return out


# expected direction: +1 = alleles that raise the measurement raise disease risk
TEXTBOOK = [("urate measurement", "MONDO:0005393", "gout", 1), ("glucose measurement", "MONDO:0005148", "type 2 diabetes mellitus", 1),
            ("bilirubin measurement", "MONDO:0005359", "cholelithiasis", 1),
            ("serum creatinine amount", "MONDO:0005300", "chronic kidney disease", 1),
            ("total cholesterol measurement", "MONDO:0005010", "coronary artery disorder", 1)]


def run() -> dict:
    from ..eval.common import write_json
    from . import metabolomics as M
    from . import regulatory as R
    ms = M.metabolite_studies()
    raw = M.coloc(ms)
    lead = (pl.scan_parquet(R.CS).filter(pl.col("studyLocusId").is_in(raw["studyLocusId"].unique().implode()))
              .select("studyLocusId", "variantId").collect(engine="streaming"))
    pairs = regions(raw, lead)
    sp = specific_pairs(pairs)
    names = dict(ms.select("trait", "trait_name").unique().iter_rows())
    kept = sp.filter("keep")
    sp.with_columns(pl.col("trait").replace_strict(names, default=None).alias("trait_name"), pl.lit("statistical").alias("evidence_type"),
                    pl.lit("OpenTargets-coloc").alias("source")).write_parquet(OUT)
    per_trait = kept.group_by("trait").len()["len"]
    s = {"method": {"region_bp": REGION_BP, "min_regions": MIN_REGIONS, "q_max": Q_MAX, "direction_share": DIRECTION_SHARE,
                    "test": "hypergeometric over regions, Benjamini-Hochberg over all pairs"},
         "input": {"colocalisation_rows": raw.height, "rows_with_a_region": pairs.height, "regions": int(pairs["region"].n_unique()),
                   "traits": int(pairs["trait"].n_unique()), "diseases": int(pairs["disease"].n_unique())},
         "pairs": {"tested": sp.height, "kept": kept.height, "kept_share": kept.height / max(sp.height, 1),
                   "one_region_only": int((sp["k"] < MIN_REGIONS).sum()),
                   "traits_with_a_kept_pair": int(kept["trait"].n_unique()), "diseases_with_a_kept_pair": int(kept["disease"].n_unique()),
                   "kept_per_trait_median": float(per_trait.median()) if kept.height else 0.0,
                   "kept_per_trait_max": int(per_trait.max()) if kept.height else 0,
                   "direction": {"raises_risk": int((kept["direction"] > 0).sum()), "lowers_risk": int((kept["direction"] < 0).sum()),
                                 "mixed": int((kept["direction"] == 0).sum())}},
         "textbook": textbook(sp, names, TEXTBOOK),
         "not_done": ["trait -> ChEBI map (R4 licence gate)", "edges in the graph", "time-split evaluation of the kept pairs"]}
    write_json("metabolite_links", s)
    from .index import metabolite_links_md
    metabolite_links_md(s)
    return s


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str))
