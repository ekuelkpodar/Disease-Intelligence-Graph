"""v4 M4 retrieval evaluation: set validation, metric known answers, abstention accounting, blocked systems, markdown.

Everything here runs on toy data, without `data/` and without model weights. The two tests at the end check the
committed query set against the real disease table and are skipped when the table is absent.
"""
from __future__ import annotations

import copy
import json
import re

import pytest

from dig.v4 import retrieval_eval as rv

DISEASES = {
    "D:1": {"id": "D:1", "name": "alpha disease", "synonyms": ["AD1", "first disease"], "definition": "A toy disease of the alpha kind."},
    "D:2": {"id": "D:2", "name": "beta disease", "synonyms": [], "definition": "A toy disease with symptoms."},
    "D:3": {"id": "D:3", "name": "gamma disease", "synonyms": ["third disease"], "definition": None},
    "D:4": {"id": "D:4", "name": "non-delta disease", "synonyms": [], "definition": None},
}


def q(qid, category, text, relevant=(), acceptable=(), excluded=(), abstain=False, split="eval", **more):
    return {"id": qid, "category": category, "text": text, "relevant": list(relevant), "acceptable": list(acceptable),
            "excluded": list(excluded), "expect_abstain": abstain, "note": "", "split": split, **more}


def toy_set() -> dict:
    return {"schema": rv.SCHEMA_SET, "review_status": "drafted by an AI assistant; not yet reviewed by a domain expert",
            "queries": [q("q1", "synonym", "first disease", ["D:1"], in_template=True, exact_label=True),
                        q("q2", "synonym", "the second one", ["D:2"], in_template=False, exact_label=False),
                        q("q3", "abbreviation", "AD1", ["D:1"], ["D:2"]),
                        q("q4", "negation", "disease but not beta", [], ["D:1"], ["D:2"]),
                        q("q5", "unsupported", "how do I treat alpha disease", [], ["D:1"], abstain=True),
                        q("q6", "unsupported", "zzzz", abstain=True)],
            "tuning": [q("t1", "synonym", "third disease", ["D:3"], split="tuning")]}


def check(qset, diseases=DISEASES):
    return rv.validate(qset, diseases, min_queries=0, min_per_category=0)


# ------------------------------------------------------------------------------------------------ validation
def test_valid_toy_set_gives_counts():
    counts = check(toy_set())
    assert counts["eval"] == 6 and counts["tuning"] == 1
    assert counts["by_category"]["synonym"] == 2 and counts["by_category"]["paraphrase"] == 0


def test_unknown_category_is_rejected():
    s = toy_set()
    s["queries"][0]["category"] = "typo"
    with pytest.raises(rv.SetError, match="q1: unknown category 'typo'"):
        check(s)


def test_id_missing_from_the_disease_table_is_rejected():
    s = toy_set()
    s["queries"][1]["relevant"] = ["D:99"]
    with pytest.raises(rv.SetError, match="q2: not in the disease table: D:99"):
        check(s)
    check(s, diseases=None)                                   # without a table the id cannot be checked


def test_query_in_both_splits_is_rejected():
    s = toy_set()
    s["tuning"][0]["text"] = "  FIRST   disease "             # same query as q1 after case and space folding
    with pytest.raises(rv.SetError, match="t1: the same query text is in both splits"):
        check(s)


def test_other_set_rules():
    s = toy_set()
    s["tuning"] = [q(f"t{i}", "synonym", f"tuning query {i}", ["D:3"], split="tuning") for i in range(rv.MAX_TUNING + 1)]
    with pytest.raises(rv.SetError, match="at most 10"):
        check(s)
    s = toy_set()
    s["queries"][5]["relevant"] = ["D:1"]                     # expects abstention and names a relevant disease
    with pytest.raises(rv.SetError, match="q6: a query that expects abstention"):
        check(s)
    s = toy_set()
    s["queries"][0]["split"] = "tuning"
    with pytest.raises(rv.SetError, match="q1: split is 'tuning'"):
        check(s)
    s = toy_set()
    s["queries"][0]["exact_label"] = False                    # "first disease" IS a synonym of D:1
    with pytest.raises(rv.SetError, match="q1: exact_label is False but the disease table gives True"):
        check(s)
    s = toy_set()
    s["queries"][0]["relevant_names"] = ["wrong name"]
    with pytest.raises(rv.SetError, match="q1: relevant_names do not match"):
        check(s)
    with pytest.raises(rv.SetError, match="at least 60") as e:
        rv.validate(toy_set(), DISEASES)                      # the real minimums apply by default
    assert "category paraphrase has 0 evaluation queries; at least 8" in str(e.value)


def test_flags_are_whole_word_matches():
    assert rv.in_text("AD1", "Alpha disease. Also called: AD1, first disease.")
    assert not rv.in_text("ms", "A toy disease with symptoms.")          # "ms" inside "symptoms" is not a match
    assert rv.flags("first disease", ["D:1"], DISEASES) == (True, True)
    assert rv.flags("toy disease", ["D:1"], DISEASES) == (True, False)   # in the definition, not a label
    assert rv.flags("unrelated", ["D:1"], DISEASES) == (False, False)
    assert rv.flags("anything", [], DISEASES) == (None, None)


# ------------------------------------------------------------------------------------------------ metric known answers
def test_recall_and_mrr_on_a_hand_computed_ranking():
    ranking = ["a", "b", "c", "d", "e", "f"]
    assert rv.recall_at(ranking, ["c"], 1) == 0.0
    assert rv.recall_at(ranking, ["c"], 5) == 1.0
    assert rv.reciprocal_rank(ranking, ["c"]) == pytest.approx(1 / 3)
    assert rv.first_rank(ranking, ["c"]) == 3
    # two relevant diseases, at ranks 2 and 6: the denominator is min(|relevant|, k)
    assert rv.recall_at(ranking, ["b", "f"], 1) == 0.0
    assert rv.recall_at(ranking, ["b", "f"], 5) == 0.5
    assert rv.recall_at(ranking, ["b", "f"], 10) == 1.0
    assert rv.reciprocal_rank(ranking, ["b", "f"]) == 0.5
    assert rv.reciprocal_rank(ranking, ["zz"]) == 0.0 and rv.first_rank(ranking, ["zz"]) is None
    assert rv.reciprocal_rank(ranking, ["f"], depth=5) == 0.0          # beyond the depth counts as not found
    assert rv.reciprocal_rank([], ["a"]) == 0.0 and rv.recall_at([], ["a"], 10) == 0.0


def test_summarise_is_deterministic_and_bounded():
    a = rv.summarise([1.0, 0.0, 1.0, 1.0])
    assert a == rv.summarise([1.0, 0.0, 1.0, 1.0])
    assert a["n"] == 4 and a["mean"] == 0.75 and 0.0 <= a["lo"] <= 0.75 <= a["hi"] <= 1.0
    assert rv.summarise([1.0, 1.0]) == {"n": 2, "mean": 1.0, "lo": 1.0, "hi": 1.0}
    assert rv.summarise([]) == {"n": 0, "mean": None, "lo": None, "hi": None}


def R(ids, abstained=False):
    return {"ids": list(ids), "scores": [1.0 - 0.1 * i for i in range(len(ids))], "abstained": abstained}


def toy_run():
    """Two systems on the toy set. Hand-computed expectations are in the tests below."""
    queries = toy_set()["queries"]
    lexical = {"q1": R(["D:1", "D:2"]), "q2": R([], abstained=True), "q3": R(["D:1"]), "q4": R(["D:2", "D:1"]),
               "q5": R(["D:1"]), "q6": R([], abstained=True)}
    dense = {"q1": R(["D:2", "D:1"]), "q2": R(["D:3", "D:4", "D:2"]), "q3": R(["D:2", "D:3", "D:1"]), "q4": R(["D:1", "D:3"]),
             "q5": R(["D:3", "D:1"]), "q6": R(["D:4"])}
    ran = {"lexical": {"info": {"kind": "lexical", "abstention_rule": "abstains when it returns nothing"}, "rankings": lexical},
           "dense": {"info": {"kind": "dense", "abstention_rule": rv.NO_RULE,
                              "model": {"model_id": "toy/model", "revision": "abc"}}, "rankings": dense}}
    not_run = {"sapbert": {"status": rv.BLOCKED_ENCODER, "reason": "weights are not installed",
                           "command": rv.COMMAND, "model": {"model_id": "cambridgeltl/SapBERT", "revision": "0906"}},
               "embeddinggemma-biomed": {"status": rv.PENDING_ACCESS, "reason": "gated", "command": "none"}}
    return queries, rv.evaluate(queries, ran, not_run, {i: r["name"] for i, r in DISEASES.items()})


def test_evaluate_known_answers_per_category():
    _, res = toy_run()
    lex, den = res["systems"]["lexical"], res["systems"]["dense"]
    # synonym: q1 and q2. lexical finds q1 at rank 1 and abstains on q2; dense has them at ranks 2 and 3.
    assert lex["metrics"]["synonym"]["n"] == 2
    assert lex["metrics"]["synonym"]["recall@1"]["mean"] == 0.5 and lex["metrics"]["synonym"]["mrr"]["mean"] == 0.5
    assert den["metrics"]["synonym"]["recall@1"]["mean"] == 0.0 and den["metrics"]["synonym"]["recall@5"]["mean"] == 1.0
    assert den["metrics"]["synonym"]["mrr"]["mean"] == pytest.approx((1 / 2 + 1 / 3) / 2, abs=1e-4)
    # "all" pools the three queries with a relevant disease (q1, q2, q3); q4 to q6 have none
    assert lex["metrics"]["all"]["n"] == 3 and lex["metrics"]["all"]["mrr"]["mean"] == pytest.approx(2 / 3, abs=1e-4)
    assert den["metrics"]["all"]["mrr"]["mean"] == pytest.approx((1 / 2 + 1 / 3 + 1 / 3) / 3, abs=1e-4)
    assert lex["metrics"]["unsupported"]["n"] == 0 and lex["metrics"]["unsupported"]["mrr"]["mean"] is None
    # acceptable hit @10: q4 has no relevant disease but an acceptable one, found by both
    assert lex["metrics"]["negation"]["n"] == 0 and lex["metrics"]["negation"]["acceptable_hit@10"] == {"n": 1, "mean": 1.0, "lo": 1.0, "hi": 1.0}
    # strata over synonym and abbreviation queries that carry the flag
    assert lex["strata"]["exact_label=true"]["n"] == 1 and lex["strata"]["exact_label=true"]["mrr"]["mean"] == 1.0
    assert lex["strata"]["exact_label=false"]["n"] == 1 and lex["strata"]["exact_label=false"]["mrr"]["mean"] == 0.0


def test_paired_difference_against_the_lexical_baseline():
    _, res = toy_run()
    assert res["systems"]["lexical"]["vs_baseline"] is None
    d = res["systems"]["dense"]["vs_baseline"]["all"]
    assert d["n"] == 3
    assert d["recall@1"]["mean"] == pytest.approx(-2 / 3, abs=1e-4)                      # 0 - 1, 0 - 0, 0 - 1
    assert d["mrr"]["mean"] == pytest.approx(((1 / 2 - 1) + (1 / 3 - 0) + (1 / 3 - 1)) / 3, abs=1e-4)


def test_abstention_and_exclusion_accounting():
    _, res = toy_run()
    lex, den = res["systems"]["lexical"]["abstention"], res["systems"]["dense"]["abstention"]
    # lexical abstains on one of the two unsupported questions (q6) and wrongly on one of four answerable ones (q2)
    assert lex["unsupported"]["n"] == 2 and lex["unsupported"]["abstained"] == 1 and lex["unsupported"]["abstained_share"] == 0.5
    assert lex["answerable"]["n"] == 4 and lex["answerable"]["wrongly_abstained"] == 1
    assert lex["unsupported"]["naming_a_disease"] == 1 and lex["unsupported"]["named_disease_at_1"] == 1
    assert lex["unsupported"]["top1_score"]["n"] == 1                     # the abstained query has no top-1 score
    # a system without a rule gets no abstention count, only its scores, and no threshold
    assert den["rule"] == rv.NO_RULE and den["threshold"] == "none chosen"
    assert den["unsupported"]["abstained"] is None and den["unsupported"]["abstained_share"] is None
    assert den["answerable"]["wrongly_abstained"] is None
    assert den["unsupported"]["top1_score"]["n"] == 2 and den["unsupported"]["named_disease_at_1"] == 0
    # exclusion (q4, "not beta"): lexical ranks the excluded disease first; dense does not return it at all
    assert res["systems"]["lexical"]["exclusion"] == {"n": 1, "excluded_at_1": 1, "excluded_at_1_share": 1.0,
                                                      "excluded_in_top10": 1, "excluded_in_top10_share": 1.0}
    assert res["systems"]["dense"]["exclusion"]["excluded_at_1"] == 0 and res["systems"]["dense"]["exclusion"]["excluded_in_top10"] == 0


def test_per_query_rows():
    queries, res = toy_run()
    assert [r["id"] for r in res["per_query"]] == [x["id"] for x in queries]
    row = res["per_query"][1]["systems"]
    assert row["lexical"] == {"rank": None, "top1": None, "top1_name": None, "top1_score": None, "abstained": True}
    assert row["dense"]["rank"] == 3 and row["dense"]["top1"] == "D:3" and row["dense"]["top1_name"] == "gamma disease"
    assert set(row) == {"lexical", "dense"}                                # systems that did not run have no row


def _numbers(node) -> list:
    if isinstance(node, bool):
        return []
    if isinstance(node, int | float):
        return [node]
    if isinstance(node, dict):
        return [x for v in node.values() for x in _numbers(v)]
    if isinstance(node, list):
        return [x for v in node for x in _numbers(v)]
    return []


def test_a_blocked_system_has_its_reason_and_no_numbers():
    _, res = toy_run()
    sap, gemma = res["systems"]["sapbert"], res["systems"]["embeddinggemma-biomed"]
    assert sap["status"] == "blocked: query encoder not available offline" and sap["reason"] == "weights are not installed"
    assert gemma["status"] == "Pending model access"
    for d in (sap, gemma):
        assert not {"metrics", "strata", "vs_baseline", "abstention", "exclusion"} & set(d)
        assert _numbers(d) == []


def toy_result() -> dict:
    queries, res = toy_run()
    return {"schema": rv.SCHEMA_RESULT, "generated": "2026-01-01T00:00:00+00:00", "status": "toy", "command": rv.COMMAND,
            "query_set": {"path": "toy.json", "sha256": "0" * 64, "schema": rv.SCHEMA_SET,
                          "review_status": toy_set()["review_status"], "queries": len(queries),
                          "by_category": {"synonym": 2}, "tuning_queries": 1, "tuning_use": "not used",
                          "kinds": {"negation": {"exclusion": 1}}},
            "constants": {"ks": list(rv.KS), "depth": rv.DEPTH, "bootstrap": rv.N_BOOT, "seed": rv.SEED,
                          "baseline": rv.BASELINE, "interval": "percentile bootstrap over queries, 95%"},
            "disease_table": {"diseases": 4, "source_version": "toy"},
            "systems": res["systems"], "per_query": res["per_query"],
            "exact_search": {"rule": "toy rule", "systems": {}, "over_threshold": [], "measured_bottleneck": None},
            "leakage": ["toy leakage note"], "caveats": ["toy caveat"], "machine": {"cpus": 1}, "seconds": 0.0}


def test_markdown_says_unreviewed_and_gives_blocked_systems_no_numbers():
    md = rv.retrieval_md(toy_result())
    assert "not yet reviewed" in md
    assert "No threshold was chosen" in md and "toy leakage note" in md and "toy caveat" in md
    assert "Nothing may be tuned on the evaluation queries" in md
    blocked = [ln for ln in md.splitlines() if ln.startswith(("| sapbert |", "| embeddinggemma-biomed |"))]
    assert blocked, "systems that did not run must still be listed"
    for ln in blocked:
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if cells[1] in (rv.BLOCKED_ENCODER, rv.PENDING_ACCESS):            # the systems table: status, model, no result
            assert cells[1:] in ([rv.BLOCKED_ENCODER, "cambridgeltl/SapBERT @ 0906", "none", "not applicable"],
                                 [rv.PENDING_ACCESS, "none", "none", "not applicable"])
        else:                                                              # a results table: every cell says "not run"
            assert set(cells[1:]) == {"not run"}
            assert not re.search(r"\d", " ".join(cells[1:]))
    assert "**sapbert**: blocked: query encoder not available offline. weights are not installed" in md
    assert "**embeddinggemma-biomed**: Pending model access" in md
    # a system that ran does have numbers, and they are the ones in the JSON
    assert "| lexical | 0.50 (0.00 to 1.00) |" in md


def test_markdown_is_built_from_the_json_alone():
    res = toy_result()
    before = rv.retrieval_md(res)
    changed = copy.deepcopy(res)
    changed["systems"]["lexical"]["metrics"]["synonym"]["mrr"] = {"n": 2, "mean": 0.1234, "lo": 0.0, "hi": 0.9}
    after = rv.retrieval_md(changed)
    assert "0.12 (0.00 to 0.90)" in after and "0.12 (0.00 to 0.90)" not in before
    assert rv.retrieval_md(json.loads(json.dumps(res))) == before         # survives a round trip through JSON


def test_rank_name_match_on_a_toy_index():
    from dig.semantic.lexical import LexicalIndex
    lex = LexicalIndex([{**r, "type": "disease"} for r in DISEASES.values()])
    out = rv.rank_name_match(lex, ["d:1", "First Disease", "non-delta disease", "nothing like it"])
    assert [r["ids"] for r in out] == [["D:1"], ["D:1"], ["D:4"], []]
    assert [r["abstained"] for r in out] == [False, False, False, True]


# ------------------------------------------------------------------------------------------------ the committed set
def _table():
    from dig.config import PROCESSED
    f = PROCESSED / "nodes_disease.parquet"
    if not f.exists():
        pytest.skip("needs data/processed/nodes_disease.parquet")
    from dig.embeddings import records
    return {r["id"]: r for r in records.load("disease", ())[0]}


def test_committed_set_passes_the_checks_that_need_no_table():
    s = rv.load_set()
    counts = rv.validate(s)
    assert s["review_status"] == "drafted by an AI assistant; not yet reviewed by a domain expert"
    assert counts["eval"] >= 60 and min(counts["by_category"].values()) >= 8 and 0 < counts["tuning"] <= 10
    assert all(x["split"] == "eval" for x in s["queries"]) and all(x["split"] == "tuning" for x in s["tuning"])
    assert all(x["expect_abstain"] for x in s["queries"] if x["category"] == "unsupported")


def test_committed_set_matches_the_real_disease_table():
    diseases = _table()
    s = rv.load_set()
    rv.validate(s, diseases)                                  # ids exist, names match, both flags recomputed
    import polars as pl

    from dig.config import PROCESSED
    xf, af = PROCESSED / "xref_index.parquet", PROCESSED / "mondo_alt_ids.parquet"
    if not (xf.exists() and af.exists()):
        pytest.skip("needs the cross-reference and alternative-id tables")
    xref = dict(pl.read_parquet(xf).select("xref", "mondo_id").iter_rows())
    alt = dict(pl.read_parquet(af).select("old_id", "mondo_id").iter_rows())
    for x in [*s["queries"], *s["tuning"]]:
        if x.get("kind") == "xref":
            assert xref[x["text"]] in x["relevant"], x["id"]
        if x.get("kind") == "alt_id":
            assert alt[x["text"]] in x["relevant"] and x["text"] not in diseases, x["id"]
