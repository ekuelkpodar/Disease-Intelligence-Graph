"""Cross-country comorbidity replication (roadmap R7): known answers on hand-made tables. No project data needed."""
import polars as pl
import pytest

from dig.v3 import replication as r


def _w(rows):
    return pl.DataFrame(rows, schema=["A", "B", "lo", "rr", "hi"], orient="row")


def test_westergaard_status_uses_either_order_and_never_guesses_from_missing_values():
    w = _w([("A01", "B01", 1.2, 2.0, 3.0), ("B01", "A01", 0.5, 0.7, 0.9),      # one order above 1 -> reproduced
            ("A01", "C01", 0.2, 0.5, 0.8), ("C01", "A01", 0.1, 0.5, 0.9),      # both below 1 -> opposite
            ("B01", "C01", 0.8, 1.0, 1.3),                                      # interval spans 1 -> inconclusive
            ("D01", "A01", None, None, None), ("A01", "D01", 0.2, 0.4, 0.6),   # one order unknown -> not "opposite"
            ("E01", "E01", 2.0, 3.0, 4.0)])                                     # a code with itself is dropped
    got = {(i, j): (s, n) for i, j, s, n in r.westergaard_pairs(w).select("i", "j", "dk_status", "dk_orders").iter_rows()}
    assert got == {("A01", "B01"): ("reproduced", 2), ("A01", "C01"): ("opposite", 2),
                   ("B01", "C01"): ("inconclusive", 1), ("A01", "D01"): ("inconclusive", 2)}
    rr = dict(r.westergaard_pairs(w).select(pl.concat_str("i", "j"), pl.col("dk_log_rr").exp()).iter_rows())
    assert rr["A01B01"] == pytest.approx((2.0 * 0.7) ** 0.5)                    # geometric mean over the two orders


def test_siggaard_status():
    s = pl.DataFrame({"D1": ["A01", "B01", "A01"], "D2": ["B01", "A01", "C01"], "RR": [0.5, 1.4, 0.9]})
    assert dict(r.siggaard_pairs(s).select(pl.concat_str("i", "j"), "dk2_status").iter_rows()) == {
        "A01B01": "reproduced", "A01C01": "opposite"}


def test_pair_replication_counts_and_comparison_rate():
    at = pl.DataFrame({"i": ["A01", "A01", "B01", "A01"], "j": ["B01", "C01", "C01", "Z99"],
                       "or_mh": [4.0, 2.0, 3.0, 5.0], "backbone": [True, False, False, True]})
    dk = pl.DataFrame({"i": ["A01", "A01", "B01", "C01", "A01"], "j": ["B01", "C01", "C01", "Z99", "Q00"],
                       "dk_status": ["reproduced", "opposite", "reproduced", "inconclusive", "reproduced"],
                       "dk_log_rr": [1.0, -1.0, 0.5, 0.0, 2.0], "dk_orders": [2, 2, 1, 1, 2]})
    dk2 = pl.DataFrame({"i": ["A01"], "j": ["B01"], "dk2_status": ["reproduced"]})
    joined, s = r.pair_replication(at, dk, dk2)
    w = s["westergaard"]
    assert w["all_significant"] == {"reproduced": 2, "opposite": 1, "inconclusive": 0, "not_listed": 1, "pairs": 4,
                                    "listed": 3, "reproduced_share_of_listed": 2 / 3, "opposite_share_of_listed": 1 / 3}
    assert (w["backbone"]["reproduced"], w["backbone"]["listed"], w["backbone"]["not_listed"]) == (1, 1, 1)
    # the comparison group is Danish pairs over Austrian codes that are not Austrian pairs: C01-Z99 only (Q00 is no Austrian code)
    assert (w["danish_pairs_not_austrian"]["listed"], w["danish_pairs_not_austrian"]["reproduced"]) == (1, 0)
    assert w["austrian_vs_not"]["table"] == [[2, 1], [0, 1]]
    assert s["siggaard"]["all_significant"]["reproduced"] == 1 and s["siggaard"]["all_significant"]["not_listed"] == 3
    assert s["both_tables"] == {"reproduced_in_both": 1, "listed_in_neither": 1}
    assert w["size_rank_correlation"]["pairs"] == 3 and w["size_rank_correlation"]["spearman"] == pytest.approx(1.0)  # ranks 3,1,2 on both sides
    assert joined.filter(pl.col("j") == "Z99")["dk_status"].to_list() == ["not listed"]


def test_community_rule_on_a_planted_structure():
    # community 1: six codes whose 15 pairs are all reproduced; community 2: six codes, none reproduced;
    # pairs across the two are half reproduced. Community 3 has too few listed pairs to be tested.
    one, two = [f"A0{k}" for k in range(6)], [f"B0{k}" for k in range(6)]
    comm = pl.DataFrame({"icd": one + two + ["C00", "C01"], "age": ["40-49"] * 14, "community": [1] * 6 + [2] * 6 + [3] * 2})
    rows = [(a, b, "reproduced") for k, a in enumerate(one) for b in one[k + 1:]]
    rows += [(a, b, "opposite") for k, a in enumerate(two) for b in two[k + 1:]]
    rows += [(a, b, "reproduced" if (x + y) % 2 == 0 else "inconclusive") for x, a in enumerate(one) for y, b in enumerate(two)]
    rows += [("C00", "C01", "reproduced")]
    dk = pl.DataFrame(rows, schema=["i", "j", "dk_status"], orient="row")
    at = pl.DataFrame({"i": [p[0] for p in rows[:15]], "j": [p[1] for p in rows[:15]]})
    s = r.community_replication(comm, dk, at)
    by = {x["community"]: x for x in s["rows"]}
    assert (s["communities"], s["testable"], s["reproduced"]) == (3, 2, 1)
    assert s["reference"] == {"listed": 36, "reproduced": 18, "share": 0.5}
    assert (by[1]["listed"], by[1]["reproduced"], by[1]["is_reproduced"]) == (15, 15, True)
    assert (by[2]["reproduced"], by[2]["is_reproduced"]) == (0, False)
    assert by[3]["testable"] is False and "is_reproduced" not in by[3]
    # one-sided Fisher for 15/15 against 18/36: C(18,15) * C(18,0) / C(51,15) ... checked against the exact value
    from math import comb
    assert by[1]["p"] == pytest.approx(comb(33, 15) / comb(51, 15))


def test_a_code_in_one_community_at_one_age_and_another_later_counts_for_both():
    comm = pl.DataFrame({"icd": ["A00", "A01", "A00", "A02"], "age": ["0-9", "0-9", "10-19", "10-19"], "community": [1, 1, 2, 2]})
    dk = pl.DataFrame({"i": ["A00", "A00", "A01"], "j": ["A01", "A02", "A02"], "dk_status": ["reproduced"] * 3})
    s = r.community_replication(comm, dk, pl.DataFrame({"i": ["A00"], "j": ["A01"]}), min_listed=1)
    assert [(x["community"], x["pairs"], x["ages"]) for x in s["rows"]] == [(1, 1, 1), (2, 1, 1)]
    assert s["reference"]["listed"] == 1                                        # A01-A02 never share a community


def test_bh_matches_hand_calculation():
    assert r.bh([0.01, 0.04, 0.03, 0.5]) == pytest.approx([0.04, 0.04 * 4 / 3, 0.04 * 4 / 3, 0.5])


def test_phecode_roll_up_rule_and_summary_hold_counts_only():
    pmap = pl.DataFrame({"ICD10": ["A00", "A00.1", "B01.0", "B01.1", "C02.0", "C02.1", "D03", "D03"],
                         "PHECODE": ["008", "008.5", "250.1", "250.1", "300", "301", "401", "402"]})
    assert r.phecode_of(["A00", "B01", "C02", "D03", "E04"], pmap) == {
        "A00": "008", "B01": "250.1", "C02": None, "D03": None, "E04": None}
    pmap2 = pl.DataFrame({"ICD10": ["A00", "A01", "B01"], "PHECODE": ["008.1", "008.2", "250"]})
    joined = pl.DataFrame({"i": ["A00", "A00", "A01"], "j": ["A01", "B01", "Z99"], "backbone": [True, False, True],
                           "dk_status": ["reproduced", "opposite", "not listed"]})
    s = r.phecode_summary(joined, pmap2)
    assert (s["codes"], s["codes_mapped"], s["phecodes"], s["phecode_groups"]) == (4, 3, 3, 2)
    assert (s["pairs_both_mapped"], s["pairs_same_group"], s["backbone_same_group"]) == (2, 1, 1)
    assert s["westergaard_same_group"]["reproduced"] == 1 and s["westergaard_different_group"]["opposite"] == 1
    assert "008" not in str(s)                                                  # no row of the map leaves the function
