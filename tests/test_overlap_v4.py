"""Layer overlap and leave-one-layer-out on a toy set with hand-worked answers."""
from dig.multiplex.layers import from_edges, from_sets
from dig.v4 import overlap as ov

IDS = ["d0", "d1", "d2", "d3", "d4"]


def _layers():
    # genes: d0-d1 strong, d0-d2 weak; d3, d4 have no gene data
    genes = from_edges("genes", "Genes", IDS, [("d0", "d1", 3.0), ("d0", "d2", 1.0)], 3, "curated", outside_table="zero", cutoff=1.0)
    # phenotypes: d0-d2 strong, d0-d1 weak, d3-d4
    phen = from_edges("phenotypes", "Phenotypes", IDS, [("d0", "d2", 0.9), ("d0", "d1", 0.35), ("d3", "d4", 0.5)], 3, "curated",
                      outside_table="below_cutoff", cutoff=0.3)
    onto = from_sets("ontology", "Ancestry", IDS, {d: {d, "root"} for d in IDS}, 3, "ontology")
    return [genes, phen, onto]


def test_co_coverage_counts():
    cc = ov.co_coverage(_layers())
    assert cc["keys"] == ["genes", "phenotypes", "ontology"]
    assert cc["counts"] == [[3, 3, 3], [3, 5, 5], [3, 5, 5]]


def test_neighbour_overlap_is_matched_to_diseases_in_both_layers():
    r = {(x["a"], x["b"]): x for x in ov.neighbour_overlap(_layers())}
    gp = r[("genes", "phenotypes")]
    # d0: {d1, d2} in both -> 1; d1: {d0} and {d0} -> 1; d2: {d0} and {d0} -> 1
    assert gp["diseases_in_both"] == 3 and gp["diseases_compared"] == 3 and gp["mean_jaccard"] == 1.0
    go = r[("genes", "ontology")]
    # ontology lists everything; restricted to the three diseases with gene data: d0 {d1,d2} vs {d1,d2}; d1 {d0} vs {d0,d2}; d2 {d0} vs {d0,d1}
    assert go["diseases_in_both"] == 3 and abs(go["mean_jaccard"] - (1 + 0.5 + 0.5) / 3) < 1e-9


def test_ranking_and_leave_one_out_on_matched_diseases():
    genes, phen, _ = _layers()
    # d0 with both layers: d1 = mean(genes pct of 3.0 = 1.0, phen pct of 0.35), d2 = mean(genes pct of 1.0 = 0.5, phen pct of 0.9 = 1.0)
    assert ov.ranked([genes], 0) == [1, 2] and ov.ranked([phen], 0) == [2, 1]
    lo = ov.leave_one_out([genes, phen], sample=10)
    assert lo["status"] == "computed" and lo["eligible_diseases"] == 3 and lo["sampled"] == 3 and lo["layers"] == ["genes", "phenotypes"]
    rows = {r["removed"]: r for r in lo["rows"]}
    assert rows["genes"]["diseases"] == 3 and rows["phenotypes"]["diseases"] == 3
    # the same two neighbours are ranked either way, so the top lists overlap fully
    assert rows["genes"]["mean_top_overlap"] == 1.0 and rows["genes"]["top_entries_no_longer_ranked"] == 0
    # percentiles: genes 3.0 -> 1.0, 1.0 -> 0.5; phenotypes 0.9 -> 1.0, 0.35 -> 1/3. For d0: d2 = 0.75, d1 = 2/3.
    assert ov.ranked([genes, phen], 0) == [2, 1]
    assert rows["genes"]["share_top1_changed"] == 0.0             # phenotypes alone also put d2 first
    assert abs(rows["phenotypes"]["share_top1_changed"] - 1 / 3) < 1e-9     # genes alone put d1 first, for d0 only
    assert rows["phenotypes"]["median_rank_move"] == 0.5          # four followed entries move by 1, 1, 0, 0
    assert ov.leave_one_out([genes])["status"] == "not available"


def test_threshold_rows_from_the_retained_table():
    t = {x["layer"]: x for x in ov.threshold(_layers())}
    assert [r["pairs"] for r in t["phenotypes"]["rows"]] == [3, 2, 2, 1, 1] and t["phenotypes"]["measure"] == "IDF-cosine"
    assert [(r["threshold"], r["pairs"], r["diseases"]) for r in t["genes"]["rows"]] == [(1, 2, 3), (2, 1, 2), (3, 1, 2), (5, 0, 0)]
    assert "ontology" not in t


def test_report_text_and_declared_shared_input():
    s = ov.overlap(_layers(), generated="2026-01-01T00:00:00+00:00", sample=10)
    assert s["schema"] == "dig-overlap/1" and s["shared_input"] == []
    md = ov.overlap_md(s)
    assert "not validation" in md and "None declared" in md and "| **genes** | 3 | 3 | 3 |" in md
    path = from_edges("pathways", "Pathways", IDS, [("d0", "d1", 0.5)], 3, "curated", outside_table="below_cutoff", cutoff=0.3)
    s2 = ov.overlap([*_layers(), path], sample=10)
    assert [x["layers"] for x in s2["shared_input"]] == [["pathways", "genes"]]
    assert "Synthetic fixture data" in ov.overlap_md({**s, "synthetic": True})


def test_equal_scores_are_ordered_by_coverage_then_row():
    # d1 and d2 both score 1.0 against d0. d2 is measured in both layers (coverage 1.0); d1 has no data in layer b, so
    # that layer is left out for it (coverage 0.5). The better-covered neighbour comes first, as in the app.
    a = from_edges("a", "A", IDS, [("d0", "d1", 1.0), ("d0", "d2", 1.0)], 3, "curated", outside_table="zero", cutoff=1.0)
    b = from_edges("b", "B", IDS, [("d0", "d2", 1.0)], 3, "curated", outside_table="zero", cutoff=1.0)
    assert ov.ranked([a], 0) == [1, 2]                      # same score, same coverage: by row
    assert ov.ranked([a, b], 0) == [2, 1]
