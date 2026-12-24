"""Research gaps export on a toy set with hand-counted answers."""
import polars as pl
import pytest

from dig.multiplex.layers import from_edges, from_sets
from dig.v4 import gaps

IDS = ["d0", "d1", "d2", "d3", "d4", "d5"]
FAM = ["a", "a", "a", "b", "b", None]


def _layers():
    genes = from_edges("genes", "Shared genes", IDS, [("d0", "d1", 2.0), ("d3", "d4", 1.0)], 2, "curated", outside_table="zero", cutoff=1.0)
    onto = from_sets("ontology", "Ancestry", IDS, {d: {d, "root"} for d in IDS}, 2, "ontology")
    return [onto, genes]


def _att():
    return pl.DataFrame({"id": ["d0", "d1", "d2", "d3", "d4"], "papers": [0, 5, 120, 0, 10_000], "genes": [0, 3, 1, 0, 7],
                         "concept_shared": [False, True, False, False, False]})


def test_paper_bins_are_fixed_and_zero_is_its_own_group():
    assert [gaps.paper_bin(n) for n in (0, 1, 9, 10, 99, 100, 999, 1000, 9999, 10_000, 10**7)] == [0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    assert gaps.bin_labels() == ["no mapped count", "1 to 9", "10 to 99", "100 to 999", "1,000 to 9,999", "10,000 or more"]


def test_payload_counts_and_denominators():
    p = gaps.gaps_payload(IDS, FAM, _layers(), _att(), generated="2026-01-01T00:00:00+00:00")
    assert p["schema"] == "dig-gaps/1" and p["diseases"] == 6 and len(p["ids_digest"]) == 64
    g = next(x for x in p["layers"] if x["key"] == "genes")
    assert g["has"] == "110110" and g["with_data"] == 4 and g["class"] == "biological" and g["absent_means"] == "unknown"
    a = p["attention"]
    assert a["papers"] == [0, 5, 120, 0, 10_000, 0] and a["bin"] == [0, 1, 3, 0, 5, 0] and a["shared"] == "010000"
    assert a["denominators"] == {"diseases": 6, "with_a_mapped_count": 3, "no_mapped_count": 3, "not_in_attention_table": 1,
                                 "count_shared_with_another_disease": 1}
    assert {x["what"] for x in p["not_available"]} == {"source diversity by database", "age of evidence"}


def test_summary_by_family_and_markdown():
    s = gaps.summary(gaps.gaps_payload(IDS, FAM, _layers(), _att(), generated="2026-01-01T00:00:00+00:00"))
    fam = {r["family"]: r for r in s["families"]}
    assert fam["a"] == {"family": "a", "diseases": 3, "with_no_biological_layer": 1, "with_all_biological_layers": 2,
                        "by_layer": {"ontology": 3, "genes": 2}, "no_mapped_paper_count": 1, "median_papers_among_counted": 62.5}
    assert fam["uncategorised"]["diseases"] == 1 and fam["uncategorised"]["median_papers_among_counted"] is None
    assert s["by_number_of_biological_layers"] == {"0": 2, "1": 4} and s["biological_layers"] == ["genes"]
    md = gaps.gaps_md(s)
    assert "not proof of novelty" in md and "| a | 3 | 1 | 2 | 1 | 62 |" in md and "none counted" in md
    assert "age of evidence" in md and "Synthetic" not in md
    assert "Synthetic fixture data: not a result." in gaps.gaps_md({**s, "synthetic": True})


def test_missing_attention_table_is_not_invented():
    p = gaps.gaps_payload(IDS, FAM, _layers(), None)
    assert p["attention"]["status"] == "not available" and "papers" not in p["attention"] and p["family"] == FAM
    md = gaps.gaps_md(gaps.summary(p))
    assert "Not available: reports/v2/attention.parquet is not part of this build." in md


def test_a_layer_on_another_disease_order_is_refused():
    other = from_sets("x", "X", list(reversed(IDS)), {"d0": {"a"}}, 2)
    with pytest.raises(ValueError, match="different disease order"):
        gaps.gaps_payload(IDS, FAM, [other], None)
