"""Known answers for the pathway enrichment map (dig/v3/enrichment_map.py). Synthetic sets only."""
import numpy as np
from scipy.stats import hypergeom

from dig.v3 import enrichment_map as em


def test_bh_known_values():
    """p = 0.01, 0.02, 0.03, 0.5 with n = 4: q = 0.04, 0.04, 0.04, 0.5 (the step-up keeps the smallest tail)."""
    assert np.allclose(em.bh(np.array([0.03, 0.5, 0.01, 0.02])), [0.04, 0.5, 0.04, 0.04])
    assert len(em.bh(np.array([]))) == 0


def _toy():
    """100 genes g0..g99. Pathway A = g0..g9, B = g5..g14 (half of each overlaps), C = g50..g59,
    tiny = 2 genes (below MIN_SIZE), huge = all 100 genes (kept for the universe, inside MAX_SIZE)."""
    g = [f"g{i}" for i in range(100)]
    return {"A": set(g[0:10]), "B": set(g[5:15]), "C": set(g[50:60]), "tiny": set(g[98:100]), "huge": set(g)}


def test_family_keeps_the_universe_and_drops_pathways_outside_the_size_limits():
    universe, tested = em.family(_toy())
    assert len(universe) == 100 and set(tested) == {"A", "B", "C", "huge"}
    _, small = em.family(_toy(), max_size=50)
    assert "huge" not in small


def test_enrich_matches_the_hypergeometric_tail_by_hand():
    """Disease genes g0..g7 plus one gene outside the universe. In A: 8 of 10; in B: 3 (g5, g6, g7); in C: 0.
    P(X >= 8) for N = 100, K = 10, n = 8 is the hand value below; the outside gene is not counted."""
    universe, tested = em.family(_toy())
    genes = {f"g{i}" for i in range(8)} | {"not_annotated"}
    e = em.enrich(genes, universe, tested)
    assert e["genes"] == 9 and e["genes_in_universe"] == 8 and e["tested"] == 4
    by = {r["pathway"]: r for r in e["rows"]}
    want = hypergeom.sf(7, 100, 10, 8)
    assert abs(by["A"]["p"] - want) < 1e-18 and by["A"]["overlap"] == 8 and by["A"]["size"] == 10
    assert abs(by["A"]["expected"] - 0.8) < 1e-12 and by["A"]["genes"] == sorted(f"g{i}" for i in range(8))
    assert "C" not in by and "huge" not in by           # no overlap; and a pathway holding every gene cannot be enriched
    assert e["rows"][0]["pathway"] == "A"               # strongest first
    assert abs(by["A"]["q"] - want * 4) < 1e-18         # smallest of four p-values


def test_enrich_needs_the_minimum_overlap_even_when_significant():
    universe, tested = em.family(_toy())
    e = em.enrich({"g0", "g1"}, universe, tested, min_overlap=3, q_max=1.1)
    assert e["rows"] == []
    assert em.enrich({"g0", "g1"}, universe, tested, min_overlap=2, q_max=1.1)["rows"][0]["pathway"] == "A"


def test_links_use_the_overlap_coefficient_of_the_full_sets():
    """A and B share 5 of 10 genes: coefficient 0.5, linked. A and C share none. A inside huge: 10 / 10 = 1."""
    _, tested = em.family(_toy())
    links = em.overlap_links(["A", "B", "C"], tested)
    assert links == [("A", "B", 0.5, 5)]
    assert em.overlap_links(["A", "B"], tested, min_coef=0.51) == []
    assert ("A", "huge", 1.0, 10) in em.overlap_links(["A", "huge"], tested)


def test_clusters_are_components_numbered_by_size():
    cl = em.clusters(["A", "B", "C", "D"], [("B", "C", 0.6, 3), ("C", "D", 0.7, 4)])
    assert cl == {"B": 0, "C": 0, "D": 0, "A": 1}
    assert em.clusters(["A"], []) == {"A": 0} and em.clusters([], []) == {}


def test_analyse_counts_and_the_attention_reminder():
    """Three diseases with more and more genes in A: the summary counts them and reports the rank correlation
    between enriched pathways and disease genes."""
    paths = _toy()
    diseases = {"d1": {f"g{i}" for i in range(3)} | {f"g{i}" for i in range(60, 63)},
                "d2": {f"g{i}" for i in range(8)},
                "d3": {f"g{i}" for i in range(15)},
                "d0": {"g70"}}
    rows, links, s = em.analyse(diseases, paths)
    assert s["diseases"] == 4 and s["universe_genes"] == 100 and s["pathways_tested"] == 4 and s["pathways"] == 5
    assert s["per_disease"]["d0"]["pathways"] == 0 and s["per_disease"]["d3"]["pathways"] == 2
    assert {(r["disease"], r["pathway"]) for r in rows} >= {("d2", "A"), ("d3", "A"), ("d3", "B")}
    assert {"disease": "d3", "a": "A", "b": "B", "coef": 0.5, "shared": 5} in links
    assert s["per_disease"]["d3"]["clusters"] == 1 and s["links"] == len(links) and s["enrichment_rows"] == len(rows)
    assert s["diseases_with_a_pathway"] == sum(1 for v in s["per_disease"].values() if v["pathways"])
    assert s["pathways_vs_genes_spearman"] is not None and s["pathways_vs_genes_spearman"] > 0
    assert s["genes_outside_universe_share"] == 0.0
