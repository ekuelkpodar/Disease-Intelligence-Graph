"""Known answers for the pathway enrichment map (dig/v3/enrichment_map.py). Synthetic sets only."""
import numpy as np
import polars as pl
import pytest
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


def _toy_graph(tmp_path, monkeypatch):
    """A graph folder, a module table and report folders under tmp_path; returns the report folder."""
    import dig.eval.common as C
    g = [f"G{i}" for i in range(60)]
    e = [("D1", "CAUSED_BY_GENE", x, 1.0, ["OMIM"]) for x in g[:6]]
    e += [("D1", "GWAS_LOCUS", g[6], 0.9, ["OpenTargets"]), ("D1", "GWAS_LOCUS", g[7], 0.2, ["OpenTargets"])]   # G7 is below L2G 0.5
    e += [("D1", "CAUSED_BY_GENE", g[8], 1.0, ["CTD"])]                       # local-only support: never used
    e += [("D1c", "CAUSED_BY_GENE", g[9], 1.0, ["OMIM"])]                     # a subtype's gene is inherited by D1
    e += [("D2", "CAUSED_BY_GENE", x, 1.0, ["OMIM"]) for x in (g[40], g[45], g[50])]
    e += [(x, "PARTICIPATES_IN", "REACT:P1", None, ["Reactome"]) for x in g[:10]]
    e += [(x, "PARTICIPATES_IN", "REACT:P2", None, ["Reactome"]) for x in g[:6] + g[20:22]]
    e += [(x, "PARTICIPATES_IN", "REACT:P3", None, ["Reactome"]) for x in g[30:60]]
    e += [(x, "PARTICIPATES_IN", "REACT:TINY", None, ["Reactome"]) for x in g[:3]]         # under the size limit
    e += [("D1c", "IS_A", "D1", None, ["MONDO"])]
    E = pl.DataFrame({"subject": [r[0] for r in e], "predicate": [r[1] for r in e], "object": [r[2] for r in e],
                      "score": [r[3] for r in e], "sources": [r[4] for r in e]},
                     schema_overrides={"score": pl.Float64, "sources": pl.List(pl.Utf8)})
    (tmp_path / "data" / "graph").mkdir(parents=True)
    E.write_parquet(tmp_path / "data" / "graph" / "edges.parquet")
    ids = ["D1", "D1c", "D2", "REACT:P1", "REACT:P2", "REACT:P3", "REACT:TINY", *g]
    pl.DataFrame({"id": ids, "name": [f"name of {i}" for i in ids]}).write_parquet(tmp_path / "data" / "graph" / "nodes.parquet")
    (tmp_path / "reports" / "netsci").mkdir(parents=True)
    pl.DataFrame({"disease": ["D1", "D2"]}).write_parquet(tmp_path / "reports" / "netsci" / "disease_modules.parquet")
    v3 = tmp_path / "reports" / "v3"
    monkeypatch.setattr(em, "DATA", tmp_path / "data")
    monkeypatch.setattr(em, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(em, "V3", v3)
    monkeypatch.setattr(C, "V3", v3)
    return v3


def test_run_on_a_toy_graph_gives_the_hand_counted_pathways_and_writes_the_report(tmp_path, monkeypatch):
    """Known answer, end to end. D1's usable genes are G0-G6 (its own, at L2G >= 0.5, from a shippable source) and
    G9 (from its subtype): 8 genes, all in the universe of 42 genes with a pathway. P1 holds all 8 and P2 holds 6
    of them; P3 holds none; the tiny pathway is not tested. P2 has 6 of its 8 genes in P1, so the two are linked.
    D2's 3 genes are all in P3, which is far too large for that to be surprising."""
    import json
    v3 = _toy_graph(tmp_path, monkeypatch)
    s = em.run()
    assert s["universe_genes"] == 42 and s["pathways"] == 4 and s["pathways_tested"] == 3
    assert s["diseases"] == 2 and s["diseases_with_a_pathway"] == 1
    assert s["per_disease"]["D1"] == {"genes": 8, "genes_in_universe": 8, "pathways": 2, "clusters": 1}
    assert s["per_disease"]["D2"]["pathways"] == 0 and s["per_disease"]["D2"]["genes"] == 3
    assert s["local_only_filter"]["edges_dropped"] == 1 and s["local_only_filter"]["by_source"] == {"CTD": 1}
    rows = pl.read_parquet(v3 / "enrichment_map.parquet").sort("pathway")
    assert rows["pathway"].to_list() == ["REACT:P1", "REACT:P2"] and rows["overlap"].to_list() == [8, 6]
    assert rows["name"].to_list() == ["name of REACT:P1", "name of REACT:P2"] and rows["disease_name"][0] == "name of D1"
    assert rows["genes"][0].to_list() == ["G0", "G1", "G2", "G3", "G4", "G5", "G6", "G9"]              # no G7, no G8
    assert rows["p"][0] == pytest.approx(hypergeom.sf(7, 42, 10, 8)) and rows["p"][1] == pytest.approx(hypergeom.sf(5, 42, 8, 8))
    edges = pl.read_parquet(v3 / "enrichment_map_edges.parquet")
    assert edges.select("a", "b", "shared").rows() == [("REACT:P1", "REACT:P2", 6)] and edges["coef"][0] == pytest.approx(6 / 8)
    assert json.loads((v3 / "enrichment_map.json").read_text())["enrichment_rows"] == 2
    md = (v3 / "enrichment_map.md").read_text()
    assert "| D1 | 8 | 2 | 1 |" in md and "not a\nresult about mechanism" in md


def test_run_stops_without_a_graph_and_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(em, "DATA", tmp_path / "data")
    monkeypatch.setattr(em, "V3", tmp_path / "v3")
    with pytest.raises(SystemExit, match="needs data/graph/edges.parquet"):
        em.run()
    assert not (tmp_path / "v3").exists()
