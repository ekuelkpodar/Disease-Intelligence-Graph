"""Per-disease ranking metrics, calibration, and bootstrap confidence intervals over diseases.

All ranking metrics take one disease's candidate scores `s` and boolean labels `y` (True = held-out positive).
Ties are handled by average ranks (AUROC) or as half a rank (MRR), so a constant scorer gets AUROC 0.5.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import rankdata
from sklearn.metrics import average_precision_score, roc_auc_score


def auroc(s: np.ndarray, y: np.ndarray) -> float:
    return float(roc_auc_score(y, s))


def auprc(s: np.ndarray, y: np.ndarray) -> float:
    return float(average_precision_score(y, s))


def hits_at_k(s: np.ndarray, y: np.ndarray, k: int) -> float:
    """Recall in the top k (ties broken by a stable sort on -s)."""
    top = np.argsort(-s, kind="stable")[:k]
    return float(y[top].sum() / max(y.sum(), 1))


def mrr(s: np.ndarray, y: np.ndarray) -> float:
    """Filtered mean reciprocal rank: each positive is ranked against the negatives only (other positives removed);
    rank = 1 + #negatives scoring higher + 0.5 * #negatives tied."""
    neg = np.sort(s[~y])
    pos = s[y]
    higher = len(neg) - np.searchsorted(neg, pos, side="right")
    tied = np.searchsorted(neg, pos, side="right") - np.searchsorted(neg, pos, side="left")
    return float(np.mean(1.0 / (1 + higher + 0.5 * tied)))


def residual_auroc(s: np.ndarray, logpop: np.ndarray, y: np.ndarray) -> float:
    """AUROC of the scorer after regressing out log popularity, on ranks: the average-rank percentile of the
    score is regressed (OLS) on the rank percentile of log popularity over this disease's candidates. Ranks make
    the check invariant to monotone transforms, so popularity itself (or log popularity) scores exactly 0.5.
    0.5 = no ranking information beyond (rank-linear) popularity."""
    rs, rp = rank_percentile(s), rank_percentile(logpop)
    X = np.c_[np.ones_like(rp), rp]
    beta, *_ = np.linalg.lstsq(X, rs, rcond=None)
    r = rs - X @ beta
    return auroc(np.round(r, 10), y)  # rounding: exact collinearity ties at 0 -> 0.5


def ece(p: np.ndarray, y: np.ndarray, n_bins: int = 10) -> float:
    """Expected calibration error with equal-width probability bins."""
    p = np.asarray(p, float)
    y = np.asarray(y, float)
    b = np.minimum((p * n_bins).astype(int), n_bins - 1)
    err = 0.0
    for k in range(n_bins):
        m = b == k
        if m.any():
            err += m.mean() * abs(p[m].mean() - y[m].mean())
    return float(err)


def reliability_curve(p: np.ndarray, y: np.ndarray, n_bins: int = 10) -> list[dict]:
    p = np.asarray(p, float)
    y = np.asarray(y, float)
    b = np.minimum((p * n_bins).astype(int), n_bins - 1)
    return [{"bin": k, "n": int((b == k).sum()), "mean_p": float(p[b == k].mean()), "frac_pos": float(y[b == k].mean())}
            for k in range(n_bins) if (b == k).any()]


def bootstrap_ci(v: np.ndarray, stat=np.median, n: int = 1000, seed: int = 0, level: float = 0.95) -> tuple[float, float]:
    """Percentile bootstrap CI of stat(v), resampling diseases with replacement."""
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    if len(v) == 0:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(v), size=(n, len(v)))
    bs = stat(v[idx], axis=1)
    a = (1 - level) / 2
    return float(np.quantile(bs, a)), float(np.quantile(bs, 1 - a))


def paired_bootstrap_ci(a: np.ndarray, b: np.ndarray, n: int = 1000, seed: int = 0) -> tuple[float, float]:
    """CI of mean(a - b) over diseases (paired), e.g. scorer AUROC minus popularity AUROC."""
    return bootstrap_ci(np.asarray(a, float) - np.asarray(b, float), stat=np.mean, n=n, seed=seed)


def rank_percentile(v: np.ndarray) -> np.ndarray:
    """Average-rank percentile in (0, 1]; used to combine scorers on a common scale."""
    return rankdata(v) / len(v)
