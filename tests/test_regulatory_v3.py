"""Known-answer tests for v3 Phase 3a (dig/v3/regulatory.py) on synthetic parquet files. No project data needed.

Locus L1 (chr1): variant at 100 (PP 0.6) and at 300 (PP 0.4).
Enhancers: b1/G1 [90,110) 0.8, b2/G1 [95,105) 0.9, b1/G2 [290,310) 0.7, b2/G2 [500,600) 0.99, b1/G3 [100,120) 0.7.
=> support(L1,G1) = 0.6*0.9 = 0.54 via b2; (L1,G2) = 0.4*0.7 = 0.28 via b1; (L1,G3) = 0.6*0.7 = 0.42 via b1.
=> PP mass: b1 = 1.0 (both variants), b2 = 0.6.  Coverage: b1 = [90,120) + [290,310) = 50 bp; b2 = 10 + 100 = 110 bp.
"""
import duckdb
import polars as pl
import pytest

import dig.v3.regulatory as R


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    loc = pl.DataFrame({"studyLocusId": ["L1"], "studyId": ["S1"], "chromosome": ["1"], "studyType": ["gwas"],
                        "locus": [[{"variantId": "1_100_A_G", "posteriorProbability": 0.6, "is95CredibleSet": True},
                                   {"variantId": "1_300_A_G", "posteriorProbability": 0.4, "is95CredibleSet": True},
                                   {"variantId": "1_105_A_G", "posteriorProbability": 0.0, "is95CredibleSet": True}]]})
    e2g = pl.DataFrame({"biosampleId": ["b1", "b2", "b1", "b2", "b1"], "geneId": ["G1", "G1", "G2", "G2", "G3"],
                        "chromosome": ["1"] * 5, "start": [90, 95, 290, 500, 100], "end": [110, 105, 310, 600, 120],
                        "score": [0.8, 0.9, 0.7, 0.99, 0.7]})
    loc.write_parquet(tmp_path / "cs.parquet")
    e2g.write_parquet(tmp_path / "e2g.parquet")
    monkeypatch.setattr(R, "CS", tmp_path / "cs.parquet")
    monkeypatch.setattr(R, "E2G", tmp_path / "e2g.parquet")
    return duckdb.connect()


def test_locus_gene_support_and_best_biosample(synthetic):
    lg, lb = R._chrom(synthetic, "1", pl.DataFrame({"studyLocusId": ["L1"]}))
    got = {g: (round(s, 6), b, n) for _, g, s, n, b in lg.sort("geneId").iter_rows()}
    assert got == {"G1": (0.54, "b2", 1), "G2": (0.28, "b1", 1), "G3": (0.42, "b1", 1)}
    assert {b: round(m, 6) for _, b, m in lb.sort("biosampleId").iter_rows()} == {"b1": 1.0, "b2": 0.6}


def test_coverage_merges_overlapping_intervals(synthetic):
    c = {b: round(v * 3.1e9) for b, v in R.coverage(synthetic).iter_rows()}
    assert c == {"b1": 50, "b2": 110}


def test_propagate_max(monkeypatch):
    monkeypatch.setattr(R.nc, "ancestors", lambda: {"child": {"parent"}, "child2": {"parent"}})
    d = pl.DataFrame({"disease": ["child", "child2"], "gene": ["G", "G"], "v": [0.2, 0.7]})
    out = {(a, g): v for a, g, v in R.propagate_max(d, "gene", "v").iter_rows()}
    assert out == {("child", "G"): 0.2, ("child2", "G"): 0.7, ("parent", "G"): 0.7}
