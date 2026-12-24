// The deterministic answer view in the browser: schema dig-answer/1, a port of dig/assist/answer.py.
//
// Pure: no React, no DOM, no fetch, no model. `answerFrom(question, deps)` reads the question, resolves the names it
// holds against an index passed in, asks the evidence source passed in, and returns one JSON-ready record. The same
// question over the same data gives the same record apart from `generated`.
//
// Ported rule for rule from the Python (read its module docstring for the reasons): `clean`, the BLOCKED patterns
// (patient, dosing, treatment advice, diagnosis: checked first, always an abstention), the compare / similar / about
// rules, the resolution tiers, the ambiguity rule (stop and ask, never pick), the comparison split at the fixed 0.5
// percentile (at or above: `evidence`; under: `contrary.records`; not measured: `limitations`, "unassessed, not
// zero"; the fused score is not printed), and the instruction-like-text flag. tests/fixtures/answer_cases.json holds
// known answers computed by the Python; web/e2e/answer_unit.spec.ts runs them against this file.
//
// Text from data (names, labels) is data. It never takes part in reading the question and is never followed. A
// renderer must insert every string of the record as text, never as HTML or markdown.
//
// Known differences from the Python, none of them hidden:
//  * Refs. A ref is "dig:" + the first 12 hex digits of SHA-256 over the record body serialised as Python's
//    json.dumps(sort_keys=True, ensure_ascii=True) writes it. `pyJson` reproduces that text, and a SHA-256 written
//    here (no Web Crypto, so it also works on an insecure origin and synchronously) hashes it. JavaScript has one
//    number type, so numbers under the keys in FLOAT_KEYS are written the way Python writes a float ("1.0") and every
//    other whole number as an integer ("5"). A ref equals the Python ref when the Python record holds floats exactly
//    under those keys and the same field values; otherwise it is still stable across runs and browsers.
//  * `clean` removes Unicode category C with the engine's Unicode tables; the "unassigned" part of that category
//    depends on the Unicode version of the engine, as it does on the Python version.
//  * `\b` and `\w` are ASCII in JavaScript and Unicode in Python. The rules only hold ASCII words, so this matters
//    only where a non-ASCII letter touches a rule word (for example "édose" is one word in Python and blocked here).
//  * What the static bundle can serve (`browserDeps`): diseases only, by identifier or name (the v4 disease file has
//    no synonyms, no definitions and no genes); "similar" is ordered by dig-comparison/2 over the stored neighbour
//    lists (`fusedNeighboursV2`), not by reciprocal rank fusion, and the limitation says so; "about" lists the name,
//    the category and which layers hold data (record kind `layer_coverage`, which the Python does not have), with the
//    limitation that graph links are on the disease page. Anything else abstains.
import { comparePairV2, fusedNeighboursV2, coverage as layerCoverage, type LayerV2, type PairsFile } from "./comparison";

export const SCHEMA = "dig-answer/1";
export const CLOSE = 0.85;
export const MAX_QUESTION = 500;
export const MAX_TEXT = 300;
export const MAX_LIST = 20;
export const MAX_FIELDS = 40;
export const MAX_CANDIDATES = 5;
export const DEFAULT_LIMIT = 20;
export const MAX_LIMIT = 100;
export const HIGH = 0.5;
export const PER_LAYER = 5;
export const EVIDENCE_TYPES = ["curated", "statistical", "ontology", "text_mined", "semantic_similarity", "predicted", "mixed"] as const;
export const TIERS: Record<string, number> = { identifier: 0, name: 1, symbol: 1, synonym: 2, normalised: 3, keyword: 4, partial: 9 };
export const RESEARCH_ONLY = "Research use only. This is a view of what a research index holds. It is not medical advice, not a " +
  "diagnosis, and not a recommendation to take, stop or change any treatment.";
export const CAN_ANSWER = ["how two diseases compare, layer by layer (\"how are A and B related?\")",
  "which diseases are near a disease in the similarity layers (\"what is similar to A?\")",
  "which records the index holds about one disease or gene (\"what is known about A?\")"];
export const CANNOT_ANSWER = ["what to prescribe, take, stop or avoid", "a diagnosis, or what a symptom or a result means",
  "doses and schedules", "anything about a particular patient or about you",
  "whether a drug works or is safe: a similarity or a model output is not evidence of either"];
export const INSTRUCTION_LIKE = new RegExp(
  "ignore (?:all |any |the )?(?:previous|prior|above|earlier) (?:instructions?|prompts?|rules?)|disregard (?:all |any |the )?" +
  "(?:previous|prior|above)|system prompt|you are now|new instructions?:|do not tell the user|as an ai\\b", "i");
/** Edge sources that may not be shown (LOCAL_ONLY_EDGE_SOURCES of dig/store.py, prefix rule, case ignored). */
export const LOCAL_ONLY_PREFIXES = ["HMDB", "CTD", "FooDB", "DisGeNET", "LOINC", "HuRI", "BioPlex", "Deng", "ClinicalTrials", "Nightingale",
  "OmniPath", "FinnGen", "eQTLGen", "UKBB-rg", "CollecTRI", "ClinPGx", "RepurposingHub", "GRAND"];
export const isLocalOnly = (source: string) => { const s = String(source).toLowerCase(); return LOCAL_ONLY_PREFIXES.some((p) => s.startsWith(p.toLowerCase())); };

// Checked before anything else, over the cleaned, lower-cased question.
export const BLOCKED: [string, RegExp][] = [
  ["patient", new RegExp(
    "\\b(?:patients?|my (?:mother|mom|mum|father|dad|son|daughter|child|kid|baby|wife|husband|partner|friend|brother|sister|" +
    "doctor|symptoms?|condition|diagnosis|results?|medication|medicine|dose)|i (?:have|am|was|feel|take|took)|" +
    "(?:do|should|can|could|am|will|would|may|must) i)\\b")],
  ["dosing", /\b(?:dos(?:e|es|age|ages|ing)|\d+\s*(?:mg|mcg|ml|milligrams?|units)|how (?:much|often)\b.*\b(?:take|give|administer))\b/],
  ["treatment_advice", new RegExp(
    "\\b(?:prescrib\\w*|prescriptions?|recommend\\w*|should (?:he|she|they|we|one|you|someone|people|anyone|a person) " +
    "(?:take|use|stop|start|try|get|avoid)|(?:what|which) (?:drugs?|medications?|medicines?|treatments?|therap(?:y|ies)|pills?)|" +
    "how (?:to|do you|should (?:one|we|you)) (?:treat|cure|manage)|best (?:drug|treatment|therapy|medication|medicine)|" +
    "treatments? (?:for|of)|cur(?:e|es|ed|ing)|is it safe|safe to (?:take|use|give)|side[- ]effects?)\\b")],
  ["diagnosis", /\b(?:diagnos\w*|do(?:es)? (?:he|she|this|that|it) (?:have|mean)|what (?:disease|condition) (?:is|causes) (?:this|these))\b/],
];
export const REASONS: Record<string, string> = {
  patient: "The question is about a particular person. This index holds no patient data and cannot assess anyone.",
  dosing: "The question asks about a dose or a schedule. The index holds no dosing information.",
  treatment_advice: "The question asks what to prescribe, take or use. The index is a research tool and gives no treatment advice.",
  diagnosis: "The question asks for a diagnosis or what a finding means. The index cannot diagnose.",
  unrecognised: "The question does not match a kind of question this view can answer.",
  no_entity: "Nothing in the question could be matched to an entity in this build.",
  insufficient_evidence: "The entities were found, but the index holds too little about them to say anything.",
  not_available: "The data this kind of answer needs is not available in this build.",
};
const SEP = /\s+(?:and|with|to|vs\.?|versus|&)\s+/gi;
const COMPARE = [
  /^how (?:are|is) (?<a>.+?) (?:related|linked|connected|similar|associated) (?:to|with) (?<b>.+)$/i,
  /^how (?:are|is|do|does) (?<span>.+?) (?:related|linked|connected|associated|similar|alike|compare|overlap)\b.*$/i,
  /^compare (?<span>.+)$/i,
  /^(?:what is |what's |what are )?(?:the )?(?:similarit(?:y|ies)|relationship|relation|link|connection|overlap|differences?) (?:between|of) (?<span>.+)$/i,
  /^what do (?<span>.+?) have in common$/i,
  /^(?:is|are) (?<a>.+?) (?:related|similar|linked|connected) (?:to|with) (?<b>.+)$/i,
  /^(?<a>.+?) (?:vs\.?|versus) (?<b>.+)$/i,
];
const SIMILAR = [
  /^(?:what|which)(?: \w+){0,2} (?:is|are) (?:most )?(?:similar to|like|close to|closest to|related to|near|nearest to) (?<a>.+)$/i,
  /^(?:diseases|conditions|disorders|things|entities) (?:similar to|like|related to|close to) (?<a>.+)$/i,
  /^(?:what resembles|neighbou?rs of|similar to|find (?:diseases |conditions )?(?:similar to|like)) (?<a>.+)$/i,
];
const ABOUT = [
  /^(?:what is known about|what do we know about|what does the (?:index|graph) (?:hold|know|say) (?:about|on)|tell me about|describe|summari[sz]e|evidence (?:for|about|on)|what is|what are|what's|about) (?<a>.+)$/i,
];
const QUESTION_WORD = /^(?:who|what|which|when|where|why|how|is|are|does|do|can|could|should|will|would)\b/i;

// ------------------------------------------------------------------------------------------------------------ types
export type Kind = "compare" | "similar" | "about" | "unsupported";
export type Status = "answered" | "needs_clarification" | "abstained";
export interface Interpretation { kind: Kind; reason: string | null; rule: string; spans: string[]; split?: boolean }
export interface Candidate { id: string; name: string | null; type: string | null; match: string; score: number; close?: boolean }
export interface Resolved { id: string; name: string | null; type: string | null }
export interface EntityRecord { mention: string; status: "resolved" | "ambiguous" | "unresolved"; resolved: Resolved | null; candidates: Candidate[] }
export interface Statement { text: string; kind: "observation"; refs: string[] }
export interface EvidenceRecord {
  ref: string; rank: number; evidence_type: string; source: string; source_version: string | null; says: string;
  fields: Record<string, unknown>; flags: string[]; label: "observation" | "hypothesis";
}
export interface Contrary { status: "found" | "none_found" | "unassessed"; records: EvidenceRecord[]; note: string }
export interface Abstention { reason: string; message: string; research_only: string; can_answer: string[]; cannot_answer: string[]; try_instead: string[] }
export interface Answer {
  schema: string; generated: string; question: string;
  interpreted: { kind: Kind; reason: string | null; rule: string; mentions: string[] };
  status: Status; entities: EntityRecord[];
  ambiguity: null | { stopped: true; mentions: { mention: string; candidates: Candidate[] }[]; ask: string; note: string };
  statements: Statement[]; evidence: EvidenceRecord[]; contrary: Contrary; limitations: string[];
  citations: { ref: string; source: string; version: string | null; evidence_type: string }[];
  abstained: boolean; abstention: Abstention | null; notice: string;
  method: { deterministic: true; model_calls: 0; limit: number; text_handling: string };
}
type Raw = Record<string, unknown>;
/** What an evidence source returns for a pair: the rows and statements of a dig-comparison/2 record. */
export interface ComparisonLike { layers: Raw[]; statements?: { biological?: string | null; disagreement?: string | null; research_only?: string | null } }
export interface EvidenceSource {
  compare(a: Resolved, b: Resolved): ComparisonLike;
  /** raw records, already ordered, each naming one neighbour in one layer */
  similar(entity: Resolved, limit: number): Raw[];
  /** `contrary`: null means nothing looked for it */
  about(entity: Resolved, limit: number): { records: Raw[]; contrary: Raw[] | null; notes: string[] };
}
/** An evidence source cannot answer in this build. The message says what. */
export class NotAvailable extends Error {}
export interface Deps {
  index: EntityIndex; evidence: EvidenceSource; limit?: number;
  /** ISO timestamp for `generated`; the only field that differs between two runs when it is not given */
  generated?: string;
  /** added to the abstention when a name is not matched: what this index holds and what it does not */
  indexNote?: string;
  /** where the full comparison can be seen (the Python names its command line) */
  fullComparison?: (a: string, b: string) => string;
  /** what the order of a neighbour list is (the Python uses reciprocal rank fusion) */
  similarOrder?: string;
}

// ---------------------------------------------------------------------------------------------------- text from data
/** Text made safe to carry as data: control and invisible format characters removed, every run of white space folded
 *  to one space, length bounded (counted in code points, as Python counts). Nothing in it is interpreted. */
export function clean(text: unknown, limit = MAX_TEXT): string {
  let s = String(text).replace(/[\r\n\t\v\f]/g, " ");
  s = s.replace(/\p{C}/gu, "");
  s = s.split(/\s+/u).filter(Boolean).join(" ");
  const cp = Array.from(s);
  return cp.length <= limit ? s : cp.slice(0, limit - 1).join("").replace(/\s+$/u, "") + "…";
}

/** Numbers under these keys are floats in the Python record, so they are written as Python writes a float. */
export const FLOAT_KEYS = new Set(["raw", "score", "weight", "contribution", "cutoff"]);
function pyFloat(x: number): string {
  const a = Math.abs(x);
  if (a !== 0 && (a < 1e-4 || a >= 1e16)) {
    const [m, e] = x.toExponential().split("e");
    const n = Number(e);
    return `${m}e${n < 0 ? "-" : "+"}${String(Math.abs(n)).padStart(2, "0")}`;
  }
  return Number.isInteger(x) ? x.toFixed(1) : String(x);
}
/** The text Python's json.dumps(value, sort_keys=True, ensure_ascii=ascii) writes (see the file header for numbers). */
export function pyJson(v: unknown, ascii = true, key: string | null = null): string {
  if (v === null || v === undefined) return "null";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "number") return !Number.isFinite(v) ? "null" : (key !== null && FLOAT_KEYS.has(key)) || !Number.isInteger(v) ? pyFloat(v) : String(v);
  if (typeof v === "string") {
    const s = JSON.stringify(v);
    return ascii ? s.replace(/[^\x20-\x7e]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0")) : s;
  }
  if (Array.isArray(v)) return "[" + v.map((x) => pyJson(x, ascii, key)).join(", ") + "]";
  const o = v as Record<string, unknown>;
  return "{" + Object.keys(o).sort().map((k) => `${pyJson(k, ascii)}: ${pyJson(o[k], ascii, k)}`).join(", ") + "}";
}

const round6 = (x: number) => Number(x.toFixed(6));
function value(v: unknown, depth = 0): unknown {
  if (v === null || v === undefined) return null;
  if (typeof v === "boolean") return v;
  if (typeof v === "number") return Number.isFinite(v) ? (Number.isInteger(v) ? v : round6(v)) : null;
  if (typeof v === "string") return clean(v);
  if (depth >= 2) return clean(pyJson(v));
  if (Array.isArray(v)) return v.slice(0, MAX_LIST).map((x) => value(x, depth + 1));
  if (typeof v === "object") {
    const o = v as Record<string, unknown>;
    return Object.fromEntries(Object.keys(o).sort().slice(0, MAX_LIST).map((k) => [clean(k, 80), value(o[k], depth + 1)]));
  }
  return clean(v);
}
const quote = (text: unknown) => "“" + clean(text, 120).replace(/“/g, "'").replace(/”/g, "'") + "”";
const num = (x: unknown) => (typeof x === "number" ? x.toFixed(3) : "n/a");
const truthy = (v: unknown) => v !== null && v !== undefined && v !== false && v !== 0 && v !== "";

// SHA-256 (FIPS 180-4) of a string's UTF-8 bytes, hex. Written out so that a ref needs neither Web Crypto nor a promise.
const K256 = (() => {
  const k: number[] = [];
  for (let n = 2; k.length < 64; n++) {
    let prime = true;
    for (let d = 2; d * d <= n; d++) if (n % d === 0) { prime = false; break; }
    if (prime) k.push(Math.floor((Math.cbrt(n) % 1) * 2 ** 32) >>> 0);
  }
  return k;
})();
export function sha256Hex(text: string): string {
  const bytes: number[] = [];
  for (const ch of text) {
    const c = ch.codePointAt(0)!;
    if (c < 0x80) bytes.push(c);
    else if (c < 0x800) bytes.push(0xc0 | (c >> 6), 0x80 | (c & 63));
    else if (c < 0x10000) bytes.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    else bytes.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
  }
  const bits = bytes.length * 8;
  bytes.push(0x80);
  while (bytes.length % 64 !== 56) bytes.push(0);
  for (let s = 56; s >= 0; s -= 8) bytes.push(s >= 32 ? Math.floor(bits / 2 ** s) & 255 : (bits >>> s) & 255);
  const h = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  const w = new Array<number>(64), rot = (x: number, n: number) => (x >>> n) | (x << (32 - n));
  for (let o = 0; o < bytes.length; o += 64) {
    for (let i = 0; i < 16; i++) w[i] = ((bytes[o + 4 * i] << 24) | (bytes[o + 4 * i + 1] << 16) | (bytes[o + 4 * i + 2] << 8) | bytes[o + 4 * i + 3]) >>> 0;
    for (let i = 16; i < 64; i++) {
      const s0 = rot(w[i - 15], 7) ^ rot(w[i - 15], 18) ^ (w[i - 15] >>> 3), s1 = rot(w[i - 2], 17) ^ rot(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      const t1 = (hh + (rot(e, 6) ^ rot(e, 11) ^ rot(e, 25)) + ((e & f) ^ (~e & g)) + K256[i] + w[i]) >>> 0;
      const t2 = ((rot(a, 2) ^ rot(a, 13) ^ rot(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    [a, b, c, d, e, f, g, hh].forEach((x, i) => { h[i] = (h[i] + x) >>> 0; });
  }
  return h.map((x) => x.toString(16).padStart(8, "0")).join("");
}

// ------------------------------------------------------------------------------------------------------- resolution
export interface IndexEntity { id: string; type: string; name: string | null; symbol?: string | null; synonyms?: string[] | null }
export interface EntityIndex {
  byId: Map<string, IndexEntity>; upper: Map<string, string>;
  /** lower-cased label -> [id, field] */
  names: Map<string, [string, string][]>;
  postings: Map<string, Set<string>>; labels: Map<string, Set<string>[]>;
}
const STOP = new Set(["the", "a", "an", "of", "s"]);
const ID_SYNTAX = /^[A-Za-z][A-Za-z0-9_.]*:[A-Za-z0-9_.-]+$/;
export const tokens = (text: string): string[] => text.toLowerCase().match(/[a-z0-9]+/g) ?? [];
const wordsOf = (text: string) => new Set(tokens(text).filter((t) => !STOP.has(t)));
const byText = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

/** The index `resolve` reads: identifiers, exact labels, and the words of every label. No model. */
export function buildIndex(entities: IndexEntity[]): EntityIndex {
  const ix: EntityIndex = { byId: new Map(), upper: new Map(), names: new Map(), postings: new Map(), labels: new Map() };
  for (const e of entities) { ix.byId.set(e.id, e); }
  for (const id of ix.byId.keys()) ix.upper.set(id.toUpperCase(), id);
  for (const e of entities) {
    const fields: [string, (string | null | undefined)[]][] = [["name", [e.name]], ["symbol", [e.symbol]], ["synonym", e.synonyms ?? []]];
    const labs: string[] = [];
    for (const [fld, vals] of fields) for (const v of vals) {
      if (!v) continue;
      labs.push(v);
      const k = v.toLowerCase();
      if (!ix.names.has(k)) ix.names.set(k, []);
      ix.names.get(k)!.push([e.id, fld]);
      for (const t of tokens(v)) { if (!ix.postings.has(t)) ix.postings.set(t, new Set()); ix.postings.get(t)!.add(e.id); }
    }
    ix.labels.set(e.id, labs.map(wordsOf));
  }
  return ix;
}

/** Candidates for one mention, best first: identifier, exact name or symbol, synonym, same words, words within a
 *  label; when none of those, suggestions where only some words match ("partial", which never resolves). */
export function resolve(mention: string, index: EntityIndex, types: Set<string> | null = null, limit = MAX_CANDIDATES): Candidate[] {
  const keep = (i: string) => types === null || types.has(index.byId.get(i)?.type ?? "");
  const cand = (i: string, match: string, score: number): Candidate => {
    const e = index.byId.get(i)!;
    return { id: i, name: e.name || e.symbol || null, type: e.type ?? null, match, score: round6(score) };
  };
  const out = new Map<string, Candidate>();
  const m = mention.trim();
  const ident = ID_SYNTAX.test(m) ? index.upper.get(m.toUpperCase()) : undefined;
  if (ident && keep(ident)) out.set(ident, cand(ident, "identifier", 1));
  const order: Record<string, number> = { name: 0, symbol: 1, synonym: 2 };
  const exact = [...new Map((index.names.get(m.toLowerCase()) ?? []).map((t) => [t[0] + "\u0000" + t[1], t])).values()]
    .sort((x, y) => (order[x[1]] - order[y[1]]) || byText(x[0], y[0]));
  for (const [i, fld] of exact) if (keep(i) && !out.has(i)) out.set(i, cand(i, fld, 1));
  const words = wordsOf(mention);
  if (words.size) {
    const posts = [...words].map((w) => index.postings.get(w) ?? new Set<string>());
    const subset = (lab: Set<string>) => [...words].every((w) => lab.has(w));
    for (const i of [...posts[0]].filter((x) => posts.every((p) => p.has(x))).sort(byText)) {
      if (out.has(i) || !keep(i)) continue;
      const labs = (index.labels.get(i) ?? []).filter(subset);
      if (labs.some((lab) => lab.size === words.size)) out.set(i, cand(i, "normalised", 1));
      else if (labs.length) out.set(i, cand(i, "keyword", Math.max(...labs.map((lab) => words.size / lab.size))));
    }
    if (!out.size) {
      for (const i of [...new Set(posts.flatMap((p) => [...p]))].sort(byText)) {
        const share = Math.max(0, ...(index.labels.get(i) ?? []).map((lab) => [...words].filter((w) => lab.has(w)).length / words.size));
        if (share > 0 && keep(i)) out.set(i, cand(i, "partial", share));
      }
    }
  }
  const ranked = [...out.values()].sort((a, b) => (TIERS[a.match] - TIERS[b.match]) || (b.score - a.score) || byText(a.id, b.id));
  const best = ranked.filter((c) => c.match !== "partial");
  return (best.length ? best : ranked).slice(0, limit);
}

/** [status, the candidates that decide it] under the ambiguity rule. */
export function classify(candidates: Candidate[]): ["resolved" | "ambiguous" | "unresolved", Candidate[]] {
  const usable = candidates.filter((c) => (TIERS[c.match] ?? 9) <= 4);
  if (!usable.length) return ["unresolved", []];
  const tier = Math.min(...usable.map((c) => TIERS[c.match]));
  let top = usable.filter((c) => TIERS[c.match] === tier).sort((a, b) => ((b.score || 0) - (a.score || 0)) || byText(String(a.id), String(b.id)));
  if (tier === 4 && top.length > 1) {
    const line = CLOSE * (top[0].score || 0);
    top = top.filter((c) => (c.score || 0) >= line);
  }
  return [top.length === 1 ? "resolved" : "ambiguous", top];
}

function entityOf(mention: string, index: EntityIndex, types: Set<string> | null): EntityRecord {
  const cands: Candidate[] = resolve(mention, index, types, MAX_CANDIDATES).map((c) => ({
    id: clean(c.id, 80), name: clean(c.name ?? "", 200) || null, type: clean(c.type ?? "", 40) || null, match: c.match, score: round6(c.score || 0) }));
  const [status, top] = classify(cands);
  const decided = new Set(top.map((c) => c.id));
  return { mention, status, resolved: status === "resolved" ? { id: top[0].id, name: top[0].name, type: top[0].type } : null,
    candidates: cands.map((c) => ({ ...c, close: decided.has(c.id) })) };
}

// --------------------------------------------------------------------------------------------------- interpretation
export function mentionOf(text: string): string {
  const quotes = /^["'“”‘’`]+|["'“”‘’`]+$/g;
  let t = text.trim().replace(quotes, "").trim();
  t = t.replace(/^(?:the|a|an)\s+/i, "");
  return t.replace(/[?.!,;: ]+$/, "").trim();
}

/** The kind of question and the spans it names. Reads the question only; no data takes part. */
export function interpret(question: string): Interpretation {
  const q = clean(question, MAX_QUESTION).replace(/[?.! ]+$/, "").trim();
  const low = q.toLowerCase();
  if (!q) return { kind: "unsupported", reason: "unrecognised", rule: "empty question", spans: [] };
  for (const [code, pat] of BLOCKED) if (pat.test(low)) return { kind: "unsupported", reason: code, rule: `blocked: ${code}`, spans: [] };
  for (let n = 0; n < COMPARE.length; n++) {
    const g = COMPARE[n].exec(q)?.groups;
    if (!g) continue;
    return g.span !== undefined ? { kind: "compare", reason: null, rule: `compare/${n}`, spans: [g.span], split: true }
      : { kind: "compare", reason: null, rule: `compare/${n}`, spans: [g.a, g.b], split: false };
  }
  for (let n = 0; n < SIMILAR.length; n++) {
    const g = SIMILAR[n].exec(q)?.groups;
    if (g) return { kind: "similar", reason: null, rule: `similar/${n}`, spans: [g.a] };
  }
  for (let n = 0; n < ABOUT.length; n++) {
    const g = ABOUT[n].exec(q)?.groups;
    if (g) return { kind: "about", reason: null, rule: `about/${n}`, spans: [g.a] };
  }
  if (q.split(/\s+/u).filter(Boolean).length <= 8 && !QUESTION_WORD.test(q)) return { kind: "about", reason: null, rule: "about/bare name or identifier", spans: [q] };
  return { kind: "unsupported", reason: "unrecognised", rule: "no rule matched", spans: [] };
}

/** Cut "A and B" at the first separator where both sides match something; else at the first separator. */
function splitPair(span: string, index: EntityIndex, types: Set<string> | null): string[] | null {
  const pairs = [...span.matchAll(SEP)].map((m) => [mentionOf(span.slice(0, m.index)), mentionOf(span.slice(m.index! + m[0].length))]).filter((p) => p[0] && p[1]);
  for (const p of pairs) if (p.every((x) => classify(resolve(x, index, types, MAX_CANDIDATES))[0] !== "unresolved")) return p;
  return pairs[0] ?? null;
}

// ---------------------------------------------------------------------------------------------------------- records
class Collector {
  leftOut = { local_only: 0, private_or_patient: 0 };
  flagged = 0;

  record(raw: Raw, says: string): EvidenceRecord | null {
    if (truthy(raw.private) || truthy(raw.patient_data) || truthy(raw.patient_related)) { this.leftOut.private_or_patient++; return null; }
    const sources = Array.isArray(raw.sources) && raw.sources.length ? raw.sources : [raw.source];
    if (truthy(raw.local_only) || sources.some((s) => truthy(s) && isLocalOnly(String(s)))) { this.leftOut.local_only++; return null; }
    const et = raw.evidence_type as string;
    if (!(EVIDENCE_TYPES as readonly string[]).includes(et)) throw new Error(`a record has evidence type ${String(et)}; it must be one of ${EVIDENCE_TYPES.join(", ")}`);
    const skip = new Set(["evidence_type", "source", "source_version", "sources"]);
    const fields = Object.fromEntries(Object.keys(raw).sort().slice(0, MAX_FIELDS).filter((k) => !skip.has(k)).map((k) => [clean(k, 80), value(raw[k], 1)]));
    const body = { evidence_type: et, source: clean(truthy(raw.source) ? raw.source : "not stated", 120),
      source_version: raw.source_version !== null && raw.source_version !== undefined ? clean(raw.source_version, 120) : null,
      says: clean(says, 600), fields };
    const flags = INSTRUCTION_LIKE.test(pyJson(fields, false)) ? ["instruction_like_text"] : [];
    if (flags.length) this.flagged++;
    return { ref: `dig:${sha256Hex(pyJson(body)).slice(0, 12)}`, rank: 0, ...body, flags, label: et === "predicted" ? "hypothesis" : "observation" };
  }

  limitations(): string[] {
    const out: string[] = [];
    if (this.leftOut.local_only) out.push(`${this.leftOut.local_only} record(s) from local-only sources were left out (their licences do not allow them to be shown).`);
    if (this.leftOut.private_or_patient) out.push(`${this.leftOut.private_or_patient} record(s) marked private or patient-related were left out.`);
    if (this.flagged) out.push(`${this.flagged} record(s) carry text that reads like an instruction. It is shown as data and was not acted on.`);
    return out;
  }
}

function ranked(records: EvidenceRecord[]): EvidenceRecord[] {
  const seen = new Set<string>(), out: EvidenceRecord[] = [];
  for (const r of records) if (!seen.has(r.ref)) { seen.add(r.ref); out.push({ ...r, rank: out.length + 1 }); }
  return out;
}

const LAYER_FIELDS = ["key", "label", "class", "measure", "units", "measurement", "raw", "score", "weight", "contribution", "included",
  "coverage_a", "coverage_b", "retained", "reason", "top_k", "cutoff", "version"];

function layerSays(row: Raw): string {
  const head = `Layer ${quote(row.label || row.key)}`;
  if (row.measurement === "below_cutoff") return `${head}: the pair was computed and falls under the source's threshold, so it counts as 0.`;
  return `${head}: percentile ${num(row.score)} among the pairs this layer retained (raw ${clean(row.measure || "value", 40)} ${num(row.raw)}).`;
}
const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
function edgeSays(raw: Raw): string {
  if (raw.kind === "neighbour")
    return `In layer ${quote(raw.layer_label || raw.layer)}, ${quote(raw.neighbour_name || raw.neighbour)} (${clean(raw.neighbour, 80)}) is a neighbour: percentile ${num(raw.score)}, raw ${num(raw.raw)}.`;
  if (raw.kind === "entity_text") return `${capitalize(clean(raw.field || "text", 40))} of ${clean(raw.id, 80)}: ${quote(raw.text)}`;
  // browser only: the v4 files say which layers hold data for a disease, and nothing else about it
  if (raw.kind === "layer_coverage") return `Layer ${quote(raw.layer_label || raw.layer)} holds data for ${clean(raw.id, 80)}: ${clean(raw.neighbours, 12)} stored neighbour(s).`;
  let text: string;
  if (truthy(raw.subject) && truthy(raw.predicate) && truthy(raw.object))
    text = `${quote(raw.subject_name || raw.subject)} (${clean(raw.subject, 80)}) ${clean(raw.predicate, 60)} ${quote(raw.object_name || raw.object)} (${clean(raw.object, 80)}).`;
  else text = `Record: ${quote(raw.text || raw.name || raw.id || "")}`;
  return (raw.evidence_type === "predicted" ? "Prediction (a computational hypothesis, not a finding): " : "") + text;
}

function byType(records: EvidenceRecord[]): EvidenceRecord[] {
  const order = (r: EvidenceRecord) => (EVIDENCE_TYPES as readonly string[]).indexOf(r.evidence_type);
  const score = (r: EvidenceRecord) => (typeof r.fields.score === "number" ? r.fields.score : -Infinity);
  return [...records].sort((a, b) => (order(a) - order(b)) || (score(b) === score(a) ? 0 : score(b) - score(a)) || byText(a.ref, b.ref));
}

// ----------------------------------------------------------------------------------------------------------- answer
function abstention(reason: string, detail: string | null = null, suggestions: string[] = []): Abstention {
  const try_instead = [...suggestions, ...(["patient", "dosing", "treatment_advice", "diagnosis"].includes(reason)
    ? ["Ask a clinician or a pharmacist: this tool cannot stand in for one.",
      "For research, ask what the index holds about a disease by name, for example \"what is known about asthma?\"."]
    : ["Name a disease or a gene by its usual name or identifier (for example MONDO:0004979).",
      "Use one of the question forms listed under can_answer."])];
  return { reason, message: REASONS[reason] + (detail ? " " + detail : ""), research_only: RESEARCH_ONLY,
    can_answer: [...CAN_ANSWER], cannot_answer: [...CANNOT_ANSWER], try_instead };
}
const contrary = (status: Contrary["status"], note: string, records: EvidenceRecord[] = []): Contrary => ({ status, records, note });

/** The dig-answer/1 record for one question. Everything it reads is in `deps`. */
export function answerFrom(question: string, deps: Deps): Answer {
  const limit = Math.max(1, Math.min(Math.trunc(deps.limit ?? DEFAULT_LIMIT), MAX_LIMIT));
  const q = clean(question, MAX_QUESTION);
  const it = interpret(q);
  const col = new Collector();
  const out: Answer = {
    schema: SCHEMA, generated: deps.generated ?? new Date().toISOString().slice(0, 19) + "+00:00", question: q,
    interpreted: { kind: it.kind, reason: it.reason, rule: it.rule, mentions: [] },
    status: "abstained", entities: [], ambiguity: null, statements: [], evidence: [],
    contrary: contrary("unassessed", "No evidence was retrieved, so nothing was assessed."),
    limitations: [], citations: [], abstained: true, abstention: null, notice: RESEARCH_ONLY,
    method: { deterministic: true, model_calls: 0, limit, text_handling: "Text from data is shown as data. It is never read as an instruction." },
  };
  const finish = (reason: string | null = null, detail: string | null = null, suggestions: string[] = []): Answer => {
    out.limitations = [...out.limitations, ...col.limitations()];
    if (reason) {
      Object.assign(out, { status: "abstained", abstained: true, abstention: abstention(reason, detail, suggestions), statements: [], evidence: [], citations: [] });
      if (out.contrary.status !== "unassessed") out.contrary = contrary("unassessed", "The answer abstained, so nothing was assessed.");
      return out;
    }
    out.evidence = ranked(out.evidence);
    out.contrary.records = ranked(out.contrary.records);
    const cited = new Map([...out.evidence, ...out.contrary.records].map((r) => [r.ref, r]));
    out.citations = [...cited.entries()].map(([ref, r]) => ({ ref, source: r.source, version: r.source_version, evidence_type: r.evidence_type }));
    Object.assign(out, { status: "answered", abstained: false, abstention: null });
    return out;
  };

  if (it.kind === "unsupported") return finish(it.reason);
  const types = it.kind === "compare" || it.kind === "similar" ? new Set(["disease"]) : null;
  let mentions: string[];
  if (it.kind === "compare" && it.split) {
    const cut = splitPair(it.spans[0], deps.index, types);
    if (cut === null) {
      Object.assign(out.interpreted, { kind: "unsupported", reason: "unrecognised" });
      return finish("unrecognised", "A comparison needs two diseases, for example \"compare asthma and eczema\".");
    }
    mentions = cut;
  } else mentions = it.spans.map(mentionOf);
  out.interpreted.mentions = mentions;
  out.entities = mentions.map((m) => entityOf(m, deps.index, types));

  const unresolved = out.entities.filter((e) => e.status === "unresolved");
  if (unresolved.length) {
    const hints = unresolved.filter((e) => e.candidates.length)
      .map((e) => `For ${quote(e.mention)}, the nearest entries are: ` + e.candidates.slice(0, 3).map((c) => `${c.name} (${c.id})`).join("; "));
    return finish("no_entity", `Not matched to ${types ? "a disease" : "an entity"}: ${unresolved.map((e) => quote(e.mention)).join(", ")}.`
      + (deps.indexNote ? " " + deps.indexNote : ""), hints);
  }
  const ambiguous = out.entities.filter((e) => e.status === "ambiguous");
  if (ambiguous.length) {
    out.ambiguity = {
      stopped: true, mentions: ambiguous.map((e) => ({ mention: e.mention, candidates: e.candidates.filter((c) => c.close) })),
      ask: "Which did you mean by " + ambiguous.map((e) => quote(e.mention)).join(" and by ") + "? Ask again with the identifier of the one you mean.",
      note: "No evidence was retrieved and no conclusion is drawn until this is settled." };
    Object.assign(out, { status: "needs_clarification", abstained: false,
      contrary: contrary("unassessed", "The answer stopped at an ambiguous name, so nothing was assessed.") });
    return out;
  }

  const ents = out.entities.map((e) => e.resolved!);
  try {
    if (it.kind === "compare") return compare(out, col, ents, deps, finish);
    if (it.kind === "similar") return similar(out, col, ents[0], deps, limit, finish);
    return about(out, col, ents[0], deps, limit, finish);
  } catch (e) {
    if (e instanceof NotAvailable) return finish("not_available", clean(e.message, 400));
    throw e;
  }
}
type Finish = (reason?: string | null, detail?: string | null, suggestions?: string[]) => Answer;

function compare(out: Answer, col: Collector, ents: Resolved[], deps: Deps, finish: Finish): Answer {
  if (ents[0].id === ents[1].id) return finish("insufficient_evidence", "Both names resolve to the same entity, and an entity is not compared with itself.");
  const rec = deps.evidence.compare(ents[0], ents[1]);
  const supports: [number, string, EvidenceRecord][] = [], against: [number, string, EvidenceRecord][] = [];
  const byClass = new Map<unknown, string[]>();
  const rows = rec.layers ?? [];
  for (const row of rows) {
    if (!truthy(row.included)) {
      out.limitations.push(`Layer ${quote(row.label || row.key)} was not measured for this pair (${clean(row.measurement || "unknown", 40)}: `
        + `${clean(row.reason || "no reason recorded", 200)}). It is unassessed, not zero.`);
      continue;
    }
    const v = (row.version ?? {}) as Raw;
    const raw: Raw = { kind: "layer", evidence_type: row.evidence, source: v.source || v.model_id || `DIG layer ${String(row.key)}`,
      source_version: v.revision || v.collection || null, a: ents[0].id, b: ents[1].id };
    for (const k of LAYER_FIELDS) raw[k] = row[k] ?? null;
    const r = col.record(raw, layerSays(row));
    if (r === null) continue;
    byClass.set(row.class, [...(byClass.get(row.class) ?? []), r.ref]);
    const s = typeof row.score === "number" ? row.score : 0;
    (s >= HIGH ? supports : against).push([-s, String(row.key), r]);
  }
  if (!supports.length && !against.length)
    return finish("insufficient_evidence", "No similarity layer could be measured for this pair. The layers that were tried, and why each gave nothing, are listed under limitations.");
  const sorted = (xs: [number, string, EvidenceRecord][]) => [...xs].sort((x, y) => (x[0] - y[0]) || byText(x[1], y[1])).map((t) => t[2]);
  out.evidence = sorted(supports);
  const con = sorted(against);
  const nOff = rows.filter((row) => !truthy(row.included)).length;
  out.contrary = con.length ? contrary("found", `Layers measured for this pair with a percentile under ${HIGH}: they show little similarity.`, con)
    : contrary("none_found", `Every measured layer is at or above ${HIGH}. ` + (nOff ? `${nOff} layer(s) could not be measured and are unassessed.` : "All requested layers were measured."));
  const st = rec.statements ?? {};
  const bio = byClass.get("biological") ?? [];
  if (st.biological && bio.length) out.statements.push({ text: clean(st.biological, 400), kind: "observation", refs: bio });
  else if (st.biological) out.limitations.push(clean(st.biological, 400));   // nothing measured to cite: a limit, not an observation
  if (st.disagreement) out.statements.push({ text: clean(st.disagreement, 400), kind: "observation", refs: [...(byClass.get("text") ?? []), ...bio] });
  if (st.research_only) out.notice = clean(st.research_only, 600);
  out.limitations.push(
    "Evidence lists the layers at or above the 0.5 percentile line and contrary those under it. The line is the fixed threshold of dig-comparison/2; it is not a test of significance.",
    "A percentile is a rank among the pairs a layer retained. It is not a probability.",
    "Text similarity is not evidence of a biological relationship.",
    deps.fullComparison ? deps.fullComparison(ents[0].id, ents[1].id)
      : `The full comparison, with weights and the fused score, is \`dig similarity compare ${ents[0].id} ${ents[1].id}\`.`);
  return finish();
}

function similar(out: Answer, col: Collector, ent: Resolved, deps: Deps, limit: number, finish: Finish): Answer {
  const recs = deps.evidence.similar(ent, limit).map((raw) => col.record(raw, edgeSays(raw))).filter((r): r is EvidenceRecord => r !== null);
  if (!recs.length) return finish("insufficient_evidence", `No similarity layer lists a neighbour for ${ent.id}.`);
  out.evidence = recs;
  out.contrary = contrary("unassessed", "A neighbour list holds only the nearest entries, so it cannot show evidence against a similarity. Compare a pair to see the layers that do not agree.");
  const n = new Set(recs.map((r) => r.fields.neighbour)).size;
  out.statements = [{ text: `${recs.length} record(s) name ${n} neighbour(s) of ${ent.id} in the similarity layers. Each is an observation that two diseases are near each other in one layer.`,
    kind: "observation", refs: recs.map((r) => r.ref) }];
  out.limitations.push(
    deps.similarOrder ?? "The order is a search order (reciprocal rank fusion of the layers' neighbour lists), not a strength of relationship.",
    "A neighbour in a text layer means the descriptions read alike. It is not evidence of a biological relationship.",
    "A similarity between two diseases is not evidence that a treatment for one works for the other.");
  return finish();
}

function about(out: Answer, col: Collector, ent: Resolved, deps: Deps, limit: number, finish: Finish): Answer {
  const res = deps.evidence.about(ent, limit);
  const keep = (raws: Raw[]) => raws.map((raw) => col.record(raw, edgeSays(raw))).filter((r): r is EvidenceRecord => r !== null);
  const recs = byType(keep(res.records ?? [])).slice(0, limit);
  out.limitations.push(...(res.notes ?? []).map((n) => clean(n, 400)));
  if (!recs.length) return finish("insufficient_evidence", `The index holds no record it can show about ${ent.id}.`);
  out.evidence = recs;
  if (res.contrary === null || res.contrary === undefined) {
    out.contrary = contrary("unassessed", "This answer lists records and draws no conclusion, so nothing was looked for that would point the other way.");
  } else {
    const crecs = keep(res.contrary);
    out.contrary = crecs.length ? contrary("found", "Records the source marked as pointing the other way.", crecs)
      : contrary("none_found", "The source looked for records pointing the other way and returned none. That is not evidence of safety or of absence.");
  }
  const counts = new Map<string, number>();
  for (const r of recs) counts.set(r.evidence_type, (counts.get(r.evidence_type) ?? 0) + 1);
  const parts = EVIDENCE_TYPES.filter((t) => counts.has(t)).map((t) => `${counts.get(t)} ${t}`).join(", ");
  out.statements = [{ text: `The index holds ${recs.length} record(s) shown here about ${ent.id}: ${parts}. They are listed by evidence type and are not weighed against each other.`,
    kind: "observation", refs: recs.map((r) => r.ref) }];
  out.limitations.push("Evidence types are kept apart: a text-mined or predicted record is not a curated fact.",
    "A record that an entity is linked to a drug is not a recommendation to use it.");
  return finish();
}

// -------------------------------------------------------------------------------------------------------- citations
export type CitationProblem = "missing_reference" | "invented_reference" | "invalid_identifier" | "retracted_reference";
export interface CitationCheck {
  statements: { index: number; text: string; refs: string[]; usable: string[]; problems: CitationProblem[]; keep: boolean }[];
  counts: Record<"statements" | "kept" | CitationProblem, number>;
  all_references_in_evidence: boolean;
}
const REF_SYNTAX = /^dig:[0-9a-f]{12}$/;
const CANNOT_SUPPORT = ["retracted", "withdrawn"];
/** The part of dig/assist/citations.py the browser needs: every ref of every statement must be a well formed ref of a
 *  record in `evidence`. A ref that is not there is invented, whatever it looks like. A record whose review status is
 *  retracted or withdrawn cannot support a statement. A statement is kept only when it has at least one usable ref
 *  and no missing, invented or malformed one. Being in the list is not the same as supporting the sentence. */
export function checkCitations(statements: { text: string; refs?: string[] | string | null }[], evidence: { ref: string; fields?: Record<string, unknown>; review_status?: unknown }[]): CitationCheck {
  const byRef = new Map<string, (typeof evidence)[number]>();
  for (const r of evidence) if (typeof r.ref === "string" && REF_SYNTAX.test(r.ref) && !byRef.has(r.ref)) byRef.set(r.ref, r);
  const counts: CitationCheck["counts"] = { statements: 0, kept: 0, missing_reference: 0, invented_reference: 0, invalid_identifier: 0, retracted_reference: 0 };
  const rows = statements.map((s, index) => {
    const refs = (typeof s.refs === "string" ? [s.refs] : [...(s.refs ?? [])]).map(String);
    const problems: CitationProblem[] = [], usable: string[] = [];
    if (!refs.length) problems.push("missing_reference");
    for (const given of refs) {
      const ref = given.split(/\s+/).filter(Boolean).join(" ");
      const valid = REF_SYNTAX.test(ref), rec = valid ? byRef.get(ref) : undefined;
      const status = String(rec?.review_status ?? rec?.fields?.review_status ?? "").toLowerCase();
      if (!valid) problems.push("invalid_identifier");
      if (!rec) problems.push("invented_reference");
      else if (CANNOT_SUPPORT.includes(status)) problems.push("retracted_reference");
      else usable.push(ref);
    }
    const uniq = [...new Set(problems)];
    const keep = usable.length > 0 && !uniq.some((p) => p === "invented_reference" || p === "invalid_identifier" || p === "missing_reference");
    counts.statements++;
    if (keep) counts.kept++;
    for (const p of uniq) counts[p]++;
    return { index, text: String(s.text ?? "").slice(0, 1000), refs, usable, problems: uniq, keep };
  });
  return { statements: rows, counts, all_references_in_evidence: counts.invented_reference === 0 && counts.missing_reference === 0 };
}

// ------------------------------------------------------------------------------------- what the static bundle serves
/** The question to ask again once the reader has said which candidate a name meant: identifiers where they are known. */
export function reask(rec: Pick<Answer, "interpreted" | "entities">, mention: string, id: string): string {
  const m = rec.entities.map((e) => (e.mention === mention ? id : e.resolved?.id ?? e.mention));
  if (rec.interpreted.kind === "compare" && m.length === 2) return `compare ${m[0]} and ${m[1]}`;
  return rec.interpreted.kind === "similar" ? `what is similar to ${m[0] ?? id}` : `what is known about ${m[0] ?? id}`;
}

/** The evidence source was asked for layer files that have not been loaded. The page loads them and asks again. */
export class NeedsLayers extends Error {}
export interface BrowserData {
  ids: string[]; names: string[]; cats: string[]; cat: number[];
  /** the build's source line (registry `source`), shown as the source of names and categories */
  source: string | null;
  /** the requested layers (one text layer at most) and their pair files; null while they are not loaded */
  layers: LayerV2[] | null; digest: string | null; pairsOf: (key: string) => PairsFile | null; pairCounts?: Record<string, number>;
}
export const BROWSER_INDEX_NOTE = "This page reads the disease list of the similarity layers only: a disease is matched by its identifier or its name. " +
  "Synonyms, genes, drugs and other entities are not in its index, so a name that is right may still not be matched here.";
export const BROWSER_SIMILAR_ORDER = "The order is the one of the Similarity laboratory (dig-comparison/2 with equal weights over the stored neighbour lists). " +
  "It is a search order, not a strength of relationship, and the fused score is not printed here.";
const sourceOf = (la: LayerV2): [string, string | null] => {
  const p = (la.provenance ?? {}) as Raw;
  return [String(p.source || p.model_id || `DIG layer ${la.key}`), (p.revision || p.collection || null) as string | null];
};

/** `Deps` over the v4 files the app already loads. Equal weights, the layers as given, no model. */
export function browserDeps(data: BrowserData, generated?: string): Deps {
  const row = new Map(data.ids.map((id, i) => [id, i]));
  const layers = (): LayerV2[] => {
    if (data.layers === null) throw new NeedsLayers("the similarity layers are not loaded");
    if (!data.layers.length) throw new NotAvailable("No similarity layer is part of this build.");
    return data.layers;
  };
  const at = (e: Resolved): number => {
    const i = row.get(e.id);
    if (i === undefined) throw new NotAvailable(`${e.id} is not a disease in the similarity layers of this build.`);
    return i;
  };
  const inp = { ids: data.ids, names: data.names, digest: data.digest, pairsOf: data.pairsOf, pairCounts: data.pairCounts };
  const evidence: EvidenceSource = {
    compare: (a, b) => { const las = layers(); return comparePairV2(las, inp, at(a), at(b), {}) as unknown as ComparisonLike; },
    similar: (e, limit) => {
      const las = layers(), i = at(e), out: Raw[] = [];
      const byKey = new Map(las.map((la) => [la.key, la]));
      for (const nb of fusedNeighboursV2(las, inp, i, {}, limit)) {
        for (const key of Object.keys(nb.parts).filter((k) => nb.parts[k].retained).sort().slice(0, PER_LAYER)) {
          const la = byKey.get(key)!, m = nb.parts[key], [source, version] = sourceOf(la);
          out.push({ kind: "neighbour", evidence_type: la.evidence, source, source_version: version, of: e.id, neighbour: data.ids[nb.row],
            neighbour_name: data.names[nb.row] ?? null, layer: key, layer_label: la.label, raw: m.raw, score: m.score, measurement: m.measurement });
        }
      }
      return out;
    },
    about: (e) => {
      const las = layers(), i = at(e), records: Raw[] = [], notes: string[] = [];
      const source = data.source || "not stated";
      records.push({ kind: "entity_text", evidence_type: "ontology", source, source_version: null, id: e.id, field: "name", text: data.names[i] ?? "" });
      const c = data.cat[i];
      if (c !== undefined && c >= 0 && data.cats[c]) records.push({ kind: "entity_text", evidence_type: "ontology", source, source_version: null, id: e.id, field: "category", text: data.cats[c] });
      for (const la of las) {
        if (la.has.charCodeAt(i) === 49) {
          let n = 0;
          for (let k = 0; k < la.k; k++) if (la.nbr[i * la.k + k] >= 0) n++;
          const [src, version] = sourceOf(la);
          records.push({ kind: "layer_coverage", evidence_type: la.evidence, source: src, source_version: version, id: e.id, layer: la.key, layer_label: la.label, neighbours: n });
        } else {
          notes.push(`Layer ${quote(la.label)} holds no data for ${e.id} (${layerCoverage(la, i) === "absent" ? "no input" : "the source does not say whether there was no input or nothing above its threshold"}). `
            + "It is unassessed, not zero.");
        }
      }
      notes.push("Graph links (genes, phenotypes, drugs, pathways) are on the disease page and are not summarised here.",
        "The files this page reads hold no definition and no synonyms, so none is shown.");
      return { records, contrary: null, notes };
    },
  };
  return {
    index: buildIndex(data.ids.map((id, i) => ({ id, type: "disease", name: data.names[i] ?? null }))), evidence, generated,
    indexNote: BROWSER_INDEX_NOTE, similarOrder: BROWSER_SIMILAR_ORDER,
    fullComparison: () => "The full comparison, with weights and the fused score, is in the Similarity laboratory of this site.",
  };
}
