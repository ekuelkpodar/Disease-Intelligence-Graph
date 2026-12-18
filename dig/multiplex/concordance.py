"""Semantic similarity against network similarity, pair by pair.

    A  high in both      concordant: two representations agree
    B  high semantic, low network    shared wording, missing graph coverage, or something to look into
    C  low semantic, high network    a link across categories that the text does not suggest
    D  low in both       little similarity under these two measures

"High" means at or above a threshold on each layer's percentile scale. The quadrant is a way to pick pairs to look at.
A pair in B or C is an outlier of two measures, not a finding.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from .layers import Layer


def quadrant(a: float, b: float, ta: float = 0.5, tb: float = 0.5) -> str:
    return ("A" if b >= tb else "B") if a >= ta else ("C" if b >= tb else "D")


def concordance_pairs(sem: Layer, net: Layer, background: int = 5000, seed: int = 0, ta: float = 0.5, tb: float = 0.5) -> pl.DataFrame:
    """Pairs that are top-k neighbours in either layer, plus random background pairs, restricted to diseases with data
    in BOTH layers. Scores are each layer's percentile; a pair outside a layer's top-k lists is scored exactly when
    the layer can (`Layer.exact`), otherwise 0 with `approx` set."""
    both = sem.has & net.has
    rows = np.flatnonzero(both)
    es, en = sem.edges(), net.edges()
    pairs = {p for p in es | en if both[p[0]] and both[p[1]]}
    origin = {p: ("both" if p in es and p in en else "semantic" if p in es else "network") for p in pairs}
    rng = np.random.default_rng(seed)
    want, tries = min(background, len(rows) * (len(rows) - 1) // 2 - len(pairs)), 0
    while want > 0 and tries < 20 * background:
        i, j = rng.choice(rows, 2, replace=False)
        p = (int(min(i, j)), int(max(i, j)))
        tries += 1
        if p not in origin:
            origin[p] = "background"
            want -= 1
    keys = sorted(origin)
    schema = {"a": pl.Utf8, "b": pl.Utf8, "semantic": pl.Float64, "network": pl.Float64, "origin": pl.Utf8,
              "quadrant": pl.Utf8, "approx": pl.Boolean}
    if not keys:
        return pl.DataFrame(schema=schema)
    i, j = np.array([p[0] for p in keys]), np.array([p[1] for p in keys])
    sa, _, below_a = sem.pairs(i, j)
    sb, _, below_b = net.pairs(i, j)
    approx = (below_a & (sem.exact is None)) | (below_b & (net.exact is None))
    ids = np.array(sem.ids)
    return pl.DataFrame({"a": ids[i], "b": ids[j], "semantic": sa, "network": sb, "origin": [origin[p] for p in keys],
                         "quadrant": [quadrant(x, y, ta, tb) for x, y in zip(sa.tolist(), sb.tolist(), strict=True)],
                         "approx": approx}, schema=schema)


def summary(pairs: pl.DataFrame, sem: Layer, net: Layer) -> dict:
    bg = pairs.filter(pl.col("origin") == "background")
    rho = None
    if bg.height > 10:
        from scipy.stats import spearmanr
        r = spearmanr(bg["semantic"].to_numpy(), bg["network"].to_numpy()).statistic
        rho = None if np.isnan(r) else float(r)
    return {"pairs": pairs.height, "diseases_with_both": int((sem.has & net.has).sum()),
            "by_quadrant": {q: int((pairs["quadrant"] == q).sum()) for q in "ABCD"},
            "by_origin": {o: int((pairs["origin"] == o).sum()) for o in ("both", "semantic", "network", "background")},
            "background_spearman": rho, "approximate_pairs": int(pairs["approx"].sum())}
