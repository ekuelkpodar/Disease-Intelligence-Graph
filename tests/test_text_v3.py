"""Known-answer tests for the text scorers (dig/v3/text.py) with hand-made vectors (no model download)."""
from types import SimpleNamespace

import numpy as np

from dig.v3 import text as T


def test_unit_rows():
    M = T.unit(np.array([[3.0, 4.0], [0.0, 0.0]]))
    assert np.allclose(M[0], [0.6, 0.8]) and np.allclose(M[1], 0)


def test_gene_centroid_ranks_nearest_gene_first(monkeypatch):
    names = ["g0", "g1", "g2", "g3"]
    E = np.array([[1, 0], [0.9, 0.1], [0, 1], [-1, 0]], dtype=np.float32)
    monkeypatch.setattr(T.nc, "interactome", lambda: SimpleNamespace(names=names))
    monkeypatch.setattr(T, "matrix", lambda ent, ids, model=T.PRIMARY: (T.unit(E), np.ones(len(ids), bool)))
    split = SimpleNamespace(task="gene", diseases=["d"], seeds={"d": np.array([0])})
    s = T.TextGeneCentroid().score(split)[0]
    assert list(np.argsort(-s)) == [0, 1, 2, 3]
