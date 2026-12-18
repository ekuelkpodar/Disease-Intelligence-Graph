"""Roadmap R4 step 1: the specificity filter for metabolite-disease colocalisation, on a table with a known answer."""
from math import comb

import polars as pl
import pytest

from dig.v3 import metabolite_links as L


def _pairs():
    rows = []
    # 100 regions. Trait DENSE colocalises with BIG in every region (K = n = N = 100).
    rows += [("DENSE", "BIG", f"1:{i}", 1) for i in range(100)]
    # Trait SPEC has 10 regions and shares all of them with disease RARE, whose only regions those are.
    rows += [("SPEC", "RARE", f"1:{i}", 1) for i in range(10)]
    # DENSE also touches RARE in 2 of RARE's 10 regions: no more than chance for a trait that is everywhere.
    rows += [("DENSE", "RARE", "1:0", -1), ("DENSE", "RARE", "1:1", 1)]
    # the same region reported twice must count once
    rows += [("SPEC", "RARE", "1:0", 1)]
    return pl.DataFrame(rows, schema=["trait", "disease", "region", "vote"], orient="row")


def test_specific_pairs_known_values():
    sp = {(r["trait"], r["disease"]): r for r in L.specific_pairs(_pairs()).to_dicts()}
    spec, dense_rare, dense_big = sp[("SPEC", "RARE")], sp[("DENSE", "RARE")], sp[("DENSE", "BIG")]
    assert (spec["k"], spec["K"], spec["n"], spec["N"]) == (10, 10, 10, 100)
    assert spec["p"] == pytest.approx(1 / comb(100, 10), rel=1e-6)          # all 10 of 10 by chance
    assert spec["expected"] == pytest.approx(1.0) and spec["keep"] and spec["direction"] == 1
    # a trait present in every region overlaps any disease with certainty: p = 1, never kept
    assert dense_rare["p"] == pytest.approx(1.0) and not dense_rare["keep"]
    assert dense_big["p"] == pytest.approx(1.0) and not dense_big["keep"]
    assert dense_rare["direction"] == 0 and dense_rare["direction_share"] == pytest.approx(0.5)     # one up, one down


def test_one_region_is_never_kept_and_direction_needs_agreement():
    rows = [("T", "D", "1:0", -1)] + [("U", "E", f"2:{i}", -1) for i in range(4)] + [("U", "E", "2:4", 1)]
    rows += [("X", "F", f"3:{i}", 1) for i in range(60)]                     # filler so the universe is large
    sp = {(r["trait"], r["disease"]): r for r in L.specific_pairs(pl.DataFrame(rows, schema=["trait", "disease", "region", "vote"], orient="row")).to_dicts()}
    assert not sp[("T", "D")]["keep"] and sp[("T", "D")]["k"] == 1
    assert sp[("U", "E")]["keep"] and sp[("U", "E")]["direction"] == -1 and sp[("U", "E")]["direction_share"] == pytest.approx(0.8)


def test_regions_from_lead_variants():
    pairs = pl.DataFrame({"trait": ["T", "T", "T"], "disease": ["D", "D", "D"], "vote": [1, 1, 1], "studyLocusId": ["a", "b", "c"]})
    lead = pl.DataFrame({"studyLocusId": ["a", "b", "c"], "variantId": ["1_1500000_A_G", "1_1999999_C_T", "HLA_x_A_G"]})
    out = L.regions(pairs, lead)
    assert out["region"].to_list() == ["1:1", "1:1"]                          # same megabase; the odd contig is dropped


def test_textbook_and_empty():
    sp = L.specific_pairs(_pairs())
    t = L.textbook(sp, {"SPEC": "spec measurement"}, [("spec measurement", "RARE", "rare disease", 1), ("spec measurement", "NONE", "x", 1)])
    assert t[0]["kept"] and t[0]["rank"] == 1 and t[0]["direction_matches"] and t[0]["diseases_kept"] == 1
    assert not t[1]["found"] and not t[1]["kept"]
    assert L.specific_pairs(pl.DataFrame(schema={"trait": pl.Utf8, "disease": pl.Utf8, "region": pl.Utf8, "vote": pl.Int8})).is_empty()


def test_report_says_what_is_kept_and_what_is_not_done(monkeypatch):
    from dig.v3 import index as IX
    sp = L.specific_pairs(_pairs())
    tb = L.textbook(sp, {"SPEC": "spec measurement"}, [("spec measurement", "RARE", "rare disease", 1), ("spec measurement", "NONE", "x", 1)])
    s = {"method": {"region_bp": L.REGION_BP, "min_regions": L.MIN_REGIONS, "q_max": L.Q_MAX, "direction_share": L.DIRECTION_SHARE, "test": "t"},
         "input": {"colocalisation_rows": 113, "rows_with_a_region": 113, "regions": 100, "traits": 2, "diseases": 2},
         "pairs": {"tested": 3, "kept": 1, "kept_share": 1 / 3, "one_region_only": 0, "traits_with_a_kept_pair": 1,
                   "diseases_with_a_kept_pair": 1, "kept_per_trait_median": 1.0, "kept_per_trait_max": 1,
                   "direction": {"raises_risk": 1, "lowers_risk": 0, "mixed": 0}},
         "textbook": tb, "not_done": ["trait -> ChEBI map (R4 licence gate)"]}
    got = {}
    monkeypatch.setattr(IX, "write_md", lambda name, text: got.update({name: text}))
    IX.metabolite_links_md(s)
    md = got["metabolite_links"]
    assert "keeps 1 of 3 trait-disease pairs" in md and "keeps 1 of 2 textbook" in md and "They are not in the" in md
    assert "| spec measurement | rare disease | yes | 10 | 1.0 |" in md and "| spec measurement | x | no | not found |" in md
    assert "not Mendelian randomisation" in md and "leaky on the time split" in md
