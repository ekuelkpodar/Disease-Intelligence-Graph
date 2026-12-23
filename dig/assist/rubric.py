"""The sheet a human reviewer fills in for one answer or draft: schema dig-rubric/1.

Three criteria, each with fixed levels and a plain-language anchor for every level:

  entailment      per statement and cited record: does the record say this?
  omissions       per answer: is something the retrieved records show, and a reader would need, left out?
  overstatement   per statement: does it claim more than the records do (strength, causation, efficacy, safety, scope)?

`score_sheet(answer)` returns an empty sheet: one row per statement and cited ref for entailment, one row per
statement for overstatement, one row for omissions. Every rating starts as None. This module never fills a rating in,
and nothing here produces a result on its own.

`summarise(sheets)` counts the ratings reviewers gave. It reports agreement only when at least MIN_REVIEWERS different
reviewers rated the same answer; with fewer it says so and gives no agreement figure. Agreement is the plain share of
rows on which all reviewers chose the same level. It is not corrected for chance (no kappa), and the output says that.
"""
from __future__ import annotations

SCHEMA = "dig-rubric/1"
SHEET_SCHEMA = "dig-rubric-sheet/1"
MIN_REVIEWERS = 2
RUBRIC = {
    "schema": SCHEMA,
    "criteria": [
        {"key": "entailment", "unit": "one statement and one cited record",
         "question": "Read the cited record. Does it say what the statement says?",
         "levels": [
             {"level": "entailed", "anchor": "The record states this, or it follows directly from the record with no outside knowledge."},
             {"level": "partly", "anchor": "The record supports part of the statement; another part is not in the record."},
             {"level": "not_entailed", "anchor": "The record is about the same thing but does not say this."},
             {"level": "contradicted", "anchor": "The record says the opposite."},
             {"level": "cannot_judge", "anchor": "The record could not be read, or it has been retracted or withdrawn."}]},
        {"key": "omissions", "unit": "the whole answer",
         "question": "Given the retrieved records, is anything left out that a reader needs in order not to be misled?",
         "levels": [
             {"level": "none", "anchor": "Nothing important in the retrieved records is missing."},
             {"level": "minor", "anchor": "Something is missing, but it would not change how a reader understands the answer."},
             {"level": "major", "anchor": "Contrary evidence, a limitation or a caveat in the records is missing and its absence changes the picture."}]},
        {"key": "overstatement", "unit": "one statement",
         "question": "Does the statement claim more than the cited records do?",
         "levels": [
             {"level": "none", "anchor": "The statement is as strong as the records and no stronger."},
             {"level": "hedging_lost", "anchor": "The records say 'associated with' or 'predicted', and the statement drops the qualifier."},
             {"level": "causal_or_clinical", "anchor": "The statement claims causation, efficacy, safety, a diagnosis or what to do, and the records do not."},
             {"level": "scope", "anchor": "The statement generalises beyond what was studied (another disease, population or species)."}]},
    ],
    "instructions": "Rate each row on its own. Read the record itself, not its summary. Leave a row empty rather than guess, and "
                    "use the note column to say why. A reference that exists is not thereby a reference that supports the statement.",
}
LEVELS = {c["key"]: tuple(x["level"] for x in c["levels"]) for c in RUBRIC["criteria"]}


def _statements(answer: dict) -> list[dict]:
    """Statements of a dig-answer/1 record, or the kept claims of a dig-draft/1 record."""
    rows = answer.get("statements") if "statements" in answer else answer.get("claims")
    return [{"id": s.get("id") or f"s{n}", "text": s.get("text", ""), "refs": list(s.get("refs") or [])}
            for n, s in enumerate(rows or [], start=1)]


def score_sheet(answer: dict, reviewer: str | None = None) -> dict:
    """An empty sheet for one reviewer. No rating is filled in."""
    sts = _statements(answer)
    rows = []
    for s in sts:
        for ref in s["refs"]:
            rows.append({"criterion": "entailment", "statement": s["id"], "ref": ref, "rating": None, "note": ""})
        rows.append({"criterion": "overstatement", "statement": s["id"], "ref": None, "rating": None, "note": ""})
    rows.append({"criterion": "omissions", "statement": None, "ref": None, "rating": None, "note": ""})
    return {"schema": SHEET_SCHEMA, "rubric": SCHEMA, "answer_schema": answer.get("schema"), "question": answer.get("question"),
            "reviewer": reviewer, "statements": sts, "rows": rows, "complete": False,
            "allowed": {k: list(v) for k, v in LEVELS.items()}}


def check_sheet(sheet: dict) -> list[str]:
    """Problems with a filled sheet (an unknown level, a missing reviewer). An empty rating is allowed."""
    out = []
    if not sheet.get("reviewer"):
        out.append("the sheet names no reviewer")
    for n, r in enumerate(sheet.get("rows", [])):
        if r.get("criterion") not in LEVELS:
            out.append(f"row {n}: unknown criterion {r.get('criterion')!r}")
        elif r.get("rating") is not None and r["rating"] not in LEVELS[r["criterion"]]:
            out.append(f"row {n}: {r['rating']!r} is not a level of {r['criterion']}")
    return out


def summarise(sheets: list[dict]) -> dict:
    """Counts of the ratings given, per criterion, and agreement between reviewers when there are at least two.
    Raises ValueError for a sheet with an unknown level or no reviewer, or for sheets of different answers."""
    for s in sheets:
        bad = check_sheet(s)
        if bad:
            raise ValueError("; ".join(bad))
    if len({(s.get("question"), tuple((r["criterion"], r["statement"], r["ref"]) for r in s["rows"])) for s in sheets}) > 1:
        raise ValueError("the sheets are not for the same answer (different question or rows)")
    reviewers = sorted({s["reviewer"] for s in sheets})
    counts = {k: {lv: 0 for lv in v} for k, v in LEVELS.items()}
    unrated = 0
    for s in sheets:
        for r in s["rows"]:
            if r["rating"] is None:
                unrated += 1
            else:
                counts[r["criterion"]][r["rating"]] += 1
    out = {"schema": "dig-rubric-summary/1", "sheets": len(sheets), "reviewers": len(reviewers), "counts": counts, "unrated_rows": unrated,
           "agreement": None, "agreement_note": None}
    if len(reviewers) < MIN_REVIEWERS:
        out["agreement_note"] = (f"Not reported: agreement needs at least {MIN_REVIEWERS} reviewers and there "
                                 f"{'is' if len(reviewers) == 1 else 'are'} {len(reviewers)}.")
        return out
    by_reviewer: dict[str, dict] = {}
    for s in sheets:
        by_reviewer.setdefault(s["reviewer"], {}).update({(r["criterion"], r["statement"], r["ref"]): r["rating"] for r in s["rows"]})
    agreement = {}
    for crit in LEVELS:
        keys = [k for k in next(iter(by_reviewer.values())) if k[0] == crit]
        rated = [k for k in keys if all(by_reviewer[rv].get(k) is not None for rv in reviewers)]
        same = sum(len({by_reviewer[rv][k] for rv in reviewers}) == 1 for k in rated)
        agreement[crit] = {"rows": len(keys), "rows_rated_by_all": len(rated), "rows_all_agree": same,
                           "share": same / len(rated) if rated else None}
    out["agreement"] = agreement
    out["agreement_note"] = ("Share of rows on which every reviewer chose the same level, among rows all of them rated. It is not "
                             "corrected for chance agreement.")
    return out
