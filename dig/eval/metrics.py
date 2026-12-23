"""Per-disease ranking metrics, calibration, and bootstrap confidence intervals over diseases.

All ranking metrics take one disease's candidate scores `s` and boolean labels `y` (True = held-out positive).
Ties are handled by average ranks (AUROC) or as half a rank (MRR), so a constant scorer gets AUROC 0.5.

Names. Two stored fields keep historical names that say more than the code does:
  `hits_k` / `hits_at_k`   is Recall@K with ties broken by input order (a stable sort on -s). It is kept only so
                           that old JSON loads and old numbers reproduce. Use `recall_at_k` for anything new.
  `auprc` / `auprc()`      is average precision (sklearn `average_precision_score`: the step-wise sum of precision
                           at each positive, weighted by the recall step). It is not the area under an
                           interpolated precision-recall curve.

Tie-aware top-of-list metrics (`precision_at_k`, `recall_at_k`, `ndcg_at_k`, `mrr_first`, `ranking_summary`).
Candidates with equal scores form a tied block. Every metric is the exact expectation over a uniformly random
ordering inside each tied block, so the result never depends on the order of the input. Edge cases, defined here
once and applied by every function through `_blocks`:
  ties across the cut     expected positives in the top K = sum over blocks of
                          positives_in_block * slots_taken_from_block / block_size.
  K above the pool        K is clamped to the number of candidates for the numerator (`k_effective`); precision
                          still divides by the K that was asked for, so it cannot reach 1 on a short pool.
  no positives            recall, NDCG and MRR are undefined and return NaN (never 0); precision is 0.0, because
                          it is defined, but `ranking_summary` sets `undefined_reason` so the row can be left out
                          of an average.
  no candidates           everything is NaN; `undefined_reason` says so.
  all positives           defined: precision = k_effective / K, recall = k_effective / n, NDCG = 1, MRR = 1.
  constant scores         one tied block: expected precision@K equals prevalence when K <= pool.
  missing predictions     non-finite scores (NaN, +inf, -inf) are never dropped. They are ranked last as one tied
                          block, below every finite score, and counted in `missing_predictions`.
  bad input               ValueError for a shape mismatch, a non 1-d array, labels that are not boolean (or
                          exactly 0/1), or K < 1.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import rankdata
from sklearn.metrics import average_precision_score, roc_auc_score


def auroc(s: np.ndarray, y: np.ndarray) -> float:
    return float(roc_auc_score(y, s))


def auprc(s: np.ndarray, y: np.ndarray) -> float:
    """Average precision (sklearn `average_precision_score`), not an interpolated area under the precision-recall
    curve. The name and the stored fields `auprc` / `mean_auprc` are historical."""
    return float(average_precision_score(y, s))


def hits_at_k(s: np.ndarray, y: np.ndarray, k: int) -> float:
    """Legacy Recall@K: recovered positives / all positives, with ties broken by input order (a stable sort on
    -s). When a tied block crosses the cut the result depends on the order of the candidates, so it is not a
    property of the scores alone. Kept, with the stored fields `hits_k` / `mean_hits_k`, so historical numbers
    reproduce; `recall_at_k` is the tie-aware replacement."""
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


# ---------------------------------------------------------------- tie-aware top-of-list metrics
def _blocks(s: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Validate one disease's scores and labels and group the candidates into tied blocks, best score first.
    Returns (start, size, positives) per block and the number of missing predictions. `start` is the number of
    candidates ranked strictly above the block, so the block occupies ranks start + 1 .. start + size.
    Non-finite scores form the last block."""
    s = np.asarray(s)
    y = np.asarray(y)
    if s.ndim != 1 or y.ndim != 1:
        raise ValueError(f"scores and labels must be 1-d, got shapes {s.shape} and {y.shape}")
    if s.shape != y.shape:
        raise ValueError(f"scores and labels differ in shape: {s.shape} and {y.shape}")
    if y.dtype != bool:
        if y.dtype.kind not in "iuf" or not np.isin(y, (0, 1)).all():
            raise ValueError("labels must be boolean (or exactly 0/1)")
        y = y.astype(bool)
    try:
        s = s.astype(float)
    except (TypeError, ValueError) as e:
        raise ValueError("scores must be numeric") from e
    bad = ~np.isfinite(s)
    s = np.where(bad, -np.inf, s)
    if len(s) == 0:
        z = np.zeros(0, dtype=int)
        return z, z, z, 0
    order = np.argsort(-s, kind="stable")
    ss, yy = s[order], y[order]
    first = np.r_[0, np.flatnonzero(ss[1:] != ss[:-1]) + 1]
    size = np.diff(np.r_[first, len(ss)])
    pos = np.add.reduceat(yy.astype(int), first)
    return first, size, pos, int(bad.sum())


def _check_k(k: int) -> int:
    if isinstance(k, bool) or int(k) != k or k < 1:
        raise ValueError(f"k must be a positive integer, got {k!r}")
    return int(k)


def _expected_hits(start: np.ndarray, size: np.ndarray, pos: np.ndarray, k: int) -> float:
    """Expected number of positives in the top min(k, pool) under a uniform ordering of each tied block."""
    taken = np.clip(k - start, 0, size)
    return float((pos * taken / np.maximum(size, 1)).sum())


def _precision(blocks: tuple, k: int) -> float:
    start, size, pos, _ = blocks
    return _expected_hits(start, size, pos, k) / k if size.sum() else float("nan")


def _recall(blocks: tuple, k: int) -> float:
    start, size, pos, _ = blocks
    return _expected_hits(start, size, pos, k) / float(pos.sum()) if pos.sum() else float("nan")


def _ndcg(blocks: tuple, k: int) -> float:
    start, size, pos, _ = blocks
    n_pos = int(pos.sum())
    if not n_pos:
        return float("nan")
    k_eff = min(k, int(size.sum()))
    cum = np.r_[0.0, np.cumsum(1.0 / np.log2(np.arange(1, k_eff + 1) + 1.0))]    # cum[r] = sum of discounts, ranks 1..r
    lo, hi = np.minimum(start, k_eff), np.minimum(start + size, k_eff)
    dcg = float((pos * (cum[hi] - cum[lo]) / size).sum())
    return dcg / float(cum[min(n_pos, k_eff)])


def _mrr_first(blocks: tuple) -> float:
    start, size, pos, _ = blocks
    hit = np.flatnonzero(pos)
    if not len(hit):
        return float("nan")
    b = hit[0]
    a, m, p = int(start[b]), int(size[b]), int(pos[b])
    j = np.arange(1, m - p + 2)                                   # possible positions of the block's first positive
    # P(J = 1) = p / m ;  P(J = j + 1) = P(J = j) * (m - j - p + 1) / (m - j)
    prob = (p / m) * np.r_[1.0, np.cumprod((m - j[:-1] - p + 1) / (m - j[:-1]))]
    return float((prob / (a + j)).sum())


def precision_at_k(s: np.ndarray, y: np.ndarray, k: int) -> float:
    """Tie-aware Precision@K: expected positives in the top K, divided by K. K above the pool is clamped for the
    numerator only. 0.0 when there are no positives; NaN when there are no candidates."""
    return _precision(_blocks(s, y), _check_k(k))


def recall_at_k(s: np.ndarray, y: np.ndarray, k: int) -> float:
    """Tie-aware Recall@K: expected positives in the top K, divided by all positives. NaN without positives."""
    return _recall(_blocks(s, y), _check_k(k))


def ndcg_at_k(s: np.ndarray, y: np.ndarray, k: int) -> float:
    """Tie-aware NDCG@K with binary gains and discount 1 / log2(rank + 1). Expected DCG under a uniform ordering
    of each tied block: every item of a block gets the mean, over the ranks the block occupies, of the discount
    truncated at K (ranks beyond K count 0). Ideal DCG puts min(n_positives, K) positives at the top. NaN without
    positives."""
    return _ndcg(_blocks(s, y), _check_k(k))


def mrr_first(s: np.ndarray, y: np.ndarray) -> float:
    """Reciprocal rank of the first positive in the whole candidate list (positives and negatives together, not
    filtered), tie-aware as the exact EXPECTED reciprocal rank under a uniform ordering of each tied block. This
    is not a mid-rank rule: with the first positive in a block of m candidates holding p positives, starting after
    `a` better candidates, its position J in the block has P(J = j) = C(m - j, p - 1) / C(m, p), and the value is
    sum_j P(J = j) / (a + j). NaN without positives. `mrr` (filtered, mean over positives) is a different
    quantity and is unchanged."""
    return _mrr_first(_blocks(s, y))


def ranking_summary(s: np.ndarray, y: np.ndarray, ks: tuple[int, ...] = (5, 10, 25)) -> dict:
    """Every tie-aware top-of-list metric for one disease, with the counts needed to read them (see the module
    docstring for the edge cases). Keys: `precision_at_<k>`, `recall_at_<k>`, `ndcg_at_<k>` and `k_effective_<k>`
    for each k, `mrr_first`, `n_candidates`, `n_positives`, `missing_predictions`, and `undefined_reason`
    (None, "no candidates" or "no positives"; when set, the NaN values must be left out of averages, not read
    as 0)."""
    ks = tuple(_check_k(k) for k in ks)
    blocks = _blocks(s, y)
    n, n_pos = int(blocks[1].sum()), int(blocks[2].sum())
    out: dict = {"n_candidates": n, "n_positives": n_pos, "missing_predictions": blocks[3],
                 "undefined_reason": "no candidates" if n == 0 else "no positives" if n_pos == 0 else None}
    for k in ks:
        out[f"k_effective_{k}"] = min(k, n)
        out[f"precision_at_{k}"] = _precision(blocks, k)
        out[f"recall_at_{k}"] = _recall(blocks, k)
        out[f"ndcg_at_{k}"] = _ndcg(blocks, k)
    out["mrr_first"] = _mrr_first(blocks)
    return out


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
