"""One similarity layer = one sparse top-k neighbour graph over a shared list of diseases.

Each layer is kept on its own, with:
  raw    the layer's own measure (cosine, Jaccard ...), not comparable between layers;
  norm   the raw value's empirical percentile among the layer's stored pairs, in (0, 1]: the only scale layers are
         combined on (rank normalisation; unnormalised measures are never added together);
  has    which diseases have data in this layer at all.

Reading a pair (i, j):
  either disease lacks data in the layer   -> not available (m = 0). Missing data is never read as zero similarity.
  both have data, pair is in a top-k list  -> its norm value.
  both have data, pair is in neither list  -> 0, flagged `below_top_k`: the pair was measured and is weaker than both
                                              diseases' k-th neighbours. This is an approximation of a small value by 0.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp

EVIDENCE = ("semantic_similarity", "curated", "statistical", "text_mined", "predicted", "ontology", "mixed")


@dataclass
class Layer:
    key: str
    label: str
    evidence: str                       # what a high score means: one of EVIDENCE
    ids: list[str]
    nbr: np.ndarray                     # int32 [n, k], -1 where a row has fewer than k neighbours
    raw: np.ndarray                     # float32 [n, k]
    has: np.ndarray                     # bool [n]
    provenance: dict = field(default_factory=dict)
    exact: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None     # raw score of arbitrary pairs, when cheap
    norm: np.ndarray = field(init=False)
    _sorted: np.ndarray = field(init=False, repr=False)
    _lookup: dict = field(init=False, repr=False)

    def __post_init__(self):
        if self.evidence not in EVIDENCE:
            raise ValueError(f"evidence must be one of {EVIDENCE}")
        ok = self.nbr >= 0
        self._sorted = np.sort(self.raw[ok].astype(np.float64))
        self.norm = np.where(ok, self.normalise(self.raw), 0).astype(np.float32)
        self._lookup = {}
        for i, j in zip(*np.nonzero(ok), strict=True):
            a, b = int(i), int(self.nbr[i, j])
            key = (a, b) if a < b else (b, a)
            self._lookup[key] = max(self._lookup.get(key, 0.0), float(self.norm[i, j]))

    def normalise(self, raw: np.ndarray) -> np.ndarray:
        """Percentile of raw values among this layer's stored pairs (0 for values below all of them)."""
        if not len(self._sorted):
            return np.zeros_like(raw, dtype=np.float64)
        return np.searchsorted(self._sorted, np.asarray(raw, dtype=np.float64), side="right") / len(self._sorted)

    @property
    def k(self) -> int:
        return int(self.nbr.shape[1])

    def pair(self, i: int, j: int) -> dict:
        """{"score": float | None, "available": bool, "below_top_k": bool} for diseases at rows i and j."""
        if not (self.has[i] and self.has[j]):
            return {"score": None, "available": False, "below_top_k": False}
        s = self._lookup.get((i, j) if i < j else (j, i))
        if s is None and self.exact is not None:
            return {"score": float(self.normalise(self.exact(np.array([i]), np.array([j])))[0]), "available": True, "below_top_k": True}
        return {"score": s or 0.0, "available": True, "below_top_k": s is None}

    def pairs(self, i: np.ndarray, j: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """`pair` for many pairs at once: (score with NaN where not available, available, below_top_k)."""
        i, j = np.asarray(i, dtype=np.int64), np.asarray(j, dtype=np.int64)
        avail = self.has[i] & self.has[j]
        stored = np.array([self._lookup.get((a, b) if a < b else (b, a), -1.0) for a, b in zip(i.tolist(), j.tolist(), strict=True)])
        below = avail & (stored < 0)
        score = np.where(avail, np.maximum(stored, 0.0), np.nan)
        if self.exact is not None and below.any():
            score[below] = self.normalise(self.exact(i[below], j[below]))
        return score, avail, below

    def edges(self) -> set[tuple[int, int]]:
        return set(self._lookup)

    def summary(self) -> dict:
        return {"key": self.key, "label": self.label, "evidence": self.evidence, "k": self.k,
                "diseases_with_data": int(self.has.sum()), "diseases": len(self.ids), "pairs": len(self._lookup), **self.provenance}


def _pad(rows: list[tuple[np.ndarray, np.ndarray]], k: int) -> tuple[np.ndarray, np.ndarray]:
    nbr, raw = np.full((len(rows), k), -1, dtype=np.int32), np.zeros((len(rows), k), dtype=np.float32)
    for i, (j, v) in enumerate(rows):
        nbr[i, :len(j)], raw[i, :len(j)] = j, v
    return nbr, raw


def from_vectors(key: str, label: str, ids: list[str], vec_ids: list[str], V: np.ndarray, k: int = 20, provenance: dict | None = None,
                 evidence: str = "semantic_similarity", block: int = 1024) -> Layer:
    """Cosine top-k from L2-normalised rows. Diseases without a vector have no data in the layer."""
    pos = {d: r for r, d in enumerate(ids)}
    keep = [(r, pos[d]) for r, d in enumerate(vec_ids) if d in pos]
    rows_v, rows_g = np.array([a for a, _ in keep]), np.array([b for _, b in keep])
    X = np.asarray(V)[rows_v] if len(keep) != len(vec_ids) or (rows_v != np.arange(len(rows_v))).any() else V
    n, kk = len(keep), min(k, max(len(keep) - 1, 0))
    out: list[tuple[np.ndarray, np.ndarray]] = [(np.empty(0, dtype=np.int32), np.empty(0, dtype=np.float32))] * len(ids)
    for s in range(0, n, block):
        S = np.asarray(X[s:s + block]) @ np.asarray(X).T
        S[np.arange(S.shape[0]), np.arange(s, s + S.shape[0])] = -np.inf
        part = np.argpartition(-S, kk - 1, axis=1)[:, :kk] if kk else np.empty((S.shape[0], 0), dtype=int)
        for a in range(S.shape[0]):
            o = part[a][np.argsort(-S[a, part[a]], kind="stable")]
            out[rows_g[s + a]] = (rows_g[o].astype(np.int32), S[a, o].astype(np.float32))
    nbr, raw = _pad(out, k)
    has = np.zeros(len(ids), dtype=bool)
    has[rows_g] = True
    back = np.full(len(ids), -1)
    back[rows_g] = np.arange(n)
    Xa = np.asarray(X)

    def exact(i, j):
        return np.einsum("ij,ij->i", Xa[back[i]], Xa[back[j]])
    return Layer(key, label, evidence, ids, nbr, raw, has, {"measure": "cosine", "normalisation": "percentile", **(provenance or {})}, exact)


def from_sets(key: str, label: str, ids: list[str], sets: dict[str, set], k: int = 20, evidence: str = "curated",
              provenance: dict | None = None, min_shared: int = 1, block: int = 2048) -> Layer:
    """Jaccard top-k between diseases described by sets (genes, phenotypes, pathways, ancestors ...). Diseases with an
    empty or missing set have no data in the layer; pairs sharing fewer than `min_shared` items are not neighbours."""
    feats: dict = {}
    r_idx, c_idx = [], []
    for r, d in enumerate(ids):
        for f in sets.get(d) or ():
            r_idx.append(r)
            c_idx.append(feats.setdefault(f, len(feats)))
    M = sp.csr_matrix((np.ones(len(r_idx), dtype=np.float32), (r_idx, c_idx)), shape=(len(ids), max(len(feats), 1)))
    size = np.asarray(M.sum(1)).ravel()
    has = size > 0
    out = []
    for s in range(0, len(ids), block):
        inter = (M[s:s + block] @ M.T).tocsr()
        for a in range(inter.shape[0]):
            lo, hi = inter.indptr[a], inter.indptr[a + 1]
            j, v = inter.indices[lo:hi], inter.data[lo:hi]
            m = (j != s + a) & (v >= min_shared)
            j, v = j[m], v[m]
            jac = v / (size[s + a] + size[j] - v)
            o = np.lexsort((j, -jac))[:k]
            out.append((j[o].astype(np.int32), jac[o].astype(np.float32)))
    nbr, raw = _pad(out, k)

    def exact(i, j):
        v = np.asarray(M[i].multiply(M[j]).sum(1)).ravel()
        return np.where(v >= min_shared, v / np.maximum(size[i] + size[j] - v, 1), 0.0)
    return Layer(key, label, evidence, ids, nbr, raw, has,
                 {"measure": "Jaccard", "normalisation": "percentile", "min_shared": min_shared, **(provenance or {})}, exact)


def from_edges(key: str, label: str, ids: list[str], edges: list[tuple[str, str, float]], k: int = 20, evidence: str = "curated",
               provenance: dict | None = None, has: set[str] | None = None) -> Layer:
    """A layer from a weighted, undirected edge list (a projection computed elsewhere). Each disease keeps its k
    heaviest edges. `has`: diseases with data in the layer; by default only the diseases that appear in an edge, so a
    disease whose pairs all fell below the table's own threshold counts as missing here, never as zero."""
    pos = {d: r for r, d in enumerate(ids)}
    adj: list[dict[int, float]] = [{} for _ in ids]
    for a, b, w in edges:
        if a in pos and b in pos and a != b:
            i, j = pos[a], pos[b]
            adj[i][j] = adj[j][i] = max(float(w), adj[i].get(j, float("-inf")))
    rows = []
    for d in adj:
        top = sorted(d.items(), key=lambda t: (-t[1], t[0]))[:k]
        rows.append((np.array([j for j, _ in top], dtype=np.int32), np.array([w for _, w in top], dtype=np.float32)))
    nbr, raw = _pad(rows, k)
    mask = np.array([bool(d) for d in adj]) if has is None else np.array([x in has for x in ids])
    return Layer(key, label, evidence, ids, nbr, raw, mask, {"measure": "edge weight", "normalisation": "percentile", **(provenance or {})})
