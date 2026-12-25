"""Tests and intervals for per-disease benchmark numbers: paired permutation test, Holm correction, a bootstrap
over groups of related diseases, and per-stratum summaries.

Every function takes one number per disease (or one pair of numbers per disease) and has no knowledge of scorers or
splits. The constants below are fixed here and are not to be changed after seeing a result.

  paired_permutation   two-sided sign-flip test on the per-disease differences a - b. Under the null hypothesis that
                       the two scorers are exchangeable for every disease, each difference is as likely to be +d as
                       -d. The statistic is |mean difference|; the p-value is the share of sign patterns whose
                       statistic is at least as large as the observed one. With n <= EXACT_MAX pairs all 2^n patterns
                       are enumerated ("exact"); above that, N_PERM random patterns are drawn ("monte_carlo") and the
                       p-value is (extreme + 1) / (n_perm + 1), which can never be 0.
  holm                 Holm's step-down adjustment of a list of p-values (family-wise error rate).
  cluster_bootstrap    bootstrap of a mean where whole groups of diseases (for example one MONDO family) are drawn
                       together, so that related diseases are not counted as independent observations.
  strata               n, mean and median with bootstrap intervals for each label; a stratum with fewer than
                       MIN_STRATUM diseases is refused, not summarised.

Multiplicity. A benchmark run makes one permutation test per scorer, metric and comparator. These p-values are NOT
corrected for the number of tests unless `holm()` is applied to them; an uncorrected p below 0.05 among dozens of
tests is expected by chance. The harness stores the Holm-adjusted value beside each raw one.

What a permutation p-value does not say. It treats diseases as independent. Related diseases (parent and child in
MONDO, or one family) share genes and drugs, so the test is anti-conservative when they are present; that is what
`cluster_bootstrap` is for. A small p says the mean difference is unlikely under exchangeability, not that the
difference is large enough to matter.
"""
from __future__ import annotations

import numpy as np

from .metrics import bootstrap_ci

EXACT_MAX = 16            # up to this many pairs: enumerate all 2^n sign patterns (65,536 at most)
N_PERM = 10_000           # Monte Carlo sign patterns above EXACT_MAX
SEED = 20261203           # the harness seed (dig/eval/common.py)
N_BOOT = 1000             # bootstrap resamples, as in metrics.bootstrap_ci
LEVEL = 0.95
MIN_STRATUM = 5           # fewer diseases than this in a stratum: no mean, median or interval is given
_TOL = 1e-12              # relative tolerance when comparing a permuted statistic with the observed one

MULTIPLICITY = ("Permutation p-values are not corrected for the number of scorers, metrics and comparators tested "
                "unless the Holm-adjusted value is read; with dozens of tests an unadjusted p below 0.05 is expected "
                "by chance.")


def paired_permutation(a, b, n_perm: int = N_PERM, seed: int = SEED) -> dict:
    """Two-sided paired sign-flip permutation test of mean(a - b) = 0 over diseases.

    Returns n (pairs used), dropped (pairs with a NaN or infinity in either value), mean_diff, p, method ("exact" or
    "monte_carlo") and n_perm (the number of sign patterns evaluated). With no usable pair, or when every difference
    is 0, p is 1.0 and `reason` says why: there is nothing to test."""
    a = np.asarray(a, dtype=float).ravel()
    b = np.asarray(b, dtype=float).ravel()
    if a.shape != b.shape:
        raise ValueError(f"paired values differ in length: {a.shape} and {b.shape}")
    if n_perm < 1:
        raise ValueError("n_perm must be at least 1")
    ok = np.isfinite(a) & np.isfinite(b)
    d = a[ok] - b[ok]
    n, dropped = int(ok.sum()), int((~ok).sum())
    if n == 0:
        return {"n": 0, "dropped": dropped, "mean_diff": None, "p": 1.0, "method": "exact", "n_perm": 0,
                "reason": "no pair with both values defined"}
    obs = abs(float(d.sum()))
    if not np.any(d != 0):
        return {"n": n, "dropped": dropped, "mean_diff": 0.0, "p": 1.0, "method": "exact", "n_perm": 0,
                "reason": "every paired difference is 0"}
    cut = obs - _TOL * max(float(np.abs(d).sum()), 1.0)
    if n <= EXACT_MAX:
        bits = (np.arange(2 ** n, dtype=np.int64)[:, None] >> np.arange(n)) & 1
        sums = (1.0 - 2.0 * bits) @ d
        p, method, used = float(np.mean(np.abs(sums) >= cut)), "exact", 2 ** n
    else:
        rng = np.random.default_rng(seed)
        extreme, left = 0, n_perm
        while left:                                    # in blocks, so memory stays small for many diseases
            m = min(left, max(1, 2_000_000 // n))
            signs = rng.integers(0, 2, size=(m, n), dtype=np.int8) * 2 - 1
            extreme += int(np.sum(np.abs(signs @ d) >= cut))
            left -= m
        p, method, used = (extreme + 1) / (n_perm + 1), "monte_carlo", n_perm
    return {"n": n, "dropped": dropped, "mean_diff": float(d.mean()), "p": p, "method": method, "n_perm": used}


def holm(pvalues) -> list[float | None]:
    """Holm step-down adjusted p-values, in the order given. The smallest of m p-values is multiplied by m, the
    next by m - 1, and so on, each at least as large as the one before and at most 1. Entries that are None or NaN
    are not tests: they stay None and do not count towards m."""
    p = [None if (x is None or not np.isfinite(x)) else float(x) for x in pvalues]
    idx = [i for i, x in enumerate(p) if x is not None]
    for i in idx:
        if not 0.0 <= p[i] <= 1.0:
            raise ValueError(f"p-value outside [0, 1]: {p[i]}")
    out: list[float | None] = [None] * len(p)
    m, running = len(idx), 0.0
    for rank, i in enumerate(sorted(idx, key=lambda i: p[i])):
        running = max(running, min(1.0, (m - rank) * p[i]))
        out[i] = running
    return out


def cluster_bootstrap(values, groups, n: int = N_BOOT, seed: int = SEED, level: float = LEVEL) -> dict:
    """Mean of `values` with a percentile interval from resampling whole groups with replacement.

    values: one number per disease. groups: one label per disease (None = no group known). A resample draws as many
    groups as there are, with replacement, and takes the mean over every disease in the drawn groups (a group drawn
    twice counts twice). Diseases with a non-finite value or no group are dropped and counted. With a single group
    every resample is the same sample: the interval has zero width, `degenerate` is True and `note` says that it
    carries no information about uncertainty."""
    v = np.asarray(values, dtype=float).ravel()
    g = list(groups)
    if len(g) != len(v):
        raise ValueError(f"values and groups differ in length: {len(v)} and {len(g)}")
    has = np.array([x is not None for x in g], dtype=bool)
    ok = np.isfinite(v) & has
    out = {"n": int(ok.sum()), "dropped_undefined": int((~np.isfinite(v)).sum()),
           "dropped_no_group": int((np.isfinite(v) & ~has).sum())}
    if not ok.any():
        return {**out, "groups": 0, "mean": None, "ci": None, "degenerate": True,
                "note": "no disease with both a value and a group"}
    names = sorted({str(g[i]) for i in np.flatnonzero(ok)})
    pos = {x: j for j, x in enumerate(names)}
    which = np.array([pos[str(g[i])] for i in np.flatnonzero(ok)])
    sums = np.bincount(which, weights=v[ok], minlength=len(names))
    counts = np.bincount(which, minlength=len(names)).astype(float)
    out |= {"groups": len(names), "mean": float(v[ok].mean())}
    if len(names) == 1:
        return {**out, "ci": [out["mean"], out["mean"]], "degenerate": True,
                "note": "one group only: every resample is the same sample, so the interval has zero width and says "
                        "nothing about uncertainty"}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(names), size=(n, len(names)))
    bs = sums[idx].sum(1) / counts[idx].sum(1)
    a = (1 - level) / 2
    return {**out, "ci": [float(np.quantile(bs, a)), float(np.quantile(bs, 1 - a))], "degenerate": False}


def strata(values, labels, n: int = N_BOOT, seed: int = SEED) -> dict:
    """label -> {"n", "mean", "median", "mean_ci", "median_ci"} over the diseases with that label and a finite
    value, or {"status": "too few", "n": n} when fewer than MIN_STRATUM remain. A label of None is not a stratum:
    those diseases are left out (count them from the caller's total)."""
    v = np.asarray(values, dtype=float).ravel()
    lab = list(labels)
    if len(lab) != len(v):
        raise ValueError(f"values and labels differ in length: {len(v)} and {len(lab)}")
    out = {}
    for name in sorted({str(x) for x in lab if x is not None}):
        x = v[np.array([y is not None and str(y) == name for y in lab], dtype=bool)]
        x = x[np.isfinite(x)]
        if len(x) < MIN_STRATUM:
            out[name] = {"status": "too few", "n": len(x)}
            continue
        out[name] = {"n": len(x), "mean": float(x.mean()), "median": float(np.median(x)),
                     "mean_ci": list(bootstrap_ci(x, np.mean, n=n, seed=seed)),
                     "median_ci": list(bootstrap_ci(x, np.median, n=n, seed=seed))}
    return out
