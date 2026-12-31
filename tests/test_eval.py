"""Known-answer tests for the v3 evaluation harness (dig/eval): metrics, negatives, lineage hold-out, RWR,
Adamic-Adar, and label-based scorers on a synthetic Split. No project data needed."""
import math

import numpy as np
import polars as pl
import pytest
import scipy.sparse as sp

from dig.eval import metrics as M
from dig.eval import negatives as N
from dig.eval.baselines import EarlierTrial, Popularity, adamic_adar_matrix, rwr_matrix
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


# ---------------------------------------------------------------- roadmap R1
def test_l3_path_graph_analytic():
    from dig.eval.r1 import l3_matrix
    # path 0-1-2-3, degrees 1, 2, 2, 1; seed {3}. Length-3 walks ending at 3:
    # 0-1-2-3 -> 1/sqrt(k1 k2) = 1/2;  2-1-2-3 -> 1/2 and 2-3-2-3 -> 1/sqrt(k3 k2) = 1/sqrt(2);  none from 1 or 3
    A = sp.csr_matrix(np.array([[0, 1, 0, 0], [1, 0, 1, 0], [0, 1, 0, 1], [0, 0, 1, 0]], float))
    s = l3_matrix(A, np.array([[0.0], [0.0], [0.0], [1.0]]))[0]
    assert s == pytest.approx([0.5, 0.0, 0.5 + 1 / math.sqrt(2), 0.0])


def test_heat_two_nodes_analytic():
    from dig.eval.r1 import heat_matrix
    # L = [[1, -1], [-1, 1]]: eigenvalues 0 and 2, so exp(-tL) e0 = ((1 + e^-2t)/2, (1 - e^-2t)/2); heat is conserved
    A = sp.csr_matrix(np.array([[0, 1], [1, 0]], float))
    h = heat_matrix(A, np.array([[1.0], [0.0]]), t=0.7)[0]
    assert h == pytest.approx([(1 + math.exp(-1.4)) / 2, (1 - math.exp(-1.4)) / 2]) and h.sum() == pytest.approx(1)


def test_novelty_strata_popularity_is_chance_on_new_candidates():
    from dig.eval.r1 import novelty_strata
    # 12 candidates; 0-5 have a training label somewhere in the fold ("known"), 6-11 have none ("new").
    # Positives: 0 (known) and 6 (new). "oracle" ranks both first; "pop" is the training degree.
    train = {"other": set(range(6)), "other2": {0, 1}}
    spl = Split(name="toy", task="drug", candidates=list("abcdefghijkl"), diseases=["D"], seeds={"D": np.array([0])},
                test={"D": {0, 6}}, exclude={"D": set()}, folds={"D": "f"}, fold_train={"f": train})
    pop = np.zeros(12)
    for v in train.values():
        pop[list(v)] += 1
    oracle = np.zeros(12)
    oracle[[0, 6]] = 1.0
    r = novelty_strata(spl, {"pop": pop[None, :], "oracle": oracle[None, :]})
    assert r["pop"]["new"]["median_auroc"] == pytest.approx(0.5) and r["pop"]["above_chance_on_new"] is False
    assert r["oracle"]["new"] == {"diseases": 1, "median_auroc": 1.0, "ci": [1.0, 1.0]}
    # one disease is too few to call it: the verdict needs MIN_AHEAD diseases
    assert r["oracle"]["above_chance_on_new"] is False and r["oracle"]["too_few_diseases_on_new"] is True
    many = [f"D{i}" for i in range(10)]
    spl10 = Split(name="toy", task="drug", candidates=list("abcdefghijkl"), diseases=many, seeds={d: np.array([0]) for d in many},
                  test={d: {0, 6} for d in many}, exclude={d: set() for d in many}, folds={d: "f" for d in many}, fold_train={"f": train})
    r10 = novelty_strata(spl10, {"pop": np.tile(pop, (10, 1)), "oracle": np.tile(oracle, (10, 1))})
    assert r10["oracle"]["new"]["diseases"] == 10 and r10["oracle"]["above_chance_on_new"] is True
    assert r10["oracle"]["too_few_diseases_on_new"] is False and r10["pop"]["above_chance_on_new"] is False
    assert r["pop"]["known"]["median_auroc"] == pytest.approx(0.9)      # candidate 0 ties with 1 above four others
    # a stratum without both a positive and a negative is skipped, not scored
    spl.test = {"D": {0}}
    assert novelty_strata(spl, {"oracle": oracle[None, :]})["oracle"]["new"] == {"diseases": 0}


def _sig(x):
    return 1 / (1 + math.exp(-x))


def test_similarity_adjusted_known_answer_two_clusters():
    from dig.eval.r1 import similarity_adjusted
    # 2 diseases x 3 drugs. Proximal pairs (z <= -1.65): (d0, c0) and (d1, c2): two clusters of two nodes; c1 in none.
    p = np.array([[1.0, 2.0, 4.0], [4.0, 2.0, 1.0]])
    z = np.array([[-3.0, -1.0, 0.0], [0.0, -1.64, -1.65]])
    S, info = similarity_adjusted(p, z)
    # similarity = (4 - p) / 4 = .75, .5, 0. Per cluster W_in = .75, W_out = 0, P = 2 / 4: QC = .75 / 1.25 = .6
    # adjusted (d0, c0) = 1.6 * .75 = 1.2; the others keep their similarity; midpoint = 1.2 / 2 = .6; c = 10
    want = np.array([[_sig(6), _sig(-1), _sig(-6)], [_sig(-6), _sig(-1), _sig(6)]])
    assert S == pytest.approx(want)
    assert info["network_pairs"] == 2 and info["clusters"] == 2 and info["pairs_adjusted"] == 2
    assert info["qc_min"] == pytest.approx(0.6) and info["qc_max"] == pytest.approx(0.6)


def test_similarity_adjusted_raises_a_non_proximal_pair_inside_a_cluster_and_only_that():
    from dig.eval.r1 import similarity_adjusted
    # Two separate blocks of 2 diseases x 2 drugs. In each, three pairs are proximal (p = 1) and the fourth
    # (d1, c1) and (d3, c3) is not an edge (p = 1.5, z = 0) but lies inside the block's cluster. Across blocks p = 2.
    p = np.full((4, 4), 2.0)
    z = np.zeros((4, 4))
    for o in (0, 2):
        p[o:o + 2, o:o + 2] = [[1.0, 1.0], [1.0, 1.5]]
        z[o:o + 2, o:o + 2] = [[-2.0, -2.0], [-2.0, 0.0]]
    S, info = similarity_adjusted(p, z)
    # similarity: .5 on the edges, .25 on the inside non-edge, 0 across. Per cluster W_in = 1.5, W_out = 0, P = 4 / 8:
    # QC = .75. adjusted: .875 on the edges, .4375 inside (raised from .25), 0 across (unchanged). midpoint .4375
    assert info["network_pairs"] == 6 and info["clusters"] == 2 and info["pairs_adjusted"] == 8
    block = np.array([[_sig(4.375), _sig(4.375)], [_sig(4.375), _sig(0.0)]])
    want = np.full((4, 4), _sig(-4.375))
    want[0:2, 0:2] = want[2:4, 2:4] = block
    assert S == pytest.approx(want)


def test_similarity_adjusted_without_proximal_pairs_is_the_plain_similarity_and_missing_scores_zero():
    from dig.eval.r1 import similarity_adjusted
    p = np.array([[1.0, 3.0, np.inf, 4.0]])
    S, info = similarity_adjusted(p, np.zeros((1, 4)))
    # similarity .75, .25, -, 0; midpoint .375
    assert S[0] == pytest.approx([_sig(3.75), _sig(-1.25), 0.0, _sig(-3.75)]) and info["network_pairs"] == 0
    assert np.all(np.diff(S[0][[3, 1, 0]]) > 0)                         # closer is always higher
    S, info = similarity_adjusted(np.full((2, 2), np.inf), np.zeros((2, 2)))
    assert not S.any() and "note" in info
    # ranking within a disease is unchanged by the sigmoid: same order as -p when nothing is adjusted
    rng = np.random.default_rng(0)
    p = rng.integers(1, 6, size=(3, 8)).astype(float)
    S, _ = similarity_adjusted(p, np.zeros((3, 8)))
    for i in range(3):
        assert np.array_equal(np.argsort(-S[i], kind="stable"), np.argsort(p[i], kind="stable"))


def test_studied_strata_declares_ahead_only_on_enough_diseases_and_flags_a_missing_reference():
    from dig.eval.r1 import MIN_AHEAD, studied_strata
    spl, pop = _studied_toy()
    n = MIN_AHEAD
    ds = [f"D{i}" for i in range(n)]
    spl.diseases, spl.seeds = ds, {d: np.array([0]) for d in ds}
    spl.test, spl.exclude, spl.folds = {d: {0, 5} for d in ds}, {d: set() for d in ds}, {d: "f" for d in ds}
    oracle = np.zeros(20)
    oracle[[0, 5]] = 1.0
    P, O = np.tile(pop, (n, 1)), np.tile(oracle, (n, 1))
    r = studied_strata(spl, {"popularity": P, "oracle": O})
    assert r["reference_run"] is True and r["min_diseases_ahead"] == n
    assert r["scorers"]["oracle"]["few"]["vs_reference"] == {"diseases": n, "median_diff": 0.5, "ci": [0.5, 0.5], "ahead": True,
                                                             "too_few_diseases": False}
    r = studied_strata(spl, {"oracle": O})
    assert r["reference_run"] is False and "vs_reference" not in r["scorers"]["oracle"]["few"]


def test_similarity_adjusted_network_without_weight_does_not_crash():
    from dig.eval.r1 import similarity_adjusted
    # the only proximal pair sits at the largest distance: its similarity, the edge weight, is 0
    S, info = similarity_adjusted(np.array([[4.0, 2.0], [2.0, 1.0]]), np.array([[-3.0, 0.0], [0.0, 0.0]]))
    assert info["network_pairs"] == 1 and info["clusters"] == 0 and "zero total weight" in info["note"]
    assert S == pytest.approx(np.array([[_sig(-3.75), _sig(1.25)], [_sig(1.25), _sig(3.75)]]))     # plain similarity, midpoint .375
    # a z stored as float32 at the threshold still counts as proximal
    _, info = similarity_adjusted(np.array([[1.0, 2.0]]), np.array([[np.float32(-1.65), 0.0]], dtype=np.float32))
    assert info["network_pairs"] == 1


def test_similarity_adjusted_scorer_un_negates_the_cached_proximity_scores(monkeypatch):
    from dig.eval import registry
    from dig.eval.methods import SimilarityAdjustedProximity
    from dig.eval.r1 import similarity_adjusted
    p = np.array([[1.0, 2.0, 4.0], [4.0, 2.0, 1.0]])
    z = np.array([[-3.0, -1.0, 0.0], [0.0, -1.0, -3.0]])
    stored = {"proximity_closest": -p, "proximity_z": -z}               # the harness stores "higher is better"
    monkeypatch.setattr(registry, "cached_score", lambda scorer, split: stored[scorer.name].astype(np.float32))
    spl = Split(name="toy", task="drug", candidates=list("abc"), diseases=["D0", "D1"], seeds={}, test={}, exclude={},
                folds={}, fold_train={})
    sc = SimilarityAdjustedProximity()
    S = sc.score(spl)
    assert S == pytest.approx(similarity_adjusted(p, z)[0], abs=1e-6)
    assert S[0].argmax() == 0 and S[1].argmax() == 2                    # the closest, significant drug ranks first
    assert sc.meta["toy"]["network_pairs"] == 2                         # the two pairs at z = -3, not the ones at z = 0


def test_similarity_adjusted_report_section_is_generated_from_the_numbers():
    from dig.eval.report import similarity_adjusted as section
    m = {"pairs": 12000, "network_pairs": 800, "clusters": 9, "pairs_adjusted": 2400, "largest_cluster": 310,
         "qc_min": 0.41, "qc_max": 0.93, "z_max": -1.65, "c": 10.0}
    md = section({"similarity_adjusted": m})
    assert "Of 12,000 scored" in md and "800 are proximal (z <= -1.65) and form 9 clusters" in md
    assert "0.41 to 0.93" in md and "2,400 pairs" in md and "not a reproduction" in md
    assert "ranks exactly like closest proximity" in section({"similarity_adjusted": {"pairs": 5, "network_pairs": 0, "z_max": -1.65}})


def _studied_toy():
    # 20 drugs. Training labels: 0-4 have one each ("few"), 5-9 have three each ("many"), 10-19 none.
    train = {f"o{j}": set(range(10)) if j == 0 else set(range(5, 10)) for j in range(3)}
    spl = Split(name="toy", task="drug", candidates=[f"c{i}" for i in range(20)], diseases=["D"], seeds={"D": np.array([0])},
                test={"D": {0, 5}}, exclude={"D": set()}, folds={"D": "f"}, fold_train={"f": train})
    pop = np.array([1.0] * 5 + [3.0] * 5 + [0.0] * 10)
    return spl, pop


def test_studied_groups_cut_at_the_median_with_ties_to_few():
    from dig.eval.r1 import studied_groups
    lab, cut = studied_groups(np.array([0, 1, 1, 2, 5, 9, 0]))
    assert cut == 2.0 and lab.tolist() == ["", "few", "few", "few", "many", "many", ""]
    lab, cut = studied_groups(np.array([3, 3, 0]))                      # all the same: nobody is "many"
    assert cut == 3.0 and lab.tolist() == ["few", "few", ""]
    assert studied_groups(np.zeros(4))[1] is None


def test_studied_strata_known_answer():
    from dig.eval.r1 import studied_strata
    spl, pop = _studied_toy()
    oracle = np.zeros(20)
    oracle[[0, 5]] = 1.0
    worst = -oracle
    r = studied_strata(spl, {"popularity": pop[None, :], "oracle": oracle[None, :], "worst": worst[None, :]})
    assert r["cut_by_fold"] == {"f": 2.0} and r["candidates_by_fold"] == {"f": {"few": 5, "many": 5}} and r["frozen_at_split"] is True
    sc = r["scorers"]
    # inside a group every candidate has the same popularity, so popularity is at chance there
    assert sc["popularity"]["few"]["median_auroc"] == pytest.approx(0.5) and "vs_reference" not in sc["popularity"]["few"]
    for g in ("few", "many"):
        assert sc["oracle"][g]["median_auroc"] == 1.0 and sc["worst"][g]["median_auroc"] == 0.0
        # one disease: the difference is reported, but nothing is declared "ahead" on fewer than MIN_AHEAD diseases
        assert sc["oracle"][g]["vs_reference"] == {"diseases": 1, "median_diff": 0.5, "ci": [0.5, 0.5], "ahead": False,
                                                   "too_few_diseases": True}
        assert sc["worst"][g]["vs_reference"]["median_diff"] == -0.5 and sc["worst"][g]["vs_reference"]["ahead"] is False


def test_studied_strata_skips_a_group_without_a_positive_and_respects_exclusions():
    from dig.eval.r1 import studied_strata
    spl, pop = _studied_toy()
    spl.test = {"D": {0}}                                               # no positive among the well-studied
    r = studied_strata(spl, {"popularity": pop[None, :]})["scorers"]["popularity"]
    assert r["many"] == {"diseases": 0} and r["few"]["diseases"] == 1
    spl.exclude = {"D": {1, 2}}                                         # 3 ranked candidates left in "few": below MIN_STRATUM
    assert studied_strata(spl, {"popularity": pop[None, :]})["scorers"]["popularity"]["few"] == {"diseases": 0}


def test_level_strata_groups_by_level_and_counts_candidates_without_one():
    from dig.eval.r1 import level_strata
    spl, pop = _studied_toy()
    levels = {f"c{i}": "Tdark" for i in range(6)} | {f"c{i}": "Tclin" for i in range(6, 12)} | {"c12": "nonsense"}
    spl.test = {"D": {0, 6}}
    s = np.zeros(20)
    s[0] = 1.0                                                          # right among Tdark, blind among Tclin
    r = level_strata(spl, {"popularity": pop[None, :], "m": s[None, :]}, levels)
    assert r["candidates"] == {"Tdark": 6, "Tbio": 0, "Tchem": 0, "Tclin": 6} and r["candidates_without_level"] == 8
    assert r["leaky_on_time_split"] is True
    assert r["scorers"]["m"]["Tdark"]["median_auroc"] == 1.0 and r["scorers"]["m"]["Tclin"]["median_auroc"] == pytest.approx(0.5)
    assert r["scorers"]["m"]["Tbio"] == {"diseases": 0}
    # popularity among Tdark: candidate 0 (1 label) against 1-4 (1 label, tie) and 5 (3 labels, above) -> (0.5*4 + 0)/5
    assert r["scorers"]["popularity"]["Tdark"]["median_auroc"] == pytest.approx(0.4)
    assert r["scorers"]["m"]["Tdark"]["vs_reference"]["median_diff"] == pytest.approx(0.6)


def test_studied_report_section_is_generated_from_the_numbers():
    from dig.eval.report import studied
    cell = {"diseases": 7, "median_auroc": 0.61, "ci": [0.55, 0.7]}
    s = {"task": "gene",
         "studied": {"measure": "training labels", "rule": "median cut", "reference": "popularity", "min_stratum": 5,
                     "scorers": {"popularity": {"few": cell, "many": {"diseases": 0}},
                                 "m": {"few": cell | {"vs_reference": {"diseases": 6, "median_diff": 0.04, "ci": [0.01, 0.08], "ahead": True}},
                                       "many": cell | {"vs_reference": {"diseases": 7, "median_diff": -0.02, "ci": [-0.05, 0.01], "ahead": False}}}}},
         "development_level": {"status": "not run", "reason": "table missing"}}
    md = studied(s)
    assert "among the little-studied (few), on at least 1 diseases: m." in md
    assert "| m | few | 7 | 0.610 0.550–0.700 | +0.040 [+0.010, +0.080] over 6 | yes |" in md
    assert "| m | many | 7 | 0.610 0.550–0.700 | -0.020 [-0.050, +0.010] over 7 | no |" in md
    assert "| popularity | many | 0 | – | – | – |" in md and "not run (table missing)" in md
    s["studied"]["scorers"]["m"]["few"]["vs_reference"]["ahead"] = False
    assert "diseases: none." in studied(s)
    s["studied"]["scorers"]["m"]["few"]["vs_reference"] |= {"too_few_diseases": True}
    assert "over 6 | too few diseases |" in studied(s)
    assert "popularity was not among the scorers of this run" in studied({**s, "studied": s["studied"] | {"reference_run": False}})
    s["development_level"] = {"reference": "popularity", "leaky_on_time_split": True, "candidates_without_level": 3,
                              "candidates": {"Tdark": 10, "Tclin": 1200}, "scorers": {"m": {"Tdark": cell, "Tclin": {"diseases": 0}}}}
    md = studied(s)
    assert "Tdark: 10, Tclin: 1,200; 3 candidates have no level" in md and "not as a prospective test" in md
    assert "| m | Tdark | 7 | 0.610 0.550–0.700 | – | – |" in md


def test_connected_share_known_answer():
    from dig.eval.r1 import connected_share
    # path 0-1-2 and a separate edge 3-4, node 5 isolated
    A = sp.csr_matrix((np.ones(6), ([0, 1, 1, 2, 3, 4], [1, 0, 2, 1, 4, 3])), shape=(6, 6))
    r = connected_share(A, [np.array([0, 1, 2]), np.array([0, 2]), np.array([0, 1, 3, 5]), np.array([5])])
    # {0,1,2} connected; {0,2} not adjacent (LCC 1 of 2 = half); {0,1,3,5} LCC 2 of 4 = half; {5} too small
    assert r == {"sets": 3, "mostly_connected": 3, "fully_connected": 1,
                 "share_mostly_connected": 1.0, "share_fully_connected": pytest.approx(1 / 3)}


def test_novelty_report_section_is_generated_from_the_numbers():
    from dig.eval.report import novelty
    s = {"task": "drug", "novelty": {"m": {"new": {"diseases": 4, "median_auroc": 0.61, "ci": [0.55, 0.7]},
                                           "known": {"diseases": 0}, "above_chance_on_new": True}},
         "connectivity": {"sets": 10, "mostly_connected": 7, "fully_connected": 2,
                          "share_mostly_connected": 0.7, "share_fully_connected": 0.2}}
    md = novelty(s)
    assert "| m | 4 | 0.610" in md and "| yes | 0 | – |" in md and "7 (70%)" in md and "2 (20%)" in md
    s["novelty"]["m"] |= {"above_chance_on_new": False, "too_few_diseases_on_new": True}
    assert "| too few diseases | 0 | – |" in novelty(s)


def test_multiplex_rwr_two_identical_layers_analytic():
    from dig.eval.r1 import multiplex_rwr
    # two nodes joined by an edge, in two identical layers, seed = node 0. By symmetry each layer holds half of the
    # mass; per layer b = (1-r)[(1-d) a + d b] and a + b = 1  =>  b = (1-r)(1-d) / (1 + (1-r)(1-2d))
    A = sp.csr_matrix(np.array([[0, 1], [1, 0]], float))
    r, d = 0.5, 0.3
    P = multiplex_rwr([A, A], np.array([[1.0], [0.0]]), restart=r, delta=d, iters=300)[0]
    b = (1 - r) * (1 - d) / (1 + (1 - r) * (1 - 2 * d))
    assert P == pytest.approx([(1 - b) / 2, b / 2]) and P.sum() == pytest.approx(0.5)   # mean over layers of half each
    # one layer = plain random walk with restart
    from dig.eval.baselines import rwr_matrix
    X = np.array([[1.0], [0.0]])
    assert multiplex_rwr([A], X, iters=200) == pytest.approx(rwr_matrix(A, X, iters=200))


def test_multiplex_rwr_reaches_a_gene_linked_only_in_the_second_layer():
    from dig.eval.r1 import multiplex_rwr
    # layer 1: edge 0-1 (node 2 isolated); layer 2: edge 1-2 (node 0 isolated). Seed 0 reaches 2 only by a layer jump.
    A1 = sp.csr_matrix(np.array([[0, 1, 0], [1, 0, 0], [0, 0, 0]], float))
    A2 = sp.csr_matrix(np.array([[0, 0, 0], [0, 0, 1], [0, 1, 0]], float))
    X = np.array([[1.0], [0.0], [0.0]])
    P = multiplex_rwr([A1, A2], X, iters=300)[0]
    assert P[2] > 0 and P[0] > P[1] > P[2] and P.sum() == pytest.approx(0.5)
    assert multiplex_rwr([A1, A2], X, delta=0.0, iters=300)[0][2] == pytest.approx(0.0)   # no jumps: unreachable


def test_dwpc_known_answer():
    from dig.eval.r1 import dwpc
    # drug x gene: drug0 -> g0, g1; drug1 -> g1.   gene x disease: g0 -> D0; g1 -> D0
    T = sp.csr_matrix(np.array([[1, 1], [0, 1]], float))
    G = sp.csr_matrix(np.array([[1], [1]], float))
    w = 0.4
    # step degrees: T rows (2, 1), T cols (1, 2); G rows (1, 1), G col (2)
    p00 = (2 * 1) ** -w * (1 * 2) ** -w + (2 * 2) ** -w * (1 * 2) ** -w        # drug0 via g0 and via g1
    p10 = (1 * 2) ** -w * (1 * 2) ** -w                                        # drug1 via g1
    assert dwpc([T, G], w).ravel() == pytest.approx([p00, p10])
    assert dwpc([T, G], 0.0).ravel() == pytest.approx([2.0, 1.0])              # no damping = plain path count


def test_gene_classifier_prefers_the_seed_clique():
    from dig.eval.r1 import MIN_POS, classifier_scores
    # two cliques of 8 genes joined by one edge. Disease A's training genes are 5 genes of clique 1; disease B's
    # are 5 genes of clique 2 (they are A's negatives). The 3 unlabelled genes of clique 1 must outrank clique 2's.
    n = 16
    M_ = np.zeros((n, n))
    M_[:8, :8] = 1
    M_[8:, 8:] = 1
    np.fill_diagonal(M_, 0)
    M_[7, 8] = M_[8, 7] = 1
    S = classifier_scores(sp.csr_matrix(M_), [np.arange(5), np.arange(8, 13), np.arange(MIN_POS - 1)])
    assert S[0, 5:7].min() > S[0, 13:].max() and S[1, 13:].min() > S[1, 5:7].max()
    assert np.isnan(S[2]).all()                                                # too few training genes: not scored


# ---------------------------------------------------------------- roadmap R2
def test_evidence_matrix_takes_the_maximum_and_ignores_unknown_genes():
    from dig.eval.r2 import evidence_matrix
    pairs = pl.DataFrame({"mondo": ["D1", "D1", "D1", "D2", "D9"], "gene": ["g0", "g0", "gX", "g2", "g1"],
                          "score": [0.2, 0.7, 0.9, 0.4, 1.0]})
    E = evidence_matrix(pairs, ["D1", "D2", "D3"], {"g0": 0, "g1": 1, "g2": 2})
    assert np.allclose(E, [[0.7, 0, 0], [0, 0, 0.4], [0, 0, 0]])      # gX is not a candidate; D3 has nothing


def test_relatives_evidence_excludes_the_disease_itself():
    from dig.eval.r2 import evidence_matrix, lineage
    # MONDO: child -> parent -> root; "other" is unrelated
    anc = {"child": {"parent", "root"}, "parent": {"root"}, "other": {"root"}}
    rel = lineage(["parent", "child"], anc)
    assert rel == {"parent": {"root", "child"}, "child": {"parent", "root"}}
    pairs = pl.DataFrame({"mondo": ["parent", "child", "other", "root"], "gene": ["g0", "g1", "g2", "g0"],
                          "score": [0.9, 0.6, 1.0, 0.3]})
    E = evidence_matrix(pairs, ["parent", "child"], {"g0": 0, "g1": 1, "g2": 2}, rel)
    # parent: its own g0 (0.9) is not used, root's g0 (0.3) and child's g1 (0.6) are; "other" is a sibling, not lineage
    assert np.allclose(E, [[0.3, 0.6, 0.0], [0.9, 0.0, 0.0]])


def test_load_2021_refuses_an_unknown_datasource(tmp_path, monkeypatch):
    from dig.eval import r2
    f = tmp_path / "part.parquet"
    pl.DataFrame({"diseaseId": ["MONDO_0000001", "MONDO_0000001"], "targetId": ["ENSG1", "ENSG1"],
                  "datasourceId": ["europepmc", "chembl"], "score": [0.4, 0.9]}).write_parquet(f)
    monkeypatch.setattr(r2, "FILE_2109", f)
    monkeypatch.setattr("dig.eval.splits.to_mondo", dict)                        # the identifier map needs data/; MONDO ids pass through
    df, found = r2.load_2021({"europepmc"})
    assert found == ["europepmc"] and df.rows() == [("MONDO:0000001", "ENSG1", 0.4)]
    df, found = r2.load_2021(None, exclude={"chembl"})                           # "every other source" drops the drug labels
    assert found == ["europepmc"] and df["score"].to_list() == [0.4]
    with pytest.raises(ValueError, match="check the identifiers"):
        r2.load_2021({"no_such_source"})


def test_evidence_2021_report_section_lists_what_was_read():
    from dig.eval.report import evidence_2021
    md = evidence_2021({"evidence_2021": {"ot2021_literature": {"datasources": ["europepmc"], "pairs": 1234,
                                                                "diseases_with_evidence": 7}}})
    assert "| ot2021_literature | europepmc | 1,234 | 7 |" in md


# ---------------------------------------------------------------- v4 embedding benchmark metrics
def test_v4_neighbour_purity_and_retrieval_known_values():
    from dig.eval import embedding_benchmarks as E
    nbr = np.array([[1, 2], [0, 2], [3, 0], [2, -1]])
    pur = E.neighbour_purity(nbr, ["a", "a", "b", None], k=2)
    assert pur[:3].tolist() == [0.5, 0.5, 0.0] and np.isnan(pur[3])          # the unlabelled neighbour never counts as same
    r = E.retrieval(np.array([[5, 1, 2, 9]]), [{1, 2, 7}], k=2)
    assert r["precision"][0] == 0.5 and r["recall"][0] == pytest.approx(1 / 3) and r["mrr"][0] == 0.5
    assert r["ndcg"][0] == pytest.approx((1 / np.log2(3)) / (1 + 1 / np.log2(3)))
    assert r["ap"][0] == pytest.approx((1 / 2 + 2 / 3) / 3)
    assert np.isnan(E.retrieval(np.array([[1]]), [set()])["mrr"][0])
    rn = E.random_neighbours(50, 5)
    assert (rn != np.arange(50)[:, None]).all() and rn.max() < 50


def test_v4_auroc_pairs_and_paired_bootstrap():
    from dig.eval import embedding_benchmarks as E
    assert E.auroc(np.array([0.9, 0.8]), np.array([0.1, 0.2])) == 1.0
    assert E.auroc(np.array([0.5, 0.5]), np.array([0.5, 0.5])) == 0.5
    pos, neg = E.sharing_pairs({"g1": [0, 1, 2], "g2": [3, 4], "big": list(range(60, 130))}, 200, max_group=50)
    assert {tuple(p) for p in pos} == {(0, 1), (0, 2), (1, 2), (3, 4)} and len(neg) == 4
    assert not any(tuple(p) in {(0, 1), (0, 2), (1, 2), (3, 4)} or (p[0] >= 60 and p[1] >= 60) for p in neg)
    a, b = np.r_[np.ones(200), np.zeros(50)], np.zeros(250)
    assert E.paired_bootstrap(a, b)["verdict"] == "better" and E.paired_bootstrap(b, a)["verdict"] == "worse"
    assert E.paired_bootstrap(a, a)["verdict"] == "no difference shown"
    ci = E.bootstrap_ci(a)
    assert ci["mean"] == 0.8 and ci["lo"] < 0.8 < ci["hi"] and E.bootstrap_ci(np.array([np.nan]))["n"] == 0
