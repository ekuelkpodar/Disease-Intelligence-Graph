"""Exact cosine search over a memory-mapped matrix, in chunks. The reference every approximate index is checked against.

Rows stay on disk (np.memmap); a query multiplies one chunk at a time, so memory is bounded by `chunk` rows whatever
the collection's size. `knn_graph` writes the sparse top-k neighbour lists of every row without ever holding an
N x N matrix.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import polars as pl

from ..embeddings.base import assert_comparable
from ..embeddings.store import Collection


def _topk(scores: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    k = min(k, scores.shape[1])
    part = np.argpartition(-scores, k - 1, axis=1)[:, :k]
    order = np.argsort(-np.take_along_axis(scores, part, 1), axis=1, kind="stable")
    idx = np.take_along_axis(part, order, 1)
    return idx, np.take_along_axis(scores, idx, 1)


class ExactIndex:
    kind = "exact"

    def __init__(self, V: np.ndarray, ids: list[str], space: dict, attrs: pl.DataFrame | None = None, chunk: int = 8192):
        if len(ids) != V.shape[0]:
            raise ValueError("one id per row")
        self.V, self.ids, self.space, self.chunk = V, list(ids), space, chunk
        self.row = {i: r for r, i in enumerate(self.ids)}
        self.attrs = attrs
        if attrs is not None and attrs["id"].to_list() != self.ids:
            raise ValueError("metadata rows must be in index order")

    # -- filters --------------------------------------------------------------------------------------------
    def mask(self, where: dict | None, exclude: set[str] | None = None) -> np.ndarray | None:
        if not where and not exclude:
            return None
        m = np.ones(len(self.ids), dtype=bool)
        for col, want in (where or {}).items():
            if self.attrs is None or col not in self.attrs.columns:
                raise KeyError(f"no metadata column {col!r} to filter on")
            vals = want if isinstance(want, list | tuple | set) else [want]
            m &= self.attrs[col].is_in(list(vals)).fill_null(False).to_numpy()
        for i in exclude or ():
            if i in self.row:
                m[self.row[i]] = False
        return m

    # -- search ---------------------------------------------------------------------------------------------
    def scores(self, Q: np.ndarray) -> np.ndarray:
        Q = np.atleast_2d(np.asarray(Q, dtype=np.float32))
        if Q.shape[1] != self.V.shape[1]:
            raise ValueError(f"query has {Q.shape[1]} dimensions, the index has {self.V.shape[1]}")
        out = np.empty((Q.shape[0], len(self.ids)), dtype=np.float32)
        for s in range(0, len(self.ids), self.chunk):
            out[:, s:s + self.chunk] = Q @ np.asarray(self.V[s:s + self.chunk]).T
        return out

    def search(self, Q, k=10, where=None, exclude=None, query_space: dict | None = None):
        if query_space is not None:
            assert_comparable({**query_space, "task": None}, {**self.space, "task": None})
        S = self.scores(Q)
        m = self.mask(where, exclude)
        if m is not None:
            S[:, ~m] = -np.inf
        idx, val = _topk(S, k)
        return [[(self.ids[j], float(v)) for j, v in zip(r, w, strict=True) if np.isfinite(v)] for r, w in zip(idx, val, strict=True)]

    def neighbours(self, entity_id: str, k: int = 10, where: dict | None = None) -> list[tuple[str, float]]:
        return self.search(np.asarray(self.V[self.row[entity_id]])[None], k, where, exclude={entity_id})[0]

    def knn_graph(self, k: int = 20, block: int = 1024) -> tuple[np.ndarray, np.ndarray]:
        """(neighbour rows int32 [n, k], cosine float32 [n, k]) for every row, self excluded, a block of rows at a time."""
        n = len(self.ids)
        k = min(k, n - 1)
        nbr, sim = np.empty((n, k), dtype=np.int32), np.empty((n, k), dtype=np.float32)
        for s in range(0, n, block):
            S = self.scores(np.asarray(self.V[s:s + block]))
            S[np.arange(S.shape[0]), np.arange(s, s + S.shape[0])] = -np.inf
            nbr[s:s + block], sim[s:s + block] = _topk(S, k)
        return nbr, sim

    def stats(self) -> dict:
        return {"kind": self.kind, "rows": len(self.ids), "dim": int(self.V.shape[1]),
                "megabytes": round(self.V.shape[0] * self.V.shape[1] * 4 / 1e6, 1), "space": self.space}


def attributes(ids: list[str], table: pl.DataFrame) -> pl.DataFrame:
    """Metadata rows (any columns, keyed by `id`) put in index order; entities without a row get nulls."""
    return pl.DataFrame({"id": ids}).join(table.unique("id"), on="id", how="left", maintain_order="left")


def open_index(col: Collection, attrs: pl.DataFrame | None = None, kind: str = "exact"):
    """An index over a collection. `kind="faiss"` loads the saved approximate index (see faiss_store.build)."""
    ids = col.ids()
    a = attributes(ids, attrs) if attrs is not None else None
    if kind == "faiss":
        from .faiss_store import FaissIndex
        return FaissIndex.load(col, a)
    return ExactIndex(col.vectors(), ids, col.manifest["space"], a)


def measure(index, exact: ExactIndex, n_queries: int = 200, k: int = 10, seed: int = 0) -> dict:
    """Latency and, against the exact index, recall@k, on rows of the collection used as queries."""
    rng = np.random.default_rng(seed)
    rows = rng.choice(len(exact.ids), min(n_queries, len(exact.ids)), replace=False)
    Q = np.asarray(exact.V[np.sort(rows)])
    t0 = time.perf_counter()
    got = index.search(Q, k + 1)
    dt = time.perf_counter() - t0
    truth = got if index is exact else exact.search(Q, k + 1)
    rec = float(np.mean([len({i for i, _ in g} & {i for i, _ in t}) / len(t) for g, t in zip(got, truth, strict=True)]))
    return {"kind": index.kind, "queries": len(rows), "k": k, "ms_per_query": round(1000 * dt / len(rows), 3),
            "queries_per_second": round(len(rows) / dt, 1), "recall_vs_exact": round(rec, 4)}


def status(root: Path | None = None) -> list[dict]:
    from ..embeddings import store
    out = []
    for c in store.collections(root):
        f = c.path / "faiss.json"
        fa = json.loads(f.read_text()) if f.exists() else None
        out.append({"collection": c.path.name, "rows": c.manifest["entities"], "exact": True,
                    "faiss": None if fa is None else ("stale" if fa["built_from"] != c.manifest["generated"] else "current")})
    return out
