"""How the layers relate to each other: edge overlap, and how evenly a disease's neighbours spread over layers."""
from __future__ import annotations

import numpy as np

from .layers import Layer


def layer_overlap(a: Layer, b: Layer) -> dict:
    """Jaccard of the two neighbour graphs' edges, among diseases with data in both layers."""
    both = a.has & b.has
    ea = {p for p in a.edges() if both[p[0]] and both[p[1]]}
    eb = {p for p in b.edges() if both[p[0]] and both[p[1]]}
    u = len(ea | eb)
    return {"a": a.key, "b": b.key, "diseases_with_both": int(both.sum()), "edges_a": len(ea), "edges_b": len(eb),
            "shared": len(ea & eb), "jaccard": len(ea & eb) / u if u else None}


def degrees(la: Layer) -> np.ndarray:
    d = np.zeros(len(la.ids), dtype=np.int64)
    for i, j in la.edges():
        d[i] += 1
        d[j] += 1
    return d


def participation(layers: list[Layer]) -> np.ndarray:
    """Multiplex participation coefficient per disease: L/(L-1) * (1 - sum_l (k_l / k_total)^2). 1 = neighbours spread
    evenly over layers, 0 = all in one layer; NaN for a disease with no neighbour in any layer."""
    D = np.stack([degrees(la) for la in layers]).astype(np.float64)
    tot = D.sum(0)
    L = len(layers)
    with np.errstate(invalid="ignore", divide="ignore"):
        p = (L / (L - 1)) * (1 - ((D / tot) ** 2).sum(0)) if L > 1 else np.zeros_like(tot)
    return np.where(tot > 0, p, np.nan)
