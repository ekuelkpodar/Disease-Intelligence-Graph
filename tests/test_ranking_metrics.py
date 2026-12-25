"""Known-answer tests for the tie-aware top-of-list metrics (dig/eval/metrics.py), their use in the benchmark
summary (dig/eval/bench.py) and the generated report section (dig/eval/report.py). No project data needed."""
import itertools
import math

import numpy as np
import pytest

from dig.eval import metrics as M

NAN_KEYS = ("recall_at_5", "ndcg_at_5", "mrr_first")


def brute(s, y, k):
    """Plain precision, recall, NDCG and reciprocal rank of the first positive, averaged over every ordering of
    the candidates that respects the scores (ties broken by each permutation in turn; non-finite scores last)."""
    s = np.where(np.isfinite(s), s, -np.inf)
    n, n_pos = len(s), int(np.sum(y))
    disc = 1 / np.log2(np.arange(1, n + 1) + 1)
    acc = np.zeros(4)
    count = 0
    for perm in itertools.permutations(range(n)):
        order = sorted(range(n), key=lambda i: (-s[i], perm[i]))
        yy = np.asarray(y, bool)[order]
        top = yy[:k]
        acc += [top.sum() / k, top.sum() / n_pos, (top * disc[:len(top)]).sum() / disc[:min(n_pos, k, n)].sum(),
                1 / (1 + int(np.argmax(yy)))]
        count += 1
    return acc / count


def test_four_tied_two_positives_at_two_is_one_half_in_any_order():
    s = np.ones(4)
    for y in itertools.permutations([True, True, False, False]):
        y = np.array(y)
        assert M.recall_at_k(s, y, 2) == pytest.approx(0.5)
        assert M.precision_at_k(s, y, 2) == pytest.approx(0.5)


def test_legacy_hits_at_k_depends_on_input_order_on_ties():
    s = np.ones(4)
    assert M.hits_at_k(s, np.array([True, True, False, False]), 2) == 1.0
    assert M.hits_at_k(s, np.array([False, False, True, True]), 2) == 0.0      # same scores and labels, reordered
    assert M.recall_at_k(s, np.array([True, True, False, False]), 2) == M.recall_at_k(s, np.array([False, False, True, True]), 2)


def test_known_answers_without_ties_equal_the_plain_definitions():
    s = np.array([0.9, 0.8, 0.7, 0.6, 0.5])
    y = np.array([0, 1, 0, 0, 1], bool)
    assert M.precision_at_k(s, y, 2) == 0.5 and M.recall_at_k(s, y, 2) == 0.5
    assert M.precision_at_k(s, y, 5) == pytest.approx(0.4) and M.recall_at_k(s, y, 5) == 1.0
    assert M.recall_at_k(s, y, 2) == M.hits_at_k(s, y, 2)                      # no ties: legacy and tie-aware agree
    # DCG@3 = 1/log2(3) (positive at rank 2); ideal = 1 + 1/log2(3)
    assert M.ndcg_at_k(s, y, 3) == pytest.approx((1 / math.log2(3)) / (1 + 1 / math.log2(3)))
    # DCG@5 adds the positive at rank 5
    assert M.ndcg_at_k(s, y, 5) == pytest.approx((1 / math.log2(3) + 1 / math.log2(6)) / (1 + 1 / math.log2(3)))
    assert M.mrr_first(s, y) == 0.5
    assert M.ndcg_at_k(np.array([3, 2, 1.0]), np.array([1, 1, 0], bool), 2) == pytest.approx(1.0)
    rng = np.random.default_rng(3)
    for _ in range(20):                                                         # random untied cases against a plain sort
        s = rng.permutation(30).astype(float)
        y = rng.random(30) < 0.2
        y[0] = True
        top = y[np.argsort(-s)]
        for k in (1, 5, 10, 30):
            assert M.precision_at_k(s, y, k) == pytest.approx(top[:k].sum() / k)
            assert M.recall_at_k(s, y, k) == pytest.approx(top[:k].sum() / y.sum())
        assert M.mrr_first(s, y) == pytest.approx(1 / (1 + np.argmax(top)))


def test_tied_block_across_the_cut_known_answers():
    # ranks: 1 = a (negative); a block of three (one positive) on ranks 2-4; then a positive on rank 5
    s = np.array([9, 5, 5, 5, 1.0])
    y = np.array([0, 1, 0, 0, 1], bool)
    assert M.precision_at_k(s, y, 2) == pytest.approx((1 * 1 / 3) / 2)        # one of the block's three slots is in the top 2
    assert M.recall_at_k(s, y, 3) == pytest.approx((1 * 2 / 3) / 2)
    # the block's positive gets the mean discount of ranks 2 and 3 over the block of three (rank 4 is cut at K = 3)
    dcg = (1 / math.log2(3) + 1 / math.log2(4)) / 3
    assert M.ndcg_at_k(s, y, 3) == pytest.approx(dcg / (1 + 1 / math.log2(3)))
    assert M.mrr_first(s, y) == pytest.approx((1 / 2 + 1 / 3 + 1 / 4) / 3)    # equally likely on ranks 2, 3, 4
    # two positives in a block of three starting at rank 1: first positive on rank 1 w.p. 2/3, on rank 2 w.p. 1/3
    assert M.mrr_first(np.array([1, 1, 1.0]), np.array([1, 1, 0], bool)) == pytest.approx(2 / 3 + 1 / 6)


@pytest.mark.parametrize("s, y", [
    ([1, 1, 1, 1], [1, 1, 0, 0]),
    ([3, 2, 2, 2, 1, 1], [0, 1, 0, 1, 1, 0]),
    ([5, 5, 4, 4, 4, 3, 3], [0, 1, 1, 0, 0, 0, 1]),
    ([2, 2, 2, 1, 1, 1, 1], [0, 0, 0, 1, 1, 0, 0]),
    ([7, np.nan, 7, np.nan, 3, 3], [0, 1, 1, 0, 0, 1]),
    ([0, 0, 0, 0, 0, 0], [1, 0, 0, 1, 0, 1]),
])
def test_agrees_with_exhaustive_enumeration_of_tie_orders(s, y):
    s, y = np.array(s, float), np.array(y, bool)
    for k in (1, 2, 3, 5, 10):
        p, r, n, rr = brute(s, y, k)
        assert M.precision_at_k(s, y, k) == pytest.approx(p)
        assert M.recall_at_k(s, y, k) == pytest.approx(r)
        assert M.ndcg_at_k(s, y, k) == pytest.approx(n)
        assert M.mrr_first(s, y) == pytest.approx(rr)


def test_permutation_invariance():
    rng = np.random.default_rng(11)
    s = rng.integers(0, 5, 40).astype(float)        # heavy ties
    s[[3, 17]] = np.nan
    y = rng.random(40) < 0.25
    ref = M.ranking_summary(s, y)
    legacy = set()
    for _ in range(200):
        p = rng.permutation(40)
        got = M.ranking_summary(s[p], y[p])
        assert got.keys() == ref.keys()
        for key, v in ref.items():
            assert got[key] == (pytest.approx(v, abs=1e-12) if isinstance(v, float) else v), key
        legacy.add(round(M.hits_at_k(np.nan_to_num(s[p], nan=-1.0), y[p], 10), 6))
    assert len(legacy) > 1                           # the legacy metric moves with the input order; that is why it is labelled


def test_k_above_the_pool_is_clamped_in_the_numerator_only():
    s = np.array([3, 2, 1.0])
    y = np.array([1, 0, 1], bool)
    r = M.ranking_summary(s, y, ks=(2, 10))
    assert r["k_effective_2"] == 2 and r["k_effective_10"] == 3
    assert r["precision_at_10"] == pytest.approx(2 / 10)      # both positives are in the pool; still divided by 10
    assert r["recall_at_10"] == 1.0
    assert r["ndcg_at_10"] == pytest.approx((1 + 1 / math.log2(4)) / (1 + 1 / math.log2(3)))
    assert r["undefined_reason"] is None


def test_no_positives_is_undefined_not_zero():
    s = np.array([3, 2, 1.0])
    y = np.zeros(3, bool)
    assert math.isnan(M.recall_at_k(s, y, 2)) and math.isnan(M.ndcg_at_k(s, y, 2)) and math.isnan(M.mrr_first(s, y))
    assert M.precision_at_k(s, y, 2) == 0.0
    r = M.ranking_summary(s, y)
    assert r["undefined_reason"] == "no positives" and r["n_positives"] == 0 and r["n_candidates"] == 3
    assert all(math.isnan(r[k]) for k in NAN_KEYS)


def test_no_candidates():
    r = M.ranking_summary(np.array([]), np.array([], bool))
    assert r["undefined_reason"] == "no candidates" and r["n_candidates"] == 0 and r["k_effective_5"] == 0
    assert math.isnan(r["precision_at_5"]) and all(math.isnan(r[k]) for k in NAN_KEYS)


def test_all_positives():
    s = np.array([4, 3, 3, 1.0])
    y = np.ones(4, bool)
    r = M.ranking_summary(s, y, ks=(2, 10))
    assert r["precision_at_2"] == 1.0 and r["recall_at_2"] == 0.5 and r["ndcg_at_2"] == pytest.approx(1.0)
    assert r["precision_at_10"] == pytest.approx(0.4) and r["recall_at_10"] == 1.0 and r["ndcg_at_10"] == pytest.approx(1.0)
    assert r["mrr_first"] == 1.0 and r["undefined_reason"] is None


def test_constant_scores_give_prevalence():
    y = np.zeros(50, bool)
    y[[4, 9, 30, 31, 49]] = True
    s = np.full(50, 0.3)
    for k in (1, 5, 10, 25, 50):
        assert M.precision_at_k(s, y, k) == pytest.approx(5 / 50)
        assert M.recall_at_k(s, y, k) == pytest.approx(k / 50)
    # first of 5 positives among 50 in random order: E[1/J], P(J = j) = C(50 - j, 4) / C(50, 5)
    want = sum(math.comb(50 - j, 4) / math.comb(50, 5) / j for j in range(1, 47))
    assert M.mrr_first(s, y) == pytest.approx(want)


def test_missing_predictions_rank_last_as_one_block_and_are_counted():
    s = np.array([2.0, np.nan, 1.0, np.inf, -np.inf, np.nan])
    y = np.array([0, 1, 0, 1, 0, 0], bool)
    r = M.ranking_summary(s, y, ks=(2, 4))
    assert r["missing_predictions"] == 4 and r["n_candidates"] == 6 and r["n_positives"] == 2
    assert r["precision_at_2"] == 0.0 and r["recall_at_2"] == 0.0         # both finite scores are negatives
    assert r["recall_at_4"] == pytest.approx((2 * 2 / 4) / 2)             # two of the four missing fill ranks 3-4
    # +inf is a missing prediction, not the best score: the first positive is in the last block (ranks 3 to 6)
    assert r["mrr_first"] == pytest.approx(brute(s, y, 2)[3]) and r["mrr_first"] < 1 / 3 + 1e-12
    assert M.ranking_summary(np.full(3, np.nan), np.array([1, 0, 0], bool), ks=(1,))["precision_at_1"] == pytest.approx(1 / 3)


def test_input_validation():
    s, y = np.array([1.0, 2.0, 3.0]), np.array([1, 0, 0], bool)
    with pytest.raises(ValueError, match="shape"):
        M.precision_at_k(s, y[:2], 1)
    with pytest.raises(ValueError, match="boolean"):
        M.recall_at_k(s, np.array([2, 0, 1]), 1)
    with pytest.raises(ValueError, match="boolean"):
        M.ndcg_at_k(s, np.array([0.5, 0, 1]), 1)
    with pytest.raises(ValueError, match="boolean"):
        M.mrr_first(s, np.array(["a", "b", "c"]))
    with pytest.raises(ValueError, match="1-d"):
        M.ranking_summary(np.ones((2, 2)), np.ones((2, 2), bool))
    for k in (0, -1, 2.5, True):
        with pytest.raises(ValueError, match="positive integer"):
            M.precision_at_k(s, y, k)
    assert M.recall_at_k(s, np.array([0, 0, 1]), 1) == 1.0                  # exact 0/1 integers are accepted


def test_existing_functions_are_unchanged():
    s = np.array([0.9, 0.8, 0.7, 0.6, 0.5])
    y = np.array([0, 1, 0, 0, 1], bool)
    assert M.hits_at_k(s, y, 2) == 0.5
    assert M.mrr(s, y) == pytest.approx((1 / 2 + 1 / 4) / 2)
    assert M.auprc(s, y) == pytest.approx((1 / 2 + 2 / 5) / 2)                # average precision: mean precision at each positive


# ---------------------------------------------------------------- benchmark summary on a toy split
def _toy():
    from dig.eval.baselines import Popularity, Scorer
    from dig.eval.splits import Split
    n = 14

    class Simple(Scorer):                 # kind "baseline" by default
        name, tasks = "rank_simple", ("drug",)

        def score(self, split):
            return np.array([np.arange(n, 0, -1.0), np.arange(n) + 0.0])     # D1: a, b first; D2: last candidate first

    class Const(Scorer):
        name, tasks, kind = "rank_const", ("drug",), "network"

        def score(self, split):
            return np.zeros((2, n))

    class Part(Scorer):
        name, tasks, kind = "rank_part", ("drug",), "network"

        def score(self, split):
            a = np.arange(n, 0, -1.0)
            a[[2, 3]] = np.nan                                               # D1: two candidates not covered
            b = np.full(n, np.nan)
            b[[0, 1]] = 1.0                                                  # D2: its only positive is not covered
            return np.array([a, b])

    # popularity: candidates 2..13 have one training label, 13 has two, 0 and 1 none
    sp_ = Split(name="toy_rank", task="drug", candidates=[f"c{i}" for i in range(n)], diseases=["D1", "D2"],
                seeds={"D1": np.array([0]), "D2": np.array([1])}, test={"D1": {0, 1}, "D2": {13}},
                exclude={"D1": set(), "D2": set()}, folds={"D1": "f", "D2": "f"},
                fold_train={"f": {"X": set(range(2, n)), "Y": {13}}})
    return sp_, [Popularity(), Simple(), Const(), Part()]


def test_bench_rows_and_summary_carry_the_tie_aware_metrics():
    from dig.eval.bench import BASELINE_RULE, PAIRED, RANK_COLS, evaluate
    sp_, scorers = _toy()
    res, per = evaluate(sp_, scorers=scorers)
    assert set(RANK_COLS) <= set(per.columns) and "missing_predictions" in per.columns
    assert {"hits_k", "auprc", "mrr", "auroc"} <= set(per.columns)             # the old columns are still there
    row = lambda s, d: per.filter((per["scorer"] == s) & (per["disease"] == d)).to_dicts()[0]
    # known per-disease answers
    assert row("popularity", "D1")["precision_at_10"] == 0.0                   # its positives are the last two of 14
    assert row("popularity", "D2")["precision_at_10"] == pytest.approx(0.1)
    assert row("rank_simple", "D1")["precision_at_10"] == pytest.approx(0.2) and row("rank_simple", "D1")["recall_at_5"] == 1.0
    assert row("rank_const", "D1")["precision_at_10"] == pytest.approx(2 / 14)  # constant score: prevalence
    assert row("rank_const", "D1")["recall_at_10"] == pytest.approx(10 / 14)
    assert row("rank_const", "D1")["hits_k"] == 1.0                             # K = 25 is above the pool of 14
    p = row("rank_part", "D1")
    assert p["n_cand"] == 12 and p["missing_predictions"] == 2 and p["precision_at_10"] == pytest.approx(0.2)
    assert p["pop_precision_at_10_same_candidates"] == 0.0 and p["base_precision_at_10_same_candidates"] == pytest.approx(0.2)
    assert per.filter((per["scorer"] == "rank_part") & (per["disease"] == "D2")).height == 0

    lb = {r["scorer"]: r for r in res["leaderboard"]}
    for r in lb.values():                                                       # no existing key was removed
        assert {"median_auroc", "mean_auprc", "mean_hits_k", "mean_mrr", "kind", "leaky", "diseases"} <= set(r)
    assert res["ranking_baseline"] == {"rule": BASELINE_RULE, "order": ["rank_simple", "popularity"]}
    # internal consistency: every summary number equals the same statistic of the per-disease rows
    for name, r in lb.items():
        k, df = r["ranking"], per.filter(per["scorer"] == name)
        assert k["eligible_diseases"] == df.height and k["undefined_diseases"] == 0
        assert k["eligible_diseases"] + k["excluded_diseases"] == 2
        assert k["k_above_pool_diseases"] == {"5": 0, "10": 0, "25": df.height}
        for c in RANK_COLS:
            v = df[c].to_numpy()
            m = k["metrics"][c]
            assert m["n"] == df.height and m["mean"] == pytest.approx(v.mean()) and m["median"] == pytest.approx(np.median(v))
            assert m["mean_ci"][0] - 1e-12 <= m["mean"] <= m["mean_ci"][1] + 1e-12
        assert k["candidates"]["max"] == int(df["n_cand"].max()) and k["positives"]["total"] == int(df["n_pos"].sum())
    assert "vs_popularity" not in lb["popularity"]["ranking"]
    assert lb["popularity"]["ranking"]["vs_baseline"]["baseline"] == "rank_simple"
    assert lb["rank_simple"]["ranking"]["vs_baseline"]["baseline"] == "popularity"   # never compared with itself
    c = lb["rank_const"]["ranking"]
    assert c["vs_baseline"]["baseline"] == "rank_simple" and set(PAIRED) <= set(c["vs_baseline"])
    assert c["vs_popularity"]["precision_at_10"]["n"] == 2
    assert c["vs_popularity"]["precision_at_10"]["mean_diff"] == pytest.approx(((2 / 14 - 0) + (1 / 14 - 0.1)) / 2)
    assert c["vs_baseline"]["precision_at_10"]["mean_diff"] == pytest.approx(((2 / 14 - 0.2) + (1 / 14 - 0.1)) / 2)
    d = c["vs_baseline"]["recall_at_10"]
    assert d["mean_diff"] == pytest.approx(d["scorer_mean"] - d["comparator_mean"]) and d["ci"][0] <= d["mean_diff"] <= d["ci"][1]
    # partial coverage: one disease kept, one excluded with its reason; comparators re-scored on the 12 covered candidates
    k = lb["rank_part"]["ranking"]
    assert k["eligible_diseases"] == 1 and k["excluded_diseases"] == 1
    assert k["excluded_reasons"] == {"no held-out positive among covered candidates": 1}
    assert k["missing_predictions_mean"] == 2.0
    assert k["vs_popularity"]["precision_at_10"] == {"n": 1, "mean_diff": pytest.approx(0.2), "ci": [pytest.approx(0.2)] * 2,
                                                     "scorer_mean": pytest.approx(0.2), "comparator_mean": 0.0}
    assert k["vs_popularity"]["recall_at_10"]["mean_diff"] == pytest.approx(1.0)
    assert k["vs_baseline"]["precision_at_10"]["mean_diff"] == pytest.approx(0.0)
    assert lb["rank_part"]["delta_vs_popularity_mean"] == pytest.approx(1.0)          # the AUROC comparison is unchanged

    # the report section is generated from those numbers
    from dig.eval.report import ranking
    md = ranking(res)
    assert "Strongest simple baseline: `rank_simple` (for `rank_simple` itself: `popularity`)" in md
    assert f"{c['metrics']['precision_at_10']['mean']:.3f}" in md and "| rank_part | 1 / 1 | 12 |" in md
    assert "no held-out positive among covered candidates: 1" in md


def test_baseline_order_rule():
    from dig.eval.bench import baseline_order
    st = lambda kind, p, leaky=False, cov=1.0, n=10: {"kind": kind, "leaky": leaky, "diseases": n, "mean_coverage": cov,
                                                      "mean_precision_at_10": p}
    order = baseline_order({"popularity": st("baseline", 0.2), "rwr": st("baseline", 0.3), "aa": st("baseline", 0.3),
                            "literature": st("baseline", 0.9, leaky=True), "net": st("network", 0.8),
                            "half": st("baseline", 0.7, cov=0.5), "few": st("baseline", 0.7, n=9),
                            "undefined": st("baseline", float("nan"))})
    assert order == ["aa", "rwr", "popularity"]        # leaky, non-baseline, partial and incomplete scorers are not eligible
    assert baseline_order({"net": st("network", 0.8)}) == []


def test_report_tolerates_json_written_before_the_new_metrics():
    from dig.eval import report as R
    old = {"scorer": "popularity", "kind": "baseline", "leaky": False, "diseases": 3, "mean_coverage": 1.0,
           "popularity_median_auroc_same": 0.6, "median_auroc": 0.6, "median_auroc_ci": [0.5, 0.7], "mean_auroc": 0.6,
           "mean_auprc": 0.111, "mean_hits_k": 0.222, "mean_mrr": 0.333, "median_auroc_resid_pop": 0.5,
           "median_auroc_pop_matched": 0.5, "median_auroc_lit_matched": None}
    s = {"k": 25, "task": "drug", "leaderboard": [old]}
    assert R.ranking(s) == R.RANK_NOT_RUN and "Not run" in R.RANK_NOT_RUN
    t = R.table(s)
    assert "mean average precision" in t and "Recall@25 (legacy: ties in input order)" in t
    assert "AUPRC" not in t and "hits@" not in t and "| 0.111 | 0.222 | 0.333 |" in t
    top = R.top_of_list(s)
    assert "average precision" in top and "Recall@25 (legacy: ties in input order)" in top and "AUPRC" not in top
    # a split where only some scorers have the block: the others say "not run", never a number
    new = dict(old, scorer="m", ranking={
        "eligible_diseases": 3, "excluded_diseases": 0, "excluded_reasons": {}, "candidates": {"median": 40.0},
        "k_above_pool_diseases": {"10": 0},
        "metrics": {c: {"n": 3, "mean": 0.25, "mean_ci": [0.2, 0.3]} for c in ("precision_at_10", "recall_at_10", "ndcg_at_10")}
        | {"mrr_first": {"n": 0, "mean": None, "mean_ci": None}},
        "vs_popularity": {c: {"n": 3, "mean_diff": 0.05, "ci": [-0.01, 0.1]} for c in ("precision_at_10", "recall_at_10")},
        "vs_baseline": {"baseline": None, "reason": "no other eligible simple baseline"}})
    md = R.ranking({"k": 25, "task": "drug", "leaderboard": [old, new]})
    assert "| popularity |" + " not run |" * 10 in md
    assert "| m | 3 / 0 | 40 | 0.250 (0.200–0.300) | 0.250 (0.200–0.300) | 0.250 (0.200–0.300) | – | +0.050 (-0.010 to +0.100; n = 3)" in md
    assert "No simple baseline was eligible" in md
