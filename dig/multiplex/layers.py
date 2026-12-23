"""One similarity layer = one sparse top-k neighbour graph over a shared list of diseases.

Each layer is kept on its own, with:
  raw    the layer's own measure (cosine, Jaccard ...), not comparable between layers;
  norm   the raw value's empirical percentile among the layer's stored pairs, in (0, 1]: the only scale layers are
         combined on (rank normalisation; unnormalised measures are never added together);
  has    which diseases have data in this layer at all.

Reading a pair (i, j), legacy rule (`Layer.pair`, method dig-fusion/1; kept so published scores can be reproduced):
  either disease lacks data in the layer   -> not available (m = 0). Missing data is never read as zero similarity.
  both have data, pair is in a top-k list  -> its norm value.
  both have data, pair is in neither list  -> 0, flagged `below_top_k`: the pair was measured and is weaker than both
                                              diseases' k-th neighbours. This is an approximation of a small value by 0.

Reading a pair with the full data contract (`Layer.measure`, used by dig/multiplex/comparison.py, method
dig-comparison/2). Three things are kept apart: whether each disease has input in the layer (source coverage), what
was measured for the pair (MEASUREMENTS), and what kind of evidence the layer is (`evidence`, `evidence_class`).

  exact          the value is known: stored in a top-k list, recomputed by `exact`, read from the layer's full pair
                 table, or a measured zero (a complete table of a count measure holds every pair with a count >= 1,
                 so a pair of two covered diseases outside it shares nothing). A measured zero is a value, not a gap.
  below_cutoff   the source table kept only pairs at or above `cutoff`; the pair was computed and fell below it. The
                 raw value was not kept (None, with the bound as the reason). On the percentile scale it is resolved:
                 it lies below every retained pair, so its score is 0.
  not_computed   the pair is outside both top-k lists and nothing here can recompute it. Its value is not known.
  absent_input   a disease has no input in this layer (no text, no annotation).
  unknown        legacy state: the layer cannot tell "no input" from "input, but nothing above the table's cut".
  unmapped, incompatible_version     set by readers (an id that is not in the index; an artifact built on another
                 disease order), never by this class.

The percentile ("norm", "score") is a rank among the pairs this layer retained. It is not a probability and not a
percentile among all possible pairs: most pairs were never retained.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp

EVIDENCE = ("semantic_similarity", "curated", "statistical", "text_mined", "predicted", "ontology", "mixed")
MEASUREMENTS = ("exact", "below_cutoff", "not_computed", "absent_input", "unknown", "unmapped", "incompatible_version")
ELIGIBLE = ("exact", "below_cutoff")        # measurements that carry a score and enter a dig-comparison/2 mean
COVERAGE = ("present", "absent", "unknown")
OUTSIDE_TABLE = ("zero", "below_cutoff", "unknown")


def evidence_class(evidence: str) -> str:
    """text | ontology | biological: the three kinds of layer a comparison reports separately."""
    return "text" if evidence == "semantic_similarity" else "ontology" if evidence == "ontology" else "biological"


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
    absent_means: str = "absent"        # what has=False says about a disease: "absent" input, or "unknown" (legacy table)
    table: dict | None = None           # (i, j) with i < j -> raw, for EVERY pair the source retained (not only top-k)
    outside_table: str = "unknown"      # a pair of two covered diseases outside `table`: one of OUTSIDE_TABLE
    cutoff: float | None = None         # the source's retention threshold on the raw measure, when it had one
    features: sp.csr_matrix | None = field(default=None, repr=False)    # set layers: diseases x items, for exact Jaccard elsewhere
    norm: np.ndarray = field(init=False)
    _sorted: np.ndarray = field(init=False, repr=False)
    _lookup: dict = field(init=False, repr=False)
    _rawlookup: dict = field(init=False, repr=False)

    def __post_init__(self):
        if self.evidence not in EVIDENCE:
            raise ValueError(f"evidence must be one of {EVIDENCE}")
        if self.absent_means not in ("absent", "unknown") or self.outside_table not in OUTSIDE_TABLE:
            raise ValueError("absent_means must be absent|unknown and outside_table one of " + ", ".join(OUTSIDE_TABLE))
        if len(self.has) != len(self.ids) or self.nbr.shape[0] != len(self.ids) or self.raw.shape != self.nbr.shape:
            raise ValueError(f"{self.key}: nbr, raw and has must have one row per id ({len(self.ids)})")
        ok = self.nbr >= 0
        self._sorted = np.sort(self.raw[ok].astype(np.float64))
        self.norm = np.where(ok, self.normalise(self.raw), 0).astype(np.float32)
        self._lookup, self._rawlookup = {}, {}
        for i, j in zip(*np.nonzero(ok), strict=True):
            a, b = int(i), int(self.nbr[i, j])
            key = (a, b) if a < b else (b, a)
            self._lookup[key] = max(self._lookup.get(key, 0.0), float(self.norm[i, j]))
            self._rawlookup[key] = max(self._rawlookup.get(key, float("-inf")), float(self.raw[i, j]))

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

    def coverage(self, i: int) -> str:
        """Source coverage of one disease: present, absent (no input) or unknown (the layer cannot tell)."""
        return "present" if self.has[i] else self.absent_means

    def bound(self, i: int, j: int) -> float | None:
        """Upper bound on the raw value of a pair that is in neither top-k list: the weaker of the two diseases'
        k-th neighbours. None unless both lists are full (a short list was not truncated, so it bounds nothing)."""
        if self.k == 0 or self.nbr[i, -1] < 0 or self.nbr[j, -1] < 0:
            return None
        return float(min(self.raw[i, -1], self.raw[j, -1]))

    def measure(self, i: int, j: int) -> dict:
        """The pair under the full data contract (module docstring). `raw` and `score` are None unless the measurement
        carries them, and `reason` says why. `retained` = the pair is in a stored top-k list."""
        ca, cb = self.coverage(i), self.coverage(j)
        out = {"coverage_a": ca, "coverage_b": cb, "measurement": "exact", "raw": None, "score": None, "retained": False,
               "bound": None, "reason": None}
        if ca != "present" or cb != "present":
            if "absent" in (ca, cb):
                return {**out, "measurement": "absent_input", "reason": "no input in this layer for at least one of the two diseases"}
            return {**out, "measurement": "unknown",
                    "reason": "the source table does not say whether the disease had no input or nothing above its threshold"}
        if i == j:
            return {**out, "measurement": "not_computed", "reason": "a disease is not compared with itself"}
        key = (i, j) if i < j else (j, i)
        if key in self._lookup:
            return {**out, "raw": self._rawlookup[key], "score": self._lookup[key], "retained": True}
        if self.exact is not None:
            raw = float(self.exact(np.array([i]), np.array([j]))[0])
            return {**out, "raw": raw, "score": float(self.normalise(np.array([raw]))[0]),
                    "reason": "outside both top-k lists; recomputed exactly"}
        if self.table is not None:
            if key in self.table:
                raw = float(self.table[key])
                return {**out, "raw": raw, "score": float(self.normalise(np.array([raw]))[0]),
                        "reason": "outside both top-k lists; read from the layer's full pair table"}
            if self.outside_table == "zero":
                return {**out, "raw": 0.0, "score": 0.0, "reason": "measured zero: both diseases are in the complete table and share nothing"}
            if self.outside_table == "below_cutoff":
                return {**out, "measurement": "below_cutoff", "score": 0.0, "bound": self.cutoff,
                        "reason": f"computed and below the source's threshold ({self.cutoff}); the raw value was not kept, "
                                  "and it ranks below every retained pair"}
        return {**out, "measurement": "not_computed", "bound": self.bound(i, j),
                "reason": "in neither disease's top-k list and not recomputable here: the value is not known"}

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

    def pairs_resolved(self, i: np.ndarray, j: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """`measure` for many pairs: (score, eligible, unresolved). `score` is NaN where the measurement carries none.
        `unresolved` marks pairs of two covered diseases whose value is not known (measurement not_computed): the
        legacy rule called those 0."""
        i, j = np.asarray(i, dtype=np.int64), np.asarray(j, dtype=np.int64)
        score, avail, below = self.pairs(i, j)
        unresolved = np.zeros(len(i), dtype=bool)
        if self.exact is None:
            for n in np.flatnonzero(below):
                m = self.measure(int(i[n]), int(j[n]))
                score[n] = np.nan if m["score"] is None else m["score"]
                unresolved[n] = m["measurement"] == "not_computed"
        return score, avail & ~unresolved, unresolved

    def edges(self) -> set[tuple[int, int]]:
        return set(self._lookup)

    def summary(self) -> dict:
        return {"key": self.key, "label": self.label, "evidence": self.evidence, "k": self.k,
                "diseases_with_data": int(self.has.sum()), "diseases": len(self.ids), "pairs": len(self._lookup),
                "absent_means": self.absent_means, "outside_table": self.outside_table, "cutoff": self.cutoff,
                "table_pairs": None if self.table is None else len(self.table), **self.provenance}


def _pad(rows: list[tuple[np.ndarray, np.ndarray]], k: int) -> tuple[np.ndarray, np.ndarray]:
    nbr, raw = np.full((len(rows), k), -1, dtype=np.int32), np.zeros((len(rows), k), dtype=np.float32)
    for i, (j, v) in enumerate(rows):
        nbr[i, :len(j)], raw[i, :len(j)] = j, v
    return nbr, raw


def vector_exact(ids: list[str], vec_ids: list[str], V: np.ndarray) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
    """Cosine of arbitrary pairs of rows of `ids`, from L2-normalised vectors: the `exact` callback of a vector layer,
    available without rebuilding its top-k lists (so a layer loaded from disk can get it back)."""
    pos = {d: r for r, d in enumerate(vec_ids)}
    back = np.array([pos.get(d, -1) for d in ids])
    Xa = np.asarray(V)

    def exact(i, j):
        return np.einsum("ij,ij->i", Xa[back[i]], Xa[back[j]])
    return exact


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
        for f in sorted(sets.get(d) or (), key=str):          # sorted: item numbers must not depend on hash order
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
                 {"measure": "Jaccard", "normalisation": "percentile", "min_shared": min_shared, **(provenance or {})}, exact,
                 features=M)


def from_edges(key: str, label: str, ids: list[str], edges: list[tuple[str, str, float]], k: int = 20, evidence: str = "curated",
               provenance: dict | None = None, has: set[str] | None = None, outside_table: str = "unknown",
               cutoff: float | None = None) -> Layer:
    """A layer from a weighted, undirected edge list (a projection computed elsewhere). Each disease keeps its k
    heaviest edges. `has`: diseases with data in the layer; by default only the diseases that appear in an edge, so a
    disease whose pairs all fell below the table's own threshold counts as missing here, never as zero: its coverage
    is "unknown" unless `has` was given. The whole edge list is kept as the layer's pair table. `outside_table` says
    what a pair of two covered diseases outside that list means; pass "zero" only for a count measure whose table is
    complete, "below_cutoff" (with `cutoff`) when the table kept pairs at or above a threshold."""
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
    table = {(i, j): w for i, d in enumerate(adj) for j, w in d.items() if i < j}
    return Layer(key, label, evidence, ids, nbr, raw, mask, {"measure": "edge weight", "normalisation": "percentile", **(provenance or {})},
                 absent_means="unknown" if has is None else "absent", table=table, outside_table=outside_table, cutoff=cutoff)
