"""Checks the references of a drafted answer against the set of records that was actually retrieved.

`validate(draft_claims, retrieved)` answers three separate questions for every reference of every claim, and keeps
them separate in the output (schema dig-citation-check/1):

  reference_in_retrieved_set   is this id one of the records the draft was given? If not, the reference is counted
                               as invented (`invented_reference`), whatever it looks like.
  reference_exists             true when the id is in the retrieved set (the record is there to be read); false when
                               the id is not even well formed; "not checked" otherwise. Nothing is looked up outside
                               the retrieved set, and no network is used.
  support                      always "not assessed" unless a human assessment is passed in. A reference that exists
                               is not thereby a reference that supports the claim: only a person who reads the record
                               can say that (dig/assist/rubric.py is the sheet for it).

A record whose `review_status` is retracted or withdrawn is flagged and cannot support a claim, even when a human
assessment says it does.

Identifier syntax: an answer ref (`dig:` + 12 hex digits), `PMID:` + digits, a DOI (`10.` + registrant + `/` + suffix,
with or without `DOI:` or a doi.org address), or a CURIE whose prefix is known (KNOWN_PREFIXES).
"""
from __future__ import annotations

import re

SCHEMA = "dig-citation-check/1"
NOT_ASSESSED = "not assessed"
CANNOT_SUPPORT = ("retracted", "withdrawn")
SUPPORT_LEVELS = ("supported", "partly_supported", "not_supported")
KNOWN_PREFIXES = frozenset({
    "dig", "PMID", "PMC", "DOI", "MONDO", "DOID", "EFO", "HP", "ORPHA", "OMIM", "OMIMPS", "MESH", "NCIT", "UMLS", "MEDGEN",
    "GARD", "SCTID", "ICD10CM", "ICD10WHO", "ENSEMBL", "ENSG", "HGNC", "NCBIGene", "UniProtKB", "CHEMBL", "CHEBI", "DRUGBANK",
    "REACT", "GO", "UBERON", "CL", "RHEA", "NCT"})
_PMID = re.compile(r"^(?:pmid|pubmed)\s*:?\s*(\d{1,9})$", re.IGNORECASE)
_DOI = re.compile(r"^(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[^\s\"<>]+)$", re.IGNORECASE)
_REF = re.compile(r"^dig:[0-9a-f]{12}$")
_CURIE = re.compile(r"^([A-Za-z][A-Za-z0-9_.]*):([A-Za-z0-9_.\-]+)$")
NOTE = ("A reference that is in the retrieved set exists and can be read. That is not the same as supporting the claim: "
        "support is \"not assessed\" until a person has read the record and filled in the rubric.")


def normalise(identifier: object) -> tuple[str | None, str]:
    """(canonical id or None when the syntax is not valid, kind). Kinds: ref, pmid, doi, curie, invalid."""
    s = " ".join(str(identifier or "").split())
    if _REF.match(s):
        return s, "ref"
    m = _PMID.match(s)
    if m:
        return f"PMID:{int(m.group(1))}", "pmid"
    m = _DOI.match(s)
    if m:
        return "DOI:" + m.group(1).lower().rstrip(".,;"), "doi"
    m = _CURIE.match(s)
    if m and m.group(1) in KNOWN_PREFIXES and m.group(1) not in ("dig", "PMID", "DOI"):
        return s, "curie"
    return None, "invalid"


def keys(record: dict) -> set[str]:
    """Every valid id a retrieved record can be cited by: its `ref`, `id`, `pmid` and `doi`."""
    out = set()
    for fld, prefix in (("ref", ""), ("id", ""), ("pmid", "PMID:"), ("doi", "")):
        v = record.get(fld)
        if v in (None, ""):
            continue
        k, _ = normalise(v if not prefix or str(v).upper().startswith(prefix) else prefix + str(v))
        if k:
            out.add(k)
    return out


def validate(draft_claims: list[dict], retrieved: list[dict], assessments: dict[tuple[str, str], dict] | None = None) -> dict:
    """`draft_claims`: [{"text", "refs": [...]}, ...] (an optional "id"; otherwise c1, c2, ...).
    `retrieved`: the records the draft was written from. `assessments`: (claim id, canonical ref) -> {"support": one of
    SUPPORT_LEVELS, "reviewer": name}; only a human supplies these."""
    by_key: dict[str, dict] = {}
    for r in retrieved:
        for k in keys(r):
            by_key.setdefault(k, r)
    assessments = assessments or {}
    claims, counts = [], {"claims": 0, "kept": 0, "missing_reference": 0, "invented_reference": 0, "invalid_identifier": 0,
                          "retracted_reference": 0, "bad_assessment": 0}
    for n, c in enumerate(draft_claims, start=1):
        cid = str(c.get("id") or f"c{n}")
        refs_in = c.get("refs") or []
        refs_in = [refs_in] if isinstance(refs_in, str) else list(refs_in)
        problems, refs, usable = [], [], []
        if not refs_in:
            problems.append("missing_reference")
        for raw in refs_in:
            canon, kind = normalise(raw)
            rec = by_key.get(canon) if canon else None
            status = str((rec or {}).get("review_status") or "").lower() or None
            entry = {"given": str(raw)[:200], "id": canon, "kind": kind, "syntax_valid": canon is not None,
                     "reference_in_retrieved_set": rec is not None,
                     "reference_exists": True if rec is not None else False if canon is None else "not checked",
                     "review_status": status, "support": NOT_ASSESSED, "assessed_by": None, "problems": []}
            if canon is None:
                entry["problems"].append("invalid_identifier")
            if rec is None:
                entry["problems"].append("invented_reference")
            elif status in CANNOT_SUPPORT:
                entry["problems"].append("retracted_reference")
                entry["support"] = f"cannot support ({status})"
            else:
                usable.append(canon)
                a = assessments.get((cid, canon))
                if a is not None:
                    if a.get("support") in SUPPORT_LEVELS and a.get("reviewer"):
                        entry["support"], entry["assessed_by"] = a["support"], str(a["reviewer"])[:120]
                    else:
                        entry["problems"].append("bad_assessment")
            problems += entry["problems"]
            refs.append(entry)
        problems = list(dict.fromkeys(problems))
        keep = bool(usable) and not {"invented_reference", "invalid_identifier", "missing_reference"} & set(problems)
        counts["claims"] += 1
        counts["kept"] += keep
        for p in problems:
            counts[p] += 1
        supports = [r["support"] for r in refs if r["support"] in SUPPORT_LEVELS]
        claims.append({"id": cid, "text": str(c.get("text") or "")[:1000], "references": refs, "usable_references": usable,
                       "problems": problems, "keep": keep,
                       "support": NOT_ASSESSED if not supports else "supported" if all(s == "supported" for s in supports)
                       else "not_supported" if all(s == "not_supported" for s in supports) else "partly_supported"})
    return {"schema": SCHEMA, "claims": claims, "counts": counts, "retrieved_records": len(retrieved),
            "all_references_in_retrieved_set": counts["invented_reference"] == 0 and counts["missing_reference"] == 0,
            "support_assessed": any(c["support"] != NOT_ASSESSED for c in claims), "note": NOTE}
