"""Known answers for the Phase 4c connectivity scorer."""
import numpy as np
import polars as pl

from dig.eval.splits import Split
from dig.v3.perturbation import SignatureReversal, reduce_shard, replicability, restrict, reversal


def test_reversal_opposite_signature_scores_one():
    dis = pl.DataFrame({"id": ["D"], "A": [2.0], "B": [-1.0], "C": [0.0]})
    drug = pl.DataFrame({"id": ["opp", "same"], "A": [-2.0, 2.0], "B": [1.0, -1.0], "C": [0.0, 0.0]})
    R, di, dj = reversal(dis, drug)
    assert di == ["D"] and dj == ["opp", "same"]
    assert np.isclose(R[0, 0], 1.0) and np.isclose(R[0, 1], -1.0)


def test_restrict_reindexes_columns_and_drops_empty_diseases():
    sp = Split(name="s", task="drug", candidates=["a", "b", "c", "d"], diseases=["X", "Y"],
               seeds={"X": np.array([1]), "Y": np.array([2])}, test={"X": {1, 3}, "Y": {0}}, exclude={"X": {2}, "Y": set()},
               folds={"X": "all", "Y": "all"}, fold_train={"all": {"Z": {2, 3}}}, targets=[np.array([i]) for i in range(4)])
    sub = restrict(sp, ["X", "Y"], [3, 2])
    assert sub.candidates == ["d", "c"] and sub.diseases == ["X"]
    assert sub.test["X"] == {0} and sub.exclude["X"] == {1} and sub.fold_train["all"]["Z"] == {0, 1}


def test_scorer_places_scores_by_id():
    s = SignatureReversal("r", np.array([[0.5, -0.2]]), ["D"], ["b", "a"])
    sp = Split(name="s", task="drug", candidates=["a", "x", "b"], diseases=["D", "E"], seeds={}, test={}, exclude={},
               folds={}, fold_train={})
    assert np.allclose(s.score(sp), [[-0.2, 0, 0.5], [0, 0, 0]])


def test_replicability_same_drug_beats_random():
    rng = np.random.default_rng(0)
    base = rng.normal(size=(30, 50))
    cols = {f"g{k}": base[:, k] for k in range(50)}
    a = pl.DataFrame({"id": [f"d{i}" for i in range(30)], **cols})
    b = pl.DataFrame({"id": [f"d{i}" for i in range(30)], **{k: v + 0.3 * rng.normal(size=30) for k, v in cols.items()}})
    r = replicability(a, b, n_null=500)
    assert r["same_drug_median_cosine"] > 0.9 > r["random_pair_median_cosine"] and r["p_mannwhitney"] < 1e-6


def test_reduce_shard_keeps_landmarks_and_doses():
    df = pl.DataFrame({"gene_name": ["A", "B", "A"], "stat": [1.0, 2.0, 3.0], "log2FoldChange": [0.1, 0.2, 0.3],
                       "drug": ["x", "x", "x"], "Cell_ID_DepMap": ["c", "c", "c"], "concentration": [0.5, 0.5, 5.0]})
    r = reduce_shard(df, ["A"])
    assert r.height == 2 and set(r["concentration"].to_list()) == {0.5, 5.0}
