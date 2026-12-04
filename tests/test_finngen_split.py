"""The FinnGen prospective split on synthetic tables (no project data needed)."""
import polars as pl

from dig.eval import finngen_split as S

INDEX = {f"g{i}": i for i in range(12)}
MAP_COLS = ["phenocode", "mondo", "match", "scheme", "via", "n_alternatives", "n_mondo", "conditional", "has_exclusion",
            "dropped_broad_alternative", "unmapped_alternatives", "release", "changed_since_R6"]


def _map(rows):
    full = [(p, m, match, "who", "own", 1, n, False, False, False, 0, rel, p == "E4") for p, m, match, n, rel in rows]
    return pl.DataFrame(full, schema=MAP_COLS, orient="row")


def _tables():
    mapping = _map([("E1", "D1", "exact", 1, "R13"), ("E1", "D1", "exact", 1, "R6"),
                    ("E1W", "D1", "narrower", 1, "R6"),               # a wider endpoint of the same disease, not strict
                    ("E2", "D2", "narrower", 1, "R13"),               # not strict: never a label
                    ("E3", "D3", "exact", 1, "R13"),
                    ("E4", "D4", "exact", 1, "R13")])                 # definition changed since R6: never a label
    new_pairs = pl.DataFrame({"phenocode": ["E1"] * 6 + ["E2", "E3", "E3", "E3", "EX"],
                              "gene": ["g1", "g2", "g3", "g4", "g5", "gZ", "g1", "g1", "g2", "g3", "g9"]})
    new_pairs = pl.concat([new_pairs, pl.DataFrame({"phenocode": ["E4"] * 3, "gene": ["g1", "g2", "g3"]})])
    old_sets = pl.DataFrame({"phenocode": ["E1W", "E1", "E9"], "gene": ["g4", "g0", "g1"]})
    return new_pairs, mapping, old_sets


def test_label_sets_known_answer():
    pos, known, counts = S.label_sets(*_tables(), INDEX)
    # E1 -> D1: g1..g5 are new; g4 had an R6 set under the wider endpoint E1W, so it is known. gZ is not a candidate.
    # E2 is not strictly mapped. E4's definition changed. EX is not mapped at all.
    assert pos == {"D1": {1, 2, 3, 5}, "D3": {1, 2, 3}}
    assert known == {"D1": {0, 4}}
    assert counts == {"strict_endpoints": 2, "strict_endpoints_with_new_pairs": 2, "diseases_with_new_pairs": 2, "new_pairs": 7}


def test_assemble_applies_the_2021_exclusion_and_thresholds():
    pos, known, counts = S.label_sets(*_tables(), INDEX)
    train = {"D1": {6, 7, 8, 9, 10}, "D3": {6, 7}, "D8": {1}}           # D3 has too few 2021 training genes
    seen = {"D1": {5, 6, 7, 8, 9, 10, 11}}                              # g5 had a weak 2021 score for D1: not a positive
    sp = S.assemble(pos, known, train, seen, list(INDEX), counts)
    assert sp.name == "time_split_finngen" and sp.task == "gene" and sp.diseases == ["D1"]
    assert sp.test == {"D1": {1, 2, 3}} and sp.seeds["D1"].tolist() == [6, 7, 8, 9, 10]
    assert sp.exclude == {"D1": {0, 4, 5, 6, 7, 8, 9, 10, 11}}          # R6 genes and every 2021 gene
    assert not (sp.test["D1"] & sp.exclude["D1"])
    assert sp.fold_train["all"]["D8"] == {1}                           # popularity still sees every 2021 disease
    assert sp.meta["test_pairs"] == 3 and sp.meta["diseases_failing_min_train"] == 1 and sp.meta["labels_local_only"]


def test_report_note_is_built_from_the_split_metadata():
    from dig.eval.report import finngen_note
    pos, known, counts = S.label_sets(*_tables(), INDEX)
    sp = S.assemble(pos, known, {"D1": {6, 7, 8, 9, 10}}, {}, list(INDEX), counts)
    md = finngen_note({"meta": sp.meta})
    assert "2 endpoints map strictly" in md and "only aggregates are reported" in md


def test_the_split_is_optional_and_local_only():
    from dig.eval.splits import LOCAL_ONLY_SPLITS, OPTIONAL_SPLITS, SPLITS
    assert S.NAME in OPTIONAL_SPLITS and S.NAME in LOCAL_ONLY_SPLITS and S.NAME not in SPLITS
