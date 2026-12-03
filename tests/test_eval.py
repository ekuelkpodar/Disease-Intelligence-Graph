"""Known-answer tests for the v3 evaluation harness (dig/eval): metrics, negatives, lineage hold-out, RWR,
Adamic-Adar, and label-based scorers on a synthetic Split. No project data needed."""
import math

import numpy as np
import pytest
import scipy.sparse as sp

from dig.eval import metrics as M
from dig.eval import negatives as N
from dig.eval.baselines import EarlierTrial, Popularity, SharedTarget, adamic_adar_matrix, rwr_matrix
from dig.eval.splits import Split, lineage_holdout


def test_auroc_perfect_reversed_constant():
    y = np.array([1, 1, 0, 0, 0], bool)
    assert M.auroc(np.array([5, 4, 3, 2, 1.0]), y) == 1.0
    assert M.auroc(np.array([1, 2, 3, 4, 5.0]), y) == 0.0
    assert M.auroc(np.zeros(5), y) == 0.5


def test_hits_and_mrr():
    s = np.array([0.9, 0.8, 0.7, 0.6, 0.5])
    y = np.array([0, 1, 0, 0, 1], bool)
    assert M.hits_at_k(s, y, 2) == 0.5          # one of two positives in the top 2
    # filtered ranks among negatives: positive 0.8 beats 2 of 3 negatives -> rank 2; 0.5 is below all 3 -> rank 4
    assert M.mrr(s, y) == pytest.approx((1 / 2 + 1 / 4) / 2)
    # a tie with one negative counts half a rank
    assert M.mrr(np.array([1.0, 1.0]), np.array([1, 0], bool)) == pytest.approx(1 / 1.5)


def test_residual_auroc_removes_popularity():
    rng = np.random.default_rng(0)
    pop = rng.integers(0, 50, 500).astype(float)
    y = rng.random(500) < 0.1
    lp = np.log1p(pop)
    assert M.residual_auroc(pop, lp, y) == 0.5          # popularity itself carries nothing beyond popularity
    assert M.residual_auroc(np.sqrt(pop), lp, y) == 0.5  # nor does any monotone transform of it
    s = y.astype(float) + 0.01 * pop                    # signal independent of popularity survives
    assert M.residual_auroc(s, lp, y) > 0.9


def test_ece_and_reliability():
    y = np.array([0, 0, 0, 1, 1, 1, 1, 1, 1, 1], bool)
    assert M.ece(np.full(10, 0.7), y) == pytest.approx(0.0)   # one bin, mean p 0.7 = 7/10 positives
    assert M.ece(np.full(10, 0.2), y) == pytest.approx(0.5)
    rc = M.reliability_curve(np.full(10, 0.7), y)
    assert rc == [{"bin": 7, "n": 10, "mean_p": 0.7, "frac_pos": 0.7}]


def test_bootstrap_ci():
    assert M.bootstrap_ci(np.full(30, 0.6)) == (0.6, 0.6)
    lo, hi = M.bootstrap_ci(np.r_[np.zeros(50), np.ones(50)], np.mean)
    assert lo < 0.5 < hi
    lo, hi = M.paired_bootstrap_ci(np.full(20, 0.8), np.full(20, 0.7))
    assert lo == pytest.approx(0.1) and hi == pytest.approx(0.1)


def test_matched_negatives_share_the_positive_bin():
    cov = np.arange(100, dtype=float)
    y = np.zeros(100, bool)
    y[[5, 95]] = True
    b = N.decile_bins(cov)
    assert list(np.bincount(b)) == [10] * 10
    negs = N.matched(y, cov, np.random.default_rng(1), k=5)
    assert len(negs) == 10 and not y[negs].any()
    assert set(b[negs]) == {0, 9}


def test_lineage_holdout():
    # tree: root > A > A1, root > B ; related = same or ancestor/descendant
    anc = {"A": {"root"}, "A1": {"A", "root"}, "B": {"root"}, "root": set()}
    rel = lambda a, b: a == b or b in anc[a] or a in anc[b]
    pairs = {"root": {1}, "A": {2}, "A1": {3}, "B": {4}}
    tr = lineage_holdout(pairs, ["A"], rel)
    assert tr == {"B": {4}}                     # A, its descendant A1 and its ancestor root are all hidden
    assert lineage_holdout(pairs, ["B"], rel) == {"A": {2}, "A1": {3}}


def test_rwr_two_nodes_analytic():
    A = sp.csr_matrix(np.array([[0, 1], [1, 0]], float))
    P = rwr_matrix(A, np.array([[1.0], [0.0]]), restart=0.5, iters=200)
    # p0 = r + (1-r) p1, p1 = (1-r) p0  =>  p0 = 1 / (2 - r)
    assert P[0, 0] == pytest.approx(2 / 3) and P[0, 1] == pytest.approx(1 / 3)


def test_adamic_adar_star():
    # edges a-b, b-c, b-d (b has degree 3); seed set {c}
    A = sp.csr_matrix(np.array([[0, 1, 0, 0], [1, 0, 1, 1], [0, 1, 0, 0], [0, 1, 0, 0]], float))
    aa = adamic_adar_matrix(A, np.array([[0.0], [0.0], [1.0], [0.0]]))[0]
    w = 1 / math.log(3)
    assert aa == pytest.approx([w, 0.0, w, w])  # a and d share neighbour b with c; b shares none with c


def _toy_split() -> Split:
    return Split(name="toy", task="drug", candidates=["x", "y", "z"], diseases=["D1", "D2"],
                 seeds={"D1": np.array([0]), "D2": np.array([1])}, test={"D1": {2}, "D2": {0}},
                 exclude={"D1": set(), "D2": set()}, folds={"D1": "f1", "D2": "f2"},
                 fold_train={"f1": {"D2": {0, 1}, "D3": {0}}, "f2": {"D1": {1}, "D2": {2}}})


def test_popularity_and_earlier_trial_use_the_fold():
    sp_ = _toy_split()
    P = Popularity().score(sp_)
    assert P[0].tolist() == [2, 1, 0]    # fold f1: x in 2 diseases, y in 1
    assert P[1].tolist() == [0, 1, 1]    # fold f2
    E = EarlierTrial().score(sp_)
    assert E[0].tolist() == [0, 0, 0]    # D1 has no labels in its own fold (held out)
    assert E[1].tolist() == [0, 0, 1]    # D2 had z in training


def test_shared_target_counts_own_training_drugs_with_a_common_target():
    sp_ = _toy_split()
    sp_.targets = [np.array([0]), np.array([0, 1]), np.array([2])]   # x and y share target 0; z is alone
    sp_.fold_train["f2"]["D2"] = {0, 2}                              # D2 already has x and z
    S = SharedTarget().score(sp_)
    assert np.floor(S[1]).tolist() == [1, 1, 1]    # x: itself; y: shares target 0 with x; z: itself
    assert np.floor(S[0]).tolist() == [0, 0, 0]    # D1 has no drugs in its own fold: popularity only
    assert S[0].argsort().tolist() == [2, 1, 0]    # ... so the order is popularity's (x in 2 diseases, y in 1)


def test_split_bins_by_covariate():
    from dig.netsci.common import split_bins_by_covariate
    cov = np.array([5, 1, 3, 0, 9, 2, 7, 4, 8, 6], float)
    bins = [np.arange(6), np.arange(6, 10)]
    bin_of, sub, parent = split_bins_by_covariate(bins, cov, 2)
    assert [m.tolist() for m in sub] == [[3, 1, 5], [2, 0, 4], [7, 9], [6, 8]]  # sorted by cov within each bin
    assert parent.tolist() == [0, 0, 1, 1]
    assert bin_of.tolist() == [1, 0, 1, 0, 1, 0, 3, 2, 3, 2]


def test_partial_coverage_compares_with_popularity_on_the_same_candidates():
    from dig.eval.baselines import Scorer
    from dig.eval.bench import evaluate

    class Perfect(Scorer):
        name, tasks = "perfect", ("drug",)

        def score(self, split):
            return np.array([[6, 5, 4, 3, 2, 1.0]])

    class Partial(Scorer):
        name, tasks = "partial", ("drug",)

        def score(self, split):
            return np.array([[6, 5, 4, 3, np.nan, np.nan]])   # candidates 4 and 5 not covered

    sp_ = Split(name="toy", task="drug", candidates=list("abcdef"), diseases=["D"], seeds={"D": np.array([0])},
                test={"D": {0, 1}}, exclude={"D": set()}, folds={"D": "f"},
                # popularity: a=0, b=0, c..f = 1 -> on all 6 candidates popularity ranks the positives last
                fold_train={"f": {"X": {2, 3, 4, 5}}})
    res, _ = evaluate(sp_, scorers=[Popularity(), Perfect(), Partial()])
    lb = {r["scorer"]: r for r in res["leaderboard"]}
    assert lb["popularity"]["median_auroc"] == 0.0
    assert lb["perfect"]["median_auroc"] == 1.0 and lb["perfect"]["mean_coverage"] == 1.0
    assert lb["partial"]["median_auroc"] == 1.0
    assert lb["partial"]["mean_coverage"] == pytest.approx(4 / 6)
    assert lb["partial"]["popularity_median_auroc_same"] == 0.0   # popularity re-scored on the 4 covered candidates
    assert lb["partial"]["delta_vs_popularity_mean"] == pytest.approx(1.0)
