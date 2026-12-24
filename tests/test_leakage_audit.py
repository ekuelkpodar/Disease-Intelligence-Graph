"""The leakage audit on toy scorers (no data needed): what is declared, what the static search finds, and who may
be named in a prospective claim."""
import json
import subprocess
import sys

import numpy as np
import polars as pl
import pytest

from dig.eval import leakage as LK
from dig.eval.baselines import Scorer
from dig.eval.splits import Split


class Honest(Scorer):
    name, tasks = "honest_toy", ("drug",)

    def score(self, split):
        out = np.zeros((len(split.diseases), len(split.candidates)))
        for i, d in enumerate(split.diseases):
            for s in split.train_of(d).values():
                out[i, list(s)] += 1
        return out


class DeclaredLeaky(Honest):
    name, leaky, description = "leaky_toy", True, "trained on the current graph"


class TextUnknownCutoff(Honest):
    name, embedding_model = "text_toy", "pubmedbert"          # SPECS: no training cutoff published


class TextStatedCutoff(Honest):
    name, embedding_model = "tfidf_toy", "tfidf"              # SPECS: a cutoff is stated ("the corpus itself")


class ReadsCurrentGraph(Scorer):
    name, tasks = "graph_toy", ("drug",)

    def score(self, split):
        e = pl.read_parquet("data/graph/edges.parquet")       # never called: the audit reads the source only
        return np.zeros((len(split.diseases), len(split.candidates))) + e.height


def _helper_reading_papers():
    from dig.eval.baselines import gene_papers
    return gene_papers()


class ReadsLiteratureThroughAHelper(Scorer):
    name, tasks = "lit_toy", ("drug",)

    def score(self, split):
        return np.full((len(split.diseases), len(split.candidates)), len(_helper_reading_papers()))


class DeclaresSplitOnly(ReadsCurrentGraph):
    name, data_reads = "declared_split_toy", ("split",)       # a declaration replaces the static search


class DeclaresCurrentGraph(Honest):
    name, data_reads = "declared_graph_toy", ("split", "current_graph")


class ToyEnsemble(Honest):
    name, kind = "ensemble_toy", "ensemble"
    components = ("honest_toy", "leaky_toy")


class CleanEnsemble(Honest):
    name, kind = "clean_ensemble_toy", "ensemble"
    components = ("honest_toy",)


def _split(name, **meta):
    return Split(name=name, task="drug", candidates=["a", "b"], diseases=["D1"], seeds={"D1": np.array([0])},
                 test={"D1": {0}}, exclude={"D1": set()}, folds={"D1": "f"}, fold_train={"f": {"X": {1}}}, meta=meta)


TIME = _split("toy_time", evaluation_kind="temporal", train_release="toy-2021")
ZERO = _split("toy_zero", evaluation_kind="zero_shot", hides_ontology_relatives=True)
RAND = _split("toy_random", evaluation_kind="random")
ALL = [Honest(), DeclaredLeaky(), TextUnknownCutoff(), TextStatedCutoff(), ReadsCurrentGraph(), ReadsLiteratureThroughAHelper(),
       DeclaresSplitOnly(), DeclaresCurrentGraph(), ToyEnsemble(), CleanEnsemble()]


@pytest.fixture(scope="module")
def audit():
    return LK.audit(ALL, [TIME, ZERO, RAND])


def v(audit, scorer, split="toy_time"):
    return audit["scorers"][scorer]["splits"][split]


def test_an_honest_scorer_is_allowed_on_the_time_split_only(audit):
    assert v(audit, "honest_toy") == {"prospective_claim_allowed": True, "status": LK.CLEAN, "reasons": []}
    for other in ("toy_zero", "toy_random"):
        x = v(audit, "honest_toy", other)
        assert x["prospective_claim_allowed"] is False and x["status"] == LK.NOT_PROSPECTIVE
    assert audit["scorers"]["honest_toy"]["flags"] == [] and audit["scorers"]["honest_toy"]["source_readable"] is True


def test_a_declared_leaky_scorer_is_excluded(audit):
    x = v(audit, "leaky_toy")
    assert x["prospective_claim_allowed"] is False and x["status"] == LK.CONTAMINATED
    assert "declared leaky" in x["reasons"][0] and "trained on the current graph" in x["reasons"][0]
    assert audit["scorers"]["leaky_toy"]["declared_leaky"] is True


def test_a_text_model_without_a_published_cutoff_is_contaminated_on_the_time_split_and_allowed_on_none(audit):
    x = v(audit, "text_toy")
    assert x["status"] == LK.CONTAMINATED and "training cutoff not published" in x["reasons"][0]
    assert not any(s["prospective_claim_allowed"] for s in audit["scorers"]["text_toy"]["splits"].values())
    m = audit["checks"]["embedding_models"]["used"]["pubmedbert"]
    assert m["knowledge_cutoff"] is None and m["used_by"] == ["text_toy"] and "contaminated" in m["treated_as"]
    # a stated cutoff is not waved through either: someone has to compare it with the split's cutoff
    y = v(audit, "tfidf_toy")
    assert y["prospective_claim_allowed"] is False and y["status"] == LK.NOT_CLEARED and "by hand" in y["reasons"][0]
    reg = audit["checks"]["embedding_models"]["registry"]
    assert reg["pubmedbert"]["cutoff_known"] is False and reg["embeddinggemma-biomed"]["cutoff_known"] is False


def test_the_static_search_flags_a_current_graph_path_as_possible_never_as_certain(audit):
    o = audit["scorers"]["graph_toy"]
    checks = {f["check"] for f in o["flags"]}
    assert checks == {"current_graph"} and all(f["level"] == LK.POSSIBLE == "possible, needs review" for f in o["flags"])
    assert any("data/graph" in f["detail"] for f in o["flags"])
    assert all(any("ReadsCurrentGraph" in w for w in f["matched_in"]) for f in o["flags"])
    x = v(audit, "graph_toy")
    assert x["prospective_claim_allowed"] is False and x["status"] == LK.NOT_CLEARED      # withheld, but not called a leak
    assert all("possible, needs review" in r for r in x["reasons"])
    # a reader reached through a helper function of the module is found too
    lit = audit["scorers"]["lit_toy"]
    assert {f["check"] for f in lit["flags"]} >= {"current_literature"}
    assert audit["checks"]["literature_counts"]["possible_static_match"] == ["lit_toy"]
    assert audit["checks"]["literature_counts"]["declared"] == []


def test_a_declared_data_reads_attribute_replaces_the_static_search(audit):
    assert v(audit, "declared_split_toy")["prospective_claim_allowed"] is True
    assert audit["scorers"]["declared_split_toy"]["reads_determined_by"].startswith("declared")
    x = v(audit, "declared_graph_toy")
    assert x["status"] == LK.CONTAMINATED and x["reasons"] == ["current_graph: declared by the scorer's data_reads"]

    class Bad(Honest):
        name, data_reads = "bad_toy", ("the internet",)
    with pytest.raises(ValueError):
        LK.audit([Bad()], [TIME])


def test_an_ensemble_inherits_the_worst_component(audit):
    x = v(audit, "ensemble_toy")
    assert x["prospective_claim_allowed"] is False and x["status"] == LK.CONTAMINATED
    assert any(r.startswith("component leaky_toy: contaminated") for r in x["reasons"])
    assert v(audit, "clean_ensemble_toy")["prospective_claim_allowed"] is True
    # a component that could not be loaded cannot be vouched for
    a = LK.audit([Honest(), type("E", (Honest,), {"name": "e", "kind": "ensemble", "components": ["honest_toy", "gone"]})()],
                 [TIME], not_importable={"gone": "not importable: ModuleNotFoundError: No module named 'torch'"})
    assert a["scorers"]["e"]["splits"]["toy_time"]["status"] == LK.NOT_CLEARED
    assert a["not_importable"] == {"gone": "not importable: ModuleNotFoundError: No module named 'torch'"}


def test_the_audit_never_says_there_is_no_leakage(audit):
    text = json.dumps(audit).lower()
    for phrase in ("no leakage", "is leak-free", "free of leaks", "is clean"):
        assert phrase not in text
    assert LK.CLEAN == "none declared or detected by these checks" and LK.CLEAN in text
    assert "does not mean the scorer is free of leakage" in audit["method"]
    assert audit["checks"]["duplicate_studies"]["status"] == "not checked"
    assert any("not shown to be leak-free" in x for x in audit["limits"])


def test_split_facts_and_kinds(audit):
    assert audit["splits"]["toy_time"]["prospective"] is True and audit["splits"]["toy_zero"]["prospective"] is False
    assert audit["checks"]["ontology_relatives"]["splits_hiding_relatives"] == ["toy_zero"]
    assert set(audit["evaluation_kinds_absent"]) == {"disease_family", "independent_source", "forward"}
    real = {k: LK.describe_split(k) for k in LK.SPLIT_INFO}
    assert {k: d["evaluation_kind"] for k, d in real.items()} == {
        "time_split_genes": "temporal", "time_split_indications": "temporal", "zero_shot_disease": "zero_shot",
        "random_edge": "random", "time_split_finngen": "independent_source"}
    assert [k for k, d in real.items() if d["hides_ontology_relatives"]] == ["zero_shot_disease"]   # lineage hidden only there
    assert set(LK.kinds_absent(list(LK.SPLIT_INFO))) == {"disease_family", "forward"}                 # never created empty
    assert LK.evaluation_kind(_split("anything")) == "undeclared"
    with pytest.raises(ValueError):
        LK.describe_split(_split("x", evaluation_kind="made_up"))
    from dig.eval.splits import OPTIONAL_SPLITS, SPLITS
    assert set(LK.SPLIT_INFO) == set(SPLITS) | set(OPTIONAL_SPLITS)                                  # a new split must be described


def test_exclude_from_prospective_labels_rows_and_keeps_contaminated_runs_out_of_claims(audit):
    row = lambda n, lo: {"scorer": n, "leaky": False, "delta_vs_popularity_mean": lo + 0.05, "delta_vs_popularity_ci": [lo, lo + 0.1]}
    result = {"splits": {"toy_time": {"leaderboard": [row("honest_toy", 0.01), row("leaky_toy", 0.2), row("graph_toy", 0.02),
                                                      row("text_toy", -0.2), row("unknown_toy", 0.3), {"scorer": "popularity", "leaky": False}]},
                         "toy_zero": {"leaderboard": [row("honest_toy", 0.01)]}}}
    out = LK.exclude_from_prospective(result, audit)
    assert "prospective_claim" not in result["splits"]["toy_time"]["leaderboard"][0]                 # the input is not changed
    ps = out["splits"]["toy_time"]["prospective_summary"]
    assert ps["prospective_split"] is True and ps["beats_popularity_and_allowed"] == ["honest_toy"]
    assert ps["beats_popularity_but_excluded"] == ["leaky_toy", "graph_toy", "unknown_toy"]
    assert ps["excluded"]["leaky_toy"] == LK.CONTAMINATED and ps["excluded"]["unknown_toy"] == "not audited"
    assert ps["excluded"]["popularity"] == "not audited"                                             # not in this toy audit
    rows = {r["scorer"]: r["prospective_claim"] for r in out["splits"]["toy_time"]["leaderboard"]}
    assert rows["honest_toy"] == {"allowed": True, "status": LK.CLEAN, "reasons": []} and rows["text_toy"]["allowed"] is False
    z = out["splits"]["toy_zero"]["prospective_summary"]
    assert z["prospective_split"] is False and z["beats_popularity_and_allowed"] == [] and z["beats_popularity_but_excluded"] == ["honest_toy"]
    # the audit stored in the result is used when none is passed; with neither, nothing is labelled
    assert LK.exclude_from_prospective(dict(result, leakage_audit=audit))["splits"]["toy_time"]["prospective_summary"] == ps
    assert "prospective_summary" not in LK.exclude_from_prospective(result)["splits"]["toy_time"]
    # the report labels the rows and names the excluded scorers
    from dig.eval import report as R
    line = R.prospective_line(out["splits"]["toy_time"])
    assert "Cleared and above popularity" in line and "`honest_toy`" in line and "`leaky_toy` (contaminated)" in line
    assert "None can be made here" in R.prospective_line(out["splits"]["toy_zero"])
    md = R.leakage({"splits": {}, "leakage_audit": audit})
    assert "| honest_toy | none declared or detected by these checks |" in md and "| leaky_toy | contaminated |" in md
    assert "Duplicate studies.** Not checked" in md and "`pubmedbert` (training cutoff: not published; used by text_toy)" in md
    assert "no leakage" not in md.lower()


def test_the_real_registry_audit():
    _, missing = LK.registered()
    a = LK.run_audit()
    assert set(a["splits"]) == set(LK.SPLIT_INFO) and a["not_importable"] == missing
    s = a["scorers"]
    for k in ("time_split_genes", "time_split_indications"):
        assert s["popularity"]["splits"][k]["prospective_claim_allowed"] is True
    assert s["literature"]["splits"]["time_split_genes"]["status"] == LK.CONTAMINATED
    assert s["node2vec"]["splits"]["time_split_genes"]["status"] == LK.CONTAMINATED
    assert s["rwr"]["splits"]["time_split_genes"]["status"] == LK.NOT_CLEARED          # current interactome: needs review
    assert s["ot2021_literature"]["splits"]["time_split_genes"]["prospective_claim_allowed"] is True
    assert not any(v["prospective_claim_allowed"] for o in s.values() for k, v in o["splits"].items()
                   if k in ("zero_shot_disease", "random_edge"))
    assert a["checks"]["literature_counts"]["declared"][-1] == "literature"
    assert a["checks"]["tuning_on_test_labels"]["deviations"][-1]["scorer"] == "(benchmark)"
    if "ensemble_stacker" in s:                                   # the Phase 5 scorers need the `learn` extra
        for n in ("text_gene_centroid", "text_disease_gene", "ensemble_borda", "ensemble_stacker"):
            assert s[n]["splits"]["time_split_genes"]["status"] == LK.CONTAMINATED, n
        assert any("cross-fitted" in r for r in s["ensemble_stacker"]["splits"]["time_split_indications"]["reasons"])
        assert not any("2026 PubTator" in r for r in s["ensemble_stacker"]["splits"]["time_split_indications"]["reasons"])
        assert any("2026 PubTator" in r for r in s["ensemble_stacker"]["splits"]["time_split_genes"]["reasons"])
        assert s["pathnet"]["splits"]["time_split_genes"]["status"] == LK.NOT_CLEARED
        assert "DIM" in a["checks"]["tuning_on_test_labels"]["modules"]["dig.v3.pathnet"]
    else:
        assert all(v.startswith("not importable: ") for v in missing.values()) and "pathnet" in missing


def test_the_command_prints_json_without_any_data():
    r = subprocess.run([sys.executable, "-m", "dig.eval.leakage"], capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr[-2000:]
    a = json.loads(r.stdout)
    assert {"method", "splits", "scorers", "checks", "limits", "not_importable", "evaluation_kinds_absent"} <= set(a)
    assert "popularity" in a["scorers"]
