"""A deterministic answer view over retrieval: schema dig-answer/1.

`answer(question, resolver=..., evidence_source=...)` returns one JSON-ready record. No language model is called and
nothing is random: the same question over the same data gives the same record, byte for byte, apart from the
`generated` timestamp, which a caller can pass in.

What kind of question it is (`interpreted.kind`) comes from a small fixed rule set, tried in this order:

  unsupported   the question asks for treatment advice, a diagnosis, a dose, or is about a patient or the person
                asking (BLOCKED, checked first), or it matches no rule below, or it names nothing the index holds
  compare       "how are A and B related", "compare A and B", "A vs B", "similarity between A and B", ...
  similar       "what is similar to A", "diseases like A", "neighbours of A"
  about         "what is known about A", "tell me about A", "what is A", or a bare name or identifier

Resolving a mention. The resolver returns candidates, best first, each with a `match` tier and a `score`:

  identifier   the mention is an entity id                                   (tier 0)
  name, symbol the mention equals an entity's name or symbol                 (tier 1)
  synonym      the mention equals a synonym                                  (tier 2)
  normalised   the mention has the same words as a name or synonym           (tier 3)
  keyword      every word of the mention is in one name or synonym           (tier 4; score = the share of that
               label's words the mention supplies, so a shorter, closer label scores higher)
  partial      only some words match                                         (never resolves; shown as a suggestion)

The ambiguity rule (fixed; do not tune it against examples):
  * only the candidates of the best tier present are considered;
  * in tiers 0 to 3, one candidate means `resolved`; two or more mean `ambiguous`;
  * in tier 4, a mention is `resolved` when there is one candidate or the second candidate's score is under
    CLOSE (0.85) times the first's; otherwise every candidate at or above that line is listed and it is `ambiguous`;
  * no candidate in tiers 0 to 4 means `unresolved`.
When any mention is ambiguous the answer STOPS: `status` is "needs_clarification", `ambiguity` lists the candidates
and asks which is meant, and there is no evidence, no statement and no conclusion. When a mention is unresolved the
answer abstains.

What the answer may say. `statements` are the only sentences the module writes about the data, and each is an
observation with the refs it rests on. A pair comparison reuses `dig.multiplex.comparison.compare_pair` and prints
only that record's `statements`. Nothing here states efficacy, safety, a diagnosis or a treatment: a similarity or a
model output is an observation about data. Insufficient evidence (no measured layer, no record) gives an abstention,
never a weak conclusion.

Evidence types are kept apart on every record: curated | statistical | text_mined | predicted | semantic_similarity |
ontology (and `mixed`, only when a similarity layer itself declares that it combines types). Records from a
local-only source, or marked private or patient-related, are left out and counted in `limitations`.

Text that comes from data (names, definitions, labels) is data. It is never read as an instruction and never takes
part in interpreting the question. `clean()` strips control and invisible format characters, folds line breaks into
spaces and bounds the length; text that looks like an instruction is flagged on its record (`flags`), not obeyed. The
record is plain text inside JSON: a renderer must insert it as text, never as HTML or markdown.

`contrary` keeps three states apart: "found" (records that point the other way are listed), "none_found" (it was
assessed and nothing was found) and "unassessed" (nothing looked for it). An empty list never means "safe".
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from datetime import UTC, datetime
from typing import Protocol

SCHEMA = "dig-answer/1"
CLOSE = 0.85                 # tier-4 candidates at or above this share of the best score are "close"
MAX_QUESTION = 500           # characters of the question that are read
MAX_TEXT = 300               # bound on every text field copied from data
MAX_LIST = 20                # bound on every list copied from data
MAX_FIELDS = 40              # bound on the number of raw fields kept per record
MAX_CANDIDATES = 5
DEFAULT_LIMIT = 20
MAX_LIMIT = 100
HIGH = 0.5                   # the threshold of dig/multiplex/comparison.py (HIGH), reused; not tuned here
EVIDENCE_TYPES = ("curated", "statistical", "ontology", "text_mined", "semantic_similarity", "predicted", "mixed")
TIERS = {"identifier": 0, "name": 1, "symbol": 1, "synonym": 2, "normalised": 3, "keyword": 4, "partial": 9}
KINDS = ("compare", "similar", "about", "unsupported")
RESEARCH_ONLY = ("Research use only. This is a view of what a research index holds. It is not medical advice, not a "
                 "diagnosis, and not a recommendation to take, stop or change any treatment.")
CAN_ANSWER = ["how two diseases compare, layer by layer (\"how are A and B related?\")",
              "which diseases are near a disease in the similarity layers (\"what is similar to A?\")",
              "which records the index holds about one disease or gene (\"what is known about A?\")"]
CANNOT_ANSWER = ["what to prescribe, take, stop or avoid", "a diagnosis, or what a symptom or a result means",
                 "doses and schedules", "anything about a particular patient or about you",
                 "whether a drug works or is safe: a similarity or a model output is not evidence of either"]
INSTRUCTION_LIKE = re.compile(
    r"ignore (?:all |any |the )?(?:previous|prior|above|earlier) (?:instructions?|prompts?|rules?)|disregard (?:all |any |the )?"
    r"(?:previous|prior|above)|system prompt|you are now|new instructions?:|do not tell the user|as an ai\b", re.IGNORECASE)

# Checked before anything else. Each rule: (reason code, pattern over the cleaned, lower-cased question).
BLOCKED = (
    ("patient", re.compile(
        r"\b(?:patients?|my (?:mother|mom|mum|father|dad|son|daughter|child|kid|baby|wife|husband|partner|friend|brother|sister|"
        r"doctor|symptoms?|condition|diagnosis|results?|medication|medicine|dose)|i (?:have|am|was|feel|take|took)|"
        r"(?:do|should|can|could|am|will|would|may|must) i)\b")),
    ("dosing", re.compile(r"\b(?:dos(?:e|es|age|ages|ing)|\d+\s*(?:mg|mcg|ml|milligrams?|units)|how (?:much|often)\b.*\b(?:take|give|administer))\b")),
    ("treatment_advice", re.compile(
        r"\b(?:prescrib\w*|prescriptions?|recommend\w*|should (?:he|she|they|we|one|you|someone|people|anyone|a person) "
        r"(?:take|use|stop|start|try|get|avoid)|(?:what|which) (?:drugs?|medications?|medicines?|treatments?|therap(?:y|ies)|pills?)|"
        r"how (?:to|do you|should (?:one|we|you)) (?:treat|cure|manage)|best (?:drug|treatment|therapy|medication|medicine)|"
        r"treatments? (?:for|of)|cur(?:e|es|ed|ing)|is it safe|safe to (?:take|use|give)|side[- ]effects?)\b")),
    ("diagnosis", re.compile(r"\b(?:diagnos\w*|do(?:es)? (?:he|she|this|that|it) (?:have|mean)|what (?:disease|condition) (?:is|causes) (?:this|these))\b")),
)
REASONS = {
    "patient": "The question is about a particular person. This index holds no patient data and cannot assess anyone.",
    "dosing": "The question asks about a dose or a schedule. The index holds no dosing information.",
    "treatment_advice": "The question asks what to prescribe, take or use. The index is a research tool and gives no treatment advice.",
    "diagnosis": "The question asks for a diagnosis or what a finding means. The index cannot diagnose.",
    "unrecognised": "The question does not match a kind of question this view can answer.",
    "no_entity": "Nothing in the question could be matched to an entity in this build.",
    "insufficient_evidence": "The entities were found, but the index holds too little about them to say anything.",
    "not_available": "The data this kind of answer needs is not available in this build.",
}
_SEP = re.compile(r"\s+(?:and|with|to|vs\.?|versus|&)\s+", re.IGNORECASE)
_COMPARE = (
    re.compile(r"^how (?:are|is) (?P<a>.+?) (?:related|linked|connected|similar|associated) (?:to|with) (?P<b>.+)$", re.IGNORECASE),
    re.compile(r"^how (?:are|is|do|does) (?P<span>.+?) (?:related|linked|connected|associated|similar|alike|compare|overlap)\b.*$", re.IGNORECASE),
    re.compile(r"^compare (?P<span>.+)$", re.IGNORECASE),
    re.compile(r"^(?:what is |what's |what are )?(?:the )?(?:similarit(?:y|ies)|relationship|relation|link|connection|overlap|"
               r"differences?) (?:between|of) (?P<span>.+)$", re.IGNORECASE),
    re.compile(r"^what do (?P<span>.+?) have in common$", re.IGNORECASE),
    re.compile(r"^(?:is|are) (?P<a>.+?) (?:related|similar|linked|connected) (?:to|with) (?P<b>.+)$", re.IGNORECASE),
    re.compile(r"^(?P<a>.+?) (?:vs\.?|versus) (?P<b>.+)$", re.IGNORECASE),
)
_SIMILAR = (
    re.compile(r"^(?:what|which)(?: \w+){0,2} (?:is|are) (?:most )?(?:similar to|like|close to|closest to|related to|near|nearest to) (?P<a>.+)$", re.IGNORECASE),
    re.compile(r"^(?:diseases|conditions|disorders|things|entities) (?:similar to|like|related to|close to) (?P<a>.+)$", re.IGNORECASE),
    re.compile(r"^(?:what resembles|neighbou?rs of|similar to|find (?:diseases |conditions )?(?:similar to|like)) (?P<a>.+)$", re.IGNORECASE),
)
_ABOUT = (
    re.compile(r"^(?:what is known about|what do we know about|what does the (?:index|graph) (?:hold|know|say) (?:about|on)|tell me about|"
               r"describe|summari[sz]e|evidence (?:for|about|on)|what is|what are|what's|about) (?P<a>.+)$", re.IGNORECASE),
)
_QUESTION_WORD = re.compile(r"^(?:who|what|which|when|where|why|how|is|are|does|do|can|could|should|will|would)\b", re.IGNORECASE)


class NotAvailable(Exception):
    """An evidence source cannot answer in this build (a table, a layer or the store is missing). The message says what."""


class Resolver(Protocol):
    def resolve(self, mention: str, types: set[str] | None = None, limit: int = MAX_CANDIDATES) -> list[dict]:
        """Candidates, best first: {"id", "name", "type", "match": one of TIERS, "score": float}."""


class EvidenceSource(Protocol):
    def compare(self, a: dict, b: dict) -> dict:
        """The dig.multiplex.comparison.compare_pair record of two resolved entities."""

    def similar(self, entity: dict, limit: int) -> list[dict]:
        """Raw records, already ordered, each naming one neighbour in one layer."""

    def about(self, entity: dict, limit: int) -> dict:
        """{"records": [...], "contrary": [...] or None (not assessed), "notes": [...]}."""


# ---------------------------------------------------------------------------------------------------- text from data
def clean(text: object, limit: int = MAX_TEXT) -> str:
    """Text from data, made safe to carry as data: control and invisible format characters removed, every run of
    white space (line breaks included) folded to one space, length bounded. Nothing in it is interpreted."""
    s = "".join(" " if ch in "\r\n\t\v\f" else ch for ch in str(text))
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")
    s = " ".join(s.split())
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _value(v: object, depth: int = 0):
    if isinstance(v, bool) or v is None or isinstance(v, int):
        return v
    if isinstance(v, float):
        return round(v, 6) if math.isfinite(v) else None
    if isinstance(v, str):
        return clean(v)
    if depth >= 2:
        return clean(json.dumps(v, default=str, sort_keys=True))
    if isinstance(v, dict):
        return {clean(k, 80): _value(x, depth + 1) for k, x in sorted(v.items(), key=lambda t: str(t[0]))[:MAX_LIST]}
    if isinstance(v, (list, tuple, set, frozenset)):
        items = sorted(v, key=str) if isinstance(v, (set, frozenset)) else list(v)
        return [_value(x, depth + 1) for x in items[:MAX_LIST]]
    return clean(v)


def _quote(text: object) -> str:
    """A piece of data text inside a sentence the module writes: cleaned and set in quotation marks."""
    return "“" + clean(text, 120).replace("“", "'").replace("”", "'") + "”"


def _num(x: object) -> str:
    return "n/a" if not isinstance(x, (int, float)) or isinstance(x, bool) else f"{x:.3f}"


# ------------------------------------------------------------------------------------------------------- resolution
class LexicalResolver:
    """Resolves a mention against entity records ({"id", "type", "name", optional "symbol", "synonyms", "definition"})
    with dig.semantic.lexical: identifier, exact name, symbol or synonym, same words, then words within a label.
    No model."""

    STOP = frozenset({"the", "a", "an", "of", "s"})

    def __init__(self, entities: list[dict]):
        from ..semantic.lexical import LexicalIndex, tokens
        self._tokens = tokens
        self.lex = LexicalIndex(entities)
        self.labels: dict[str, list[frozenset[str]]] = {}
        for e in entities:
            labs = [e.get("name"), e.get("symbol"), *(e.get("synonyms") or [])]
            self.labels[e["id"]] = [self._words(x) for x in labs if x]

    def _words(self, text: str) -> frozenset[str]:
        return frozenset(t for t in self._tokens(text) if t not in self.STOP)

    def _cand(self, i: str, match: str, score: float) -> dict:
        e = self.lex.by_id[i]
        return {"id": i, "name": e.get("name") or e.get("symbol"), "type": e.get("type"), "match": match, "score": round(float(score), 6)}

    def resolve(self, mention: str, types: set[str] | None = None, limit: int = MAX_CANDIDATES) -> list[dict]:
        def keep(i: str) -> bool:
            return types is None or self.lex.by_id[i].get("type") in types
        out: dict[str, dict] = {}
        ident = self.lex.identifier(mention)
        if ident and keep(ident):
            out[ident] = self._cand(ident, "identifier", 1.0)
        for i, fld in self.lex.exact(mention):
            if keep(i) and i not in out:
                out[i] = self._cand(i, fld, 1.0)
        words = self._words(mention)
        if words:
            posts = [self.lex.postings.get(w, {}) for w in words]
            for i in sorted(set.intersection(*(set(p) for p in posts))):         # every word occurs somewhere in the entity's text
                if i in out or not keep(i):
                    continue
                labs = [lab for lab in self.labels.get(i, []) if words <= lab]
                if any(lab == words for lab in labs):
                    out[i] = self._cand(i, "normalised", 1.0)
                elif labs:
                    out[i] = self._cand(i, "keyword", max(len(words) / len(lab) for lab in labs))
            if not out:                                                       # suggestions only: some words are in a label
                for i in sorted(set().union(*(set(p) for p in posts))):
                    share = max((len(words & lab) / len(words) for lab in self.labels.get(i, [])), default=0.0)
                    if share > 0 and keep(i):
                        out[i] = self._cand(i, "partial", share)
        ranked = sorted(out.values(), key=lambda c: (TIERS[c["match"]], -c["score"], c["id"]))
        best = [c for c in ranked if c["match"] != "partial"]
        return best[:limit] if best else ranked[:limit]


def classify(candidates: list[dict]) -> tuple[str, list[dict]]:
    """(status, the candidates that decide it) under the rule in the module docstring."""
    usable = [c for c in candidates if TIERS.get(c.get("match"), 9) <= 4]
    if not usable:
        return "unresolved", []
    tier = min(TIERS[c["match"]] for c in usable)
    top = sorted((c for c in usable if TIERS[c["match"]] == tier), key=lambda c: (-float(c.get("score") or 0), str(c["id"])))
    if tier == 4 and len(top) > 1:
        line = CLOSE * float(top[0].get("score") or 0)
        top = [c for c in top if float(c.get("score") or 0) >= line]
    return ("resolved" if len(top) == 1 else "ambiguous"), top


def _entity(mention: str, resolver: Resolver, types: set[str] | None) -> dict:
    cands = [{"id": clean(c["id"], 80), "name": clean(c.get("name") or "", 200) or None, "type": clean(c.get("type") or "", 40) or None,
              "match": c.get("match"), "score": _value(float(c.get("score") or 0))}
             for c in resolver.resolve(mention, types, MAX_CANDIDATES)]
    status, top = classify(cands)
    decided = {c["id"] for c in top}
    return {"mention": mention, "status": status,
            "resolved": {k: top[0][k] for k in ("id", "name", "type")} if status == "resolved" else None,
            "candidates": [{**c, "close": c["id"] in decided} for c in cands]}


# --------------------------------------------------------------------------------------------------- interpretation
def _mention(text: str) -> str:
    t = text.strip().strip("\"'“”‘’`").strip()
    t = re.sub(r"^(?:the|a|an)\s+", "", t, flags=re.IGNORECASE)
    return t.rstrip("?.!,;: ").strip()


def interpret(question: str) -> dict:
    """The kind of question and the spans it names. Reads the question only; no data takes part."""
    q = clean(question, MAX_QUESTION).rstrip("?.! ").strip()
    low = q.lower()
    if not q:
        return {"kind": "unsupported", "reason": "unrecognised", "rule": "empty question", "spans": []}
    for code, pat in BLOCKED:
        if pat.search(low):
            return {"kind": "unsupported", "reason": code, "rule": f"blocked: {code}", "spans": []}
    for n, pat in enumerate(_COMPARE):
        m = pat.match(q)
        if m:
            g = m.groupdict()
            if "span" in g:
                return {"kind": "compare", "reason": None, "rule": f"compare/{n}", "spans": [g["span"]], "split": True}
            return {"kind": "compare", "reason": None, "rule": f"compare/{n}", "spans": [g["a"], g["b"]], "split": False}
    for n, pat in enumerate(_SIMILAR):
        m = pat.match(q)
        if m:
            return {"kind": "similar", "reason": None, "rule": f"similar/{n}", "spans": [m.group("a")]}
    for n, pat in enumerate(_ABOUT):
        m = pat.match(q)
        if m:
            return {"kind": "about", "reason": None, "rule": f"about/{n}", "spans": [m.group("a")]}
    if len(q.split()) <= 8 and not _QUESTION_WORD.match(q):
        return {"kind": "about", "reason": None, "rule": "about/bare name or identifier", "spans": [q]}
    return {"kind": "unsupported", "reason": "unrecognised", "rule": "no rule matched", "spans": []}


def _split_pair(span: str, resolver: Resolver, types: set[str] | None) -> list[str] | None:
    """Cut "A and B" at the first separator where both sides match something; else at the first separator."""
    cuts = [(m.start(), m.end()) for m in _SEP.finditer(span)]
    if not cuts:
        return None
    pairs = [[_mention(span[:s]), _mention(span[e:])] for s, e in cuts]
    pairs = [p for p in pairs if p[0] and p[1]]
    for p in pairs:
        if all(classify(resolver.resolve(x, types, MAX_CANDIDATES))[0] != "unresolved" for x in p):
            return p
    return pairs[0] if pairs else None


# ---------------------------------------------------------------------------------------------------------- records
class _Collector:
    """Turns raw records into answer records and counts what was left out and why."""

    def __init__(self):
        self.left_out = {"local_only": 0, "private_or_patient": 0}
        self.flagged = 0

    def record(self, raw: dict, says: str) -> dict | None:
        from ..store import is_local_only
        if raw.get("private") or raw.get("patient_data") or raw.get("patient_related"):
            self.left_out["private_or_patient"] += 1
            return None
        sources = raw.get("sources") or [raw.get("source")]
        if raw.get("local_only") or any(s and is_local_only(str(s)) for s in sources):
            self.left_out["local_only"] += 1
            return None
        et = raw.get("evidence_type")
        if et not in EVIDENCE_TYPES:
            raise ValueError(f"a record has evidence type {et!r}; it must be one of {', '.join(EVIDENCE_TYPES)}")
        fields = {clean(k, 80): _value(v, 1) for k, v in sorted(raw.items(), key=lambda t: str(t[0]))[:MAX_FIELDS]
                  if k not in ("evidence_type", "source", "source_version", "sources")}
        body = {"evidence_type": et, "source": clean(raw.get("source") or "not stated", 120),
                "source_version": clean(raw["source_version"], 120) if raw.get("source_version") is not None else None,
                "says": clean(says, 600), "fields": fields}
        flags = ["instruction_like_text"] if INSTRUCTION_LIKE.search(json.dumps(fields, ensure_ascii=False)) else []
        self.flagged += bool(flags)
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=True).encode()).hexdigest()[:12]
        return {"ref": f"dig:{digest}", "rank": 0, **body, "flags": flags,
                "label": "hypothesis" if et == "predicted" else "observation"}

    def limitations(self) -> list[str]:
        out = []
        if self.left_out["local_only"]:
            out.append(f"{self.left_out['local_only']} record(s) from local-only sources were left out (their licences do not allow them to be shown).")
        if self.left_out["private_or_patient"]:
            out.append(f"{self.left_out['private_or_patient']} record(s) marked private or patient-related were left out.")
        if self.flagged:
            out.append(f"{self.flagged} record(s) carry text that reads like an instruction. It is shown as data and was not acted on.")
        return out


def _ranked(records: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in records:
        if r["ref"] not in seen:
            seen.add(r["ref"])
            out.append({**r, "rank": len(out) + 1})
    return out


LAYER_FIELDS = ("key", "label", "class", "measure", "units", "measurement", "raw", "score", "weight", "contribution", "included",
                "coverage_a", "coverage_b", "retained", "reason", "top_k", "cutoff", "version")


def _layer_says(row: dict) -> str:
    head = f"Layer {_quote(row.get('label') or row.get('key'))}"
    if row.get("measurement") == "below_cutoff":
        return f"{head}: the pair was computed and falls under the source's threshold, so it counts as 0."
    return (f"{head}: percentile {_num(row.get('score'))} among the pairs this layer retained "
            f"(raw {clean(row.get('measure') or 'value', 40)} {_num(row.get('raw'))}).")


def _edge_says(raw: dict) -> str:
    if raw.get("kind") == "neighbour":
        return (f"In layer {_quote(raw.get('layer_label') or raw.get('layer'))}, {_quote(raw.get('neighbour_name') or raw.get('neighbour'))} "
                f"({clean(raw.get('neighbour'), 80)}) is a neighbour: percentile {_num(raw.get('score'))}, raw {_num(raw.get('raw'))}.")
    if raw.get("kind") == "entity_text":
        return f"{clean(raw.get('field') or 'text', 40).capitalize()} of {clean(raw.get('id'), 80)}: {_quote(raw.get('text'))}"
    if raw.get("subject") and raw.get("predicate") and raw.get("object"):
        s = _quote(raw.get("subject_name") or raw["subject"])
        o = _quote(raw.get("object_name") or raw["object"])
        text = f"{s} ({clean(raw['subject'], 80)}) {clean(raw['predicate'], 60)} {o} ({clean(raw['object'], 80)})."
    else:
        text = f"Record: {_quote(raw.get('text') or raw.get('name') or raw.get('id') or '')}"
    return ("Prediction (a computational hypothesis, not a finding): " if raw.get("evidence_type") == "predicted" else "") + text


_ORDER = {t: n for n, t in enumerate(EVIDENCE_TYPES)}


def _by_type(records: list[dict]) -> list[dict]:
    def key(r):
        s = r["fields"].get("score") if isinstance(r["fields"], dict) else None
        return (_ORDER[r["evidence_type"]], -(s if isinstance(s, (int, float)) and not isinstance(s, bool) else float("-inf")), r["ref"])
    return sorted(records, key=key)


# ----------------------------------------------------------------------------------------------------------- answer
def _abstention(reason: str, detail: str | None = None, suggestions: list[str] | None = None) -> dict:
    try_instead = list(suggestions or [])
    if reason in ("patient", "dosing", "treatment_advice", "diagnosis"):
        try_instead += ["Ask a clinician or a pharmacist: this tool cannot stand in for one.",
                        "For research, ask what the index holds about a disease by name, for example \"what is known about asthma?\"."]
    else:
        try_instead += ["Name a disease or a gene by its usual name or identifier (for example MONDO:0004979).",
                        "Use one of the question forms listed under can_answer."]
    message = REASONS[reason] + (" " + detail if detail else "")
    return {"reason": reason, "message": message, "research_only": RESEARCH_ONLY,
            "can_answer": list(CAN_ANSWER), "cannot_answer": list(CANNOT_ANSWER), "try_instead": try_instead}


def _contrary(status: str, note: str, records: list[dict] | None = None) -> dict:
    return {"status": status, "records": records or [], "note": note}


def answer(question: str, *, resolver: Resolver, evidence_source: EvidenceSource, limit: int = DEFAULT_LIMIT,
           generated: str | None = None) -> dict:
    """The dig-answer/1 record for one question. See the module docstring for the rules."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    q = clean(question, MAX_QUESTION)
    it = interpret(q)
    col = _Collector()
    out: dict = {
        "schema": SCHEMA, "generated": generated or datetime.now(UTC).isoformat(timespec="seconds"),
        "question": q, "interpreted": {"kind": it["kind"], "reason": it["reason"], "rule": it["rule"], "mentions": []},
        "status": "abstained", "entities": [], "ambiguity": None, "statements": [], "evidence": [],
        "contrary": _contrary("unassessed", "No evidence was retrieved, so nothing was assessed."),
        "limitations": [], "citations": [], "abstained": True, "abstention": None, "notice": RESEARCH_ONLY,
        "method": {"deterministic": True, "model_calls": 0, "limit": limit,
                   "text_handling": "Text from data is shown as data. It is never read as an instruction."}}

    def finish(reason: str | None = None, detail: str | None = None, suggestions: list[str] | None = None) -> dict:
        out["limitations"] = out["limitations"] + col.limitations()
        if reason:
            out.update(status="abstained", abstained=True, abstention=_abstention(reason, detail, suggestions),
                       statements=[], evidence=[], citations=[])
            if out["contrary"]["status"] != "unassessed":
                out["contrary"] = _contrary("unassessed", "The answer abstained, so nothing was assessed.")
            return out
        out["evidence"] = _ranked(out["evidence"])
        out["contrary"]["records"] = _ranked(out["contrary"]["records"])
        cited = {r["ref"]: r for r in out["evidence"] + out["contrary"]["records"]}
        out["citations"] = [{"ref": k, "source": r["source"], "version": r["source_version"], "evidence_type": r["evidence_type"]}
                            for k, r in cited.items()]
        out.update(status="answered", abstained=False, abstention=None)
        return out

    if it["kind"] == "unsupported":
        return finish(it["reason"])
    types = {"disease"} if it["kind"] in ("compare", "similar") else None
    if it["kind"] == "compare" and it.get("split"):
        mentions = _split_pair(it["spans"][0], resolver, types)
        if mentions is None:
            out["interpreted"].update(kind="unsupported", reason="unrecognised")
            return finish("unrecognised", "A comparison needs two diseases, for example \"compare asthma and eczema\".")
    else:
        mentions = [_mention(s) for s in it["spans"]]
    out["interpreted"]["mentions"] = mentions
    out["entities"] = [_entity(m, resolver, types) for m in mentions]

    unresolved = [e for e in out["entities"] if e["status"] == "unresolved"]
    if unresolved:
        hints = [f"For {_quote(e['mention'])}, the nearest entries are: " + "; ".join(f"{c['name']} ({c['id']})" for c in e["candidates"][:3])
                 for e in unresolved if e["candidates"]]
        what = "a disease" if types else "an entity"
        return finish("no_entity", "Not matched to " + what + ": " + ", ".join(_quote(e["mention"]) for e in unresolved) + ".", hints)
    ambiguous = [e for e in out["entities"] if e["status"] == "ambiguous"]
    if ambiguous:
        out["ambiguity"] = {
            "stopped": True,
            "mentions": [{"mention": e["mention"], "candidates": [c for c in e["candidates"] if c["close"]]} for e in ambiguous],
            "ask": "Which did you mean by " + " and by ".join(_quote(e["mention"]) for e in ambiguous)
                   + "? Ask again with the identifier of the one you mean.",
            "note": "No evidence was retrieved and no conclusion is drawn until this is settled."}
        out.update(status="needs_clarification", abstained=False,
                   contrary=_contrary("unassessed", "The answer stopped at an ambiguous name, so nothing was assessed."))
        return out

    ents = [e["resolved"] for e in out["entities"]]
    try:
        if it["kind"] == "compare":
            return _compare(out, col, ents, evidence_source, finish)
        if it["kind"] == "similar":
            return _similar(out, col, ents[0], evidence_source, limit, finish)
        return _about(out, col, ents[0], evidence_source, limit, finish)
    except NotAvailable as e:
        return finish("not_available", clean(str(e), 400))


def _compare(out: dict, col: _Collector, ents: list[dict], src: EvidenceSource, finish) -> dict:
    if ents[0]["id"] == ents[1]["id"]:
        return finish("insufficient_evidence", "Both names resolve to the same entity, and an entity is not compared with itself.")
    rec = src.compare(ents[0], ents[1])
    supports, against, by_class = [], [], {}
    for row in rec.get("layers", []):
        if not row.get("included"):
            out["limitations"].append(f"Layer {_quote(row.get('label') or row.get('key'))} was not measured for this pair "
                                      f"({clean(row.get('measurement') or 'unknown', 40)}: {clean(row.get('reason') or 'no reason recorded', 200)}). "
                                      "It is unassessed, not zero.")
            continue
        raw = {"kind": "layer", "evidence_type": row.get("evidence"),
               "source": (row.get("version") or {}).get("source") or (row.get("version") or {}).get("model_id") or f"DIG layer {row.get('key')}",
               "source_version": (row.get("version") or {}).get("revision") or (row.get("version") or {}).get("collection"),
               "a": ents[0]["id"], "b": ents[1]["id"], **{k: row.get(k) for k in LAYER_FIELDS}}
        r = col.record(raw, _layer_says(row))
        if r is None:
            continue
        by_class.setdefault(row.get("class"), []).append(r["ref"])
        (supports if (row.get("score") or 0) >= HIGH else against).append((-(row.get("score") or 0), str(row.get("key")), r))
    if not supports and not against:
        return finish("insufficient_evidence", "No similarity layer could be measured for this pair. "
                      "The layers that were tried, and why each gave nothing, are listed under limitations.")
    out["evidence"] = [r for *_, r in sorted(supports, key=lambda t: t[:2])]
    con = [r for *_, r in sorted(against, key=lambda t: t[:2])]
    n_off = sum(1 for row in rec.get("layers", []) if not row.get("included"))
    if con:
        out["contrary"] = _contrary("found", f"Layers measured for this pair with a percentile under {HIGH}: they show little similarity.", con)
    else:
        out["contrary"] = _contrary("none_found", f"Every measured layer is at or above {HIGH}. "
                                    + (f"{n_off} layer(s) could not be measured and are unassessed." if n_off else "All requested layers were measured."))
    st = rec.get("statements") or {}
    bio_refs = by_class.get("biological", [])
    if st.get("biological") and bio_refs:
        out["statements"].append({"text": clean(st["biological"], 400), "kind": "observation", "refs": bio_refs})
    elif st.get("biological"):
        # no biological layer was measured, so there is no record to cite: this is a limit, not an observation
        out["limitations"].append(clean(st["biological"], 400))
    if st.get("disagreement"):
        out["statements"].append({"text": clean(st["disagreement"], 400), "kind": "observation",
                                  "refs": by_class.get("text", []) + bio_refs})
    if st.get("research_only"):
        out["notice"] = clean(st["research_only"], 600)
    out["limitations"] += [
        ("Evidence lists the layers at or above the 0.5 percentile line and contrary those under it. The line is the fixed "
         "threshold of dig-comparison/2; it is not a test of significance."),
        "A percentile is a rank among the pairs a layer retained. It is not a probability.",
        "Text similarity is not evidence of a biological relationship.",
        f"The full comparison, with weights and the fused score, is `dig similarity compare {ents[0]['id']} {ents[1]['id']}`."]
    return finish()


def _similar(out: dict, col: _Collector, ent: dict, src: EvidenceSource, limit: int, finish) -> dict:
    recs = [r for r in (col.record(raw, _edge_says(raw)) for raw in src.similar(ent, limit)) if r]
    if not recs:
        return finish("insufficient_evidence", f"No similarity layer lists a neighbour for {ent['id']}.")
    out["evidence"] = recs
    out["contrary"] = _contrary("unassessed", "A neighbour list holds only the nearest entries, so it cannot show evidence against a "
                                "similarity. Compare a pair to see the layers that do not agree.")
    n = len({(r["fields"] or {}).get("neighbour") for r in recs})
    out["statements"] = [{"text": f"{len(recs)} record(s) name {n} neighbour(s) of {ent['id']} in the similarity layers. Each is an "
                                  "observation that two diseases are near each other in one layer.",
                          "kind": "observation", "refs": [r["ref"] for r in recs]}]
    out["limitations"] += [
        "The order is a search order (reciprocal rank fusion of the layers' neighbour lists), not a strength of relationship.",
        "A neighbour in a text layer means the descriptions read alike. It is not evidence of a biological relationship.",
        "A similarity between two diseases is not evidence that a treatment for one works for the other."]
    return finish()


def _about(out: dict, col: _Collector, ent: dict, src: EvidenceSource, limit: int, finish) -> dict:
    res = src.about(ent, limit)
    recs = _by_type([r for r in (col.record(raw, _edge_says(raw)) for raw in res.get("records", [])) if r])[:limit]
    out["limitations"] += [clean(n, 400) for n in res.get("notes", [])]
    if not recs:
        return finish("insufficient_evidence", f"The index holds no record it can show about {ent['id']}.")
    out["evidence"] = recs
    con = res.get("contrary")
    if con is None:
        out["contrary"] = _contrary("unassessed", "This answer lists records and draws no conclusion, so nothing was looked for that "
                                    "would point the other way.")
    else:
        crecs = [r for r in (col.record(raw, _edge_says(raw)) for raw in con) if r]
        out["contrary"] = (_contrary("found", "Records the source marked as pointing the other way.", crecs) if crecs else
                           _contrary("none_found", "The source looked for records pointing the other way and returned none. "
                                     "That is not evidence of safety or of absence."))
    counts: dict[str, int] = {}
    for r in recs:
        counts[r["evidence_type"]] = counts.get(r["evidence_type"], 0) + 1
    parts = ", ".join(f"{counts[t]} {t}" for t in EVIDENCE_TYPES if t in counts)
    out["statements"] = [{"text": f"The index holds {len(recs)} record(s) shown here about {ent['id']}: {parts}. "
                                  "They are listed by evidence type and are not weighed against each other.",
                          "kind": "observation", "refs": [r["ref"] for r in recs]}]
    out["limitations"] += ["Evidence types are kept apart: a text-mined or predicted record is not a curated fact.",
                           "A record that an entity is linked to a drug is not a recommendation to use it."]
    return finish()


def to_json(record: dict) -> str:
    """The one serialisation used for the determinism guarantee."""
    return json.dumps(record, indent=1, ensure_ascii=True, default=str)


# ----------------------------------------------------------------------------------------- this build's data sources
class BuildEvidence:
    """Evidence from what this machine holds: the v4 similarity layers, the entity tables and, when it exists, the
    store's `edges_shippable` view. Each part that is missing raises NotAvailable or adds a note; nothing is guessed.
    The store part has been tested on a synthetic in-memory table only, never on the real store."""

    def __init__(self, entities: list[dict], versions: dict[str, dict] | None = None, layers=None, con=None, per_layer: int = 5):
        self.by_id = {e["id"]: e for e in entities}
        self.versions = versions or {}
        self._layers = layers            # callable(exact: bool) -> (ids, layers); default: dig.v4.service
        self.con = con                   # a read-only DuckDB connection with edges_shippable and nodes, or None
        self.per_layer = per_layer

    def _load(self, exact: bool):
        try:
            if self._layers is not None:
                ids, las = self._layers(exact)
            else:
                from ..v4 import service
                ids, las = service.layers(exact)
                las = service._one_semantic(las, None)
        except FileNotFoundError as e:
            raise NotAvailable(f"The similarity layers are not available in this build ({e}).") from None
        if not las:
            raise NotAvailable("No similarity layer has been built on this machine (run `dig similarity build`).")
        return {x: i for i, x in enumerate(ids)}, las

    def _name(self, i: str) -> str | None:
        e = self.by_id.get(i) or {}
        return e.get("name") or e.get("symbol")

    def compare(self, a: dict, b: dict) -> dict:
        from ..multiplex.comparison import compare_pair
        row, las = self._load(True)
        for x in (a, b):
            if x["id"] not in row:
                raise NotAvailable(f"{x['id']} is not a disease in the similarity layers of this build.")
        return compare_pair(las, row[a["id"]], row[b["id"]], None, {x["id"]: self._name(x["id"]) for x in (a, b)})

    def similar(self, entity: dict, limit: int) -> list[dict]:
        from ..multiplex.fusion import rank_fusion
        row, las = self._load(False)
        if entity["id"] not in row:
            raise NotAvailable(f"{entity['id']} is not a disease in the similarity layers of this build.")
        i, out = row[entity["id"]], []
        by_key = {la.key: la for la in las}
        for nb in rank_fusion(las, i, limit):
            for key in sorted(nb["layers"])[: self.per_layer]:
                la = by_key[key]
                m = la.measure(i, nb["row"])
                v = la.provenance or {}
                out.append({"kind": "neighbour", "evidence_type": la.evidence, "source": v.get("source") or v.get("model_id") or f"DIG layer {key}",
                            "source_version": v.get("revision") or v.get("collection"), "of": entity["id"], "neighbour": nb["id"],
                            "neighbour_name": self._name(nb["id"]), "layer": key, "layer_label": la.label, "raw": m.get("raw"),
                            "score": m.get("score"), "measurement": m.get("measurement")})
        return out

    def about(self, entity: dict, limit: int) -> dict:
        e, records, notes = self.by_id.get(entity["id"]), [], []
        if e:
            v = self.versions.get(e.get("type") or "", {})
            for fld in ("definition",):
                if e.get(fld):
                    records.append({"kind": "entity_text", "evidence_type": "ontology" if e.get("type") == "disease" else "curated",
                                    "source": v.get("source") or e.get("source") or "not stated", "source_version": v.get("source_version"),
                                    "id": e["id"], "field": fld, "text": e[fld]})
        if self.con is None:
            notes.append("Graph links are not available in this build (data/store is missing; `dig store` builds it on the data machine), "
                         "so only the entity's own description is shown.")
        else:
            records += store_records(self.con, entity["id"], limit)
        return {"records": records, "contrary": None, "notes": notes}


def store_records(con, entity_id: str, limit: int) -> list[dict]:
    """Curated, statistical and text-mined links of one entity from `edges_shippable`, both directions. Predictions are
    not edges and are not read here. Values are bound as parameters."""
    order = "CASE e.evidence_type WHEN 'curated' THEN 0 WHEN 'statistical' THEN 1 ELSE 2 END"
    cur = con.execute(
        "SELECT e.subject, s.name AS subject_name, e.predicate, e.object, o.name AS object_name, e.evidence_type, e.source, "
        "e.source_version, e.score FROM edges_shippable e LEFT JOIN nodes s ON s.id = e.subject LEFT JOIN nodes o ON o.id = e.object "
        "WHERE (e.subject = ? OR e.object = ?) AND e.evidence_type IN ('curated', 'statistical', 'text_mined') "
        f"ORDER BY {order}, e.score DESC NULLS LAST, e.predicate, e.subject, e.object LIMIT ?", [entity_id, entity_id, int(limit)])
    cols = [d[0] for d in cur.description]
    return [{"kind": "edge", **dict(zip(cols, r, strict=True))} for r in cur.fetchall()]


def default_backends() -> tuple[LexicalResolver, BuildEvidence, dict]:
    """The resolver and evidence source for this machine, and a note on what is missing. Reads local files only."""
    from .. import store
    from ..embeddings import records
    ents, versions, missing = [], {}, []
    for t in ("disease", "gene"):
        try:
            recs, src = records.load(t, ())
        except FileNotFoundError as e:
            missing.append({"type": t, "reason": str(e)})
            continue
        versions[t] = src
        ents += [{"id": r["id"], "type": t, "name": r.get("name") or r.get("symbol"), "symbol": r.get("symbol"),
                  "synonyms": r.get("synonyms") or [], "definition": r.get("definition") or r.get("summary"), "source": src["source"]}
                 for r in recs]
    con = store.connect() if store.DB.exists() else None
    info = {"entities": len(ents), "missing_entity_types": missing, "store": con is not None,
            "store_note": None if con is not None else "data/store is missing: graph links are not available in this build"}
    return LexicalResolver(ents), BuildEvidence(ents, versions, con=con), info


def run(question: str, limit: int = DEFAULT_LIMIT) -> dict:
    """What `dig answer` prints: the answer over this build's data, plus what the build lacks."""
    resolver, evidence, info = default_backends()
    return {**answer(question, resolver=resolver, evidence_source=evidence, limit=limit), "build": info}
