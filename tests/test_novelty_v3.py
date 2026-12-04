"""Roadmap R9.3 novelty description on a hand-made table: every percentile and count is known in advance."""
import polars as pl

from dig.v3 import novelty as nv

# five genes with a paper count (10, 20, 30, 40, 50) and one mapping gap (0)
GENE_PAPERS = {"g1": 10, "g2": 20, "g3": 30, "g4": 40, "g5": 50, "g0": 0}
DISEASE_PAPERS = {"dA": 100, "dB": 200, "dC": 0}


def test_percentile_is_the_share_with_strictly_fewer_and_skips_gaps():
    assert nv.percentile_of(GENE_PAPERS) == {"g1": 0.0, "g2": 0.2, "g3": 0.4, "g4": 0.6, "g5": 0.8}
    assert nv.percentile_of({"a": 5, "b": 5, "c": 9}) == {"a": 0.0, "b": 0.0, "c": 2 / 3}        # ties share the lowest rank


def _frame(tdl=None):
    hyp = pl.DataFrame({"drug": ["X", "Y", "Z", "X"], "disease": ["dA", "dB", "dC", "dB"]})
    targets = {"X": ["g1", "g5", "g0"], "Y": ["g4"], "Z": ["g0"]}
    return nv.describe(hyp, targets, GENE_PAPERS, {"g1"}, DISEASE_PAPERS, tdl)


def test_describe_known_answer():
    r = {(x["drug"], x["disease"]): x for x in _frame().to_dicts()}
    x = r["X", "dA"]                                         # targets g1 (10 papers, pct 0), g5 (50, pct 0.8), g0 (gap)
    assert (x["n_targets"], x["n_targets_with_papers"], x["target_papers_median"], x["target_pct_median"]) == (3, 2, 30.0, 0.4)
    assert (x["least_studied_target"], x["least_studied_papers"], x["least_studied_pct"], x["n_targets_understudied"]) == ("g1", 10, 0.0, 1)
    assert (x["disease_papers"], x["disease_pct"]) == (100, 0.0) and x["tdl_counts"] is None
    y = r["Y", "dB"]
    assert (y["target_pct_median"], y["least_studied_target"], y["disease_pct"], y["n_targets_understudied"]) == (0.6, "g4", 0.5, 0)
    z = r["Z", "dC"]                                         # only a mapping gap on both sides: unknown, not "unstudied"
    assert (z["n_targets"], z["n_targets_with_papers"]) == (1, 0)
    assert z["target_pct_median"] is None and z["least_studied_target"] is None and z["disease_papers"] is None and z["disease_pct"] is None


def test_summary_counts_hypotheses_and_drugs():
    df = _frame()
    s = nv.summarise(df, pl.Series([True, False, False, False]))
    assert (s["hypotheses"], s["drugs"], s["diseases"]) == (4, 3, 3)
    assert (s["hypotheses_with_target_papers"], s["hypotheses_with_disease_papers"]) == (3, 3)
    assert (s["all_targets_above_median_gene"], s["any_target_below_median_gene"]) == (1, 2)      # Y against X twice
    assert (s["with_an_understudied_target"], s["per_drug"]["with_an_understudied_target"]) == (2, 1)
    assert (s["disease_below_median_disease"], s["least_target_and_disease_below_median"]) == (1, 1)
    assert s["target_pct_median"]["n"] == 3 and s["target_pct_median"]["median"] == 0.4
    assert s["by_trial_status"]["in_trials"]["hypotheses"] == 1 and s["by_trial_status"]["untested"]["hypotheses"] == 3
    assert s["tdl"] is None                                   # no development-level table: reported as missing, not as zero


def test_development_levels_when_the_table_exists():
    df = _frame({"g1": "Tclin", "g5": "Tclin", "g4": "Tbio", "g0": "Tdark"})
    r = {(x["drug"], x["disease"]): x for x in df.to_dicts()}
    assert r["X", "dA"]["tdl_counts"] == [1, 0, 0, 2] and r["Y", "dB"]["tdl_counts"] == [0, 1, 0, 0]   # Tdark, Tbio, Tchem, Tclin
    s = nv.summarise(df)
    assert s["tdl"] == {"hypotheses_with_a_level": 4, "all_targets_Tclin": 0, "any_target_Tdark": 3, "any_target_Tbio_or_Tdark": 4}
    assert "by_trial_status" not in s


def test_report_is_generated_from_the_json(tmp_path, monkeypatch):
    from dig.v3 import index
    out = {}
    monkeypatch.setattr(index, "write_md", lambda name, text: out.update({name: text}))
    s = nv.summarise(_frame(), pl.Series([True, False, False, False])) | {
        "inputs": {"genes_without_papers": 1, "diseases_without_papers": 1}, "figure": "reports/figures/v3_novelty.png"}
    index.novelty_md(s)
    md = out["novelty"]
    assert "4 drug-repurposing hypotheses (3 drugs, 3 diseases)" in md and "1 of 3 (33%)" in md
    assert "Not available in this run" in md and "adds no score" in md
