"""v4 multiplex similarity: layers, fusion with coverage, concordance quadrants, on inputs with known answers."""
import numpy as np
import pytest

from dig.multiplex import (
    concordance_pairs,
    from_sets,
    from_vectors,
    fuse_pair,
    fused_neighbours,
    quadrant,
    rank_fusion,
    snf,
)
from dig.multiplex.concordance import summary
from dig.multiplex.fusion import compare
from dig.multiplex.metrics import layer_overlap, participation

IDS = ["d0", "d1", "d2", "d3", "d4"]


def _gene_layer():
    #  d0 {a,b}  d1 {a,b,c}  d2 {c}  d3 {} (no data)  d4 {z}
    return from_sets("genes", "Shared genes", IDS, {"d0": {"a", "b"}, "d1": {"a", "b", "c"}, "d2": {"c"}, "d4": {"z"}}, k=2)


def test_jaccard_layer_known_values():
    la = _gene_layer()
    assert la.has.tolist() == [True, True, True, False, True]
    assert IDS[la.nbr[0, 0]] == "d1" and la.raw[0, 0] == pytest.approx(2 / 3)
    assert la.nbr[0, 1] == -1 and (la.nbr[4] == -1).all()                 # d4 has data but shares nothing
    assert [IDS[j] for j in la.nbr[1]] == ["d0", "d2"] and la.raw[1, 1] == pytest.approx(1 / 3)
    # percentile among the stored values {2/3, 2/3, 1/3, 1/3}: the two pairs get 1.0 and 0.5
    assert la.pair(0, 1) == {"score": 1.0, "available": True, "below_top_k": False}
    assert la.pair(1, 2)["score"] == pytest.approx(0.5)
    assert la.pair(0, 2) == {"score": 0.0, "available": True, "below_top_k": True}       # measured, nothing shared
    assert la.pair(0, 3) == {"score": None, "available": False, "below_top_k": False}    # d3 has no data: not zero
    assert la.summary()["diseases_with_data"] == 4


def test_vector_layer_and_exact_scores_outside_top_k():
    ang = np.deg2rad([0, 10, 80, 170])
    V = np.c_[np.cos(ang), np.sin(ang)].astype(np.float32)
    la = from_vectors("sem", "Semantic", IDS, ["d0", "d1", "d2", "d4"], V, k=1)
    assert la.has.tolist() == [True, True, True, False, True] and IDS[la.nbr[0, 0]] == "d1" and IDS[la.nbr[4, 0]] == "d2"
    assert la.raw[0, 0] == pytest.approx(np.cos(np.deg2rad(10)), abs=1e-6)
    p = la.pair(0, 4)                                                       # not a top-1 neighbour either way: scored exactly
    assert p["below_top_k"] and p["score"] == 0.0                           # cos 170 deg is below every stored value
    assert la.pair(0, 3)["available"] is False


def test_fusion_formula_coverage_and_insufficient_evidence():
    parts = {"x": {"score": 0.8, "available": True}, "y": {"score": 0.2, "available": True}, "z": {"score": None, "available": False}}
    f = fuse_pair(parts, {"x": 3, "y": 1, "z": 4})
    assert f["score"] == pytest.approx((3 * 0.8 + 1 * 0.2) / 4) and f["coverage"] == pytest.approx(4 / 8)
    assert f["layers_available"] == 2 and f["contributions"]["z"] is None
    # the missing layer does not pull the score down: same score without it
    assert fuse_pair({k: parts[k] for k in "xy"}, {"x": 3, "y": 1})["score"] == pytest.approx(f["score"])
    none = fuse_pair({"z": parts["z"]}, {})
    assert none["score"] is None and none["insufficient_evidence"] and none["coverage"] == 0
    assert fuse_pair(parts, {"x": 0, "y": 0, "z": 0})["score"] is None      # zero denominator
    with pytest.raises(ValueError):
        fuse_pair(parts, {"x": -1})


def test_fused_neighbours_and_rank_fusion():
    g = _gene_layer()
    s = from_sets("pheno", "Shared phenotypes", IDS, {"d0": {"p"}, "d2": {"p"}, "d3": {"p", "q"}}, k=2, evidence="curated")
    nb = fused_neighbours([g, s], 0, k=5)
    assert {r["id"] for r in nb} == {"d1", "d2", "d3"}
    by = {r["id"]: r for r in nb}
    assert by["d1"]["coverage"] == pytest.approx(0.5) and by["d1"]["score"] == 1.0        # only the gene layer has data for d1
    assert by["d2"]["coverage"] == 1.0                                                    # both layers measured d0-d2
    assert by["d3"]["coverage"] == pytest.approx(0.5)
    assert [r["id"] for r in fused_neighbours([g, s], 0, weights={"pheno": 0})] == ["d1"]
    rf = rank_fusion([g, s], 0)
    assert rf[0]["layers_used"] == ["genes", "pheno"] and {r["id"] for r in rf} == {"d1", "d2", "d3"}
    c = compare([g, s], 0, 3)
    assert c["layers"]["genes"]["available"] is False and c["fused"]["coverage"] == 0.5 and c["weights_are"] == "equal"
    assert "exploratory" in compare([g, s], 0, 3, {"genes": 2})["weights_are"]


def test_quadrants_and_concordance_pairs():
    assert [quadrant(*p) for p in [(0.9, 0.9), (0.9, 0.1), (0.1, 0.9), (0.1, 0.1)]] == ["A", "B", "C", "D"]
    g = _gene_layer()
    ang = np.deg2rad([0, 5, 90, 180])
    sem = from_vectors("sem", "Semantic", IDS, ["d0", "d1", "d2", "d4"], np.c_[np.cos(ang), np.sin(ang)].astype(np.float32), k=1)
    pairs = concordance_pairs(sem, g, background=10, seed=0)
    assert set(pairs["a"]) | set(pairs["b"]) <= {"d0", "d1", "d2", "d4"}     # d3 lacks gene data: never plotted
    row = {(r["a"], r["b"]): r for r in pairs.to_dicts()}
    assert row[("d0", "d1")]["quadrant"] == "A" and row[("d0", "d1")]["origin"] == "both"
    assert not pairs["approx"].any()                                        # both layers can score any pair exactly
    s = summary(pairs, sem, g)
    assert s["diseases_with_both"] == 4 and sum(s["by_quadrant"].values()) == pairs.height


def test_layer_overlap_and_participation():
    g = _gene_layer()
    same = layer_overlap(g, g)
    assert same["jaccard"] == 1.0 and same["shared"] == 2
    other = from_sets("o", "Other", IDS, {"d0": {"q"}, "d2": {"q"}, "d1": {"r"}}, k=2)
    assert layer_overlap(g, other)["jaccard"] == 0.0
    p = participation([g, other])
    assert p[0] == pytest.approx(1.0) and p[1] == pytest.approx(0.0) and np.isnan(p[3])   # d0: one edge in each layer


def test_snf_keeps_block_structure():
    rng = np.random.default_rng(0)
    block = np.kron(np.eye(2), np.ones((5, 5)))
    mats = [np.clip(block + rng.normal(0, 0.3, block.shape), 0, None) for _ in range(3)]
    mats = [(m + m.T) / 2 for m in mats]
    F = snf(mats, K=3, t=10)
    np.fill_diagonal(F, 0)
    inside, across = F[:5, :5].sum() + F[5:, 5:].sum(), F[:5, 5:].sum() * 2
    assert np.allclose(F, F.T) and inside > 3 * across
    with pytest.raises(ValueError):
        snf([np.ones((3, 3)), np.ones((4, 4))])


def test_from_edges_keeps_missing_apart_from_zero():
    from dig.multiplex.layers import from_edges
    ids = ["a", "b", "c", "d"]
    la = from_edges("g", "genes", ids, [("a", "b", 3.0), ("b", "c", 1.0), ("a", "zz", 9.0)], k=2)
    assert la.has.tolist() == [True, True, True, False]
    assert la.pair(0, 1)["score"] == 1.0 and la.pair(1, 2)["score"] == 0.5      # percentiles of the two stored weights
    assert la.pair(0, 2) == {"score": 0.0, "available": True, "below_top_k": True}
    assert la.pair(0, 3) == {"score": None, "available": False, "below_top_k": False}
    # a disease known to have data, with no edge, is available and scores 0
    lb = from_edges("g", "genes", ids, [("a", "b", 3.0)], k=2, has={"a", "b", "d"})
    assert lb.pair(0, 3)["available"] and lb.pair(0, 3)["score"] == 0.0 and not lb.pair(0, 2)["available"]


def test_pairs_matches_pair_one_by_one():
    import numpy as np

    from dig.multiplex.layers import from_edges, from_sets
    ids = [f"d{i}" for i in range(6)]
    sets = {"d0": {1, 2, 3}, "d1": {2, 3, 4}, "d2": {3}, "d3": {9}, "d4": {1, 2, 3, 4}}
    for la in (from_sets("s", "sets", ids, sets, k=1), from_edges("e", "edges", ids, [("d0", "d1", 1.0), ("d1", "d2", 2.0)], k=1)):
        i, j = np.triu_indices(len(ids), 1)
        score, avail, below = la.pairs(i, j)
        for n, (a, b) in enumerate(zip(i.tolist(), j.tolist(), strict=True)):
            one = la.pair(a, b)
            assert one["available"] == avail[n] and one["below_top_k"] == below[n]
            assert (one["score"] is None and np.isnan(score[n])) or abs(one["score"] - score[n]) < 1e-9
