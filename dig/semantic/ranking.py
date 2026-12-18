"""Ways to merge ranked lists from different retrieval methods. Scores of different methods are never added raw."""
from __future__ import annotations


def rrf(lists: dict[str, list[str]], k: int = 60) -> list[tuple[str, float, dict[str, int]]]:
    """Reciprocal rank fusion: score = sum over methods of 1 / (k + rank). Returns (id, score, {method: rank})."""
    return weighted_ranks(lists, dict.fromkeys(lists, 1.0), k)


def weighted_ranks(lists: dict[str, list[str]], weights: dict[str, float], k: int = 60) -> list[tuple[str, float, dict[str, int]]]:
    score: dict[str, float] = {}
    ranks: dict[str, dict[str, int]] = {}
    for method, ids in lists.items():
        w = weights.get(method, 1.0)
        if w < 0:
            raise ValueError("weights must not be negative")
        for r, i in enumerate(dict.fromkeys(ids), start=1):
            score[i] = score.get(i, 0.0) + w / (k + r)
            ranks.setdefault(i, {})[method] = r
    return [(i, s, ranks[i]) for i, s in sorted(score.items(), key=lambda t: (-t[1], t[0]))]


def minmax_fusion(scored: dict[str, list[tuple[str, float]]], weights: dict[str, float] | None = None) -> list[tuple[str, float]]:
    """Score fusion after scaling each method's scores to [0, 1] over its own list. Only meaningful when every method
    returned enough results for its range to mean something; rank fusion is the default for that reason."""
    out: dict[str, float] = {}
    for m, rows in scored.items():
        if not rows:
            continue
        lo, hi = min(s for _, s in rows), max(s for _, s in rows)
        for i, s in rows:
            out[i] = out.get(i, 0.0) + (weights or {}).get(m, 1.0) * ((s - lo) / (hi - lo) if hi > lo else 1.0)
    return sorted(out.items(), key=lambda t: (-t[1], t[0]))


def graph_rerank(ranked: list[tuple[str, float, dict]], adjacency: dict[str, set[str]], anchors: list[str], boost: float = 0.25):
    """Raise results linked in the graph to an anchor (an entity the query matched exactly). The link is reported, so a
    result moved up this way is shown as evidence-backed for that link and nothing more."""
    linked = {a: adjacency.get(a, set()) for a in anchors}
    out = []
    for i, s, ranks in ranked:
        via = sorted(a for a, nb in linked.items() if i in nb)
        out.append((i, s * (1 + boost * len(via)), ranks, via))
    return sorted(out, key=lambda t: (-t[1], t[0]))
