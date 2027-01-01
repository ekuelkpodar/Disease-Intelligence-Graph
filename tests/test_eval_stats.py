"""Known-answer tests for dig/eval/stats.py (no data needed)."""
import itertools

import numpy as np
import pytest

from dig.eval import stats as ST


def brute_p(d):
    """Two-sided sign-flip p by plain enumeration, written independently of the module."""
    obs = abs(sum(d))
    hits = sum(abs(sum(s * x for s, x in zip(signs, d))) >= obs - 1e-12 for signs in itertools.product((1, -1), repeat=len(d)))
    return hits / 2 ** len(d)


def test_exact_p_values_by_hand():
    r = ST.paired_permutation([1, 1, 1], [0, 0, 0])
    assert r == {"n": 3, "dropped": 0, "mean_diff": 1.0, "p": 0.25, "method": "exact", "n_perm": 8}   # +++ and ---
    assert ST.paired_permutation([1, 0], [0, 1])["p"] == 1.0                    # differences [1, -1]: observed sum 0
    # differences [3, 1]: sums 4, 2, -2, -4 -> two of four reach |4|
    assert ST.paired_permutation([3, 1], [0, 0])["p"] == 0.5
    # differences [2, 1, -1]: observed 2; sums over 8 patterns: 2, 4, 0, 2, -2, 0, -4, -2 -> 6 of 8 reach |2|
    assert ST.paired_permutation([2, 1, 0], [0, 0, 1])["p"] == 0.75
    # ten equal positive differences: only the all-plus and all-minus patterns are as extreme
    assert ST.paired_permutation(np.ones(10), np.zeros(10))["p"] == pytest.approx(2 / 1024)


def test_exact_agrees_with_enumeration_and_is_symmetric():
    rng = np.random.default_rng(1)
    for n in (1, 4, 7):
        a, b = rng.normal(size=n), rng.normal(size=n)
        r, s = ST.paired_permutation(a, b), ST.paired_permutation(b, a)
        assert r["p"] == pytest.approx(brute_p(a - b)) and r["method"] == "exact" and r["n_perm"] == 2 ** n
        assert s["p"] == r["p"] and s["mean_diff"] == pytest.approx(-r["mean_diff"])   # swapping keeps p, flips the sign


def test_monte_carlo_agrees_with_exact_and_is_never_zero(monkeypatch):
    rng = np.random.default_rng(2)
    a, b = rng.normal(0.4, 1, size=12), rng.normal(0, 1, size=12)
    exact = ST.paired_permutation(a, b)
    assert exact["method"] == "exact" and exact["n_perm"] == 4096
    monkeypatch.setattr(ST, "EXACT_MAX", 0)                                     # force the Monte Carlo branch on the same data
    mc = ST.paired_permutation(a, b, n_perm=20000, seed=3)
    assert mc["method"] == "monte_carlo" and mc["n_perm"] == 20000
    assert mc["p"] == pytest.approx(exact["p"], abs=0.015)                      # about 4 standard errors at p = 0.5
    assert ST.paired_permutation(b, a, n_perm=20000, seed=3)["p"] == mc["p"]    # symmetric with the same seed
    big = ST.paired_permutation(np.ones(40), np.zeros(40), n_perm=999)
    assert big["p"] == pytest.approx(1 / 1000)                                  # (0 + 1) / (999 + 1), not 0
    monkeypatch.undo()
    assert ST.paired_permutation(np.ones(17), np.zeros(17))["method"] == "monte_carlo"   # first n above EXACT_MAX
    assert ST.paired_permutation(np.ones(16), np.zeros(16))["method"] == "exact"


def test_nan_pairs_are_dropped_and_counted_and_empty_cases_give_one():
    r = ST.paired_permutation([1, np.nan, 1, 1, np.inf], [0, 0, 0, np.nan, 0])
    assert r["n"] == 2 and r["dropped"] == 3 and r["p"] == 0.5 and r["mean_diff"] == 1.0
    none = ST.paired_permutation([np.nan], [1.0])
    assert none["p"] == 1.0 and none["n"] == 0 and none["dropped"] == 1 and none["mean_diff"] is None and "no pair" in none["reason"]
    assert ST.paired_permutation([], [])["p"] == 1.0
    same = ST.paired_permutation([0.2, 0.5, 0.1], [0.2, 0.5, 0.1])
    assert same["p"] == 1.0 and same["mean_diff"] == 0.0 and "every paired difference is 0" in same["reason"]
    with pytest.raises(ValueError):
        ST.paired_permutation([1, 2], [1])
    with pytest.raises(ValueError):
        ST.paired_permutation([1], [0], n_perm=0)


def test_holm_hand_worked():
    # sorted 0.01, 0.03, 0.04 -> 3 * 0.01 = 0.03, 2 * 0.03 = 0.06, 1 * 0.04 = 0.04 raised to 0.06
    assert ST.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert ST.holm([0.5, 0.6]) == pytest.approx([1.0, 1.0])                     # capped at 1
    assert ST.holm([0.02]) == [0.02] and ST.holm([]) == []
    out = ST.holm([0.01, None, float("nan"), 0.02])                             # two tests, not four
    assert out[1] is None and out[2] is None and out[0] == pytest.approx(0.02) and out[3] == pytest.approx(0.02)
    with pytest.raises(ValueError):
        ST.holm([1.2])
    assert "not corrected" in ST.MULTIPLICITY and "NOT\ncorrected" in ST.__doc__


def test_cluster_bootstrap_one_group_is_degenerate_and_says_so():
    r = ST.cluster_bootstrap([1.0, 2.0, 3.0], ["a", "a", "a"])
    assert r["groups"] == 1 and r["n"] == 3 and r["mean"] == 2.0 and r["ci"] == [2.0, 2.0]
    assert r["degenerate"] is True and "nothing about uncertainty" in r["note"]


def test_cluster_bootstrap_known_answers():
    # two groups with means 0 and 1, sizes 2 and 2: a resample is aa, ab, ba or bb -> mean 0, 0.5, 0.5 or 1
    r = ST.cluster_bootstrap([0, 0, 1, 1], ["a", "a", "b", "b"], n=4000, seed=1)
    assert r["groups"] == 2 and r["mean"] == 0.5 and r["ci"] == [0.0, 1.0] and r["degenerate"] is False
    # every disease its own group: the same as an ordinary bootstrap of the mean (same seed, same draw shape)
    v = np.random.default_rng(5).normal(size=30)
    own = ST.cluster_bootstrap(v, list(range(30)), seed=7)
    rng = np.random.default_rng(7)
    idx = rng.integers(0, 30, size=(ST.N_BOOT, 30))
    plain = np.quantile(v[np.argsort([str(i) for i in range(30)])][idx].mean(1), [0.025, 0.975])
    assert own["ci"] == pytest.approx(plain.tolist())
    # perfectly correlated members: grouping must widen the interval compared with treating them as independent
    base = np.random.default_rng(6).normal(size=12)
    vals, grp = np.repeat(base, 10), np.repeat(np.arange(12), 10)
    clustered = ST.cluster_bootstrap(vals, grp.tolist())
    naive = ST.cluster_bootstrap(vals, list(range(120)))
    assert clustered["ci"][1] - clustered["ci"][0] > 2 * (naive["ci"][1] - naive["ci"][0])
    # undefined values and missing groups are dropped and counted
    r = ST.cluster_bootstrap([1.0, np.nan, 3.0, 5.0], ["a", "a", None, "b"])
    assert r["n"] == 2 and r["dropped_undefined"] == 1 and r["dropped_no_group"] == 1 and r["mean"] == 3.0
    empty = ST.cluster_bootstrap([np.nan], ["a"])
    assert empty["mean"] is None and empty["ci"] is None and empty["groups"] == 0
    with pytest.raises(ValueError):
        ST.cluster_bootstrap([1.0], ["a", "b"])


def test_strata_refuse_small_groups_and_summarise_the_rest():
    vals = [1, 2, 3, 4, 5, 10, 20, np.nan, 7, 7, 7, 7]
    labs = ["a"] * 5 + ["b", "b", "b"] + ["c"] * 3 + [None]
    s = ST.strata(vals, labs)
    assert s["a"]["n"] == 5 and s["a"]["mean"] == 3.0 and s["a"]["median"] == 3.0
    assert s["a"]["mean_ci"][0] <= 3.0 <= s["a"]["mean_ci"][1] and len(s["a"]["median_ci"]) == 2
    assert s["b"] == {"status": "too few", "n": 2}                               # the NaN is not counted
    assert s["c"] == {"status": "too few", "n": 3} and set(s) == {"a", "b", "c"}  # None is not a stratum
    assert ST.MIN_STRATUM == 5 and ST.strata([1.0] * 4, ["x"] * 4)["x"] == {"status": "too few", "n": 4}
    with pytest.raises(ValueError):
        ST.strata([1.0], [])


# ---------------------------------------------------------------- the benchmark blocks built on these, on a toy split
N_C, N_D = 20, 15
DIS = [f"D{i:02d}" for i in range(N_D)]
FAM = {d: ("A" if i < 8 else "B") for i, d in enumerate(DIS)}


def _m2_split(name="toy_m2", families=True):
    """15 diseases x 20 drugs, one held-out positive each (column 0). Training labels: disease i has 1, 2 or 3 of
    the columns 10..12 (five diseases each), so popularity is 15, 10, 5 on those columns and 0 elsewhere: the
    positive is tied with 16 other unpopular drugs for the 7 places left in a top 10, so popularity's precision@10
    is 7/170 and its recall@10 is 7/17 for every disease."""
    from dig.eval.splits import Split
    train = {d: set(range(10, 11 + i // 5)) for i, d in enumerate(DIS)}
    meta = {"evaluation_kind": "temporal", "train_release": "toy-2021"} | ({"families": FAM} if families else {})
    return Split(name=name, task="drug", candidates=[f"c{j}" for j in range(N_C)], diseases=list(DIS),
                 seeds={d: np.array([0]) for d in DIS}, test={d: {0} for d in DIS}, exclude={d: set() for d in DIS},
                 folds={d: "all" for d in DIS}, fold_train={"all": train}, meta=meta)


def _m2_scorers():
    from dig.eval.baselines import Popularity, Scorer

    def good():
        S = np.tile(np.arange(N_C, 0, -1.0), (N_D, 1))            # column 0 first ...
        S[10:, 0] = -1.0                                           # ... except for the last five diseases: last
        return S

    class Good(Scorer):
        name, tasks, kind = "good", ("drug",), "network"

        def score(self, split):
            return good()

    class Part(Scorer):
        name, tasks, kind = "part", ("drug",), "network"

        def score(self, split):
            S = good()
            S[:6, 19] = np.nan                                     # six diseases: one drug not covered
            return S

    class Stacked(Good):
        name = "stacked"

        def __init__(self):
            self.meta = {"toy_m2": {"ece": 0.01}}                  # cross-fitted probabilities, as the stacker reports

    class Declares(Good):
        name, held_out_probabilities = "declares", True

    return [Popularity(), Good(), Part(), Stacked(), Declares()]


def _evaluated(**kw):
    from dig.eval.bench import evaluate
    return evaluate(_m2_split(**kw), scorers=_m2_scorers())


def test_bench_permutation_strata_related_and_shortlist_known_answers():
    from dig.eval.bench import PAIRED
    res, _ = _evaluated()
    lb = {r["scorer"]: r for r in res["leaderboard"]}
    pop, good, part = lb["popularity"]["ranking"], lb["good"]["ranking"], lb["part"]["ranking"]
    assert pop["metrics"]["precision_at_10"]["mean"] == pytest.approx(7 / 170)
    assert pop["metrics"]["recall_at_10"]["mean"] == pytest.approx(7 / 17)
    # paired difference and its permutation test, on the pairs the difference uses
    d = np.r_[np.full(10, 0.1 - 7 / 170), np.full(5, -7 / 170)]
    vp = good["vs_popularity"]
    assert vp["precision_at_10"]["mean_diff"] == pytest.approx(65 / 2550) and vp["precision_at_10"]["n"] == 15
    perm = vp["permutation"]["precision_at_10"]
    assert perm["n"] == 15 and perm["method"] == "exact" and perm["n_perm"] == 2 ** 15
    assert perm["mean_diff"] == pytest.approx(vp["precision_at_10"]["mean_diff"]) and perm["p"] == pytest.approx(brute_p(d))
    assert set(PAIRED) == set(vp["permutation"]) == set(good["vs_baseline"]["permutation"])
    assert "vs_popularity" not in pop and pop["vs_baseline"]["baseline"] is None and "permutation" not in pop["vs_baseline"]
    # Holm over every test of the split, written beside the raw p
    cells = [r["ranking"][vs]["permutation"][c] for r in res["leaderboard"] for vs in ("vs_popularity", "vs_baseline")
             if "permutation" in r["ranking"].get(vs, {}) for c in PAIRED]
    assert res["permutation_tests"]["tests"] == len(cells) == 24 and "not corrected" in res["permutation_tests"]["multiplicity"]
    assert [c["p_holm"] for c in cells] == pytest.approx(ST.holm([c["p"] for c in cells]))
    assert all(c["p_holm"] >= c["p"] for c in cells)
    # attention tertiles from the split's training labels (1, 2, 3 labels; cut points at 5/3 and 7/3)
    att = res["stratification"]["attention"]
    assert att["cut_points"] == pytest.approx([5 / 3, 7 / 3]) and att["diseases"] == {"low": 5, "middle": 5, "high": 5}
    assert "training labels" in att["measure"]
    a = good["strata"]["attention"]["precision_at_10"]
    assert [a[k]["n"] for k in ("low", "middle", "high")] == [5, 5, 5]
    assert [a[k]["mean"] for k in ("low", "middle", "high")] == pytest.approx([0.1, 0.1, 0.0])
    assert good["strata"]["attention"]["recall_at_10"]["high"]["median"] == 0.0
    # coverage: full for every disease of `good`; six partly covered diseases for `part`
    assert set(good["strata"]["coverage"]["precision_at_10"]) == {"full"}
    cv = part["strata"]["coverage"]["precision_at_10"]
    assert cv["partial"]["n"] == 6 and cv["partial"]["mean"] == pytest.approx(0.1)
    assert cv["full"]["n"] == 9 and cv["full"]["mean"] == pytest.approx(0.4 / 9)
    # family strata and the family bootstrap: A has 8 diseases (all hits), B has 7 (two hits)
    fam = good["strata"]["family"]["precision_at_10"]
    assert fam["A"]["mean"] == pytest.approx(0.1) and fam["B"]["mean"] == pytest.approx(0.2 / 7) and fam["B"]["n"] == 7
    assert res["stratification"]["family"]["sizes"] == {"A": 8, "B": 7}
    rd = good["related_diseases"]
    assert rd["status"] == "run" and rd["precision_at_10"]["groups"] == 2 and rd["precision_at_10"]["n"] == 15
    assert rd["precision_at_10"]["mean_diff"] == pytest.approx(65 / 2550)
    # two families: a resample is AA, AB or BB, so the 95% interval runs from B's mean difference to A's
    assert rd["precision_at_10"]["ci"] == pytest.approx([-15 / 1190, 10 / 170])
    ci = vp["precision_at_10"]["ci"]
    fci = rd["precision_at_10"]["ci"]
    assert fci[0] < ci[0] and fci[1] - fci[0] > ci[1] - ci[0]                  # wider than the disease bootstrap
    assert pop["related_diseases"]["status"] == "not applicable"
    # shortlist: `good` misses five diseases entirely; popularity's tied expectation is never exactly 0
    u = good["shortlist_uncertainty"]
    assert u["n"] == 15 and u["zero_hit_diseases"] == 5 and u["zero_hit_share"] == pytest.approx(1 / 3)
    assert u["precision_mean"] == pytest.approx(good["metrics"]["precision_at_10"]["mean"])
    assert u["precision_mean_ci"] == good["metrics"]["precision_at_10"]["mean_ci"]
    assert u["zero_hit_share_ci"][0] <= 1 / 3 <= u["zero_hit_share_ci"][1]
    assert pop["shortlist_uncertainty"]["zero_hit_diseases"] == 0
    # split-level labels
    assert res["evaluation_kind"] == "temporal"
    assert res["label_semantics"]["negatives"] == "unobserved labels" and res["label_semantics"]["known_negatives_in_main_metrics"] is False
    assert res["adverse_trial_sensitivity"]["status"] == "not run" and "kept separate" in res["adverse_trial_sensitivity"]["reason"]
    # calibration: nothing numeric anywhere
    assert lb["good"]["calibration"]["status"] == "not reported" and "where" not in lb["good"]["calibration"]
    assert lb["stacked"]["calibration"]["where"] == "phase5.stacker" and "cross-fitted" in lb["stacked"]["calibration"]["reason"]
    assert lb["declares"]["calibration"]["status"] == "declared"
    assert not any(isinstance(v, float) for r in lb.values() for v in r["calibration"].values())


def test_family_and_attention_are_not_guessed():
    from dig.eval import bench as B
    from dig.eval.splits import Split
    res, _ = _evaluated(families=False)
    good = {r["scorer"]: r for r in res["leaderboard"]}["good"]["ranking"]
    assert res["stratification"]["family"]["status"] == "not available" and "current node table" in res["stratification"]["family"]["reason"]
    assert good["strata"]["family"]["status"] == "not available"
    assert good["related_diseases"] == {"status": "not available", "reason": res["stratification"]["family"]["reason"]}
    # folds count as families only on the split whose folds are MONDO categories
    mk = lambda name: Split(name=name, task="drug", candidates=["a", "b"], diseases=["D1", "D2"],
                            seeds={"D1": np.array([0, 1]), "D2": np.array([0])}, test={"D1": {0}, "D2": {1}},
                            exclude={"D1": set(), "D2": set()}, folds={"D1": "f1", "D2": "f2"},
                            fold_train={"f1": {"X": {0}}, "f2": {"X": {0}}})
    assert B.families(mk("zero_shot_disease"))["of"] == {"D1": "f1", "D2": "f2"}
    assert B.families(mk("some_other_split"))["status"] == "not available"
    # no training label for any disease in its own fold (zero-shot): the seeds are used, and the measure says so
    st = B.stratification(mk("zero_shot_disease"))
    assert "split.seeds" in st["attention"]["measure"] and st["attention"]["status"] == "available"
    assert st["_attention_of"] == {"D1": "high", "D2": "low"}
    same = mk("x")
    same.seeds = {"D1": np.array([0]), "D2": np.array([1])}
    assert B.stratification(same)["attention"]["status"] == "not available"


def test_adverse_trial_block_stays_separate_and_aggregate():
    from dig.eval.bench import adverse_trial_block
    sp_ = _m2_split()
    assert adverse_trial_block(sp_, {})["status"] == "not run"
    assert adverse_trial_block(sp_, {"hard_negatives": {"good": {"negatives": 3, "auroc": None}}})["status"] == "not run"
    b = adverse_trial_block(sp_, {"hard_negatives": {"good": {"positives": 15, "negatives": 40, "auroc": 0.6}}})
    assert b["status"] == "run" and b["where"] == "phase5.hard_negatives" and b["known_negatives"] == 40
    assert "auroc" not in b and "no pair-level row" in b["kept_separate"]


def test_report_sections_are_generated_from_the_numbers_and_say_not_run_without_them():
    from dig.eval import report as R
    res, _ = _evaluated()
    good = {r["scorer"]: r for r in res["leaderboard"]}["good"]["ranking"]
    av = R.averages(res)
    for col in ("macro mean precision@10 (95% CI)", "median precision@10 (95% CI)",
                "paired mean difference vs popularity (95% CI; n pairs)", "Holm-adjusted p", "macro mean recall@10"):
        assert col in av
    assert "not corrected" in av and "24 tests" in av
    p = good["vs_popularity"]["permutation"]["precision_at_10"]
    assert f"{p['p']:.3f} ({p['p_holm']:.3f}; exact)" in av and "+0.025 (" in av and "n = 15)" in av
    st = R.strata(res)
    assert "5 low, 5 middle, 5 high" in st and "0.100 (0.100–0.100; n = 5)" in st and "| A | 8 |" in st
    assert "partly covered disease (n = 1;" in st and "; n = 6)" in st
    rel = R.related(res)
    assert "family bootstrap" in rel and "-0.013 to +0.059; n = 2)" in rel
    sh = R.shortlist(res)
    assert "| good | 15 |" in sh and "| 5 | 33% (" in sh
    lab = R.label_semantics(res)
    assert "unobserved labels" in lab and "not the same as a known negative" in lab and "not run" in lab
    cal = R.calibration(res)
    assert "Not reported for 3 of 5 scorers" in cal and "`stacked`" in cal and "cross-fitted" in cal
    assert "Not available" in R.related(_evaluated(families=False)[0])
    old = {"k": 25, "task": "drug", "leaderboard": [{"scorer": "popularity", "leaky": False}]}
    for f in (R.averages, R.strata, R.related, R.shortlist, R.label_semantics, R.calibration, R.prospective_line):
        assert "Not run" in f(old)
    assert "Not run" in R.leakage({"splits": {}})
    kinds = R.evaluation_kinds({"splits": {"time_split_genes": {}, "zero_shot_disease": {}, "random_edge": {}}})
    assert "| temporal |" in kinds and "| zero_shot |" in kinds and "| random |" in kinds
    assert "**disease family**" in kinds and "**forward**" in kinds and "**independent source**" in kinds
    assert "never quoted as a result on another" in kinds


def test_run_writes_into_an_isolated_directory_and_leaves_the_committed_report_alone(tmp_path, monkeypatch):
    import hashlib
    import json
    import types

    import scipy.sparse as sp

    from dig.config import ROOT
    from dig.eval import bench as B
    from dig.eval import registry as REG
    from dig.eval import report as R
    kept = [ROOT / "reports" / "v3" / "benchmark.json", ROOT / "reports" / "v3" / "benchmark.md", ROOT / "README.md",
            ROOT / "reports" / "v3" / "benchmark_per_disease.parquet"]
    digest = lambda: [hashlib.sha1(p.read_bytes()).hexdigest() if p.exists() else None for p in kept]
    before = digest()
    scorers = _m2_scorers()
    monkeypatch.setattr(B, "SPLITS", {"toy_m2": _m2_split})
    monkeypatch.setattr(B, "OPTIONAL_SPLITS", {})
    monkeypatch.setattr(B, "applicable", lambda split, names=None: scorers)
    monkeypatch.setattr(REG, "_SCORES", {})
    monkeypatch.setattr(B.nc, "interactome", lambda: types.SimpleNamespace(A=sp.identity(N_C, format="csr")))
    assert B.out_dir() is None                                                   # default: reports/v3, as before
    monkeypatch.setenv(B.OUT_ENV, str(tmp_path / "env"))
    out = B.run()
    assert out["output_dir"] == str(tmp_path / "env")
    for f in ("benchmark.json", "benchmark.md", "benchmark_per_disease.parquet", "v3_benchmark.png"):
        assert (tmp_path / "env" / f).exists(), f
    assert digest() == before                                                    # nothing committed was rewritten
    saved = json.loads((tmp_path / "env" / "benchmark.json").read_text())
    assert saved["splits"]["toy_m2"]["evaluation_kind"] == "temporal"
    assert saved["evaluation_kinds_absent"].keys() >= {"random", "zero_shot", "forward"}
    audit = saved["leakage_audit"]
    assert set(audit["scorers"]) == {s.name for s in scorers}
    assert audit["scorers"]["popularity"]["splits"]["toy_m2"]["prospective_claim_allowed"] is True
    md = (tmp_path / "env" / "benchmark.md").read_text()
    assert "## Leakage audit" in md and "Paired differences with permutation tests" in md and "## Kinds of evaluation" in md
    assert "Prospective claims." in md and "family bootstrap" in md
    # the roadmap additions run inside the loop and reach both files
    sp_ = saved["splits"]["toy_m2"]
    assert sp_["studied"]["reference_run"] is True and set(sp_["studied"]["scorers"]) == {s.name for s in scorers}
    assert sp_["studied"]["cut_by_fold"] == {"all": 10.0} and sp_["studied"]["candidates_by_fold"] == {"all": {"few": 2, "many": 1}}
    # the positive (column 0) has no training label, so no disease has a positive among the studied candidates
    assert all(c == {"diseases": 0} for r in sp_["studied"]["scorers"].values() for c in r.values())
    assert sp_["development_level"] == {"status": "not run", "reason": "drug task: candidates are drugs"}
    assert "pooled" in json.dumps(sp_["pair_level"]) and "similarity_adjusted" not in sp_
    assert "Little-studied versus well-studied drugs" in md and "By target development level: not run (drug task" in md
    assert "| good | few | 0 | – | – | – |" in md
    monkeypatch.delenv(B.OUT_ENV)
    assert B.run(out=tmp_path / "arg")["output_dir"] == str(tmp_path / "arg") and (tmp_path / "arg" / "benchmark.json").exists()
    assert digest() == before
    # the comparison of two files reads only what both carry
    old = json.loads(kept[0].read_text())
    txt = R.compare(old, saved)
    assert "only in the new file" in txt and "leakage_audit: absent in old, present in new" in txt
    same = R.compare(saved, saved)
    assert "verdict changed for: none" in same and "15 -> 15 diseases" in same


def test_committed_benchmark_json_still_renders_and_every_new_section_says_not_run():
    import json

    from dig.config import ROOT
    from dig.eval import report as R
    p = ROOT / "reports" / "v3" / "benchmark.json"
    if not p.exists():
        pytest.skip("no committed benchmark.json")
    b = json.loads(p.read_text())
    md = R.render(b)
    if not any("permutation_tests" in s for s in b["splits"].values()):         # the file predates this analysis
        for title in ("Paired differences with permutation tests", "Results by stratum", "Sensitivity to related diseases",
                      "How far to trust a top-10 list", "What a negative is", "Calibration", "Prospective claims"):
            assert md.count(f"**{title}.** Not run") == len(b["splits"]), title
    if "leakage_audit" not in b:
        assert "## Leakage audit\n\nNot run" in md
    assert "## Kinds of evaluation" in md and "## How to read this" in md
