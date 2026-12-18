"""Optional approximate index (FAISS HNSW over inner product). Needs `pip install -e ".[vector]"`.

The index file sits next to the collection and records which build of the collection it was made from; `load` refuses
a stale index instead of returning neighbours of vectors that no longer exist.
"""
from __future__ import annotations

import json
import time

import numpy as np
import polars as pl

from ..embeddings.store import Collection
from .local import ExactIndex

M, EF_CONSTRUCTION, EF_SEARCH = 32, 200, 128


class StaleIndex(RuntimeError):
    pass


def build(col: Collection) -> dict:
    import faiss
    V = np.ascontiguousarray(col.vectors(mmap=False), dtype=np.float32)
    t0 = time.perf_counter()
    ix = faiss.IndexHNSWFlat(V.shape[1], M, faiss.METRIC_INNER_PRODUCT)
    ix.hnsw.efConstruction = EF_CONSTRUCTION
    ix.add(V)
    f = col.path / "faiss.index"
    faiss.write_index(ix, str(f))
    info = {"built_from": col.manifest["generated"], "rows": int(V.shape[0]), "seconds": round(time.perf_counter() - t0, 2),
            "megabytes": round(f.stat().st_size / 1e6, 1), "params": {"M": M, "efConstruction": EF_CONSTRUCTION, "efSearch": EF_SEARCH}}
    (col.path / "faiss.json").write_text(json.dumps(info, indent=1))
    return info


class FaissIndex(ExactIndex):
    kind = "faiss-hnsw"

    @classmethod
    def load(cls, col: Collection, attrs: pl.DataFrame | None = None) -> FaissIndex:
        import faiss
        f = col.path / "faiss.json"
        if not f.exists():
            raise FileNotFoundError(f"no FAISS index for {col.path.name}; run `dig vectorstore build --kind faiss`")
        if json.loads(f.read_text())["built_from"] != col.manifest["generated"]:
            raise StaleIndex(f"the FAISS index of {col.path.name} was built from an older version of the collection; rebuild it")
        self = cls(col.vectors(), col.ids(), col.manifest["space"], attrs)
        self.ix = faiss.read_index(str(col.path / "faiss.index"))
        self.ix.hnsw.efSearch = EF_SEARCH
        return self

    def search(self, Q, k=10, where=None, exclude=None, query_space=None):
        if where or exclude:                       # filtered queries fall back to the exact scan: correct, and still fast here
            return super().search(Q, k, where, exclude, query_space)
        Q = np.ascontiguousarray(np.atleast_2d(Q), dtype=np.float32)
        D, I = self.ix.search(Q, min(k, len(self.ids)))
        return [[(self.ids[j], float(d)) for j, d in zip(r, w, strict=True) if j >= 0] for r, w in zip(I, D, strict=True)]
