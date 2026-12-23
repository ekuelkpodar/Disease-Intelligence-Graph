"""Tests for the frozen-prediction registry: tmp_path only, synthetic scores, no project data."""
import json

import polars as pl
import pytest

from dig import prediction_registry as P

POP = ["C:1", "C:2", "D:1", "D:2", "D:3"]


def _scores(v=0.9):
    return pl.DataFrame({"drug": ["C:1", "C:1", "C:2"], "disease": ["D:1", "D:2", "D:1"], "score": [v, 0.2, 0.5]})


def _freeze(d, **over):
    kw = {"name": "run-a", "method": "toy_proximity", "method_config": {"k": 3}, "cutoff": "2026-12-01", "population": POP,
              "exclusions": [{"id": "D:9", "reason": "no drug target in the network"}], "scores": _scores(),
              "baseline": {"name": "popularity", "scores": _scores(0.1)},
              "outcomes": ["new approved indication for the drug-disease pair"],
              "analysis_plan": "AUROC against popularity, paired bootstrap over diseases, one test.",
              "evaluate_on_or_after": "2027-06-01", "data_manifest": {"release_id": "abc123"}, "kind": "prospective",
              "now": "2026-12-23T10:00:00Z"}
    kw.update(over)
    return P.freeze(d, **kw)


def _obs(public=("2027-01-10", "2027-02-01"), ids=(("C:1", "D:1"), ("C:2", "D:1"))):
    return pl.DataFrame({"drug": [i[0] for i in ids], "disease": [i[1] for i in ids], "outcome": [True, False],
                         "observation_date": ["2027-01-05", "2027-01-20"], "public_date": list(public),
                         "ingestion_date": ["2027-03-01", "2027-03-01"]})


def _lines(d):
    return (d / P.LOG).read_text().splitlines(keepends=True)


def test_freeze_then_verify_is_clean(tmp_path):
    r = _freeze(tmp_path)
    assert P.verify(tmp_path) == []
    assert r["type"] == "run" and r["seq"] == 0 and r["prev_hash"] == P.GENESIS and r["hash"] == P.record_hash(r)
    assert r["kind"] == "prospective" and r["id_columns"] == ["drug", "disease"] and r["n_scores"] == 3
    assert r["n_population"] == 5 and r["baseline"]["frozen_here"] and r["data_manifest"]["release_id"] == "abc123"
    assert set(r["payloads"]) == {f"runs/{r['run_id']}.{s}" for s in
                                  ("scores.parquet", "frozen.json", "baseline.parquet", "data_manifest.json")}
    assert P.load_scores(tmp_path, "run-a").equals(_scores())
    assert P.load_population(tmp_path, r["run_id"])["population"] == POP
    assert P.head(tmp_path) == {"records": 1, "hash": r["hash"]}
    assert P.verify(tmp_path, expect_head=r["hash"]) == [] and P.verify(tmp_path, expect_head="f" * 64) != []
    r2 = _freeze(tmp_path, name="run-b")
    assert r2["seq"] == 1 and r2["prev_hash"] == r["hash"] and P.verify(tmp_path) == []
    assert P.verify(tmp_path / "nothing-here") == []


def test_editing_a_line_is_detected(tmp_path):
    _freeze(tmp_path)
    _freeze(tmp_path, name="run-b")
    log = tmp_path / P.LOG
    log.write_text(log.read_text().replace("one test.", "two tests."))
    problems = P.verify(tmp_path)
    assert any("hash does not match" in p for p in problems)
    # an edit that also recomputes the record's own hash still breaks the link from the next record
    lines = _lines(tmp_path)
    rec = json.loads(lines[0])
    rec["hash"] = P.record_hash(rec)
    log.write_text(P.canonical(rec) + "\n" + lines[1])
    problems = P.verify(tmp_path)
    assert not any("record 0" in p for p in problems) and any("record 1" in p and "prev_hash" in p for p in problems)


def test_deleting_a_line_is_detected(tmp_path):
    for n in ("run-a", "run-b", "run-c"):
        _freeze(tmp_path, name=n)
    lines = _lines(tmp_path)
    (tmp_path / P.LOG).write_text(lines[0] + lines[2])                 # a record from the middle
    assert any("prev_hash" in p for p in P.verify(tmp_path))
    (tmp_path / P.LOG).write_text(lines[0] + lines[1])                 # the last record (truncation)
    problems = P.verify(tmp_path)
    assert any("HEAD does not match" in p for p in problems) and any("not referenced by any record" in p for p in problems)
    (tmp_path / P.LOG).write_text(lines[0] + lines[1] + lines[2][:40])  # cut in the middle of a record
    assert any("truncated" in p for p in P.verify(tmp_path))
    (tmp_path / P.LOG).unlink()
    assert any("records were deleted" in p for p in P.verify(tmp_path))


def test_swapping_two_lines_is_detected(tmp_path):
    for n in ("run-a", "run-b", "run-c"):
        _freeze(tmp_path, name=n)
    lines = _lines(tmp_path)
    (tmp_path / P.LOG).write_text(lines[0] + lines[2] + lines[1])
    problems = P.verify(tmp_path)
    assert any("seq is 2, expected 1" in p for p in problems) and any("prev_hash" in p for p in problems)


def test_changing_a_payload_byte_is_detected(tmp_path):
    r = _freeze(tmp_path)
    f = tmp_path / f"runs/{r['run_id']}.scores.parquet"
    raw = bytearray(f.read_bytes())
    raw[len(raw) // 2] ^= 1
    f.chmod(0o644)
    f.write_bytes(bytes(raw))
    assert any("scores.parquet has changed" in p for p in P.verify(tmp_path))
    with pytest.raises(P.RegistryError, match="has changed"):
        P.load_scores(tmp_path, "run-a")
    f.unlink()
    assert any("scores.parquet is missing" in p for p in P.verify(tmp_path))


def test_a_second_freeze_under_the_same_name_is_refused_and_there_is_no_update_or_delete(tmp_path):
    _freeze(tmp_path)
    before = (tmp_path / P.LOG).read_bytes()
    with pytest.raises(P.RegistryError, match="already frozen"):
        _freeze(tmp_path, scores=_scores(0.99))
    assert (tmp_path / P.LOG).read_bytes() == before and len(list((tmp_path / "runs").iterdir())) == 4
    public = {n for n in dir(P) if not n.startswith("_")}
    assert not {n for n in public if any(w in n.lower() for w in ("update", "delete", "remove", "edit", "relabel"))}
    # nothing is appended to a registry that no longer verifies
    (tmp_path / P.LOG).write_text((tmp_path / P.LOG).read_text().replace("toy_proximity", "better_method"))
    with pytest.raises(P.RegistryError, match="does not verify"):
        _freeze(tmp_path, name="run-b")


@pytest.mark.parametrize("over, message", [
    ({"population": []}, "population is empty"),
    ({"scores": _scores().head(0)}, "scores are empty"),
    ({"scores": _scores().drop("score")}, "lack a `score` column"),
    ({"scores": pl.DataFrame({"drug": ["C:1", "C:1"], "disease": ["D:1", "D:1"], "score": [0.1, 0.2]})}, "more than once"),
    ({"scores": pl.DataFrame({"drug": ["C:1"], "disease": ["D:1"], "score": [float("nan")]})}, "finite number"),
    ({"scores": pl.DataFrame({"drug": ["C:7"], "disease": ["D:1"], "score": [0.1]})}, "not in the population"),
    ({"exclusions": [{"id": "D:1", "reason": "x"}]}, "among the exclusions"),
    ({"exclusions": [{"id": "D:9"}]}, "`id` and a `reason`"),
    ({"analysis_plan": "  "}, "analysis plan"),
    ({"outcomes": []}, "outcome definition"),
    ({"baseline": {}}, "baseline with a name"),
    ({"baseline": {"name": "popularity"}}, "frozen scores"),
    ({"evaluate_on_or_after": "2026-12-01"}, "must be after the cutoff"),
    ({"evaluate_on_or_after": "June 2027"}, "ISO date"),
    ({"cutoff": "2026-12-24", "evaluate_on_or_after": "2027-06-01"}, "later than the day it is frozen"),
    ({"kind": "pre-registered"}, "kind must be one of"),
    ({"name": ""}, "needs a name"),
])
def test_freeze_refusals_write_nothing(tmp_path, over, message):
    with pytest.raises(P.RegistryError, match=message):
        _freeze(tmp_path, **over)
    assert not (tmp_path / P.LOG).exists() and not (tmp_path / "runs").exists()


def test_baseline_by_hash_and_cutoff_on_the_freeze_day_are_accepted(tmp_path):
    r = _freeze(tmp_path, baseline={"name": "popularity", "scores_sha256": "a" * 64}, cutoff="2026-12-23",
                data_manifest=None)
    assert r["baseline"] == {"name": "popularity", "scores_sha256": "a" * 64, "frozen_here": False}
    assert r["data_manifest"] is None and len(r["payloads"]) == 2 and P.verify(tmp_path) == []


def test_a_valid_evaluation_is_a_new_linked_record_and_the_run_record_is_byte_identical(tmp_path):
    run = _freeze(tmp_path)
    before = _lines(tmp_path)[0]
    payload = {p: (tmp_path / p).read_bytes() for p in run["payloads"]}
    e = P.add_evaluation(tmp_path, "run-a", observations=_obs(), evaluated="2027-06-15", metrics={"auroc": 0.5},
                         notes="first look", now="2027-06-15T09:00:00Z")
    lines = _lines(tmp_path)
    assert len(lines) == 2 and lines[0] == before
    assert all((tmp_path / p).read_bytes() == raw for p, raw in payload.items())
    assert e["type"] == "evaluation" and e["run_id"] == run["run_id"] and e["run_hash"] == run["hash"]
    assert e["prev_hash"] == run["hash"] and e["run_kind"] == "prospective" and e["evaluated"] == "2027-06-15"
    assert e["n_observations"] == 2 and e["n_outcome_true"] == 1 and e["public_date_range"] == ["2027-01-10", "2027-02-01"]
    assert e["observation_date_range"] == ["2027-01-05", "2027-01-20"] and e["ingestion_date_range"] == ["2027-03-01"] * 2
    assert e["missing_dates"] == {"observation_date": 0, "public_date": 0, "ingestion_date": 0}
    assert list(e["payloads"]) == [f"evaluations/{e['eval_id']}.observations.parquet"]
    assert P.verify(tmp_path) == [] and P.evaluations(tmp_path, "run-a") == [e]
    assert P.get_run(tmp_path, "run-a") == run


def test_observations_public_on_or_before_the_cutoff_are_rejected(tmp_path):
    _freeze(tmp_path)
    for public in ("2026-12-01", "2026-11-30"):                 # the cutoff day itself, and before it
        with pytest.raises(P.RegistryError, match="public on or before the cutoff"):
            P.add_evaluation(tmp_path, "run-a", observations=_obs(public=(public, "2027-02-01")),
                             evaluated="2027-06-15", metrics={}, now="2027-06-15T09:00:00Z")
    assert len(_lines(tmp_path)) == 1 and not (tmp_path / "evaluations").exists()


def test_early_evaluations_and_unknown_ids_are_rejected(tmp_path):
    _freeze(tmp_path)
    with pytest.raises(P.RegistryError, match="too early"):
        P.add_evaluation(tmp_path, "run-a", observations=_obs(), evaluated="2027-05-31", metrics={},
                         now="2027-05-31T09:00:00Z")
    with pytest.raises(P.RegistryError, match="too early"):      # the default date is the day of recording
        P.add_evaluation(tmp_path, "run-a", observations=_obs(), metrics={}, now="2027-03-01T09:00:00Z")
    with pytest.raises(P.RegistryError, match="after the day it is recorded"):
        P.add_evaluation(tmp_path, "run-a", observations=_obs(), evaluated="2027-07-01", metrics={},
                         now="2027-06-15T09:00:00Z")
    with pytest.raises(P.RegistryError, match=r"2 observed id\(s\) are outside the frozen population.*C:8.*D:8"):
        P.add_evaluation(tmp_path, "run-a", observations=_obs(ids=(("C:8", "D:8"), ("C:2", "D:1"))),
                         evaluated="2027-06-15", metrics={}, now="2027-06-15T09:00:00Z")
    with pytest.raises(P.RegistryError, match="no frozen run"):
        P.add_evaluation(tmp_path, "run-z", observations=_obs(), evaluated="2027-06-15", metrics={},
                         now="2027-06-15T09:00:00Z")
    with pytest.raises(P.RegistryError, match="lack the column"):
        P.add_evaluation(tmp_path, "run-a", observations=_obs().drop("ingestion_date"), evaluated="2027-06-15",
                         metrics={}, now="2027-06-15T09:00:00Z")
    assert len(_lines(tmp_path)) == 1 and P.verify(tmp_path) == []


def test_later_observations_cannot_enter_an_earlier_evaluation(tmp_path):
    _freeze(tmp_path)
    first = P.add_evaluation(tmp_path, "run-a", observations=_obs(), evaluated="2027-06-15", metrics={"auroc": 0.5},
                             now="2027-06-15T09:00:00Z")
    line = _lines(tmp_path)[1]
    later = _obs(public=("2027-01-10", "2027-08-01"))
    with pytest.raises(P.RegistryError, match="later observations cannot enter an earlier evaluation"):
        P.add_evaluation(tmp_path, "run-a", observations=later, evaluated="2027-06-15", metrics={},
                         now="2027-09-01T09:00:00Z")
    # they go into a new evaluation record; the first evaluation and its observations stay as they were
    second = P.add_evaluation(tmp_path, "run-a", observations=later, evaluated="2027-09-01", metrics={"auroc": 0.6},
                              now="2027-09-01T09:00:00Z")
    assert _lines(tmp_path)[1] == line and second["seq"] == 2 and second["eval_id"] != first["eval_id"]
    assert pl.read_parquet(tmp_path / next(iter(first["payloads"]))).equals(_obs())
    assert [e["evaluated"] for e in P.evaluations(tmp_path, "run-a")] == ["2027-06-15", "2027-09-01"]
    assert P.verify(tmp_path) == []


def test_a_missing_date_is_refused_for_a_prospective_run(tmp_path):
    _freeze(tmp_path)
    for col in P.DATE_COLUMNS:
        obs = _obs().with_columns(pl.Series(col, ["2027-01-10", None]))
        with pytest.raises(P.RegistryError, match=f"have no {col}"):
            P.add_evaluation(tmp_path, "run-a", observations=obs, evaluated="2027-06-15", metrics={},
                             now="2027-06-15T09:00:00Z")
    assert len(_lines(tmp_path)) == 1


def test_a_retrospective_run_is_labelled_and_stays_labelled(tmp_path):
    # a reconstruction may claim a cutoff in the past and may be evaluated at once; it is stored with its label
    run = _freeze(tmp_path, name="retro", kind="retrospective_reconstruction", cutoff="2021-09-30",
                  evaluate_on_or_after="2021-10-01")
    assert run["kind"] == "retrospective_reconstruction"
    obs = _obs(public=("2023-01-10", "2024-02-01")).with_columns(
        pl.Series("observation_date", ["2022-12-01", None]), pl.Series("ingestion_date", ["2026-11-01", "2026-11-01"]))
    e = P.add_evaluation(tmp_path, "retro", observations=obs, evaluated="2026-12-23", metrics={"auroc": 0.5},
                         now="2026-12-23T11:00:00Z")
    assert e["run_kind"] == "retrospective_reconstruction" and e["missing_dates"]["observation_date"] == 1
    # the label cannot be changed: the same name cannot be frozen again as prospective, add_evaluation takes no kind,
    # and an edit to the stored label breaks verification
    with pytest.raises(P.RegistryError, match="already frozen"):
        _freeze(tmp_path, name="retro", kind="prospective")
    with pytest.raises(TypeError):
        P.add_evaluation(tmp_path, "retro", observations=obs, evaluated="2026-12-23", metrics={}, kind="prospective")
    assert P.get_run(tmp_path, "retro")["kind"] == "retrospective_reconstruction"
    log = tmp_path / P.LOG
    log.write_text(log.read_text().replace('"kind":"retrospective_reconstruction"', '"kind":"prospective"'))
    assert any("hash does not match" in p for p in P.verify(tmp_path))
    # the cutoff rule still holds for a reconstruction
    with pytest.raises(P.RegistryError):
        _freeze(tmp_path / "other", name="retro", kind="retrospective_reconstruction", cutoff="2021-09-30",
                evaluate_on_or_after="2021-09-30")
