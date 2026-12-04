"""Known-answer tests for v3 Phase 2 (dig/v3/direction.py, dig/v3/signed.py). No project data needed.

Toy signed-directed graph (6 genes):
    A -(+)-> B -(+)-> D -(-)-> E        F isolated from A
    A -(-)-> C -(-)-> D
An inhibitor of A (seed A = -1) gives B = -1, C = +1, D = -1 by both shortest paths (agreement 1), E = +1, F unreached.
"""
import numpy as np
import polars as pl

from dig.v3.direction import action_sign, resolve
from dig.v3.signed import SignedGraph, consistency, enrichment, label, signed_reach

NET = pl.DataFrame({"source": ["A", "A", "B", "C", "D", "F"], "target": ["B", "C", "D", "D", "E", "E"],
                    "sign": [1, -1, 1, -1, -1, 1]}, schema_overrides={"sign": pl.Int8})


def _graph():
    return SignedGraph(NET)


def test_signed_reach_counts_and_depths():
    G = _graph()
    n = len(G.genes)
    P0, N0 = np.zeros((n, 1)), np.zeros((n, 1))
    N0[G.ix["A"], 0] = 1
    dist, P, N = signed_reach(G.Apos, G.Aneg, P0, N0)
    got = {g: (int(dist[G.ix[g], 0]), int(P[G.ix[g], 0]), int(N[G.ix[g], 0])) for g in G.genes}
    assert got == {"A": (0, 0, 1), "B": (1, 0, 1), "C": (1, 1, 0), "D": (2, 0, 2), "E": (3, 2, 0), "F": (-1, 0, 0)}
    dist2, _, _ = signed_reach(G.Apos, G.Aneg, P0, N0, max_depth=2)
    assert dist2[G.ix["E"], 0] == -1


def test_signed_reach_ambiguous_gene_has_half_agreement():
    net = NET.with_columns(pl.when(pl.col("source") == "C").then(1).otherwise(pl.col("sign")).cast(pl.Int8).alias("sign"))
    G = SignedGraph(net)
    n = len(G.genes)
    P0, N0 = np.zeros((n, 1)), np.zeros((n, 1))
    N0[G.ix["A"], 0] = 1
    _, P, N = signed_reach(G.Apos, G.Aneg, P0, N0)
    assert (P[G.ix["D"], 0], N[G.ix["D"], 0]) == (1, 1)            # one path each way: sign 0


def test_consistency_and_labels():
    G = _graph()
    targets = {"inhA": [("A", -1)], "agoA": [("A", 1)], "bindA": [("A", 0)]}
    risk = {"X": {"E": 1, "B": -1}, "Y": {"E": -1, "F": 1}, "Z": {"F": 1}}
    score, n, agree = consistency(G, risk, ["X", "Y", "Z"], ["inhA", "agoA", "bindA"], targets)
    # inhA pushes E up (+1) and B down (-1): X (E risk-up, B risk-down) is worsened, Y (E protective) is helped
    assert score[0, 0] == -1 and n[0, 0] == 2
    assert score[1, 0] == 1 and n[1, 0] == 1                        # F is unreachable from A
    assert score[0, 1] == 1 and score[1, 1] == -1                    # the agonist is the mirror image
    assert np.isnan(score[2, 0]) and np.isnan(score[:, 2]).all()     # no informative gene / no signed seed
    assert agree[0, 0] == 1.0
    lab = label(score, n)
    assert lab[0, 0] == "likely_harmful" and lab[1, 0] == "likely_therapeutic" and lab[2, 0] == "direction_unknown"
    assert label(score, n, min_genes=2)[1, 0] == "direction_unknown"


def test_path_has_requested_sign_and_is_shortest():
    G = _graph()
    p = G.path([("A", -1)], "E", +1)
    assert p[0][0] == "A" and p[-1][0] == "E" and len(p) == 4
    assert np.prod([s for _, s in p]) == 1
    assert G.path([("A", -1)], "E", -1) is None                      # every path to E is +1
    assert G.path([("A", -1)], "F", 1) is None


def test_enrichment_odds_ratio():
    lab = np.array([["likely_harmful"] * 4 + ["likely_therapeutic"] * 4])
    y = np.array([[True, True, True, False, True, False, False, False]])
    r = enrichment(lab, y, np.ones_like(y), "likely_harmful", "likely_therapeutic")
    assert r["rate_a"] == 0.75 and r["rate_b"] == 0.25
    assert abs(r["odds_ratio"] - (3.5 / 1.5) / (1.5 / 3.5)) < 1e-9   # Haldane-corrected
    assert r["pairs_a"] == 4 and r["pairs_b"] == 4


def test_action_sign_and_resolve():
    assert action_sign("INHIBITOR") == -1 and action_sign("agonist") == 1
    assert action_sign("BINDING AGENT") == 0 and action_sign(None) == 0
    v = pl.DataFrame({"disease": ["d"] * 4 + ["e"] * 2, "gene": ["g"] * 4 + ["h"] * 2, "vote": [1, 1, 1, -1, 1, -1]},
                     schema_overrides={"vote": pl.Int8})
    r = {(d, g): x for d, g, x, _ in resolve(v).iter_rows()}
    assert r == {("d", "g"): 0, ("e", "h"): 0}                       # 3 of 4 => |sum|/n = 0.5 < 2/3
    v2 = v.with_columns(pl.Series("w", [1.0, 1.0, 1.0, 0.1, 1.0, 1.0]))
    assert {(d, g): x for d, g, x, _ in resolve(v2, "w").iter_rows()}[("d", "g")] == 1


def test_outcome_comparison_direction():
    from dig.v3.signed import _ab
    assert _ab("contraindication") == ("likely_harmful", "likely_therapeutic")      # not caught by "indication"
    assert _ab("faers_adverse_event_excl_indicated") == ("likely_harmful", "likely_therapeutic")
    assert _ab("approved_indication") == _ab("time_split_indication") == ("likely_therapeutic", "likely_harmful")


# ---------------------------------------------------------------- roadmap R3 (dig/v3/signed_r3.py)
def test_merge_signed_drops_pairs_the_sources_disagree_on():
    from dig.v3.signed_r3 import merge_signed
    a = pl.DataFrame({"source": ["A", "A", "B"], "target": ["B", "C", "C"], "sign": [1, -1, 1]})
    b = pl.DataFrame({"source": ["A", "A", "C", "D"], "target": ["B", "C", "D", "D"], "sign": [1, 1, -1, 1]})
    m, st = merge_signed({"x": a, "y": b})
    # A->B agrees in both; A->C disagrees and is dropped; B->C and C->D come from one source; D->D is a self-loop
    assert m.select("source", "target", "sign", "n_sources").rows() == [("A", "B", 1, 2), ("B", "C", 1, 1), ("C", "D", -1, 1)]
    assert st["conflicting_pairs_dropped"] == 1 and st["edges_in_more_than_one_source"] == 1 and st["genes"] == 4


def test_signed_walks_count_every_route():
    from dig.v3.signed_r3 import signed_walks
    G = _graph()
    n = len(G.genes)
    P0, N0 = np.zeros((n, 1)), np.zeros((n, 1))
    N0[G.ix["A"], 0] = 1                                             # an inhibitor of A
    P, N = signed_walks(G.Apos, G.Aneg, P0, N0, max_len=3)
    got = {g: (int(P[G.ix[g], 0]), int(N[G.ix[g], 0])) for g in G.genes}
    # same counts as the shortest-path rule on this graph without cycles: D is reached twice, both "down"
    assert got == {"A": (0, 1), "B": (0, 1), "C": (1, 0), "D": (0, 2), "E": (2, 0), "F": (0, 0)}
    # a positive feedback edge D -> B adds longer walks, which the shortest-path rule ignores
    loop = pl.concat([NET, pl.DataFrame({"source": ["D"], "target": ["B"], "sign": [1]}, schema_overrides={"sign": pl.Int8})])
    L = SignedGraph(loop)
    P0, N0 = np.zeros((len(L.genes), 1)), np.zeros((len(L.genes), 1))
    N0[L.ix["A"], 0] = 1
    P, N = signed_walks(L.Apos, L.Aneg, P0, N0, max_len=3)
    assert (int(P[L.ix["B"], 0]), int(N[L.ix["B"], 0])) == (0, 3)      # A->B, and A->B->D->B, A->C->D->B


def test_walk_consistency_and_coverage_known_answer():
    from dig.v3.signed_r3 import consistency_walks, coverage
    G = _graph()
    risk = {"dis1": {"D": 1, "E": 1, "Z": 1}, "dis2": {"F": 1}}       # Z is not in the graph; F cannot be reached
    targets = {"inhibA": [("A", -1)], "noSign": [("A", 0)]}
    score, n = consistency_walks(G, risk, ["dis1", "dis2"], ["inhibA", "noSign"], targets, max_len=3)
    # inhibA: D goes down (protective, +1), E goes up (harmful, -1): mean 0 over 2 informative genes
    assert score[0, 0] == 0 and n[0, 0] == 2 and np.isnan(score[1, 0]) and n[:, 1].tolist() == [0, 0]
    c = coverage(G, risk, ["dis1", "dis2"], ["inhibA", "noSign"], targets, n)
    assert c["directed_risk_genes"] == 4 and c["directed_risk_genes_in_graph"] == 3
    assert c["signed_drug_targets"] == 1 and c["signed_drug_targets_in_graph"] == 1
    assert c["pairs"] == 4 and c["pairs_scored"] == 1 and c["median_informative_genes_when_scored"] == 2
    assert c["pairs_reaching_half_of_the_disease_genes"] == 1 and c["diseases_with_any_scored_pair"] == 1


def test_evaluate_applies_the_pass_rule_fixed_in_advance():
    from dig.v3 import signed_r3 as R
    G = _graph()
    risk = {"up": {"D": 1}, "down": {"D": -1}}                         # inhibiting A lowers D: good for "up", bad for "down"
    targets = {"inhibA": [("A", -1)]}
    out = R.evaluate(G, "shortest", risk, targets, outcome_pairs=lambda ds: {"contraindication": {("inhibA", "down")}},
                     time_split=lambda lab, computed, dix, rix: {"ci": [1.2, 3.0]})
    assert out["labels"] == {"likely_therapeutic": 1, "likely_harmful": 1, "direction_unknown": 0}
    assert out["validation"]["contraindication"]["rate_a"] == 1.0 and out["coverage"]["pairs_scored"] == 2
    assert R.passes({"time_split_indication": {"ci": [1.2, 3.0]}, "contraindication": {"ci": [1.1, 9.0]}})
    assert not R.passes({"time_split_indication": {"ci": [1.2, 3.0]}, "contraindication": {"ci": [0.9, 9.0]}})
    assert not R.passes({"time_split_indication": {"ci": [1.2, 3.0]}})        # an outcome that was not computed fails


def test_signed_r3_report_states_what_was_and_was_not_tested(tmp_path, monkeypatch):
    from dig.v3 import index as IX
    from dig.v3 import signed_r3 as R
    G = _graph()
    ev = R.evaluate(G, "walks", {"up": {"D": 1}, "down": {"D": -1}}, {"inhibA": [("A", -1)]},
                    outcome_pairs=lambda ds: {"contraindication": {("inhibA", "down")}},
                    time_split=lambda lab, computed, dix, rix: {"odds_ratio": 1.0, "ci": [0.5, 2.0], "pairs_a": 1, "pairs_b": 1})
    s = {"params": {"max_depth_shortest": 3, "max_len_walks": 4, "pass_on": list(R.PASS_ON)},
         "settings": {"signor/walks": {"graph": "signor", "variant": "walks", "edges": 6, "genes": 6, **ev}},
         "settings_tried": 1, "settings_passing": [], "extra_signed_sources": [], "merged": None}
    got = {}
    monkeypatch.setattr(IX, "write_md", lambda name, text: got.update({name: text}))
    IX.signed_r3_md(s)
    md = got["signed_r3"]
    assert "None of the 1 settings passes" in md and "cannot test whether a larger graph helps" in md
    assert "| signor | walks | 6 | 2 (100.0%) | 1 / 1 |" in md
