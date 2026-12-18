"""v4: metrics for comparing embedding spaces on entity-level tasks. Pure functions; `dig/v4/bench.py` runs them.

Every metric is computed per query (per disease), so two models are compared by a PAIRED bootstrap over the same
diseases. Nothing here knows which model is new: a model is reported as better only when the paired interval of the
difference excludes zero.
"""
from __future__ import annotations

import numpy as np

SEED, N_BOOT = 0, 2000


def bootstrap_ci(x: np.ndarray, n: int = N_BOOT, seed: int = SEED) -> dict:
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    if not len(x):
        return {"mean": None, "lo": None, "hi": None, "n": 0}
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), (n, len(x)))].mean(1) if len(x) * n <= 2e8 else \
        np.array([x[rng.integers(0, len(x), len(x))].mean() for _ in range(n)])
    return {"mean": float(x.mean()), "lo": float(np.quantile(means, 0.025)), "hi": float(np.quantile(means, 0.975)), "n": len(x)}


def paired_bootstrap(a: np.ndarray, b: np.ndarray, n: int = N_BOOT, seed: int = SEED) -> dict:
    """Mean of a - b over the same queries, with a 95% interval. `verdict` is about a relative to b."""
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    ok = np.isfinite(a) & np.isfinite(b)
    d = bootstrap_ci((a - b)[ok], n, seed)
    if d["n"] == 0:
        return {**d, "verdict": "not comparable"}
    return {**d, "verdict": "better" if d["lo"] > 0 else "worse" if d["hi"] < 0 else "no difference shown"}


def neighbour_purity(nbr: np.ndarray, labels: list, k: int = 10) -> np.ndarray:
    """Per row: share of its first k neighbours that carry the row's label. NaN for rows without a label."""
    lab = np.array([-1 if x is None else hash(x) for x in labels])
    out = np.full(len(labels), np.nan)
    nb = nbr[:, :k]
    ok = nb >= 0
    same = (lab[np.where(ok, nb, 0)] == lab[:, None]) & ok & (lab[np.where(ok, nb, 0)] != -1)
    has = np.array([x is not None for x in labels]) & ok.any(1)
    out[has] = same[has].sum(1) / ok[has].sum(1)
    return out


def retrieval(nbr: np.ndarray, relevant: list[set[int]], k: int = 10) -> dict[str, np.ndarray]:
    """Per-query precision@k, recall@k, reciprocal rank, NDCG@k and average precision (over the stored neighbours) for
    queries with at least one relevant item; NaN elsewhere. `relevant[i]`: rows relevant to row i."""
    n = len(relevant)
    out = {m: np.full(n, np.nan) for m in ("precision", "recall", "mrr", "ndcg", "ap")}
    disc = 1 / np.log2(np.arange(2, nbr.shape[1] + 2))
    for i, rel in enumerate(relevant):
        if not rel:
            continue
        hits = np.array([j in rel for j in nbr[i] if j >= 0], dtype=bool)
        top = hits[:k]
        out["precision"][i] = top.sum() / k
        out["recall"][i] = top.sum() / len(rel)
        pos = np.flatnonzero(hits)
        out["mrr"][i] = 1 / (pos[0] + 1) if len(pos) else 0.0
        ideal = disc[:min(len(rel), k)].sum()
        out["ndcg"][i] = (top * disc[:len(top)]).sum() / ideal
        out["ap"][i] = (np.cumsum(hits)[pos] / (pos + 1)).sum() / min(len(rel), len(hits)) if len(pos) else 0.0
    return out


def auroc(pos: np.ndarray, neg: np.ndarray) -> float:
    """Probability a positive scores above a negative (ties count half)."""
    from scipy.stats import rankdata
    r = rankdata(np.concatenate([pos, neg]))
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def sharing_pairs(groups: dict, n_items: int, max_group: int = 50, cap: int = 20000, seed: int = SEED):
    """(positive pairs, negative pairs) of row indices: positives share a group (a gene with 2..max_group diseases),
    negatives are random pairs of rows that belong to some group and share none."""
    rng = np.random.default_rng(seed)
    pos = set()
    member = set()
    for rows in groups.values():
        rows = sorted(set(rows))
        member.update(rows)
        if 2 <= len(rows) <= max_group:
            pos.update((a, b) for x, a in enumerate(rows) for b in rows[x + 1:])
    pos_l = sorted(pos)
    if len(pos_l) > cap:
        pos_l = [pos_l[i] for i in np.sort(rng.choice(len(pos_l), cap, replace=False))]
    cand = np.array(sorted(member))
    shared = {(a, b) for rows in groups.values() for x, a in enumerate(sorted(set(rows))) for b in sorted(set(rows))[x + 1:]} \
        if sum(len(r) ** 2 for r in groups.values()) < 5e7 else pos
    neg, tries = [], 0
    while len(neg) < len(pos_l) and tries < 50 * max(len(pos_l), 1) and len(cand) > 1:
        a, b = rng.choice(cand, 2, replace=False)
        p = (int(min(a, b)), int(max(a, b)))
        tries += 1
        if p not in shared:
            neg.append(p)
    return np.array(pos_l, dtype=np.int64).reshape(-1, 2), np.array(neg, dtype=np.int64).reshape(-1, 2)


def pair_cosine(V: np.ndarray, pairs: np.ndarray) -> np.ndarray:
    return np.einsum("ij,ij->i", np.asarray(V[pairs[:, 0]]), np.asarray(V[pairs[:, 1]])) if len(pairs) else np.empty(0)


def cluster_agreement(V: np.ndarray, labels: list, sample: int = 5000, seed: int = SEED) -> dict:
    """k-means with one cluster per label on a sample of labelled rows: adjusted Rand index, normalised mutual
    information, and the silhouette of the LABELS in the space (cosine)."""
    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score, silhouette_score
    idx = np.array([i for i, x in enumerate(labels) if x is not None])
    rng = np.random.default_rng(seed)
    idx = np.sort(rng.choice(idx, min(sample, len(idx)), replace=False))
    X, y = np.asarray(V[idx], dtype=np.float32), np.array([labels[i] for i in idx])
    k = len(set(y))
    if k < 2 or len(idx) <= k:
        return {"n": len(idx), "ari": None, "nmi": None, "silhouette": None}
    pred = KMeans(k, n_init=3, random_state=seed).fit_predict(X)
    return {"n": len(idx), "clusters": k, "ari": float(adjusted_rand_score(y, pred)),
            "nmi": float(normalized_mutual_info_score(y, pred)), "silhouette": float(silhouette_score(X, y, metric="cosine"))}


def random_neighbours(n: int, k: int, seed: int = SEED) -> np.ndarray:
    """A neighbour table drawn at random (no self-neighbours): the null every metric is read against."""
    rng = np.random.default_rng(seed)
    nb = rng.integers(0, n - 1, (n, k))
    return (nb + (nb >= np.arange(n)[:, None])).astype(np.int32)
