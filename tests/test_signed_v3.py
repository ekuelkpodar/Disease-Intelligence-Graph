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
