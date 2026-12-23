"""One task framework for small read-only jobs: audit records and a review queue.

A `Job` has a name, a description and `run(ctx)`, which returns a list of findings. `read_only` must be True:
`register` refuses anything else. A job is handed one object, a `ReadOnlyContext`, and nothing more. The context can
give back a copy of a value the caller injected, or read a file the caller listed by name. It has no method that
writes, no database handle and no network client, and it cannot be given new attributes.

  Honest limit: this is an interface rule, not a sandbox. Python cannot stop job code from importing a module and
  writing a file. The rule is kept by review and by tests: jobs live in dig/jobs/tasks.py, take only `ctx`, and the
  framework accepts only plain JSON data back.

`run_job` does three things around a job and nothing else:
  1. appends the job's findings to `review_queue.jsonl`, each with status "needs_review";
  2. appends one audit record to `audit.jsonl`: seq, prev_hash, job, started, finished, inputs_digest, n_findings,
     status, and `hash`, the SHA-256 of the record without that field. `prev_hash` is the hash of the record before,
     so editing, removing or reordering a line breaks the chain (`verify_audit`);
  3. returns both.
Run statuses: "ok", "input_not_available" (a named input was missing; the job did not guess) and "error".

The queue is append-only too. A finding never changes; `review()` appends a person's decision as a new record, and
`queue()` folds the file into the current state. A decision is a note for people. Nothing is accepted automatically,
and this package has no function that moves a finding into the graph, changes a prediction, contacts anyone or
decides anything clinical. Acting on a finding is a person's work, done with the normal tools and their own gates.

Both files are local data. The default directory is data/jobs/. The repository's .gitignore lists data/ subfolders one
by one and data/jobs is not among them, so the directory gets its own .gitignore ("*") when it is created.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

AUDIT, QUEUE = "audit.jsonl", "review_queue.jsonl"
GENESIS = "0" * 64
NEEDS_REVIEW = "needs_review"
DECISIONS = ("confirmed", "dismissed", "needs_more_information")
RUN_STATUSES = ("ok", "input_not_available", "error")
MAX_FINDINGS = 500
REGISTRY: dict[str, Job] = {}


class MissingInput(Exception):
    """A job asked for an input that was not provided or a file that does not exist."""


class ReadOnlyContext:
    """What a job can see. `inputs`: name -> value (the job gets a deep copy). `files`: name -> path the job may read."""

    __slots__ = ("_files", "_frozen", "_inputs")

    def __init__(self, inputs: Mapping[str, object] | None = None, files: Mapping[str, Path | str] | None = None):
        object.__setattr__(self, "_inputs", dict(inputs or {}))
        object.__setattr__(self, "_files", {k: Path(v) for k, v in (files or {}).items()})
        object.__setattr__(self, "_frozen", True)

    def __setattr__(self, name, value):
        raise AttributeError("the job context is read-only")

    def __delattr__(self, name):
        raise AttributeError("the job context is read-only")

    def has(self, name: str) -> bool:
        return name in self._inputs or (name in self._files and self._files[name].is_file())

    def names(self) -> list[str]:
        return sorted(set(self._inputs) | set(self._files))

    def _file(self, name: str) -> Path:
        p = self._files.get(name)
        if p is None:
            raise MissingInput(f"input {name!r} was not provided")
        if not p.is_file():
            raise MissingInput(f"input {name!r}: {p} does not exist on this machine")
        return p

    def input(self, name: str):
        """A deep copy of an injected value."""
        if name not in self._inputs:
            raise MissingInput(f"input {name!r} was not provided")
        return copy.deepcopy(self._inputs[name])

    def read_text(self, name: str) -> str:
        return self._file(name).read_text(encoding="utf-8")

    def read_json(self, name: str):
        try:
            return json.loads(self.read_text(name))
        except ValueError as e:
            raise MissingInput(f"input {name!r} is not valid JSON ({e})") from None

    def read_jsonl(self, name: str) -> list:
        try:
            return [json.loads(line) for line in self.read_text(name).splitlines() if line.strip()]
        except ValueError as e:
            raise MissingInput(f"input {name!r} is not valid JSON lines ({e})") from None

    def get(self, name: str):
        """The injected value when there is one, else the named file read as JSON."""
        return self.input(name) if name in self._inputs else self.read_json(name)

    def digest(self) -> str:
        """SHA-256 over the injected values and the bytes of the listed files (a missing file counts as missing)."""
        h = hashlib.sha256()
        for k in sorted(self._inputs):
            h.update(json.dumps([k, self._inputs[k]], sort_keys=True, default=repr).encode())
        for k in sorted(self._files):
            p = self._files[k]
            h.update(json.dumps([k, hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "missing"]).encode())
        return h.hexdigest()


@dataclass(frozen=True)
class Job:
    name: str
    description: str
    run: Callable[[ReadOnlyContext], list[dict]]
    read_only: bool = True
    inputs: tuple[str, ...] = ()


def register(job: Job) -> Job:
    """Adds a job to REGISTRY. A job that is not read-only is refused."""
    if job.read_only is not True:
        raise ValueError(f"job {job.name!r}: only read-only jobs can be registered")
    if not job.name or not job.name.replace("_", "").isalnum():
        raise ValueError(f"job name {job.name!r} must be letters, digits and underscores")
    if job.name in REGISTRY and REGISTRY[job.name] is not job:
        raise ValueError(f"a job named {job.name!r} is already registered")
    REGISTRY[job.name] = job
    return job


def default_dir() -> Path:
    from ..config import DATA
    return DATA / "jobs"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _prepare(directory: Path | None) -> Path:
    d = Path(directory) if directory is not None else default_dir()
    d.mkdir(parents=True, exist_ok=True)
    ignore = d / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return d


def _lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _append(path: Path, records: list[dict]) -> None:
    if records:
        with path.open("a", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r, sort_keys=True, ensure_ascii=True) + "\n")


def record_hash(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def run_job(job: Job | str, ctx: ReadOnlyContext, directory: Path | None = None, now: Callable[[], str] = _now) -> dict:
    """Run one registered job, queue its findings for review and append the audit record."""
    if isinstance(job, str):
        if job not in REGISTRY:
            raise KeyError(f"no job named {job!r}; known: {', '.join(sorted(REGISTRY))}")
        job = REGISTRY[job]
    if job.read_only is not True or REGISTRY.get(job.name) is not job:
        raise ValueError(f"job {job.name!r} is not a registered read-only job")
    d = _prepare(directory)
    audit = _lines(d / AUDIT)
    seq = audit[-1]["seq"] + 1 if audit else 1
    started, status, message, findings = now(), "ok", None, []
    try:
        raw = job.run(ctx)
        if not isinstance(raw, list) or not all(isinstance(f, dict) for f in raw):
            raise TypeError("a job must return a list of findings (dicts)")
        raw = json.loads(json.dumps(raw[:MAX_FINDINGS], sort_keys=True))        # plain JSON data only
        findings = [{"kind": "finding", "id": f"{job.name}:{seq}:{n}", "job": job.name, "run": seq, "status": NEEDS_REVIEW,
                     "created": started, "summary": str(f.get("summary", ""))[:500], "detail": f.get("detail"),
                     "label": "observation for review, not a conclusion"} for n, f in enumerate(raw, start=1)]
    except MissingInput as e:
        status, message = "input_not_available", f"Input not available: {e}"
    except Exception as e:  # noqa: BLE001 - a failing job must still leave an audit record
        status, message = "error", f"{type(e).__name__}: {str(e)[:300]}"
    rec = {"seq": seq, "prev_hash": audit[-1]["hash"] if audit else GENESIS, "job": job.name, "started": started, "finished": now(),
           "inputs_digest": ctx.digest(), "n_findings": len(findings), "status": status, "message": message, "read_only": True}
    rec["hash"] = record_hash(rec)
    _append(d / QUEUE, findings)
    _append(d / AUDIT, [rec])
    return {"audit": rec, "findings": findings, "directory": str(d),
            "note": "Findings wait for a person in the review queue. Nothing was changed anywhere else."}


def verify_audit(directory: Path | None = None) -> dict:
    """Check the audit chain: sequence numbers, each record's hash, and each link to the record before."""
    d = Path(directory) if directory is not None else default_dir()
    problems, prev, n = [], GENESIS, 0
    try:
        records = _lines(d / AUDIT)
    except ValueError as e:
        return {"ok": False, "records": 0, "problems": [f"the audit file is not valid JSON lines ({e})"]}
    for n, r in enumerate(records, start=1):
        if r.get("seq") != n:
            problems.append(f"line {n}: seq is {r.get('seq')!r}, expected {n}")
        if r.get("prev_hash") != prev:
            problems.append(f"line {n}: prev_hash does not match the record before")
        if r.get("hash") != record_hash(r):
            problems.append(f"line {n}: the record does not match its hash")
        prev = r.get("hash")
    return {"ok": not problems, "records": n, "problems": problems, "last_hash": prev if n else None}


def queue(directory: Path | None = None) -> list[dict]:
    """The review queue as it stands: every finding with the decisions people recorded on it, oldest first."""
    d = Path(directory) if directory is not None else default_dir()
    items: dict[str, dict] = {}
    for r in _lines(d / QUEUE):
        if r.get("kind") == "finding":
            items[r["id"]] = {**r, "reviews": []}
        elif r.get("kind") == "review" and r.get("finding") in items:
            it = items[r["finding"]]
            it["reviews"].append({k: r[k] for k in ("decision", "reviewer", "note", "at")})
            it["status"] = r["decision"]
    return list(items.values())


def review(directory: Path | None, finding_id: str, decision: str, reviewer: str, note: str = "", now: Callable[[], str] = _now) -> dict:
    """Record a person's decision on one finding as a new line in the queue file. It changes nothing else: a
    "confirmed" finding is a finding a person agreed with, and acting on it is that person's separate work."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
    if not str(reviewer or "").strip():
        raise ValueError("a review needs the name of the person who made it")
    d = Path(directory) if directory is not None else default_dir()
    if finding_id not in {i["id"] for i in queue(d)}:
        raise KeyError(f"no finding {finding_id!r} in the queue")
    rec = {"kind": "review", "finding": finding_id, "decision": decision, "reviewer": str(reviewer).strip()[:120],
           "note": str(note)[:2000], "at": now()}
    _append(d / QUEUE, [rec])
    return rec
