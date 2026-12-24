// Loaders, types and wording for two optional v3 files:
//   v3/hypotheses_dossier.json.gz  (schema dig-dossier/1, written by dig/web_dossier.py)   one compact row per hypothesis
//   v3/evidence.json.gz            (schema dig-evidence-set/1, dig.provenance.summarise)   claim-level evidence records
// Both may be missing from a build. Nothing here computes a statistic: every count is read from the file, and an
// unavailable value (the string "unknown", or null in a dossier row) is printed as "unknown".
import { json, NotFound } from "./data";

export const DOSSIER_FILE = "v3/hypotheses_dossier.json.gz";
export const EVIDENCE_FILE = "v3/evidence.json.gz";
export type U<T> = T | "unknown";

// ------------------------------------------------------------------ evidence records
export interface ClaimHead {
  id: string; subject: string; predicate: string; object: string; context: unknown; version: U<string>; evidence_types: string[];
  subject_type?: string; object_type?: string; biolink_predicate?: string;
}
export interface TypeCount { records: number; independent_groups: number; groups_with_unknown_basis: number }
export interface StudyGroup {
  id: string; basis: "identifier" | "declared" | "unknown"; identifiers: U<string[]>; evidence_ids: string[]; n_records: number; n_support: number;
  sources: string[]; evidence_types: string[]; directions: string[]; repeated_citation: boolean; status: "supporting" | "retracted" | "withdrawn";
}
export interface ConflictSide {
  group: string; direction: U<string>; population: U<string>; tissue: U<string>; measurement: U<string>; evidence_ids: string[]; sources: string[];
}
export type ConflictKind = "contradiction" | "different_contexts" | "context_unknown" | "relay_disagreement";
export interface Conflict {
  kind: ConflictKind; same_context: U<boolean>; same_study: U<boolean>; differs_in: string[]; unknown_in: string[]; a: ConflictSide; b: ConflictSide;
}
export interface RetractedRecord {
  evidence_id: string; review_status: U<string>; reason: string; source: U<string>; record_id: U<string>; publications: U<string[]>; independence_group?: string;
}
export interface EvidenceRecord {
  id: string; evidence_type: string; original_source: U<string>; aggregator_chain: U<string[]>; record_id: U<string>; publications: U<string[]>;
  study_ids: U<string[]>; mapping_justification: U<string>; mapping_ambiguous: U<boolean>; population: U<string>; tissue: U<string>; measurement: U<string>;
  observation_date: U<string>; public_date: U<string>; ingestion_date: U<string>;
  effect: U<{ value: U<number>; unit: U<string>; direction: U<string> }>; uncertainty: U<{ kind: U<string>; lo: U<number>; hi: U<number>; se: U<number> }>;
  review_status: U<string>; license: U<string>; source_url: U<string>; independence_group: string;
}
export interface ClaimSummary {
  title: string; claim: ClaimHead; text: string; records: number; records_listed: number; independent_groups: number; groups_with_unknown_basis: number;
  repeated_citations: number; by_evidence_type: Record<string, TypeCount>; groups: StudyGroup[]; conflicts: Conflict[];
  conflict_counts: Partial<Record<ConflictKind, number>>; retracted: RetractedRecord[]; ambiguous_mappings: number; mappings_unknown: number;
  missing_source_url: number; local_only_withheld: number; evidence: EvidenceRecord[]; notes: string[];
}
export interface EvidenceFile { schema: string; synthetic?: boolean; generated?: string; claims: ClaimSummary[] }

/** Claim-level evidence records. Rejects with NotFound when the build has no such file (the usual case so far). */
export const evidenceFile = () => json<EvidenceFile>(EVIDENCE_FILE);

/** Any value from the files as text. Unavailable is always the word "unknown": never blank, 0 or a dash. */
export function show(v: unknown): string {
  if (v === null || v === undefined || v === "" || v === "unknown") return "unknown";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "unknown";
  if (Array.isArray(v)) return v.length ? v.map(show).join(", ") : "none";
  if (typeof v === "object") {
    const e = Object.entries(v as Record<string, unknown>);
    return e.length ? e.map(([k, x]) => `${k}: ${show(x)}`).join("; ") : "none";
  }
  return String(v);
}
export const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

export const CONFLICT_LABEL: Record<ConflictKind, string> = {
  contradiction: "contradiction in the same context",
  different_contexts: "different contexts (not necessarily a contradiction)",
  context_unknown: "context unknown: cannot tell",
  relay_disagreement: "one study relayed with opposite directions",
};
export const conflictLabel = (k: string) => CONFLICT_LABEL[k as ConflictKind] ?? k.replace(/_/g, " ");

/** "N records from M independent studies; K repeat a study already counted." Support records only. */
export function countSentence(c: ClaimSummary): string {
  const k = c.repeated_citations;
  return `${plural(c.records, "record")} from ${plural(c.independent_groups, "independent study", "independent studies")}; `
    + `${k === 1 ? "1 repeats" : `${k} repeat`} a study already counted.`;
}
export function unknownSentence(c: ClaimSummary): string {
  const u = c.groups_with_unknown_basis;
  return `${u} of unknown basis (no identifier, so ${u === 1 ? "it" : "they"} cannot be counted as independent).`;
}
/** Only an https link is ever rendered; anything else is "no link available". */
export const safeUrl = (u: unknown): string | null => (typeof u === "string" && u.startsWith("https://") ? u : null);

// ------------------------------------------------------------------ hypothesis dossier
export type ForValue = number | boolean | string | null;
export type AgainstCell = [string, string | null];
export type NetCell = [string, number | null];
export interface DossierRow {
  drug: string; disease: string; claim: string; set: string; method: number; assumptions: number; for: Record<string, ForValue>;
  against: Record<string, AgainstCell>; counter: string; nets: NetCell[]; netText: string; limits: number[];
}
export interface Reconciliation { sets: [string, string]; sizes: [number, number]; in_both: number; only_first: number; only_second: number; note: string }
export interface DossierFile {
  schema: string; synthetic?: boolean; generated?: string; label: string; networks: string[]; methods: string[]; assumption_sets: string[][];
  limitations: string[]; notes: { for: Record<string, string>; against: Record<string, string> };
  trials: { caveat: string; shown: boolean; note: string }; sets: Record<string, number>; reconciliation: Reconciliation | null;
  change_history: { date: string; change: string; version: string }[] | "unknown";
  status_codes: Record<string, string>; network_codes: Record<string, string>; cols: string[]; rows: unknown[][];
}

let dossierPromise: Promise<DossierFile | null> | null = null;
/** The dossier file, loaded once. Resolves to null when the build has no such file; other failures can be retried. */
export function dossierFile(): Promise<DossierFile | null> {
  dossierPromise ??= json<DossierFile>(DOSSIER_FILE).catch((e: unknown) => {
    if (e instanceof NotFound) return null;
    dossierPromise = null;
    throw e;
  });
  return dossierPromise;
}

export const dossierKey = (drug: string, disease: string) => `${drug}|${disease}`;
export function parseDossierKey(v: string | null): [string, string] | null {
  if (!v) return null;
  const i = v.indexOf("|");
  return i > 0 && i < v.length - 1 ? [v.slice(0, i), v.slice(i + 1)] : null;
}

const indexes = new WeakMap<DossierFile, Map<string, DossierRow>>();
/** Rows by "drug|disease". Columns are read by name, so a file with extra columns still works. */
export function dossierIndex(f: DossierFile): Map<string, DossierRow> {
  let m = indexes.get(f);
  if (!m) {
    m = new Map();
    for (const r of f.rows) {
      const row = Object.fromEntries(f.cols.map((c, i) => [c, r[i]])) as unknown as DossierRow;
      m.set(dossierKey(row.drug, row.disease), row);
    }
    indexes.set(f, m);
  }
  return m;
}

const STATUS_WORDS: Record<string, string> = { found: "found", none_found: "none found", unassessed: "not assessed" };
/** Counter-evidence status in words: "found", "none found" or "not assessed". */
export function statusWords(f: DossierFile, code: string): string {
  const s = f.status_codes?.[code] ?? code;
  return STATUS_WORDS[s] ?? s.replace(/_/g, " ");
}
export type NetStatus = "assessed" | "unavailable" | "unknown";
export function netStatus(f: DossierFile, code: string): NetStatus {
  const s = f.network_codes?.[code];
  return s === "assessed" || s === "unavailable" ? s : "unknown";
}
const NETWORK_NAME: Record<string, string> = { string: "STRING", huri: "HuRI", bioplex: "BioPlex", consensus: "Consensus" };
export const networkName = (n: string) => NETWORK_NAME[n] ?? n;
export const setName = (s: string) => s.replace(/_/g, "-");
const WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
const nets = (n: number) => `${n} ${n === 1 ? "network" : "networks"}`;

/**
 * One unambiguous sentence about the networks. The number of supporting networks is read from `netText`
 * ("S of A assessed[, U unavailable]") and never recomputed here, because the file does not carry the support
 * threshold. The denominator is always the networks that could test the hypothesis, never the full list when
 * fewer were testable. If `netText` does not parse, or disagrees with the per-network codes, it is printed as it is.
 */
export function networkSentence(f: DossierFile, row: DossierRow): string {
  const st = row.nets.map((n) => netStatus(f, n[0]));
  const a = st.filter((s) => s === "assessed").length, x = st.filter((s) => s === "unavailable").length, q = st.length - a - x;
  if (st.length > 0 && a === 0 && x === 0) {
    const n = st.length, home = f.reconciliation?.sets[0] ?? "networks";
    const why = row.set && row.set !== home ? ` (this hypothesis is only in the ${setName(row.set)} set)` : "";
    return `Not run on the ${WORDS[n] ?? n} networks${why}.`;
  }
  const m = /^(\d+) of (\d+) assessed(?:, (\d+) unavailable)?$/.exec(row.netText ?? "");
  if (!m || Number(m[2]) !== a || Number(m[1]) > a || (q === 0 && Number(m[3] ?? 0) !== x)) return row.netText || "unknown";
  const could = x ? `${nets(x)} could not test it` : "", notRun = q ? `${nets(q)} ${q === 1 ? "was" : "were"} not run` : "";
  if (a === 0) return `None of the ${nets(st.length)} could test this hypothesis${notRun ? `; ${notRun}` : ""}.`;
  return [`Supported on ${m[1]} of the ${nets(a)} that could test it`, could, notRun].filter(Boolean).join("; ") + ".";
}
