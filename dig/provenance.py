"""Milestone M3: trace a claim to its original evidence (schema `dig-claim/1`).

A CLAIM is one typed statement: subject, predicate, object, a context and a version. An EVIDENCE record is one
reason to believe it, as one database relayed it. The graph's collapsed edges keep one row per
(subject, predicate, object, evidence_type) with parallel per-source lists; this module adds the layer above that:
which study each record rests on, who relayed it, and what is not known about it. Nothing here writes to the graph,
the store, `predictions/` or the web bundle. It is a data model plus pure functions that return JSON-ready dicts.

Rules the code enforces
-----------------------
* Evidence types stay separate. A record has exactly one of curated | statistical | text_mined | predicted, every
  count in `summarise` is given per type, and a schema predicate refuses an evidence type its row in
  `dig.schema.PREDICATES` does not allow (so a predicted record cannot hang on CAUSED_BY_GENE).
* A field that is not available is the literal string "unknown" (`UNKNOWN`). Never None, never empty, never dropped.
  `normalise()` enforces this and raises ValueError on a value outside an enumeration.
* A record from a local-only source (dig/store.py `LOCAL_ONLY_EDGE_SOURCES`, plus `EXTRA_LOCAL_ONLY` here) has
  `shippable = False`. So has a record whose sources are all unknown: what cannot be named cannot be cleared.
  With `shippable_only=True` such records are removed BEFORE anything is computed, so no identifier, group or
  conflict derived from them can appear; only their count is reported.

JSON form of a claim (`Claim.to_json()`; every key always present)
-------------------------------------------------------------------
  schema            "dig-claim/1"
  id                "claim:" + 24 hex characters, see "Claim id" below
  subject, object   CURIEs (or the graph's bare ENSG... / CHEMBL... ids)
  predicate         a key of dig.schema.PREDICATES, or an extension predicate starting with "digx:"
  subject_type, object_type   node type from dig.schema.node_type, or "unknown"
  biolink_predicate           from dig.schema.PREDICATES, or "unknown" for an extension predicate
  context           dict of qualifiers (tissue, population, direction, ...); {} allowed
  version           release or graph version string, or "unknown"
  evidence_types    sorted list of the types present, or "unknown" when no evidence is attached yet

Claim id. `id = "claim:" + sha256(canonical)[:24]`, where canonical is the UTF-8 JSON text of
`["dig-claim-id/1", subject, predicate, object, context]` written with sorted keys, separators "," and ":" and
ASCII escapes. Context entries whose value is unknown are left out first, so `{}` and `{"tissue": "unknown"}` give
the same id. The version and the evidence are NOT in the hash: the id survives a source refresh and a new release,
and changes only when the statement or its context changes.

JSON form of an evidence record (`Evidence.to_json()`; every key always present)
--------------------------------------------------------------------------------
  id                    "ev:" + 24 hex (hash of claim id, type, sources, record id, identifiers, context)
  claim_id              the claim it supports or disputes
  evidence_type         curated | statistical | text_mined | predicted
  original_source       who produced the observation, or "unknown"
  aggregator_chain      list, from the database DIG read back towards the original source; "unknown" if not known.
                        When the database DIG read is itself the origin, the chain has that one name
  record_id             the source's own record identifier
  source_version        version of the database DIG read (not in the M3 list; the edge table carries it)
  source_score          the source's score for the edge, a number (its meaning differs by source; it is not an effect)
  publications          list of normalised ids (PMID:..., DOI:..., PMCID:...), or "unknown"
  study_ids             list of study identifiers (trial registry, GWAS/EWAS catalogue ...), or "unknown"
  mapping_justification an SSSOM justification CURIE ("semapv:..."), or "unknown"
  mapping_ambiguous     true | false | "unknown"
  population, tissue, measurement     strings
  observation_date, public_date, ingestion_date     ISO dates (YYYY, YYYY-MM or YYYY-MM-DD)
  effect                {value: number, unit: string, direction: increase | decrease | no_effect}
  uncertainty           {kind: string such as "ci95", lo: number, hi: number, se: number}
  review_status         reviewed | unreviewed | retracted | withdrawn
  license, source_url   strings
  independence_group    filled by `independence_groups`
  shippable             true | false (always a boolean)
Any of these except `id`, `claim_id`, `evidence_type` and `shippable` can be "unknown"; inside `effect` and
`uncertainty` each key can be "unknown" on its own.

What the current graph can fill (`from_edge`)
---------------------------------------------
From one collapsed edge row: claim subject/predicate/object, evidence_type, the database DIG read (first entry of
`aggregator_chain`), `source_version`, `source_score`, `shippable`, and `original_source` only for the sources that
dig/graph/assemble.py already records as relayed (`AGGREGATOR`: the Monarch and Open Targets relays). From the
per-source qualifiers: `publications` when a source wrote a `pmids` list (today only HMDB, which is local-only) and
`study_ids` when it wrote `studies` (today only the EWAS Catalog). Everything else is "unknown" until the ingests
carry it: record ids, mapping justification, population, tissue, measurement, all three dates, effect, uncertainty,
review status, licence per record, source URL. The claim context is {} because collapsed edges keep their
qualifiers per source, not per statement. `data/graph` does not exist where this was written, so `from_edge` has
only been run on synthetic rows.

Known limits
------------
* Identifiers are linked by text only. A record that cites a paper by PMID and another that cites the same paper by
  DOI are NOT linked unless some record carries both. One study published in several papers is linked only through
  a shared study id. So `independent_groups` is an upper bound on the number of independent studies.
* A shared identifier says "same underlying study", not "same analysis". Two analyses of one cohort published under
  different identifiers count as two groups.
* `to_kgx_edge` was written from memory of the Biolink slot names and was not validated with kgx.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

from .schema import EVIDENCE_TYPES, PREDICATES, node_type

SCHEMA = "dig-claim/1"
ID_RECIPE = "dig-claim-id/1"          # part of the hashed text; change it only with a new id recipe
UNKNOWN = "unknown"
HASH_CHARS = 24
EVIDENCE_ORDER = ("curated", "statistical", "text_mined", "predicted")
assert set(EVIDENCE_ORDER) == EVIDENCE_TYPES
EXTENSION_PREFIX = "digx:"            # predicates outside dig.schema.PREDICATES; never written to the graph
HYPOTHESIS_PREDICATE = "digx:PREDICTED_TO_TREAT"
REVIEW_STATUSES = ("reviewed", "unreviewed", "retracted", "withdrawn", UNKNOWN)
DIRECTIONS = ("increase", "decrease", "no_effect", UNKNOWN)
JUSTIFICATION_PREFIX = "semapv:"
CONTEXT_FIELDS = ("population", "tissue", "measurement")
# Local-only names that dig/store.py's edge-source prefixes do not cover (they never were graph edge sources).
# Compared after dropping case, spaces and punctuation.
EXTRA_LOCAL_ONLY = ("repurposinghub", "phecode", "clinicaltrials", "dengplasma", "ctd", "foodb", "hmdb", "finngen",
                    "omnipath", "collectri")
# per-source qualifier keys the ingests write today that name a publication or a study
QUALIFIER_PUBLICATION_KEYS = ("pmids",)
QUALIFIER_STUDY_KEYS = ("studies",)

LABEL = "Hypothesis, not a recommendation"
FAILED_TRIAL_SENTENCE = "A failed trial does not establish general ineffectiveness."
TRIALS_LOCAL_NOTE = ("Trial records are local-only data and are not shown in this view. "
                     "Nothing here says whether a trial exists, failed or was stopped.")
COUNTER_STATUSES = ("found", "none_found", "unassessed")
COUNTER_KINDS = ("contraindication", "harmful_direction", "target_safety", "failed_trials")
NETWORKS = ("string", "huri", "bioplex", "consensus")     # the four Phase 1 networks (columns z_<name>)
# hypothesis columns that come from ClinicalTrials.gov: read only when local=True
TRIAL_KEYS = ("trials_failed_efficacy", "trials_stopped_safety", "trial_ids", "stop_reasons")
STOP_REASON_KEYS = ("trial_id", "category", "reason", "phase", "condition", "population")
NOVELTY_KEYS = ("n_targets", "n_targets_with_papers", "target_papers_median", "target_pct_median",
                "least_studied_target", "least_studied_papers", "least_studied_pct", "n_targets_understudied",
                "disease_papers", "disease_pct", "tdl_counts")
PROXIMITY_ASSUMPTIONS = [
    "The drug's listed targets are the ones through which it acts.",
    "The disease's gene set is correct and complete enough to place the disease in the network.",
    ("Network closeness between targets and disease genes means the drug can affect the disease. "
    "It does not say whether the effect helps or harms."),
    ("The interaction network is treated as complete and unbiased. It is neither: well-studied proteins have "
    "more recorded interactions."),
    "The degree-matched random sets are a fair null for this drug and disease.",
]


# ------------------------------------------------------------------ unknown handling
def is_unknown(v: Any) -> bool:
    """True for None, NaN, an empty or blank string, an empty list or dict, and "unknown" in any case."""
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    if isinstance(v, str):
        return v.strip() == "" or v.strip().lower() == UNKNOWN
    if isinstance(v, (list, tuple, set, frozenset, dict)):
        return len(v) == 0
    return False


def _text(v: Any, name: str) -> str:
    if is_unknown(v):
        return UNKNOWN
    if not isinstance(v, str):
        raise ValueError(f"{name}: expected text, got {type(v).__name__}")  # noqa: TRY004
    return v.strip()


def _number(v: Any, name: str) -> float | int | str:
    if is_unknown(v):
        return UNKNOWN
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{name}: expected a number, got {v!r}")  # noqa: TRY004
    if math.isinf(v):
        raise ValueError(f"{name}: not finite")
    return v


def _enum(v: Any, allowed: tuple[str, ...], name: str) -> str:
    v = _text(v, name)
    if v not in allowed:
        raise ValueError(f"{name}: {v!r} is not one of {list(allowed)}")
    return v


def _date(v: Any, name: str) -> str:
    v = _text(v if not isinstance(v, (dt.date, dt.datetime)) else v.isoformat()[:10], name)
    if v == UNKNOWN:
        return v
    if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", v):
        raise ValueError(f"{name}: {v!r} is not an ISO date (YYYY, YYYY-MM or YYYY-MM-DD)")
    try:
        dt.date(int(v[:4]), int(v[5:7] or 1), int(v[8:10] or 1))
    except ValueError as e:
        raise ValueError(f"{name}: {v!r} is not a real date") from e
    return v


def _hash(parts: Any) -> str:
    text = json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:HASH_CHARS]


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def local_only(source: str) -> bool:
    """True when a source name belongs to a source whose rows must not leave the machine."""
    from .store import is_local_only
    q = _squash(source)
    return is_local_only(source) or any(q.startswith(p) for p in EXTRA_LOCAL_ONLY)


# ------------------------------------------------------------------ identifiers
def normalise_identifier(raw: Any, kind: str = "publication") -> str:
    """One spelling per identifier, so that the same paper or study cited in two styles is recognised.

    PubMed ids become `PMID:<digits>` (from "PMID: 123", "pubmed:123", a pubmed URL, or bare digits in a
    publication list), DOIs become `DOI:<lower-case doi>` (from "doi:", doi.org and dx.doi.org forms), PMC ids
    become `PMCID:PMC<digits>`. Anything else is kept, with spaces collapsed, and upper-cased when it is a study id
    (NCT, GCST ... ids are case-insensitive). Bare digits in a study list are NOT taken to be PubMed ids."""
    if kind not in ("publication", "study"):
        raise ValueError(f"unknown identifier kind {kind!r}")
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        raise ValueError(f"identifier must be text or an integer, got {raw!r}")  # noqa: TRY004
    s = re.sub(r"\s+", " ", str(raw)).strip()
    if is_unknown(s):
        raise ValueError("an unknown identifier cannot be in a list; leave the list out instead")
    m = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", s, re.IGNORECASE) or re.fullmatch(r"(?:pmid|pubmed)\s*:?\s*(\d+)", s, re.IGNORECASE)
    if m or (kind == "publication" and s.isdigit()):
        return f"PMID:{int(m.group(1) if m else s)}"
    m = re.fullmatch(r"(?:pmcid\s*:?\s*)?pmc\s*(\d+)", s, re.IGNORECASE)
    if m:
        return f"PMCID:PMC{int(m.group(1))}"
    m = re.fullmatch(r"(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)?(10\.\d{4,9}/\S+)", s, re.IGNORECASE)
    if m:
        return "DOI:" + m.group(1).lower()
    return s.upper() if kind == "study" else s


def _id_list(v: Any, kind: str, name: str) -> list[str] | str:
    if is_unknown(v):
        return UNKNOWN
    if isinstance(v, (str, int)) and not isinstance(v, bool):
        v = [v]
    if not isinstance(v, (list, tuple, set, frozenset)):
        raise ValueError(f"{name}: expected a list of identifiers")  # noqa: TRY004
    return sorted({normalise_identifier(x, kind) for x in v})


# ------------------------------------------------------------------ claim
def _curie(v: Any, name: str) -> str:
    v = _text(v, name)
    if v == UNKNOWN:
        raise ValueError(f"{name}: a claim needs a {name}")
    if node_type(v) is None and not re.fullmatch(r"[A-Za-z][\w.]*:\S+", v):
        raise ValueError(f"{name}: {v!r} is not a CURIE")
    return v


def _context(ctx: Any) -> dict:
    """Keys are text; values are text, numbers, booleans or lists of text. Unknown values are dropped (see module
    docstring: an unknown qualifier and an absent one are the same statement)."""
    if ctx is None or ctx == UNKNOWN:
        return {}
    if not isinstance(ctx, dict):
        raise ValueError("context: expected a dict")  # noqa: TRY004
    out = {}
    for k in sorted(ctx):
        v = ctx[k]
        if not isinstance(k, str) or not k.strip():
            raise ValueError(f"context: key {k!r} is not text")
        if is_unknown(v):
            continue
        if isinstance(v, (list, tuple, set, frozenset)):
            if not all(isinstance(x, str) for x in v):
                raise ValueError(f"context[{k}]: a list must hold text only")
            v = sorted(set(v))
        elif isinstance(v, str):
            v = v.strip()
        elif isinstance(v, float) and math.isinf(v) or not isinstance(v, (bool, int, float)):
            raise ValueError(f"context[{k}]: unsupported value {v!r}")
        out[k.strip()] = v
    return out


def _types(v: Any, name: str = "evidence_types") -> list[str] | str:
    if is_unknown(v):
        return UNKNOWN
    if isinstance(v, str):
        raise ValueError(f"{name}: expected a list, never one merged label")  # noqa: TRY004
    bad = set(v) - EVIDENCE_TYPES
    if bad:
        raise ValueError(f"{name}: unknown evidence type {sorted(map(str, bad))}")
    return [t for t in EVIDENCE_ORDER if t in set(v)]


def claim_id(subject: str, predicate: str, obj: str, context: dict | None = None) -> str:
    """The stable id: see "Claim id" in the module docstring. Evidence and version are not part of it."""
    return "claim:" + _hash([ID_RECIPE, subject, predicate, obj, _context(context)])


@dataclass(frozen=True)
class Claim:
    subject: str
    predicate: str
    object: str
    context: dict = field(default_factory=dict)
    version: str = UNKNOWN
    evidence_types: Any = UNKNOWN
    id: str = ""

    def __post_init__(self):
        s, o = _curie(self.subject, "subject"), _curie(self.object, "object")
        p = _text(self.predicate, "predicate")
        if p in PREDICATES:
            dom, rng = PREDICATES[p][0], PREDICATES[p][1]
            for what, x, allowed in (("subject", s, dom), ("object", o, rng)):
                t = node_type(x)
                if t is not None and t not in allowed:
                    raise ValueError(f"{p}: {what} {x!r} is a {t}, expected one of {sorted(allowed)}")
        elif not (p.startswith(EXTENSION_PREFIX) and len(p) > len(EXTENSION_PREFIX)):
            raise ValueError(f"predicate {p!r} is neither in dig.schema.PREDICATES nor a '{EXTENSION_PREFIX}' extension")
        ctx = _context(self.context)
        cid = claim_id(s, p, o, ctx)
        if self.id and self.id != cid:
            raise ValueError(f"claim id {self.id!r} does not match its content (expected {cid})")
        for k, v in (("subject", s), ("predicate", p), ("object", o), ("context", ctx), ("id", cid),
                     ("version", _text(self.version, "version")), ("evidence_types", _types(self.evidence_types))):
            object.__setattr__(self, k, v)

    def to_json(self) -> dict:
        return {"schema": SCHEMA, "id": self.id, "subject": self.subject, "predicate": self.predicate,
                "object": self.object, "subject_type": node_type(self.subject) or UNKNOWN,
                "object_type": node_type(self.object) or UNKNOWN,
                "biolink_predicate": PREDICATES[self.predicate][2] if self.predicate in PREDICATES else UNKNOWN,
                "context": dict(self.context), "version": self.version,
                "evidence_types": list(self.evidence_types) if isinstance(self.evidence_types, list) else UNKNOWN}

    @classmethod
    def from_json(cls, d: dict) -> Claim:
        if d.get("schema", SCHEMA) != SCHEMA:
            raise ValueError(f"not a {SCHEMA} claim: schema {d.get('schema')!r}")
        return cls(subject=d.get("subject"), predicate=d.get("predicate"), object=d.get("object"),
                   context=d.get("context") or {}, version=d.get("version"),
                   evidence_types=d.get("evidence_types"), id=d.get("id") or "")


# ------------------------------------------------------------------ evidence
def _effect(v: Any) -> dict:
    v = {} if is_unknown(v) else v
    if not isinstance(v, dict) or set(v) - {"value", "unit", "direction"}:
        raise ValueError("effect: expected {value, unit, direction}")
    return {"value": _number(v.get("value"), "effect.value"), "unit": _text(v.get("unit"), "effect.unit"),
            "direction": _enum(v.get("direction"), DIRECTIONS, "effect.direction")}


def _uncertainty(v: Any) -> dict:
    v = {} if is_unknown(v) else v
    if not isinstance(v, dict) or set(v) - {"kind", "lo", "hi", "se"}:
        raise ValueError("uncertainty: expected {kind, lo, hi, se}")
    out = {"kind": _text(v.get("kind"), "uncertainty.kind"), "lo": _number(v.get("lo"), "uncertainty.lo"),
           "hi": _number(v.get("hi"), "uncertainty.hi"), "se": _number(v.get("se"), "uncertainty.se")}
    if UNKNOWN not in (out["lo"], out["hi"]) and out["lo"] > out["hi"]:
        raise ValueError("uncertainty: lo is above hi")
    if out["se"] != UNKNOWN and out["se"] < 0:
        raise ValueError("uncertainty: se is negative")
    return out


@dataclass(frozen=True)
class Evidence:
    claim_id: str
    evidence_type: str
    original_source: Any = UNKNOWN
    aggregator_chain: Any = UNKNOWN
    record_id: Any = UNKNOWN
    source_version: Any = UNKNOWN
    source_score: Any = UNKNOWN
    publications: Any = UNKNOWN
    study_ids: Any = UNKNOWN
    mapping_justification: Any = UNKNOWN
    mapping_ambiguous: Any = UNKNOWN
    population: Any = UNKNOWN
    tissue: Any = UNKNOWN
    measurement: Any = UNKNOWN
    observation_date: Any = UNKNOWN
    public_date: Any = UNKNOWN
    ingestion_date: Any = UNKNOWN
    effect: Any = UNKNOWN
    uncertainty: Any = UNKNOWN
    review_status: Any = UNKNOWN
    license: Any = UNKNOWN
    source_url: Any = UNKNOWN
    independence_group: Any = UNKNOWN
    shippable: Any = None
    id: str = ""

    def __post_init__(self):
        v: dict[str, Any] = {}
        cid = _text(self.claim_id, "claim_id")
        if not re.fullmatch(rf"claim:[0-9a-f]{{{HASH_CHARS}}}", cid):
            raise ValueError(f"claim_id {cid!r} is not a claim id")
        v["claim_id"] = cid
        if isinstance(self.evidence_type, (list, tuple, set)):
            raise ValueError("evidence_type: exactly one type per record")  # noqa: TRY004
        v["evidence_type"] = _enum(self.evidence_type, EVIDENCE_ORDER, "evidence_type")
        v["original_source"] = _text(self.original_source, "original_source")
        chain = self.aggregator_chain
        if is_unknown(chain):
            chain = UNKNOWN
        elif isinstance(chain, str) or not all(isinstance(x, str) and not is_unknown(x) for x in chain):
            raise ValueError("aggregator_chain: expected an ordered list of source names")
        else:
            chain = [x.strip() for x in chain]
        v["aggregator_chain"] = chain
        for k in ("record_id", "source_version", "population", "tissue", "measurement", "license", "source_url"):
            v[k] = _text(getattr(self, k), k)
        v["source_score"] = _number(self.source_score, "source_score")
        v["publications"] = _id_list(self.publications, "publication", "publications")
        v["study_ids"] = _id_list(self.study_ids, "study", "study_ids")
        mj = _text(self.mapping_justification, "mapping_justification")
        if mj != UNKNOWN and not re.fullmatch(rf"{JUSTIFICATION_PREFIX}\w+", mj):
            raise ValueError(f"mapping_justification: {mj!r} is not a '{JUSTIFICATION_PREFIX}' term")
        v["mapping_justification"] = mj
        ma = self.mapping_ambiguous
        if not isinstance(ma, bool):
            if not is_unknown(ma):
                raise ValueError(f"mapping_ambiguous: {ma!r} is not true, false or 'unknown'")
            ma = UNKNOWN
        v["mapping_ambiguous"] = ma
        for k in ("observation_date", "public_date", "ingestion_date"):
            v[k] = _date(getattr(self, k), k)
        v["effect"], v["uncertainty"] = _effect(self.effect), _uncertainty(self.uncertainty)
        v["review_status"] = _enum(self.review_status, REVIEW_STATUSES, "review_status")
        v["independence_group"] = _text(self.independence_group, "independence_group")
        names = ([] if chain == UNKNOWN else list(chain)) + ([] if v["original_source"] == UNKNOWN else [v["original_source"]])
        can_ship = bool(names) and not any(local_only(n) for n in names)
        if self.shippable is not None and not isinstance(self.shippable, bool):
            raise ValueError("shippable: expected a boolean")
        if self.shippable is True and not can_ship:
            raise ValueError("shippable=True on a record whose source is local-only or unknown")
        v["shippable"] = can_ship if self.shippable is None else self.shippable
        eid = "ev:" + _hash([cid, v["evidence_type"], v["original_source"], chain, v["record_id"], v["publications"],
                             v["study_ids"], v["population"], v["tissue"], v["measurement"]])
        if self.id and self.id != eid:
            raise ValueError(f"evidence id {self.id!r} does not match its content (expected {eid})")
        v["id"] = eid
        for k, x in v.items():
            object.__setattr__(self, k, x)

    @property
    def relay(self) -> str:
        """The database DIG read the record from (first of the chain), else the original source, else unknown."""
        return self.aggregator_chain[0] if isinstance(self.aggregator_chain, list) else self.original_source

    def to_json(self) -> dict:
        d = {"id": self.id}
        d.update({f.name: getattr(self, f.name) for f in dataclasses.fields(self) if f.name != "id"})
        for k in ("aggregator_chain", "publications", "study_ids"):
            d[k] = list(d[k]) if isinstance(d[k], list) else UNKNOWN
        d["effect"], d["uncertainty"] = dict(self.effect), dict(self.uncertainty)
        return d

    @classmethod
    def from_json(cls, d: dict) -> Evidence:
        known = {f.name for f in dataclasses.fields(cls)}
        extra = set(d) - known
        if extra:
            raise ValueError(f"unknown evidence field(s) {sorted(extra)}")
        return cls(**d)


EVIDENCE_FIELDS = tuple(["id"] + [f.name for f in dataclasses.fields(Evidence) if f.name != "id"])


def normalise(record: Claim | Evidence | dict) -> Claim | Evidence:
    """Return the record in canonical form: every unavailable field is "unknown", identifiers are normalised, ids
    are recomputed and checked, enumerations are validated. A dict with `claim_id` is read as evidence, any other
    dict as a claim. Invalid values raise ValueError."""
    if isinstance(record, (Claim, Evidence)):
        return type(record).from_json(record.to_json())
    if not isinstance(record, dict):
        raise ValueError("normalise: expected a Claim, an Evidence or a dict")  # noqa: TRY004
    return Evidence.from_json(record) if "claim_id" in record else Claim.from_json(record)


def with_evidence(claim: Claim, evidence: list[Evidence]) -> Claim:
    """The same claim (same id) with `evidence_types` set to the types its records carry."""
    return dataclasses.replace(claim, evidence_types=sorted({e.evidence_type for e in evidence}) or UNKNOWN)


def _check_pair(claim: Claim, evidence: list[Evidence]) -> None:
    seen = set()
    for e in evidence:
        if e.claim_id != claim.id:
            raise ValueError(f"evidence {e.id} belongs to {e.claim_id}, not to {claim.id}")
        if e.id in seen:
            raise ValueError(f"evidence {e.id} is given twice")
        seen.add(e.id)
        if claim.predicate in PREDICATES and e.evidence_type not in PREDICATES[claim.predicate][3]:
            raise ValueError(f"{claim.predicate} does not accept {e.evidence_type} evidence")
        if isinstance(claim.evidence_types, list) and e.evidence_type not in claim.evidence_types:
            raise ValueError(f"evidence type {e.evidence_type} is not in the claim's evidence_types")


# ------------------------------------------------------------------ independence
def independence_groups(evidence: list[Evidence]) -> tuple[list[Evidence], list[dict]]:
    """Put records that rest on the same underlying study in one group, whatever database relayed them.

    Two records are linked when they share a normalised publication or study identifier; links are transitive (a
    record with a PMID and a DOI joins the records that carry either). A record with no identifier at all gets a
    group of its own with basis "unknown": nobody can say whether it repeats another record, so it must not be
    counted as an independent replication. A caller who knows two records share a study can say so by giving both
    the same `independence_group` value before the call (any text not starting with "ig:"); that is basis
    "declared" and is treated as one more shared identifier.

    Returns (records with `independence_group` filled, groups). A group is
    {id, basis: "identifier" | "declared" | "unknown", identifiers, evidence_ids, n_records}. Group ids are
    deterministic: a hash of the group's identifiers, or of the record id for an unknown-basis group.
    See the module docstring for what text matching cannot see."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    keys: dict[str, list[str]] = {}
    for e in evidence:
        ks = [k for lst in (e.publications, e.study_ids) if isinstance(lst, list) for k in lst]
        if e.independence_group != UNKNOWN and not e.independence_group.startswith("ig:"):
            ks.append("declared:" + e.independence_group)
        keys[e.id] = ks
        for k in ks[1:]:
            parent[find(k)] = find(ks[0])
    members: dict[str, list[Evidence]] = {}
    for e in evidence:
        root = find(keys[e.id][0]) if keys[e.id] else "record:" + e.id
        members.setdefault(root, []).append(e)
    out, groups = {}, []
    for root, recs in members.items():
        ids = sorted({k for r in recs for k in keys[r.id]})
        if not ids:
            gid, basis = "ig:unknown:" + recs[0].id.split(":", 1)[1], UNKNOWN
        else:
            gid = "ig:" + _hash(ids)
            basis = "identifier" if any(not k.startswith("declared:") for k in ids) else "declared"
        groups.append({"id": gid, "basis": basis, "identifiers": [k for k in ids if not k.startswith("declared:")] or UNKNOWN,
                       "evidence_ids": sorted(r.id for r in recs), "n_records": len(recs)})
        for r in recs:
            out[r.id] = dataclasses.replace(r, independence_group=gid)
    return [out[e.id] for e in evidence], sorted(groups, key=lambda g: g["id"])


# ------------------------------------------------------------------ summary for the evidence drawer
def _same_context(a: dict, b: dict) -> tuple[Any, list[str], list[str]]:
    differs = [f for f in CONTEXT_FIELDS if UNKNOWN not in (a[f], b[f]) and a[f] != b[f]]
    unknown = [f for f in CONTEXT_FIELDS if UNKNOWN in (a[f], b[f])]
    return (False if differs else UNKNOWN if unknown else True), differs, unknown


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def summarise(claim: Claim, evidence: list[Evidence], shippable_only: bool = True) -> dict:
    """Everything the evidence drawer shows for one claim, as a JSON-ready dict.

    Order of work: (1) with `shippable_only`, drop every record with `shippable = False` and remember only how many
    (`local_only_withheld`); (2) group the rest by underlying study; (3) set aside retracted and withdrawn records;
    (4) count and compare what is left.

    Retraction rule. A `retracted` record takes its whole identifier-based group out of the support counts, because
    a retraction is about the study, not about the database that noticed it; the other records of the group are
    listed under `retracted` with reason "same_study_retracted". A `withdrawn` record is about that one database
    entry and removes only itself.

    Keys of the result
      schema, claim (Claim JSON), shippable_only
      records_listed            records in `evidence` (after step 1)
      records                   records counted as support (after step 3)
      independent_groups        groups with a known basis and at least one support record
      groups_with_unknown_basis support records with no publication or study id (each is its own group)
      repeated_citations        support records beyond the first in their group (same study, relayed again)
      text                      e.g. "5 records, 2 independent studies, 1 of unknown basis"
      by_evidence_type          {type: {records, independent_groups, groups_with_unknown_basis}} for all four types,
                                never added up; a study relayed as two types is counted under each
      evidence_types            types among the support records
      groups                    [{id, basis, identifiers, evidence_ids, n_records, n_support, sources,
                                  evidence_types, directions, repeated_citation, status}]
      conflicts                 pairs of observations whose effect directions differ, each side WITH its context:
                                [{kind, same_context, same_study, differs_in, unknown_in, a, b}], a and b being
                                {group, direction, population, tissue, measurement, evidence_ids, sources}.
                                kind: "contradiction" (same context, different studies), "different_contexts"
                                (at least one known context field differs: not a contradiction),
                                "context_unknown" (cannot tell), "relay_disagreement" (one study, relayed with
                                opposite directions)
      conflict_counts           {kind: n} for the four kinds
      retracted                 [{evidence_id, review_status, reason, source, record_id, publications,
                                  independence_group}], and `support_excludes_retracted: true`
      ambiguous_mappings, mappings_unknown, missing_source_url    counts over the support records
      local_only_withheld       number only; 0 when shippable_only is False
      local_only_included       records with shippable = False that ARE in the output (only when not shippable_only)
      shippable                 false when the output holds any local-only record: never export such a summary
      evidence                  the listed records (Evidence JSON, `independence_group` filled)
      notes                     plain sentences the drawer can show
    """
    _check_pair(claim, evidence)
    shown = [e for e in evidence if e.shippable] if shippable_only else list(evidence)
    withheld = len(evidence) - len(shown)
    shown, groups = independence_groups(shown)
    by_id = {e.id: e for e in shown}
    excluded: dict[str, str] = {}
    for g in groups:
        recs = [by_id[i] for i in g["evidence_ids"]]
        study_retracted = g["basis"] != UNKNOWN and any(r.review_status == "retracted" for r in recs)
        for r in recs:
            if r.review_status in ("retracted", "withdrawn"):
                excluded[r.id] = "record"
            elif study_retracted:
                excluded[r.id] = "same_study_retracted"
    support = [e for e in shown if e.id not in excluded]

    def counts(recs: list[Evidence]) -> dict:
        gb = {g["id"]: g["basis"] for g in groups}
        gs = {e.independence_group for e in recs}
        return {"records": len(recs), "independent_groups": sum(gb[g] != UNKNOWN for g in gs),
                "groups_with_unknown_basis": sum(gb[g] == UNKNOWN for g in gs)}

    total = counts(support)
    group_rows = []
    for g in groups:
        recs = [by_id[i] for i in g["evidence_ids"]]
        sup = [r for r in recs if r.id not in excluded]
        status = "supporting" if sup else ("retracted" if any(r.review_status == "retracted" for r in recs) else "withdrawn")
        group_rows.append({**g, "n_support": len(sup), "sources": sorted({r.relay for r in recs}),
                           "evidence_types": [t for t in EVIDENCE_ORDER if any(r.evidence_type == t for r in recs)],
                           "directions": sorted({r.effect["direction"] for r in recs}),
                           "repeated_citation": len(recs) > 1, "status": status})

    units: dict[tuple, list[Evidence]] = {}
    for e in support:
        if e.effect["direction"] != UNKNOWN:
            units.setdefault((e.independence_group, e.population, e.tissue, e.measurement, e.effect["direction"]), []).append(e)
    sides = [{"group": k[0], "direction": k[4], "population": k[1], "tissue": k[2], "measurement": k[3],
              "evidence_ids": sorted(r.id for r in recs), "sources": sorted({r.relay for r in recs})}
             for k, recs in sorted(units.items())]
    conflicts = []
    for i, a in enumerate(sides):
        for b in sides[i + 1:]:
            if a["direction"] == b["direction"]:
                continue
            same, differs, unknown = _same_context(a, b)
            same_study = a["group"] == b["group"]
            kind = ("different_contexts" if same is False else "relay_disagreement" if same_study
                    else "contradiction" if same is True else "context_unknown")
            conflicts.append({"kind": kind, "same_context": same, "same_study": same_study, "differs_in": differs,
                              "unknown_in": unknown, "a": a, "b": b})
    kinds = ("contradiction", "different_contexts", "context_unknown", "relay_disagreement")
    retracted = [{"evidence_id": e.id, "review_status": e.review_status, "reason": excluded[e.id], "source": e.relay,
                  "record_id": e.record_id, "publications": e.publications, "independence_group": e.independence_group}
                 for e in shown if e.id in excluded]
    text = (f"{_plural(total['records'], 'record', 'records')}, "
            f"{_plural(total['independent_groups'], 'independent study', 'independent studies')}, "
            f"{total['groups_with_unknown_basis']} of unknown basis")
    notes = ["Records that cite the same publication or study are one group: a repeated citation, not a replication.",
             ("A record with no publication or study identifier is of unknown basis and is not counted as an "
             "independent study."),
             "Identifiers are matched as text, so the number of independent studies is an upper bound.",
             "Retracted and withdrawn records are listed separately and are not in any support count.",
             ("Opposite directions in different populations, tissues or measurements are listed as different "
             "contexts, not as a contradiction.")]
    if withheld:
        notes.append(f"{_plural(withheld, 'record', 'records')} from local-only sources withheld; nothing about "
                     "them is shown or counted.")
    local_in = sum(not e.shippable for e in shown)
    return {
        "schema": SCHEMA, "claim": claim.to_json(), "shippable_only": bool(shippable_only),
        "records_listed": len(shown), **total,
        "repeated_citations": total["records"] - len({e.independence_group for e in support}),
        "text": text,
        "by_evidence_type": {t: counts([e for e in support if e.evidence_type == t]) for t in EVIDENCE_ORDER},
        "evidence_types": [t for t in EVIDENCE_ORDER if any(e.evidence_type == t for e in support)],
        "groups": group_rows, "conflicts": conflicts,
        "conflict_counts": {k: sum(c["kind"] == k for c in conflicts) for k in kinds},
        "retracted": retracted, "support_excludes_retracted": True,
        "ambiguous_mappings": sum(e.mapping_ambiguous is True for e in support),
        "mappings_unknown": sum(e.mapping_ambiguous == UNKNOWN for e in support),
        "missing_source_url": sum(e.source_url == UNKNOWN for e in support),
        "local_only_withheld": withheld, "local_only_included": local_in, "shippable": local_in == 0,
        "evidence": [e.to_json() for e in shown], "notes": notes,
    }


# ------------------------------------------------------------------ from the graph's edge table
def _as_list(v: Any) -> list:
    if v is None:
        return []
    return list(v) if not isinstance(v, (str, bytes)) else [v]


def from_edge(row: dict, version: str, origins: dict[str, str] | None = None,
              licenses: dict[str, str] | None = None) -> tuple[Claim, list[Evidence]]:
    """One Claim and one Evidence record per source, from one graph edge row.

    `row` is a collapsed edge as dig/graph/assemble.py `collapse()` writes it (subject, predicate, object,
    evidence_type, score, sources, source_versions, source_scores, qualifiers as a JSON object keyed by source,
    n_sources) or an uncollapsed one (source, source_version, score, qualifiers). The module docstring lists what
    can be filled; everything else is "unknown" and nothing is guessed. In particular the edge's score goes to
    `source_score`, never to `effect`, and `evidence_type: curated` does not become `review_status: reviewed`.

    `origins` (source name -> original source) and `licenses` (source name -> licence text) let a caller supply
    what the edge does not carry. Without `origins`, `original_source` is filled only for sources that
    dig/graph/assemble.py lists as relayed (`AGGREGATOR`), from its `INFORES` table.
    A local-only source still gets a record, with `shippable = False`. Per-source lists that are not parallel to
    `sources` are ignored (version and score become "unknown") rather than paired by position.
    """
    from .graph.assemble import AGGREGATOR, INFORES
    collapsed = "sources" in row and row["sources"] is not None
    sources = _as_list(row["sources"] if collapsed else row.get("source"))
    if not sources or any(is_unknown(s) for s in sources):
        raise ValueError("edge row has no source")
    if len(set(sources)) != len(sources):
        raise ValueError("edge row lists a source twice")

    def parallel(col: str, single: str) -> list:
        vals = _as_list(row.get(col)) if collapsed else [row.get(single)]
        return vals if len(vals) == len(sources) else [None] * len(sources)

    versions, scores = parallel("source_versions", "source_version"), parallel("source_scores", "score")
    quals: dict[str, Any] = {}
    try:
        q = json.loads(row["qualifiers"]) if isinstance(row.get("qualifiers"), str) else row.get("qualifiers")
        if collapsed and isinstance(q, dict):
            quals = q
        elif not collapsed and isinstance(q, dict):
            quals = {sources[0]: q}
    except ValueError:
        quals = {}                       # not JSON: cannot tell whose detail it is, so none of it is used
    claim = Claim(subject=row["subject"], predicate=row["predicate"], object=row["object"], context={},
                  version=version, evidence_types=[row["evidence_type"]])
    out = []
    for s, v, sc in zip(sources, versions, scores):
        q = quals.get(s) if isinstance(quals.get(s), dict) else {}
        pubs = [x for k in QUALIFIER_PUBLICATION_KEYS for x in _as_list(q.get(k)) if not is_unknown(x)]
        studies = [x for k in QUALIFIER_STUDY_KEYS for x in _as_list(q.get(k)) if not is_unknown(x)]
        origin = (origins or {}).get(s) or (INFORES.get(s) if s in AGGREGATOR else None)
        out.append(Evidence(claim_id=claim.id, evidence_type=row["evidence_type"], original_source=origin,
                            aggregator_chain=[s], source_version=None if v is None else str(v),
                            source_score=sc, publications=pubs, study_ids=[str(x) for x in studies],
                            license=(licenses or {}).get(s)))
    _check_pair(claim, out)
    return claim, out


# ------------------------------------------------------------------ hypothesis dossier
def hypothesis_id(h: dict) -> str:
    """`<drug>|<disease>`: the id to reconcile hypothesis sets on."""
    if is_unknown(h.get("drug")) or is_unknown(h.get("disease")):
        raise ValueError("a hypothesis needs `drug` and `disease`")
    return f"{h['drug']}|{h['disease']}"


def reconcile_sets(original_ids, expanded_ids) -> dict:
    """Match two hypothesis sets by id before any number from one is set against the other.

    Returns {original, expanded, matched, only_original, only_expanded, matched_ids}. A repeated id in either set
    raises: a set with duplicates has no well-defined size."""
    a, b = list(original_ids), list(expanded_ids)
    if len(set(a)) != len(a) or len(set(b)) != len(b):
        raise ValueError("a hypothesis set holds a repeated id")
    sa, sb = set(a), set(b)
    return {"original": len(sa), "expanded": len(sb), "matched": len(sa & sb), "only_original": len(sa - sb),
            "only_expanded": len(sb - sa), "matched_ids": sorted(sa & sb)}


def ratio_across_sets(numerator_ids, denominator_ids, reconciled: dict | None = None) -> dict:
    """A share whose numerator comes from one hypothesis set and whose denominator from another.

    Refused (ValueError) unless `reconciled`, the result of `reconcile_sets`, is passed. With it, both sides are
    cut down to the matched ids first, and the numerator to ids that are also in the denominator, so the two
    numbers count the same hypotheses. Returns {numerator, denominator, ratio, dropped_numerator,
    dropped_denominator, restricted_to_matched}; `ratio` is "unknown" when the denominator is empty."""
    if not isinstance(reconciled, dict) or "matched_ids" not in reconciled:
        raise ValueError("refusing to compare counts from two hypothesis sets: pass reconcile_sets(...) as `reconciled`")
    ok = set(reconciled["matched_ids"])
    num, den = set(numerator_ids), set(denominator_ids)
    den_ok = den & ok
    num_ok = num & den_ok
    return {"numerator": len(num_ok), "denominator": len(den_ok),
            "ratio": len(num_ok) / len(den_ok) if den_ok else UNKNOWN,
            "dropped_numerator": len(num - num_ok), "dropped_denominator": len(den - den_ok),
            "restricted_to_matched": True}


def _get(h: dict, key: str) -> Any:
    v = h.get(key)
    return UNKNOWN if is_unknown(v) and not isinstance(v, (list, tuple)) else v


def network_support(assessed: Any, supporting: Any, total: int = len(NETWORKS)) -> dict:
    """{assessed, supporting, unavailable, total, text}. The text names the denominator that was really tested:
    "2 of 2 assessed, 2 unavailable" is not "2 of 4 assessed". Unknown inputs give "unknown" counts and say so."""
    if is_unknown(assessed) or is_unknown(supporting):
        return {"assessed": UNKNOWN, "supporting": UNKNOWN, "unavailable": UNKNOWN, "total": total,
                "text": f"not assessed on any of {total} networks"}
    a, s = int(assessed), int(supporting)
    if not 0 <= s <= a <= total:
        raise ValueError(f"networks: need 0 <= supporting ({s}) <= assessed ({a}) <= total ({total})")
    text = f"{s} of {a} assessed" + (f", {total - a} unavailable" if total > a else "")
    return {"assessed": a, "supporting": s, "unavailable": total - a, "total": total, "text": text}


def _flag_status(v: Any) -> str:
    return "unassessed" if is_unknown(v) else ("found" if v else "none_found")


def dossier(hypothesis: dict, novelty: dict | None = None, trials: dict | None = None, local: bool = False,
            change_history: list[dict] | None = None, assumptions: list[str] | None = None,
            version: str = UNKNOWN) -> dict:
    """Everything the hypothesis dossier shows for one drug-disease hypothesis, as a JSON-ready dict.

    `hypothesis` is a row of a `predictions/drug_repurposing_hypotheses*.parquet` table as a dict (the ensemble
    columns are read when present). `novelty` is its row of reports/v3/hypothesis_novelty.parquet. `trials` is its
    row of the LOCAL trial table (trials_failed_efficacy, trials_stopped_safety, trial_ids, and optionally
    stop_reasons: a list of {trial_id, category, reason, phase, condition, population}).

    Trial data is local-only. With `local=False` (the default) nothing trial-derived is read: not from `trials`,
    not from trial columns that may sit in `hypothesis`; the `trials` block is the same fixed note whatever was
    passed, and the dossier is `shippable: true`. With `local=True` counts and stop reasons are included, each
    reason with its own trial, phase, condition and population, and the dossier is `shippable: false`.

    Only allow-listed keys of the inputs are copied; an unexpected column is ignored, not echoed.

    Keys of the result
      schema, label ("Hypothesis, not a recommendation"), id (`<drug>|<disease>`), claim (Claim JSON with predicate
      digx:PREDICTED_TO_TREAT and evidence type predicted), drug, disease, drug_name, disease_name
      method            text from the hypothesis row, or "unknown"
      assumptions       list of sentences (the network-proximity ones when the method says "proximity", the
                        caller's list when given), or "unknown"
      evidence_for      fixed list of {kind, status: "available" | "unknown", value, note}
      evidence_against  fixed list of {kind, status: found | none_found | unassessed, detail, note}, one per
                        counter-evidence kind
      counter_evidence  {kinds: {kind: status}, found, none_found, unassessed, text}. A kind whose input field is
                        missing is "unassessed", never "none_found"
      prior_attention   the novelty description (allow-listed fields, "unknown" when missing) with its caveats
      networks          {assessed, supporting, unavailable, total, text, per_network: [{network, status, z}]}
      trials            see above; always carries `caveat`: "A failed trial does not establish general
                        ineffectiveness."
      limitations       list of sentences
      change_history    list of {date, change, version}, or "unknown"
      local, shippable
    """
    hid = hypothesis_id(hypothesis)
    claim = Claim(subject=hypothesis["drug"], predicate=HYPOTHESIS_PREDICATE, object=hypothesis["disease"],
                  version=version, evidence_types=["predicted"])
    method = _get(hypothesis, "method")
    if assumptions is None and isinstance(method, str) and "proximity" in method.lower():
        assumptions = PROXIMITY_ASSUMPTIONS

    nets = network_support(hypothesis.get("n_networks_tested"), hypothesis.get("n_networks_supporting"))
    per = []
    for n in NETWORKS:
        z = hypothesis.get(f"z_{n}")
        per.append({"network": n, "z": UNKNOWN if is_unknown(z) else z,
                    "status": UNKNOWN if f"z_{n}" not in hypothesis else "unavailable" if is_unknown(z) else "assessed"})
    nets["per_network"] = per

    def item(kind: str, key: str, note: str) -> dict:
        v = _get(hypothesis, key)
        return {"kind": kind, "status": "unknown" if v == UNKNOWN else "available", "value": v, "note": note}

    evidence_for = [
        item("network_proximity_z", "z", "z-score of target-to-disease-gene closeness against a degree-matched null; "
                                         "more negative is closer."),
        item("n_targets", "n_targets", "Targets of the drug used in the calculation."),
        item("approved_in_lineage", "approved_in_lineage", "The drug is approved for a related disease (MONDO lineage)."),
        item("in_trials", "in_trials", "The pair has a clinical-indication record. A trial is not a result."),
        item("calibrated_score", "ensemble_probability", "Stacker score after isotonic calibration; cross-fitted, "
                                                         "not strictly prospective."),
        item("methods_agreeing", "n_components_top10", "Component methods that rank the drug in the disease's top 10%."),
        item("supporting_paths", "paths_json", "Top paths of the path model, as a JSON string."),
    ]

    label_dir = _get(hypothesis, "direction_label")
    dir_status = ("unassessed" if label_dir in (UNKNOWN, "direction_unknown")
                  else "found" if label_dir == "likely_harmful" else "none_found")
    safety = hypothesis.get("target_safety_events")
    against = {
        "contraindication": {
            "status": _flag_status(hypothesis.get("contraindicated_in_lineage")),
            "detail": _get(hypothesis, "contraindications"),
            "note": "Contraindication recorded for the disease or its MONDO lineage (text-mined source)."},
        "harmful_direction": {
            "status": dir_status, "detail": label_dir,
            "note": "Signed-path direction label. Exploratory: these labels did not predict held-out outcomes. "
                    "An unknown direction is unassessed, not safe."},
        "target_safety": {
            "status": "unassessed" if is_unknown(safety) else ("found" if safety else "none_found"),
            "detail": {"events": UNKNOWN if is_unknown(safety) else safety,
                       "examples": _get(hypothesis, "target_safety_examples")},
            "note": "Safety liabilities recorded for the drug's targets. They are about the target, not this disease."},
    }
    trial_block: dict[str, Any] = {"caveat": FAILED_TRIAL_SENTENCE}
    if not local:
        against["failed_trials"] = {"status": "unassessed", "detail": UNKNOWN,
                                    "note": "Not assessed in this view: trial records are local-only data."}
        trial_block.update({"shown": False, "note": TRIALS_LOCAL_NOTE})
    else:
        t = {k: (trials or {}).get(k, hypothesis.get(k)) for k in TRIAL_KEYS}
        eff, saf = t["trials_failed_efficacy"], t["trials_stopped_safety"]
        have = not (eff is None and saf is None)
        reasons = t["stop_reasons"]
        if not is_unknown(reasons):
            reasons = [{k: (UNKNOWN if is_unknown(r.get(k)) else r[k]) for k in STOP_REASON_KEYS} for r in reasons]
        against["failed_trials"] = {
            "status": "unassessed" if not have else ("found" if (eff or 0) + (saf or 0) > 0 else "none_found"),
            "detail": {"failed_efficacy": UNKNOWN if eff is None else eff, "stopped_safety": UNKNOWN if saf is None else saf},
            "note": "Phase 2 or later trials of the drug in the disease lineage stopped for efficacy or safety. "
                    + FAILED_TRIAL_SENTENCE}
        trial_block.update({
            "shown": True, "failed_efficacy": UNKNOWN if eff is None else eff,
            "stopped_safety": UNKNOWN if saf is None else saf,
            "trial_ids": UNKNOWN if is_unknown(t["trial_ids"]) else list(t["trial_ids"]),
            "stop_reasons": UNKNOWN if is_unknown(reasons) else reasons,
            "note": "Local view. Trial records must not be exported, committed or shown publicly. Read each stop "
                    "reason with its own trial: the condition may be a relative of this disease, and the "
                    "population, dose and phase are that trial's."})
    statuses = {k: against[k]["status"] for k in COUNTER_KINDS}
    n = {s: sum(v == s for v in statuses.values()) for s in COUNTER_STATUSES}
    counter = {"kinds": statuses, **n,
               "text": f"{n['found']} found, {n['none_found']} none found, {n['unassessed']} unassessed"}

    attention: dict[str, Any] = {k: UNKNOWN for k in NOVELTY_KEYS}
    if novelty:
        attention.update({k: _get(novelty, k) for k in NOVELTY_KEYS})
        for k in ("disease_papers", "least_studied_papers"):
            if attention[k] == 0:
                attention[k] = UNKNOWN         # a count of 0 is a mapping gap, not "unstudied"
    attention["status"] = "available" if novelty else UNKNOWN
    attention["notes"] = [
        "How well studied the drug's targets and the disease already are (paper counts). It is not a score.",
        "Drug targets are well studied almost by construction; the least-studied target and the disease say more.",
        "It says nothing about whether this drug-disease pair has been studied.",
        "A missing count is a mapping gap, not evidence that nothing was published."]

    limitations = [
        "This is a computational hypothesis. It is not a finding and not a recommendation.",
        ("Whether the method beats ranking by popularity is reported in the benchmark (reports/v3/benchmark.md); "
        "this dossier does not restate it."),
        ("Counter-evidence marked unassessed was not looked for or could not be looked for. It is not an absence "
        "of counter-evidence."),
        FAILED_TRIAL_SENTENCE,
    ]
    if nets["unavailable"] not in (UNKNOWN, 0):
        limitations.append(f"{_plural(nets['unavailable'], 'network', 'networks')} could not test this hypothesis "
                           "(drug targets or disease genes missing from the network). That is not evidence "
                           "against it, and it is not support either.")
    if nets["assessed"] == UNKNOWN:
        limitations.append("Robustness across networks was not assessed for this hypothesis.")
    if dir_status == "unassessed":
        limitations.append("The direction of the effect (helps or harms) is unknown.")
    if not novelty:
        limitations.append("Prior attention is unknown for this hypothesis.")

    history: Any = UNKNOWN
    if not is_unknown(change_history):
        history = [{"date": _date(c.get("date"), "change_history.date"), "change": _text(c.get("change"), "change"),
                    "version": _text(c.get("version"), "version")} for c in change_history]
        if any(c["change"] == UNKNOWN for c in history):
            raise ValueError("change_history: an entry without `change` says nothing")

    return {"schema": SCHEMA, "label": LABEL, "id": hid, "claim": claim.to_json(),
            "drug": hypothesis["drug"], "disease": hypothesis["disease"],
            "drug_name": _get(hypothesis, "drug_name"), "disease_name": _get(hypothesis, "disease_name"),
            "method": method, "assumptions": list(assumptions) if assumptions else UNKNOWN,
            "evidence_for": evidence_for,
            "evidence_against": [{"kind": k, **against[k]} for k in COUNTER_KINDS],
            "counter_evidence": counter, "prior_attention": attention, "networks": nets, "trials": trial_block,
            "limitations": limitations, "change_history": history, "local": bool(local), "shippable": not local}


# ------------------------------------------------------------------ KGX / Biolink
def to_kgx_edge(claim: Claim, evidence: list[Evidence]) -> list[dict]:
    """KGX-style edge dicts for one claim: one per evidence type, never one merged edge.

    Follows the project's existing KGX export (dig/graph/assemble.py) and reuses its tables: `KNOWLEDGE`
    (evidence type -> Biolink `knowledge_level`, `agent_type`), `INFORES` / `_infores` (source name -> infores id)
    and `AGGREGATOR`. Slots filled: id, subject, predicate (the Biolink predicate from dig.schema), object,
    category, original_predicate (the DIG predicate), knowledge_level, agent_type, primary_knowledge_source,
    aggregator_knowledge_source, supporting_knowledge_sources, publications, plus the non-Biolink `evidence_type`,
    `dig_claim_id`, `dig_evidence_ids`, `dig_independent_groups`.

    Only shippable records that are not retracted or withdrawn are used (same rule as `summarise`); a type left
    with no record gives no edge. `primary_knowledge_source` follows the existing export's convention (the first
    source by name), and is "unknown" when no record names a source: such an edge is not valid KGX and should not
    be exported. An extension predicate (digx:) has no Biolink mapping and raises.

    Written from memory of the Biolink association slot names. It was NOT validated with kgx or against the
    Biolink model (no network where this was written); run `make kgx-validate` before relying on it."""
    from .graph.assemble import AGGREGATOR, KNOWLEDGE, _infores
    if claim.predicate not in PREDICATES:
        raise ValueError(f"{claim.predicate} has no Biolink mapping in dig.schema")
    s = summarise(claim, evidence, shippable_only=True)
    excluded = {r["evidence_id"] for r in s["retracted"]}
    recs = [Evidence.from_json(e) for e in s["evidence"] if e["id"] not in excluded]
    out = []
    for t in EVIDENCE_ORDER:
        rs = [r for r in recs if r.evidence_type == t]
        if not rs:
            continue
        names = sorted({r.relay for r in rs if r.relay != UNKNOWN})
        aggs = sorted({AGGREGATOR[n] for n in names if n in AGGREGATOR})
        level, agent = KNOWLEDGE[t]
        out.append({
            "id": f"{claim.id}:{t}", "subject": claim.subject, "predicate": PREDICATES[claim.predicate][2],
            "object": claim.object, "category": "biolink:Association", "original_predicate": claim.predicate,
            "knowledge_level": level, "agent_type": agent,
            "primary_knowledge_source": _infores(names[0]) if names else UNKNOWN,
            "aggregator_knowledge_source": ["infores:disease-intelligence-graph"] + aggs,
            "supporting_knowledge_sources": [_infores(n) for n in names] or UNKNOWN,
            "publications": sorted({p for r in rs if isinstance(r.publications, list) for p in r.publications}) or UNKNOWN,
            "evidence_type": t, "dig_claim_id": claim.id, "dig_evidence_ids": sorted(r.id for r in rs),
            "dig_independent_groups": len({r.independence_group for r in rs
                                           if not r.independence_group.startswith("ig:unknown:")}),
        })
    return out
