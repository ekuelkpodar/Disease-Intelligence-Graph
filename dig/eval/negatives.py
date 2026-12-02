"""Negative sets for one disease's ranking.

  uniform       every candidate that is not a positive (the default; what the v2 time split used)
  matched       for each positive, k negatives drawn from the same decile of a covariate:
                popularity (training degree) or literature (PubTator paper count). Under covariate-matched
                negatives the covariate itself scores AUROC ~0.5 by construction, so whatever a scorer keeps is
                signal beyond that covariate.
Deciles are rank-based over the disease's candidate pool, so heavy ties (many genes with popularity 0) are split
deterministically by the stable order.
"""
from __future__ import annotations

import numpy as np

N_BINS = 10
K_PER_POSITIVE = 10


def decile_bins(cov: np.ndarray, n_bins: int = N_BINS) -> np.ndarray:
    order = np.argsort(cov, kind="stable")
    b = np.empty(len(cov), dtype=int)
    b[order] = (np.arange(len(cov)) * n_bins) // max(len(cov), 1)
    return b


def matched(y: np.ndarray, cov: np.ndarray, rng: np.random.Generator, k: int = K_PER_POSITIVE,
            n_bins: int = N_BINS) -> np.ndarray:
    """Indices of negatives (into y) matched to the positives' covariate bins; k per positive, sampled with
    replacement across positives, without replacement within one positive's draw. Returns unique indices."""
    b = decile_bins(cov, n_bins)
    neg = ~y
    out = []
    for i in np.flatnonzero(y):
        pool = np.flatnonzero(neg & (b == b[i]))
        if len(pool):
            out.append(rng.choice(pool, size=min(k, len(pool)), replace=False))
    return np.unique(np.concatenate(out)) if out else np.array([], dtype=int)


def uniform(y: np.ndarray) -> np.ndarray:
    return np.flatnonzero(~y)
