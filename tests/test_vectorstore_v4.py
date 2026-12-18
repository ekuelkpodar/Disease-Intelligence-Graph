"""v4 vector indexes and the single-cell serialiser, on small inputs with known answers."""
import numpy as np
import polars as pl
import pytest

from dig.embeddings import get_provider
from dig.embeddings import store as S
from dig.embeddings import templates as T
from dig.embeddings.base import IncompatibleSpaces
from dig.multimodal.single_cell import serialise_cell, serialise_matrix
from dig.vectorstore import ExactIndex, open_index
from dig.vectorstore.local import attributes, measure

SPACE = {"model_id": "m", "revision": "1", "dim": 2, "task": "Document", "normalisation": "l2", "corpus": None}


def _index():
    ang = np.deg2rad([0, 10, 20, 90, 180])
    V = np.c_[np.cos(ang), np.sin(ang)].astype(np.float32)
    ids = ["a", "b", "c", "d", "e"]
    return ExactIndex(V, ids, SPACE, pl.DataFrame({"id": ids, "cat": ["x", "x", "y", "y", None]}), chunk=2)


def test_exact_search_known_angles():
    ix = _index()
    hits = ix.neighbours("a", k=4)
    assert [i for i, _ in hits] == ["b", "c", "d", "e"]
    assert [round(s, 4) for _, s in hits] == [round(float(np.cos(np.deg2rad(x))), 4) for x in (10, 20, 90, 180)]
    assert [i for i, _ in ix.neighbours("a", k=4, where={"cat": "y"})] == ["c", "d"]        # null metadata never matches
    with pytest.raises(KeyError):
        ix.search(ix.V[:1], where={"nope": 1})
    with pytest.raises(ValueError, match="dimensions"):
        ix.search(np.ones((1, 3)))
    with pytest.raises(IncompatibleSpaces):
        ix.search(ix.V[:1], query_space={**SPACE, "revision": "2"})


def test_knn_graph_matches_brute_force():
    rng = np.random.default_rng(0)
    V = rng.normal(size=(60, 8)).astype(np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True)
    ix = ExactIndex(V, [str(i) for i in range(60)], {**SPACE, "dim": 8}, chunk=7)
    nbr, sim = ix.knn_graph(k=5, block=11)
    full = V @ V.T
    np.fill_diagonal(full, -np.inf)
    want = np.argsort(-full, axis=1)[:, :5]
    assert (nbr == want).all() and np.allclose(sim, np.take_along_axis(full, want, 1), atol=1e-6)
    assert measure(ix, ix, n_queries=20, k=5)["recall_vs_exact"] == 1.0


def test_index_over_a_collection_and_faiss_recall(tmp_path):
    rng = np.random.default_rng(1)                 # distinct random words, so no two rows tie
    texts = {f"D:{i:03d}": " ".join(f"w{w}" for w in rng.integers(0, 400, 12)) for i in range(300)}
    S.build("disease", T.get("disease", "name"), texts, get_provider("hashing-fixture"),
            {"source": "synthetic", "source_version": "0", "license_status": "fixture"}, root=tmp_path, log=lambda *_: None)
    col = S.find("disease", "hashing-fixture", root=tmp_path)
    ix = open_index(col, pl.DataFrame({"id": ["D:001"], "organ": [1]}))
    assert ix.attrs["organ"].null_count() == 299 and ix.stats()["rows"] == 300
    assert attributes(["b", "a"], pl.DataFrame({"id": ["a"], "v": [1]}))["v"].to_list() == [None, 1]
    faiss_store = pytest.importorskip("dig.vectorstore.faiss_store")
    pytest.importorskip("faiss")
    with pytest.raises(FileNotFoundError):
        open_index(col, kind="faiss")
    faiss_store.build(col)
    fx = open_index(col, kind="faiss")
    assert measure(fx, ix, n_queries=50, k=10)["recall_vs_exact"] >= 0.95
    assert fx.neighbours("D:000", 3, where=None)[0][0] != "D:000"
    # the collection changes: the saved index must refuse to answer
    S.build("disease", T.get("disease", "name"), {**texts, "D:new": "another"}, get_provider("hashing-fixture"),
            {"source": "synthetic", "source_version": "0", "license_status": "fixture"}, root=tmp_path, log=lambda *_: None)
    m = col.manifest
    m["generated"] = "later"
    (col.path / "manifest.json").write_text(__import__("json").dumps(m))
    with pytest.raises(faiss_store.StaleIndex):
        open_index(col, kind="faiss")


def test_single_cell_text_reproduces_the_model_card_example():
    counts = {"CD74": 120, "CD3E": 9, "CD3D": 9, "IL7R": 4, "MS4A1": 1, "NKG7": 1}
    want = ("Expressed genes: 6. Expression histogram (log1p, bin=0.5): 4.0:2 5.5:1 6.0:2 7.5:1. "
            "Genes: 9.03: CD74; 6.44: CD3E, CD3D; 5.63: IL7R; 4.25: MS4A1, NKG7")
    assert serialise_cell(counts) == want
    # genes off the canonical list are dropped BEFORE normalising, so they change nothing
    assert serialise_cell({**counts, "MALAT1": 5000, "ZERO": 0}, canonical=set(counts)) == want
    assert serialise_cell(counts, top_n=1).endswith("Genes: 9.03: CD74") and "Expressed genes: 6." in serialise_cell(counts, top_n=1)
    with pytest.raises(ValueError, match="raw counts"):
        serialise_cell({"CD74": 1.5})
    X = np.array([[120, 9, 9, 4, 1, 1], [0, 0, 0, 0, 0, 0]])
    out = serialise_matrix(X, list(counts))
    assert out[0] == want and out[1].startswith("Expressed genes: 0.")
