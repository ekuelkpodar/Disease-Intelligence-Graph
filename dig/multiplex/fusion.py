"""Combine similarity layers without hiding what is missing.

For diseases i and j, with layer k's normalised score s_k, availability m_k (1 when both diseases have data in the layer)
and a non-negative weight w_k:

    S(i, j) = sum_k w_k m_k s_k / sum_k w_k m_k            (None when the denominator is 0: insufficient evidence)
    coverage(i, j) = sum_k w_k m_k / sum_k w_k             (share of the weight that had data)

Weights chosen by hand are exploratory: nothing here validates them. `rank_fusion` needs no weights. `snf` is
Similarity Network Fusion (Wang et al. 2014) for small disease sets held as dense matrices.
"""
from __future__ import annotations

import numpy as np

from .layers import Layer


def fuse_pair(parts: dict[str, dict], weights: dict[str, float]) -> dict:
    """`parts`: layer key -> Layer.pair(...) result. Layers with no weight entry count with weight 1."""
    for k, w in weights.items():
        if w < 0:
            raise ValueError(f"weight of {k} is negative")
    w = {k: float(weights.get(k, 1.0)) for k in parts}
    total = sum(w.values())
    den = sum(w[k] for k, p in parts.items() if p["available"])
    num = sum(w[k] * p["score"] for k, p in parts.items() if p["available"])
    return {"score": num / den if den > 0 else None, "coverage": den / total if total > 0 else 0.0,
            "layers_available": sum(p["available"] and w[k] > 0 for k, p in parts.items()),
            "layers_enabled": sum(v > 0 for v in w.values()), "insufficient_evidence": den <= 0,
            "contributions": {k: (w[k] * p["score"] / den if p["available"] and den > 0 else None) for k, p in parts.items()}}


def compare(layers: list[Layer], i: int, j: int, weights: dict[str, float] | None = None) -> dict:
    parts = {la.key: la.pair(i, j) for la in layers}
    return {"a": layers[0].ids[i], "b": layers[0].ids[j], "layers": parts, "fused": fuse_pair(parts, weights or {}),
            "weights_are": "exploratory (chosen by hand, not validated)" if weights else "equal"}


def fused_neighbours(layers: list[Layer], i: int, weights: dict[str, float] | None = None, k: int = 20,
                     min_coverage: float = 0.0) -> list[dict]:
    """Candidates are the union of i's neighbours in the weighted layers; each is scored with `fuse_pair`."""
    weights = weights or {}
    cand: set[int] = set()
    for la in layers:
        if weights.get(la.key, 1.0) > 0 and la.has[i]:
            cand |= {int(j) for j in la.nbr[i] if j >= 0}
    rows = []
    for j in cand:
        f = fuse_pair({la.key: la.pair(i, j) for la in layers}, weights)
        if f["score"] is not None and f["coverage"] >= min_coverage:
            rows.append({"id": layers[0].ids[j], "row": j, **f})
    return sorted(rows, key=lambda r: (-r["score"], -r["coverage"], r["id"]))[:k]


def rank_fusion(layers: list[Layer], i: int, k: int = 20, rrf_k: int = 60) -> list[dict]:
    """Reciprocal rank fusion of i's neighbour lists. A layer without data for i contributes nothing (and is reported)."""
    score: dict[int, float] = {}
    seen: dict[int, list[str]] = {}
    used = [la.key for la in layers if la.has[i]]
    for la in layers:
        if not la.has[i]:
            continue
        for rank, j in enumerate((int(j) for j in la.nbr[i] if j >= 0), start=1):
            score[j] = score.get(j, 0.0) + 1.0 / (rrf_k + rank)
            seen.setdefault(j, []).append(la.key)
    return [{"id": layers[0].ids[j], "row": j, "score": s, "layers": seen[j], "layers_used": used}
            for j, s in sorted(score.items(), key=lambda t: (-t[1], t[0]))[:k]]


def snf(mats: list[np.ndarray], K: int = 20, t: int = 20) -> np.ndarray:
    """Similarity Network Fusion of dense, symmetric, non-negative matrices over the same items (no missing rows).
    Returns the fused matrix; rows sum to 1 before the final symmetrisation. Use on subsets (hundreds to a few thousand)."""
    if len({m.shape for m in mats}) != 1:
        raise ValueError("all matrices must have the same shape")
    n = mats[0].shape[0]
    K = min(K, n - 1)

    def full_kernel(W):
        W = W.astype(np.float64).copy()
        np.fill_diagonal(W, 0)
        P = W / np.maximum(2 * W.sum(1, keepdims=True), 1e-12)
        np.fill_diagonal(P, 0.5)
        return P

    def local_kernel(W):
        W = W.astype(np.float64).copy()
        np.fill_diagonal(W, 0)
        keep = np.zeros_like(W, dtype=bool)
        idx = np.argpartition(-W, K - 1, axis=1)[:, :K]
        keep[np.arange(n)[:, None], idx] = True
        S = np.where(keep, W, 0)
        return S / np.maximum(S.sum(1, keepdims=True), 1e-12)
    P = [full_kernel(m) for m in mats]
    S = [local_kernel(m) for m in mats]
    if len(mats) == 1:
        return (P[0] + P[0].T) / 2
    for _ in range(t):
        total = sum(P)
        P = [S[v] @ ((total - P[v]) / (len(mats) - 1)) @ S[v].T for v in range(len(mats))]
        P = [(p + p.T) / 2 for p in P]
    return sum(P) / len(P)
