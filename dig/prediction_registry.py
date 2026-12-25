"""A local, append-only registry of frozen predictions, so that a later evaluation is honestly prospective.

The point: write the scores, the baseline, the outcome definitions and the analysis plan down BEFORE the outcomes
are known, in a form that cannot be quietly edited afterwards. An evaluation is then a separate record that links
to the frozen run and never changes it.

Storage (one directory; default `predictions/registry/`, every function takes it as an argument):

  registry.jsonl               one JSON record per line, append-only. Each record carries `seq`, `prev_hash` and
                               `hash` = SHA-256 of the record's canonical JSON without `hash`, so the lines form a
                               chain: changing, removing or reordering a line breaks every hash after it
  HEAD                         `<number of records> <hash of the last record>`, rewritten on every append
  runs/<run_id>.scores.parquet the frozen scores; `.baseline.parquet` the frozen baseline scores (when given),
  runs/<run_id>.frozen.json    the population and exclusions, `.data_manifest.json` the data manifest (when given)
  evaluations/<eval_id>.observations.parquet   the observations an evaluation used

Every payload file's SHA-256 is in the record that owns it. Files are created exclusively (an existing file is
never overwritten) and made read-only.

Records
-------
type "run": seq, prev_hash, hash, run_id, name, kind, frozen (UTC timestamp), cutoff, evaluate_on_or_after, method,
method_config, id_columns, n_scores, n_population, n_exclusions, baseline {name, scores_sha256, frozen_here},
outcomes, analysis_plan, data_manifest {release_id, sha256} or null, payloads {path: sha256}.

type "evaluation": seq, prev_hash, hash, eval_id, run_id, run_hash, run_kind (copied from the run, never given by
the caller), recorded (UTC timestamp), evaluated (date), n_observations, n_outcome_true, public_date_range,
missing_dates, metrics, notes, payloads.

What is refused
---------------
`freeze`: an empty population or empty scores; scores without a `score` column or an id column, with a null or
non-finite score, a null id or a repeated id row; a scored id that is not in the population or is among the
exclusions; an exclusion without `id` and `reason`; no analysis plan, no outcome definitions, no baseline (a name
plus either its scores or their SHA-256); a cutoff or evaluation date that is not an ISO date;
`evaluate_on_or_after` not after `cutoff`; a `prospective` freeze whose cutoff is later than the day of the freeze;
a kind other than `prospective` or `retrospective_reconstruction`; a name that is already frozen; and any append to
a registry that does not verify.

`add_evaluation`: an unknown run; an evaluation dated before the run's `evaluate_on_or_after` or after the day it
is recorded; observations with an id outside the frozen population (count and examples are reported); an
observation whose `public_date` is on or before the run's cutoff (it was knowable when the run was frozen, so
counting it would leak); an observation with any date after the evaluation date (later observations cannot enter
an earlier evaluation: they go into a new evaluation record); a missing observation, public or ingestion date on a
prospective run (never guessed); a missing outcome; a repeated id row.

There is no update and no delete function, on purpose. A mistake is corrected by freezing a new run under a new
name and saying so in its analysis plan. A retrospective reconstruction is stored with that label, its evaluations
copy the label from the run, and nothing can relabel it prospective.

Limits, stated plainly
----------------------
- Timestamps are this machine's clock. Whoever runs `freeze` can set the clock or pass `now`, so the registry alone
  does not prove WHEN a run was frozen.
- The chain shows that the file is internally consistent. Someone with write access can rewrite the whole file,
  HEAD and payloads into a new consistent chain. An edit is only detectable after the fact if a later hash was
  recorded somewhere this person cannot change: `head(dir)["hash"]` can be put in a commit message, a release
  manifest or a message to a colleague, and `verify(dir, expect_head=...)` checks against it. This module does not
  do that for you.
- Truncating the last records is seen through HEAD and through payload files no record refers to, and both can be
  removed by the same person. The external head hash is what catches it.
- `kind="retrospective_reconstruction"` is not prospective: the outcomes existed when the run was written, and no
  check here can show that they were not looked at. Report such a run as retrospective.
- The cutoff ("no information after this date was used") is a statement by whoever freezes the run. The registry
  records it and holds evaluations to it; it cannot check the method's inputs.
- `predictions/` is committed and the repository is public. A run or an evaluation whose rows come from a
  local-only source (ClinicalTrials.gov labels, FinnGen, ...) must be frozen into a directory outside the
  repository; nothing here checks that.
- Appends are not locked: use one process at a time.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl

from .digest import file_sha256

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "predictions" / "registry"
LOG = "registry.jsonl"
HEAD = "HEAD"
GENESIS = "0" * 64
KINDS = ("prospective", "retrospective_reconstruction")
DATE_COLUMNS = ("observation_date", "public_date", "ingestion_date")
EXAMPLES = 5


class RegistryError(ValueError):
    """The request would break a rule of the registry. Nothing was written."""


def canonical(record: dict) -> str:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def record_hash(record: dict) -> str:
    return hashlib.sha256(canonical({k: v for k, v in record.items() if k != "hash"}).encode("utf-8")).hexdigest()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _iso_date(value, what: str) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str) or len(value) != 10:
        raise RegistryError(f"{what} must be an ISO date (YYYY-MM-DD), got {value!r}")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as e:
        raise RegistryError(f"{what} must be an ISO date (YYYY-MM-DD), got {value!r}") from e


def _timestamp(now: str | None) -> str:
    if now is None:
        return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        t = datetime.fromisoformat(now)
    except (ValueError, AttributeError) as e:
        raise RegistryError(f"`now` must be an ISO timestamp, got {now!r}") from e
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parquet(df: pl.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.write_parquet(buf)
    return buf.getvalue()


def records(directory: Path) -> list[dict]:
    """Every record, in order. Raises `RegistryError` if a line is not JSON (run `verify` for the full picture)."""
    path = Path(directory) / LOG
    if not path.is_file():
        return []
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").split("\n")):
        if line:
            try:
                out.append(json.loads(line))
            except ValueError as e:
                raise RegistryError(f"line {n + 1} of {LOG} is not JSON") from e
    return out


def head(directory: Path) -> dict:
    """The last record's position and hash: the value to store somewhere else (see the module docstring)."""
    recs = records(directory)
    return {"records": len(recs), "hash": recs[-1]["hash"] if recs else GENESIS}


def verify(directory: Path, expect_head: str | None = None) -> list[str]:
    """Recompute the chain and every payload hash. Returns the problems found; an empty list means consistent.

    `expect_head` is a head hash that was stored outside the registry: the only check that survives someone
    rewriting the whole directory.
    """
    directory = Path(directory)
    problems: list[str] = []
    path = directory / LOG
    if not path.is_file():
        if (directory / HEAD).is_file() or any(directory.glob("runs/*")) or any(directory.glob("evaluations/*")):
            problems.append(f"{LOG} is missing but the registry has a HEAD or payload files: records were deleted")
        if expect_head not in (None, GENESIS):
            problems.append("the registry is empty but a head hash was expected")
        return problems
    text = path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        problems.append(f"{LOG} does not end with a newline: the last record is truncated")
    prev, count, referenced, names = GENESIS, 0, set(), {}
    for n, line in enumerate(text.split("\n")):
        if not line:
            continue
        where = f"record {count} (line {n + 1})"
        try:
            rec = json.loads(line)
        except ValueError:
            rec = None
        if not isinstance(rec, dict):
            problems.append(f"{where}: not a JSON record (edited or truncated)")
            count += 1
            prev = None
            continue
        if line != canonical(rec):
            problems.append(f"{where}: the line is not in canonical form (edited)")
        if rec.get("hash") != record_hash(rec):
            problems.append(f"{where}: hash does not match the record's content (edited)")
        if rec.get("seq") != count:
            problems.append(f"{where}: seq is {rec.get('seq')}, expected {count} (reordered, deleted or inserted)")
        if prev is None or rec.get("prev_hash") != prev:
            problems.append(f"{where}: prev_hash does not match the record before it (reordered, deleted or edited)")
        if rec.get("type") == "run":
            if rec.get("name") in names:
                problems.append(f"{where}: the name {rec.get('name')!r} is frozen twice")
            names[rec.get("name")] = rec
        elif rec.get("type") == "evaluation":
            run = next((r for r in names.values() if r.get("run_id") == rec.get("run_id")), None)
            if run is None:
                problems.append(f"{where}: evaluation of a run that is not recorded before it")
            elif rec.get("run_hash") != run.get("hash") or rec.get("run_kind") != run.get("kind"):
                problems.append(f"{where}: evaluation does not match its run's hash or kind")
        for rel, sha in (rec.get("payloads") or {}).items():
            referenced.add(rel)
            f = directory / rel
            if not f.is_file():
                problems.append(f"{where}: payload {rel} is missing")
            elif file_sha256(f) != sha:
                problems.append(f"{where}: payload {rel} has changed (SHA-256 differs from the record)")
        prev = rec.get("hash")
        count += 1
    for sub in ("runs", "evaluations"):
        for f in sorted((directory / sub).glob("*")) if (directory / sub).is_dir() else []:
            rel = f.relative_to(directory).as_posix()
            if rel not in referenced:
                problems.append(f"payload {rel} is not referenced by any record (a record was deleted or truncated)")
    hp = directory / HEAD
    if not hp.is_file():
        problems.append("HEAD is missing")
    elif hp.read_text(encoding="utf-8").strip() != f"{count} {prev}":
        problems.append(f"HEAD does not match the log ({count} records ending in {prev}): records were deleted, "
                        "truncated or appended outside this module")
    if expect_head is not None and prev != expect_head:
        problems.append(f"the head hash is {prev}, not the expected {expect_head}: the registry was rewritten or "
                        "the expected hash belongs to another state")
    return problems


def _require_intact(directory: Path) -> list[dict]:
    problems = verify(directory)
    if problems:
        raise RegistryError("the registry does not verify, so nothing is appended:\n  - " + "\n  - ".join(problems))
    return records(directory)


def _write_payload(directory: Path, rel: str, data: bytes) -> str:
    f = directory / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(f, "xb") as fh:                  # exclusive: an existing payload is never overwritten
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except FileExistsError as e:
        raise RegistryError(f"payload {rel} already exists and is never overwritten") from e
    os.chmod(f, 0o444)
    return _sha(data)


def _append(directory: Path, recs: list[dict], body: dict, payloads: dict[str, bytes]) -> dict:
    written = []
    try:
        hashes = {}
        for rel, data in payloads.items():
            hashes[rel] = _write_payload(directory, rel, data)
            written.append(rel)
        rec = {**body, "seq": len(recs), "prev_hash": recs[-1]["hash"] if recs else GENESIS, "payloads": hashes}
        rec["hash"] = record_hash(rec)
        line = canonical(rec) + "\n"
    except Exception:
        for rel in written:                        # a record that was never appended leaves no payload behind
            (directory / rel).unlink(missing_ok=True)
        raise
    with open(directory / LOG, "a", encoding="utf-8", newline="") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())
    (directory / HEAD).write_text(f"{rec['seq'] + 1} {rec['hash']}\n", encoding="utf-8")
    return rec


def _check_frame(df, what: str, id_columns: list[str], extra: tuple[str, ...]) -> pl.DataFrame:
    if not isinstance(df, pl.DataFrame) or df.height == 0:
        raise RegistryError(f"{what} are empty")
    missing = [c for c in (*id_columns, *extra) if c not in df.columns]
    if missing:
        raise RegistryError(f"{what} lack the column(s) {missing}")
    for c in id_columns:
        if df[c].dtype != pl.Utf8 or df[c].null_count():
            raise RegistryError(f"{what}: id column {c!r} must be text with no missing value")
    if df.select(id_columns).is_duplicated().any():
        raise RegistryError(f"{what}: the same id row appears more than once")
    return df


def _outside(df: pl.DataFrame, id_columns: list[str], allowed: set[str]) -> list[str]:
    seen: set[str] = set()
    for c in id_columns:
        seen.update(df[c].unique().to_list())
    return sorted(seen - allowed)


def freeze(directory: Path, *, name: str, method: str, method_config: dict, cutoff: str, population: list[str],
           exclusions: list[dict], scores: pl.DataFrame, baseline: dict, outcomes: list[str], analysis_plan: str,
           evaluate_on_or_after: str, data_manifest: dict | None = None, kind: str = "prospective",
           id_columns: list[str] | None = None, now: str | None = None) -> dict:
    """Freeze one prediction run and return its record. See the module docstring for everything that is refused.

    `scores` has one or more text id columns (all text columns other than `score` unless `id_columns` names them)
    and a numeric `score`. `population` lists every eligible entity id: each id in a score row must be in it.
    `baseline` is `{"name": ..., "scores": DataFrame}` (frozen here, same columns) or
    `{"name": ..., "scores_sha256": "<64 hex>"}` for scores frozen elsewhere.
    """
    directory = Path(directory)
    if kind not in KINDS:
        raise RegistryError(f"kind must be one of {KINDS}, got {kind!r}")
    if not isinstance(name, str) or not name.strip():
        raise RegistryError("a run needs a name")
    if not isinstance(method, str) or not method.strip():
        raise RegistryError("a run needs a method")
    if not isinstance(analysis_plan, str) or not analysis_plan.strip():
        raise RegistryError("a run needs an analysis plan, written before the outcomes are known")
    if not outcomes or not all(isinstance(o, str) and o.strip() for o in outcomes):
        raise RegistryError("a run needs at least one prespecified outcome definition")
    cutoff = _iso_date(cutoff, "cutoff")
    evaluate_on_or_after = _iso_date(evaluate_on_or_after, "evaluate_on_or_after")
    if evaluate_on_or_after <= cutoff:
        raise RegistryError(f"evaluate_on_or_after ({evaluate_on_or_after}) must be after the cutoff ({cutoff})")
    frozen = _timestamp(now)
    if kind == "prospective" and cutoff > frozen[:10]:
        raise RegistryError(f"a prospective run cannot have a cutoff ({cutoff}) later than the day it is frozen "
                            f"({frozen[:10]}): information up to the cutoff does not exist yet")

    population = list(population or [])
    if not population or not all(isinstance(i, str) and i for i in population):
        raise RegistryError("the population is empty (or holds something that is not an id)")
    if len(set(population)) != len(population):
        raise RegistryError("the population lists an id more than once")
    exclusions = list(exclusions or [])
    for x in exclusions:
        if not isinstance(x, dict) or not x.get("id") or not x.get("reason"):
            raise RegistryError("every exclusion needs an `id` and a `reason`")
    excluded = {x["id"] for x in exclusions}

    if not isinstance(scores, pl.DataFrame) or scores.height == 0:
        raise RegistryError("the scores are empty")
    if "score" not in scores.columns:
        raise RegistryError("the scores lack a `score` column")
    ids = list(id_columns) if id_columns else [c for c in scores.columns if c != "score" and scores[c].dtype == pl.Utf8]
    if not ids:
        raise RegistryError("the scores need at least one text id column")
    _check_frame(scores, "the scores", ids, ("score",))
    if not scores["score"].dtype.is_numeric() or scores["score"].null_count() or \
            not all(math.isfinite(v) for v in scores["score"].to_list()):
        raise RegistryError("every score must be a finite number")
    eligible = set(population)
    if out := _outside(scores, ids, eligible):
        raise RegistryError(f"{len(out)} scored id(s) are not in the population, e.g. {out[:EXAMPLES]}")
    if hit := sorted(set().union(*(set(scores[c].to_list()) for c in ids)) & excluded):
        raise RegistryError(f"{len(hit)} scored id(s) are among the exclusions, e.g. {hit[:EXAMPLES]}")

    if not isinstance(baseline, dict) or not baseline.get("name"):
        raise RegistryError("a run needs a baseline with a name, frozen with it")
    base_scores, base_sha = baseline.get("scores"), baseline.get("scores_sha256")
    if isinstance(base_scores, pl.DataFrame):
        _check_frame(base_scores, "the baseline scores", ids, ("score",))
        if out := _outside(base_scores, ids, eligible):
            raise RegistryError(f"{len(out)} baseline id(s) are not in the population, e.g. {out[:EXAMPLES]}")
    elif not (isinstance(base_sha, str) and len(base_sha) == 64 and all(c in "0123456789abcdef" for c in base_sha)):
        raise RegistryError("the baseline needs its frozen scores (`scores`) or their SHA-256 (`scores_sha256`)")
    try:
        canonical({"method_config": method_config, "data_manifest": data_manifest})
    except (TypeError, ValueError) as e:
        raise RegistryError(f"method_config and data_manifest must be plain JSON values ({e})") from e

    recs = _require_intact(directory)
    if any(r.get("type") == "run" and r.get("name") == name for r in recs):
        raise RegistryError(f"a run named {name!r} is already frozen. A frozen run is never replaced: freeze the new "
                            "one under a new name and say in its analysis plan what it corrects.")

    score_bytes = _parquet(scores)
    run_id = _sha(f"{name}\n{frozen}\n{_sha(score_bytes)}".encode())[:16]
    payloads = {f"runs/{run_id}.scores.parquet": score_bytes,
                f"runs/{run_id}.frozen.json": canonical({"population": population, "exclusions": exclusions}).encode()}
    if isinstance(base_scores, pl.DataFrame):
        base_bytes = _parquet(base_scores)
        payloads[f"runs/{run_id}.baseline.parquet"] = base_bytes
        base_sha = _sha(base_bytes)
    manifest_ref = None
    if data_manifest is not None:
        m_bytes = canonical(data_manifest).encode()
        payloads[f"runs/{run_id}.data_manifest.json"] = m_bytes
        manifest_ref = {"release_id": data_manifest.get("release_id") if isinstance(data_manifest, dict) else None,
                        "sha256": _sha(m_bytes)}
    body = {"type": "run", "run_id": run_id, "name": name, "kind": kind, "frozen": frozen, "cutoff": cutoff,
            "evaluate_on_or_after": evaluate_on_or_after, "method": method, "method_config": method_config or {},
            "id_columns": ids, "n_scores": scores.height, "n_population": len(population),
            "n_exclusions": len(exclusions),
            "baseline": {"name": baseline["name"], "scores_sha256": base_sha,
                         "frozen_here": isinstance(base_scores, pl.DataFrame)},
            "outcomes": list(outcomes), "analysis_plan": analysis_plan, "data_manifest": manifest_ref}
    return _append(directory, recs, body, payloads)


def get_run(directory: Path, run_id: str) -> dict:
    for r in records(directory):
        if r.get("type") == "run" and run_id in (r.get("run_id"), r.get("name")):
            return r
    raise RegistryError(f"no frozen run {run_id!r}")


def _payload(directory: Path, run: dict, suffix: str) -> bytes:
    rel = f"runs/{run['run_id']}.{suffix}"
    data = (Path(directory) / rel).read_bytes()
    if _sha(data) != run["payloads"].get(rel):
        raise RegistryError(f"payload {rel} has changed since the run was frozen")
    return data


def load_scores(directory: Path, run_id: str) -> pl.DataFrame:
    """The frozen scores, read only after their hash has been checked against the record."""
    return pl.read_parquet(io.BytesIO(_payload(directory, get_run(directory, run_id), "scores.parquet")))


def load_population(directory: Path, run_id: str) -> dict:
    """`{"population": [...], "exclusions": [...]}` as frozen, hash-checked."""
    return json.loads(_payload(directory, get_run(directory, run_id), "frozen.json"))


def evaluations(directory: Path, run_id: str) -> list[dict]:
    run = get_run(directory, run_id)
    return [r for r in records(directory) if r.get("type") == "evaluation" and r.get("run_id") == run["run_id"]]


def add_evaluation(directory: Path, run_id: str, *, observations: pl.DataFrame, metrics: dict,
                   evaluated: str | None = None, notes: str = "", now: str | None = None) -> dict:
    """Record one evaluation of a frozen run as a new, linked record. The run record is not touched.

    `observations` has the run's id columns plus `outcome`, `observation_date` (when the event happened),
    `public_date` (when it became publicly knowable) and `ingestion_date` (when it entered DIG's data). The three
    dates are kept apart because the leak test is about `public_date`: an outcome public on or before the cutoff
    could have been known when the run was frozen.
    """
    directory = Path(directory)
    recs = _require_intact(directory)
    run = next((r for r in recs if r.get("type") == "run" and run_id in (r.get("run_id"), r.get("name"))), None)
    if run is None:
        raise RegistryError(f"no frozen run {run_id!r}")
    recorded = _timestamp(now)
    evaluated = _iso_date(evaluated, "evaluated") if evaluated is not None else recorded[:10]
    if evaluated < run["evaluate_on_or_after"]:
        raise RegistryError(f"the run may be evaluated on or after {run['evaluate_on_or_after']}; an evaluation dated "
                            f"{evaluated} is too early")
    if evaluated > recorded[:10]:
        raise RegistryError(f"an evaluation cannot be dated {evaluated}, after the day it is recorded ({recorded[:10]})")
    ids = run["id_columns"]
    obs = _check_frame(observations, "the observations", ids, ("outcome", *DATE_COLUMNS))
    if obs["outcome"].null_count():
        raise RegistryError("an observation has no outcome")
    eligible = set(json.loads(_payload(directory, run, "frozen.json"))["population"])
    if out := _outside(obs, ids, eligible):
        raise RegistryError(f"{len(out)} observed id(s) are outside the frozen population, e.g. {out[:EXAMPLES]}")

    prospective = run["kind"] == "prospective"
    missing, ranges = {}, {}
    for c in DATE_COLUMNS:
        values = obs[c].to_list()
        missing[c] = sum(v is None or v == "" for v in values)
        if missing[c] and prospective:
            raise RegistryError(f"{missing[c]} observation(s) have no {c}. A prospective run needs all three dates; "
                                "a missing date is not guessed")
        dates = [_iso_date(v, c) for v in values if v not in (None, "")]
        ranges[c] = [min(dates), max(dates)] if dates else None
        if c == "public_date":
            early = [d for d in dates if d <= run["cutoff"]]
            if early:
                raise RegistryError(f"{len(early)} observation(s) were public on or before the cutoff "
                                    f"({run['cutoff']}), e.g. {sorted(early)[:EXAMPLES]}: they were knowable when the "
                                    "run was frozen, so counting them would leak")
        late = [d for d in dates if d > evaluated]
        if late:
            raise RegistryError(f"{len(late)} observation(s) have a {c} after the evaluation date ({evaluated}), "
                                f"e.g. {sorted(late)[:EXAMPLES]}: later observations cannot enter an earlier "
                                "evaluation. Record a new evaluation for them")
    try:
        canonical(metrics)
    except (TypeError, ValueError) as e:
        raise RegistryError(f"metrics must be plain JSON values, with no NaN ({e})") from e
    if not isinstance(metrics, dict):
        raise RegistryError("metrics must be a dictionary")

    data = _parquet(obs)
    eval_id = _sha(f"{run['run_id']}\n{recorded}\n{_sha(data)}".encode())[:16]
    truthy = obs["outcome"].cast(pl.Boolean, strict=False)
    body = {"type": "evaluation", "eval_id": eval_id, "run_id": run["run_id"], "run_hash": run["hash"],
            "run_kind": run["kind"], "recorded": recorded, "evaluated": evaluated, "n_observations": obs.height,
            "n_outcome_true": int(truthy.sum() or 0) if truthy.null_count() == 0 else None,
            "public_date_range": ranges["public_date"], "observation_date_range": ranges["observation_date"],
            "ingestion_date_range": ranges["ingestion_date"], "missing_dates": missing,
            "metrics": metrics, "notes": notes or ""}
    return _append(directory, recs, body, {f"evaluations/{eval_id}.observations.parquet": data})
