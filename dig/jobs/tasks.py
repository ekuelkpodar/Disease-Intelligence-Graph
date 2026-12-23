"""Five read-only jobs on dig/jobs/framework.py. Each takes its inputs from the context, so each is tested on small
synthetic inputs, and each stops with "input not available" when an input is missing instead of guessing.

  monitor_releases      two release manifests (dig/release.py): can their files be combined, and which files differ.
                        Inputs: manifest_old, manifest_new; optional edges_old, edges_new (injected tables) for claims.
  provenance_review     two inputs, either or both. `claim_evidence`: a list of {claim, evidence} in the dig-claim/1
                        form; each goes through dig.provenance.summarise, and a finding lists its retracted or
                        withdrawn records, missing source addresses, unknown or ambiguous mappings, contradictions
                        and the number of local-only records withheld. `records`: flat records of any shape, checked
                        with the minimal rule defined here (`provenance_problems`: no source, no source address, no
                        stated licence, or a retracted or withdrawn status). dig/provenance.py appeared while this
                        module was being written, so the flat check stays for records that are not in its form.
  contradiction_check   the same subject, predicate and object, in the same context, recorded with opposite
                        directions. Input: claims.
  benchmark_summary     which scorers do or do not beat the popularity baseline, read from reports/v3/benchmark.json,
                        and how each model compares with the file's own baseline in reports/v4/benchmark.json (v4 has
                        no popularity baseline). Only numbers that are in the files are quoted. Inputs: benchmark_v3,
                        benchmark_v4 (either may be missing; both missing is "input not available").
  report_draft          a markdown draft assembled from other jobs' findings, marked DRAFT and unreviewed.
                        Input: findings (injected) or review_queue (the queue file).

Every finding is an observation for a person to check. A difference between two releases is not a new result, a
contradiction between two records does not say which is right, and a draft is not a report.
"""
from __future__ import annotations

from pathlib import Path

from .framework import Job, MissingInput, ReadOnlyContext, register

MAX_LISTED = 20
UNKNOWN = ("", "unknown", "not stated", "none", "n/a", "unspecified", "?")
BAD_STATUS = ("retracted", "withdrawn")
DIRECTIONS = {"+": 1, "up": 1, "increases": 1, "increase": 1, "activates": 1, "positive": 1, "helps": 1, "protective": 1,
              "-": -1, "down": -1, "decreases": -1, "decrease": -1, "inhibits": -1, "negative": -1, "harms": -1, "risk": -1}


# --------------------------------------------------------------------------------------------------- monitor_releases
def _monitor_releases(ctx: ReadOnlyContext) -> list[dict]:
    old, new = ctx.get("manifest_old"), ctx.get("manifest_new")
    try:
        from ..release import compare_releases, stale
    except ImportError as e:
        raise MissingInput(f"dig.release could not be imported ({e})") from None
    s = stale(old, new)
    diff = s["differing"]
    out = []
    if not s["compatible"]:
        out.append({"summary": "The two releases are not compatible: their files must not be combined.",
                    "detail": {"reasons": s["reasons"], "release_ids": s["release_ids"], "ordering_digests": s["ordering_digests"]}})
    n = sum(len(diff[k]) for k in ("changed", "only_in_a", "only_in_b"))
    if n:
        out.append({"summary": f"{len(diff['changed'])} file(s) changed, {len(diff['only_in_a'])} only in the old release, "
                               f"{len(diff['only_in_b'])} only in the new one.",
                    "detail": {"changed": diff["changed"][:MAX_LISTED], "only_in_old": diff["only_in_a"][:MAX_LISTED],
                               "only_in_new": diff["only_in_b"][:MAX_LISTED], "listed_at_most": MAX_LISTED,
                               "same_release": s["same_release"], "note": s["note"]}})
    if ctx.has("edges_old") and ctx.has("edges_new"):
        c = compare_releases(ctx.input("edges_old"), ctx.input("edges_new"))
        if any(c["counts"][k] for k in ("added", "withdrawn", "revised", "remapped")):
            out.append({"summary": "Claims differ between the two releases: " + ", ".join(f"{c['counts'][k]} {k}" for k in
                                                                                      ("added", "withdrawn", "revised", "remapped")) + ".",
                        "detail": {"counts": c["counts"], "old_claims": c["old_claims"], "new_claims": c["new_claims"],
                                   "examples": c["examples"], "note": c["note"]}})
    return out


# -------------------------------------------------------------------------------------------------- provenance_review
def _unknown(v: object) -> bool:
    return v is None or str(v).strip().lower() in UNKNOWN


def provenance_problems(record: dict) -> list[str]:
    """The minimal local check: what a record does not say about where it came from."""
    out = []
    if _unknown(record.get("source")):
        out.append("unknown_source")
    if _unknown(record.get("source_url") if "source_url" in record else record.get("url")):
        out.append("unknown_source_url")
    if _unknown(record.get("license") if "license" in record else record.get("licence")):
        out.append("unknown_licence")
    status = str(record.get("review_status") or record.get("status") or "").lower()
    if status in BAD_STATUS:
        out.append(f"{status}_record")
    return out


def _claim_review(items: list) -> list[dict]:
    """Claims with their evidence, through dig.provenance.summarise (shippable records only)."""
    try:
        from .. import provenance as P
    except ImportError as e:
        raise MissingInput(f"dig.provenance could not be imported ({e}); pass flat `records` for the minimal check") from None
    out = []
    for n, item in enumerate(items[:MAX_LISTED * 5]):
        try:
            claim = P.normalise(item["claim"])
            s = P.summarise(claim, [P.normalise({**e, "claim_id": claim.id}) for e in item.get("evidence") or []])
        except (KeyError, TypeError, ValueError) as e:
            out.append({"summary": f"claim {n}: the record is not a valid dig-claim/1 claim with evidence ({str(e)[:160]}).",
                        "detail": {"index": n, "check": "dig.provenance.normalise"}})
            continue
        gaps = {"retracted_or_withdrawn": len(s["retracted"]), "missing_source_url": s["missing_source_url"],
                "mappings_unknown": s["mappings_unknown"], "ambiguous_mappings": s["ambiguous_mappings"],
                "contradictions": s["conflict_counts"].get("contradiction", 0), "local_only_withheld": s["local_only_withheld"]}
        if any(gaps.values()):
            out.append({"summary": f"{claim.id} ({claim.subject} {claim.predicate} {claim.object}): "
                                   + ", ".join(f"{v} {k}" for k, v in gaps.items() if v) + f". Support: {s['text']}.",
                        "detail": {"claim": claim.id, "gaps": gaps, "support": s["text"], "by_evidence_type": s["by_evidence_type"],
                                   "retracted": s["retracted"][:MAX_LISTED], "check": "dig.provenance.summarise, shippable records only"}})
    return out


def _provenance_review(ctx: ReadOnlyContext) -> list[dict]:
    if ctx.has("claim_evidence"):
        items = ctx.get("claim_evidence")
        if not isinstance(items, list):
            raise MissingInput("input 'claim_evidence' must be a list of {claim, evidence}")
        return _claim_review(items) + (_flat_review(ctx) if ctx.has("records") else [])
    return _flat_review(ctx)


def _flat_review(ctx: ReadOnlyContext) -> list[dict]:
    records = ctx.get("records")
    if not isinstance(records, list):
        raise MissingInput("input 'records' must be a list of records")
    out, counts = [], {}
    for n, r in enumerate(records):
        probs = provenance_problems(r if isinstance(r, dict) else {})
        for p in probs:
            counts[p] = counts.get(p, 0) + 1
        if probs and len(out) < MAX_LISTED:
            rid = r.get("ref") or r.get("id") or f"record {n}" if isinstance(r, dict) else f"record {n}"
            out.append({"summary": f"{str(rid)[:80]}: " + ", ".join(probs),
                        "detail": {"record": str(rid)[:200], "problems": probs, "source": (r or {}).get("source") if isinstance(r, dict) else None}})
    if counts:
        out.insert(0, {"summary": f"{sum(1 for r in records if provenance_problems(r if isinstance(r, dict) else {}))} of {len(records)} "
                                  "record(s) have a provenance gap.",
                       "detail": {"counts": dict(sorted(counts.items())), "records": len(records), "listed_at_most": MAX_LISTED,
                                  "check": "minimal local check on flat records (provenance_problems)"}})
    return out


# ------------------------------------------------------------------------------------------------ contradiction_check
def _contradiction_check(ctx: ReadOnlyContext) -> list[dict]:
    claims = ctx.get("claims")
    if not isinstance(claims, list):
        raise MissingInput("input 'claims' must be a list of records")
    groups: dict[tuple, dict[int, list[dict]]] = {}
    skipped = 0
    for c in claims:
        sign = DIRECTIONS.get(str((c or {}).get("direction", "")).strip().lower()) if isinstance(c, dict) else None
        if sign is None or not all(c.get(k) for k in ("subject", "predicate", "object")):
            skipped += 1
            continue
        key = (str(c["subject"]), str(c["predicate"]), str(c["object"]), str(c.get("context") or ""))
        groups.setdefault(key, {}).setdefault(sign, []).append(c)
    out = []
    for key in sorted(groups):
        g = groups[key]
        if 1 in g and -1 in g:
            def brief(rows):
                return [{"ref": r.get("ref") or r.get("id"), "source": r.get("source"), "direction": r.get("direction"),
                         "evidence_type": r.get("evidence_type")} for r in rows[:MAX_LISTED]]
            out.append({"summary": f"{key[0]} {key[1]} {key[2]}" + (f" [{key[3]}]" if key[3] else "") + ": recorded with opposite directions.",
                        "detail": {"subject": key[0], "predicate": key[1], "object": key[2], "context": key[3] or None,
                                   "one_direction": brief(g[1]), "other_direction": brief(g[-1]),
                                   "note": "Two records disagree. This does not say which is right; the records may differ in "
                                           "dose, tissue, population or method that the context field does not capture."}})
    if out and skipped:
        out.append({"summary": f"{skipped} claim(s) had no usable direction or no subject, predicate and object, and were not compared.",
                    "detail": {"skipped": skipped, "directions_understood": sorted(DIRECTIONS)}})
    return out


# -------------------------------------------------------------------------------------------------- benchmark_summary
def _v3(doc: dict) -> list[dict]:
    out = []
    for name, split in sorted((doc.get("splits") or {}).items()):
        better, worse, unclear, no_cmp = [], [], [], []
        for row in split.get("leaderboard") or []:
            if row.get("scorer") == "popularity":
                continue
            ci = row.get("delta_vs_popularity_ci")
            entry = {"scorer": row.get("scorer"), "leaky": row.get("leaky"), "delta_vs_popularity_mean": row.get("delta_vs_popularity_mean"),
                     "delta_vs_popularity_ci": ci}
            if not (isinstance(ci, list) and len(ci) == 2 and all(isinstance(x, (int, float)) for x in ci)):
                no_cmp.append(entry)
            elif ci[0] > 0:
                better.append(entry)
            elif ci[1] < 0:
                worse.append(entry)
            else:
                unclear.append(entry)
        clean_better = [e["scorer"] for e in better if not e["leaky"]]
        out.append({"summary": f"{name}: {len(better)} scorer(s) above popularity ({len(clean_better)} of them not marked leaky), "
                               f"{len(worse)} below, {len(unclear)} not distinguishable from it.",
                    "detail": {"file": "reports/v3/benchmark.json", "split": name, "task": split.get("task"), "diseases": split.get("diseases"),
                               "rule": "above: the whole interval of the paired mean AUROC difference is over 0; below: the whole "
                                       "interval is under 0; otherwise not distinguishable. Numbers are copied from the file.",
                               "above_popularity": better, "below_popularity": worse, "not_distinguishable": unclear,
                               "no_comparison_in_file": no_cmp, "split_notes": split.get("notes"),
                               "caution": "A scorer marked leaky uses data newer than the split; its number is not a prospective result."}})
    return out


def _v4(doc: dict) -> list[dict]:
    base = (doc.get("parameters") or {}).get("baseline")
    rows = [p for p in doc.get("paired") or [] if p.get("b") == base]
    by_model: dict[str, dict[str, list]] = {}
    for p in rows:
        by_model.setdefault(str(p.get("a")), {}).setdefault(str(p.get("verdict")), []).append(
            {"metric": p.get("metric"), "mean": p.get("mean"), "lo": p.get("lo"), "hi": p.get("hi"), "n": p.get("n")})
    pending = sorted(k for k, m in (doc.get("models") or {}).items() if "pending" in str(m.get("status", "")).lower())
    parts = [f"{m}: " + ", ".join(f"{len(v)} {k}" for k, v in sorted(vs.items())) for m, vs in sorted(by_model.items())]
    return [{"summary": f"v4 against its own baseline ({base}); it has no popularity baseline. " + ("; ".join(parts) + "." if parts else "No paired rows.")
                        + (f" No number exists for: {', '.join(pending)}." if pending else ""),
             "detail": {"file": "reports/v4/benchmark.json", "generated": doc.get("generated"), "baseline": base,
                        "baseline_note": doc.get("baseline_note"), "verdicts_are": "the file's own `verdict` field per metric",
                        "by_model": by_model, "models_without_results": pending}}]


def _benchmark_summary(ctx: ReadOnlyContext) -> list[dict]:
    out, missing = [], []
    for name, fn in (("benchmark_v3", _v3), ("benchmark_v4", _v4)):
        try:
            doc = ctx.get(name)
        except MissingInput as e:
            missing.append(str(e))
            continue
        if isinstance(doc, dict):
            out += fn(doc)
    if len(missing) == 2:
        raise MissingInput("; ".join(missing))
    if missing:
        out.append({"summary": "One benchmark file was not available and is not summarised.", "detail": {"missing": missing}})
    return out


# ------------------------------------------------------------------------------------------------------- report_draft
def _line(text: object, limit: int = 300) -> str:
    s = " ".join("".join(ch if ch.isprintable() else " " for ch in str(text)).split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _report_draft(ctx: ReadOnlyContext) -> list[dict]:
    try:
        findings = ctx.get("findings")
    except MissingInput:
        findings = [r for r in ctx.read_jsonl("review_queue") if r.get("kind") == "finding" and r.get("job") != "report_draft"]
    if not isinstance(findings, list):
        raise MissingInput("input 'findings' must be a list of findings")
    findings = [f for f in findings if isinstance(f, dict)]
    by_job: dict[str, list[dict]] = {}
    for f in findings:
        by_job.setdefault(str(f.get("job") or "unknown job"), []).append(f)
    lines = ["# DRAFT: job findings (unreviewed)", "",
             "> DRAFT. Assembled by a program from job findings. No person has reviewed it. Every line is an observation",
             "> for review, not a result, and nothing here is a clinical statement.", ""]
    if not findings:
        lines += ["No findings were available to assemble.", ""]
    for job in sorted(by_job):
        lines += [f"## {_line(job, 80)}", ""]
        for f in by_job[job]:
            lines.append(f"- [{_line(f.get('status') or 'needs_review', 40)}] {_line(f.get('summary'))} (`{_line(f.get('id') or 'no id', 80)}`)")
        lines.append("")
    lines += ["## Not done", "", "- No finding was checked against its source.", "- No number was recomputed.",
              "- Nothing was added to the graph, the store, predictions/ or reports/.", ""]
    return [{"summary": f"DRAFT, unreviewed: a markdown summary of {len(findings)} finding(s) from {len(by_job)} job(s).",
             "detail": {"draft": True, "reviewed": False, "findings_used": len(findings), "jobs": sorted(by_job),
                        "markdown": "\n".join(lines)}}]


monitor_releases = register(Job("monitor_releases", "Compare two release manifests: compatibility and files that differ.",
                                _monitor_releases, inputs=("manifest_old", "manifest_new", "edges_old", "edges_new")))
provenance_review = register(Job("provenance_review", "List records with an unknown source, address or licence, or a retracted status.",
                                 _provenance_review, inputs=("claim_evidence", "records")))
contradiction_check = register(Job("contradiction_check", "Find the same subject, predicate and object recorded with opposite directions.",
                                   _contradiction_check, inputs=("claims",)))
benchmark_summary = register(Job("benchmark_summary", "Which scorers do or do not beat the baseline, quoting only numbers in the benchmark files.",
                                 _benchmark_summary, inputs=("benchmark_v3", "benchmark_v4")))
report_draft = register(Job("report_draft", "Assemble a markdown DRAFT from other jobs' findings. Unreviewed.",
                            _report_draft, inputs=("findings", "review_queue")))
JOBS = (monitor_releases, provenance_review, contradiction_check, benchmark_summary, report_draft)


def default_context(directory: Path | None = None, files: dict[str, Path | str] | None = None) -> ReadOnlyContext:
    """The context `dig jobs run` uses: the two committed benchmark files and the review queue, plus any files the
    caller names (`--input name=path`). Release manifests, records and claims have no default: name them."""
    from ..config import REPORTS
    from .framework import QUEUE, default_dir
    d = Path(directory) if directory is not None else default_dir()
    base = {"benchmark_v3": REPORTS / "v3" / "benchmark.json", "benchmark_v4": REPORTS / "v4" / "benchmark.json", "review_queue": d / QUEUE}
    return ReadOnlyContext(files={**base, **(files or {})})
