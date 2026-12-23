// One disease pair under an explicit, versioned method: the browser side of dig/multiplex/comparison.py and of the
// pair contract in dig/multiplex/layers.py. tests/fixtures/comparison_cases.json is run against both.
//
//   dig-fusion/1       the first published rule (lib/multiplex.ts): a pair outside both top-k lists counts as 0.
//   dig-comparison/2   a layer enters the weighted mean only when its measurement carries a score: "exact" (stored,
//                      recomputed from shipped sets, read from the full pair table, or a measured zero) and
//                      "below_cutoff" (computed, under the source's threshold: it ranks below every retained pair).
//                      Everything else is excluded and listed with its reason.
//       S = Σ w·s / Σ w over included layers          coverage = Σ w included / Σ w requested (w > 0)
//
// This module is pure (no fetch, no DOM), so the unit spec can import it directly.
import { pair as legacyPair, fuse as legacyFuse, type LayerData } from "./multiplex";

export const METHOD = "dig-comparison/2";
export const LEGACY_METHOD = "dig-fusion/1";
export const EXPORT_SCHEMA = "dig-comparison-export/1";
export const HIGH = 0.5;
export const NO_BIOLOGY = "No biological comparison available for these layers.";
export const RESEARCH_ONLY = "Research use only. A similarity between two diseases is an observation about data, not evidence that " +
  "a treatment for one works for the other, and not a diagnosis or a clinical recommendation.";
export const SCALE_NOTE = "A percentile is a rank among the pairs this layer retained. It is not a probability, and not a " +
  "percentile among all possible pairs.";
const UNITS: Record<string, string> = { cosine: "cosine similarity (0 to 1)", Jaccard: "Jaccard index (0 to 1)" };

export type Measurement = "exact" | "below_cutoff" | "not_computed" | "absent_input" | "unknown" | "unmapped" | "incompatible_version";
export type Coverage = "present" | "absent" | "unknown";
export type EvidenceClass = "text" | "ontology" | "biological";
export const ELIGIBLE: Measurement[] = ["exact", "below_cutoff"];

/** A layer file. The fields after `provenance` exist from schema dig-layer/2 on; a file without them is a legacy artifact. */
export interface LayerV2 extends LayerData {
  schema?: string; ids_digest?: string; class?: EvidenceClass; absent_means?: "absent" | "unknown";
  outside_table?: "zero" | "below_cutoff" | "unknown"; cutoff?: number | null; pairs?: string | null;
}
/** v4/pairs/<key>.json.gz: the full pair table (upper triangle, CSR) or the item sets of a set layer. */
export interface PairsFile {
  schema: string; ids_digest: string; key: string; synthetic?: boolean; kind: "table" | "sets";
  outside_table?: "zero" | "below_cutoff" | "unknown"; cutoff?: number | null; min_shared?: number;
  indptr: number[]; nbr?: number[]; w?: number[]; items?: number[];
}
export interface Measured {
  coverage_a: Coverage; coverage_b: Coverage; measurement: Measurement; raw: number | null; score: number | null;
  retained: boolean; bound: number | null; reason: string | null;
}
export interface FusedV2 {
  method: string; score: number | null; coverage: number | null; included_weight: number; requested_weight: number;
  layers_included: number; layers_requested: number; contributions: Record<string, number | null>;
  exclusions: { layer: string; measurement: Measurement; reason: string | null; weight: number }[];
  by_class: Record<EvidenceClass, { requested: number; included: number; score: number | null }>;
}

export const evidenceClass = (evidence: string): EvidenceClass =>
  evidence === "semantic_similarity" ? "text" : evidence === "ontology" ? "ontology" : "biological";
export const classOf = (la: LayerV2): EvidenceClass => la.class ?? evidenceClass(la.evidence);
export const isLegacyLayer = (la: LayerV2) => la.schema === undefined || la.ids_digest === undefined;

export function checkWeights(weights: Record<string, unknown>): void {
  for (const [k, w] of Object.entries(weights)) {
    if (typeof w !== "number" || !Number.isFinite(w) || w < 0) throw new Error(`weight of ${k} must be a finite number >= 0, got ${String(w)}`);
  }
}

export function fuseMeasured(parts: Record<string, Pick<Measured, "measurement" | "score"> & { reason?: string | null }>,
  weights: Record<string, number>, classes: Record<string, EvidenceClass> = {}): FusedV2 {
  checkWeights(weights);
  const keys = Object.keys(parts);
  const w: Record<string, number> = {};
  for (const k of keys) w[k] = weights[k] ?? 1;
  const requested = keys.reduce((s, k) => s + (w[k] > 0 ? w[k] : 0), 0);
  const inc = keys.filter((k) => w[k] > 0 && ELIGIBLE.includes(parts[k].measurement) && parts[k].score !== null);
  const den = inc.reduce((s, k) => s + w[k], 0);
  const num = inc.reduce((s, k) => s + w[k] * parts[k].score!, 0);
  const by_class = {} as FusedV2["by_class"];
  for (const c of ["text", "ontology", "biological"] as EvidenceClass[]) {
    const ks = keys.filter((k) => classes[k] === c && w[k] > 0), got = ks.filter((k) => inc.includes(k));
    const d = got.reduce((s, k) => s + w[k], 0);
    by_class[c] = { requested: ks.length, included: got.length, score: d > 0 ? got.reduce((s, k) => s + w[k] * parts[k].score!, 0) / d : null };
  }
  const contributions: Record<string, number | null> = {};
  for (const k of keys) contributions[k] = inc.includes(k) ? (w[k] * parts[k].score!) / den : null;
  return {
    method: METHOD, score: den > 0 ? num / den : null, coverage: requested > 0 ? den / requested : null,
    included_weight: den, requested_weight: requested, layers_included: inc.length, layers_requested: keys.filter((k) => w[k] > 0).length,
    contributions,
    exclusions: keys.filter((k) => w[k] > 0 && !inc.includes(k)).map((k) => ({ layer: k, measurement: parts[k].measurement, reason: parts[k].reason ?? null, weight: w[k] })),
    by_class,
  };
}

export interface Statements { biological: string; disagreement: string | null; research_only: string }
/** What may be said in words about the pair. The app and the export print these and nothing else about biology. */
export function statements(f: FusedV2): Statements {
  const bio = f.by_class.biological, text = f.by_class.text;
  const biological = bio.included === 0 ? NO_BIOLOGY
    : bio.included < bio.requested ? `${bio.included} of ${bio.requested} biological layers were measured for this pair; the others are listed under exclusions.`
    : `All ${bio.requested} requested biological layers were measured for this pair.`;
  let disagreement: string | null = null;
  const complete = bio.requested > 0 && bio.included === bio.requested && text.included > 0;
  if (complete && text.score !== null && bio.score !== null) {
    if (text.score >= HIGH && bio.score < HIGH) disagreement = "The descriptions read alike, and the measured biological layers show little overlap.";
    else if (bio.score >= HIGH && text.score < HIGH) disagreement = "The measured biological layers overlap, and the descriptions do not read alike.";
  }
  return { biological, disagreement, research_only: RESEARCH_ONLY };
}

// ---------------------------------------------------------------------------------------------- one layer, one pair
const hasData = (la: LayerData, i: number) => la.has.charCodeAt(i) === 49;

export function coverage(la: LayerV2, i: number): Coverage {
  if (hasData(la, i)) return "present";
  const means = la.absent_means ?? (classOf(la) === "biological" ? "unknown" : "absent");      // legacy projection: not known
  return means;
}

function slot(la: LayerData, i: number, j: number): number {
  const o = i * la.k;
  for (let c = 0; c < la.k; c++) if (la.nbr[o + c] === j) return o + c;
  return -1;
}

const sortedCache = new WeakMap<LayerData, Float64Array>();
/** Raw values of every stored neighbour entry, ascending: the reference Layer.normalise uses in Python (a mutual
 *  pair is stored on both rows and counts twice there, so it does here). */
function storedRaw(la: LayerData): Float64Array {
  let s = sortedCache.get(la);
  if (s) return s;
  const vals: number[] = [];
  for (let n = 0; n < la.nbr.length; n++) if (la.nbr[n] >= 0) vals.push(la.raw[n]);
  s = Float64Array.from(vals).sort();
  sortedCache.set(la, s);
  return s;
}
/** Percentile of a raw value among the layer's stored pairs (the share of them at or below it). */
export function normalise(la: LayerData, raw: number): number {
  const s = storedRaw(la);
  if (!s.length) return 0;
  let lo = 0, hi = s.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (s[m] <= raw) lo = m + 1; else hi = m; }
  return lo / s.length;
}

/** Upper bound on the raw value of a pair in neither top-k list: the weaker of the two diseases' k-th neighbours.
 *  Null unless both lists are full (a short list was not truncated, so it bounds nothing). */
export function bound(la: LayerData, i: number, j: number): number | null {
  const e = (r: number) => r * la.k + la.k - 1;
  if (la.k === 0 || la.nbr[e(i)] < 0 || la.nbr[e(j)] < 0) return null;
  return Math.min(la.raw[e(i)], la.raw[e(j)]);
}

function tableValue(pf: PairsFile, i: number, j: number): number | null {
  const a = Math.min(i, j), b = Math.max(i, j);
  let lo = pf.indptr[a], hi = pf.indptr[a + 1] - 1;
  while (lo <= hi) { const m = (lo + hi) >> 1, v = pf.nbr![m]; if (v === b) return pf.w![m]; if (v < b) lo = m + 1; else hi = m - 1; }
  return null;
}
function jaccard(pf: PairsFile, i: number, j: number): number {
  let p = pf.indptr[i], q = pf.indptr[j], shared = 0;
  const pe = pf.indptr[i + 1], qe = pf.indptr[j + 1], it = pf.items!;
  const total = pe - p + qe - q;
  while (p < pe && q < qe) { if (it[p] === it[q]) { shared++; p++; q++; } else if (it[p] < it[q]) p++; else q++; }
  return shared >= (pf.min_shared ?? 1) && total - shared > 0 ? shared / (total - shared) : 0;
}

/**
 * The pair under the full data contract. `digest` is the ordering digest of the disease list in use (null when it
 * could not be computed). `pf` is the layer's pair file when it has been loaded and belongs to the same ordering.
 */
export function measure(la: LayerV2, pf: PairsFile | null, i: number, j: number, digest: string | null): Measured {
  const out: Measured = { coverage_a: "unknown", coverage_b: "unknown", measurement: "exact", raw: null, score: null, retained: false, bound: null, reason: null };
  if (i < 0 || j < 0) return { ...out, measurement: "unmapped", reason: "the identifier is not a disease in this build" };
  if (la.ids_digest !== undefined && digest !== null && la.ids_digest !== digest)
    return { ...out, measurement: "incompatible_version", reason: "this layer file was built on a different disease list than the one loaded; its rows cannot be matched" };
  const ca = coverage(la, i), cb = coverage(la, j);
  out.coverage_a = ca; out.coverage_b = cb;
  if (ca !== "present" || cb !== "present") {
    return ca === "absent" || cb === "absent"
      ? { ...out, measurement: "absent_input", reason: "no input in this layer for at least one of the two diseases" }
      : { ...out, measurement: "unknown", reason: "the source table does not say whether the disease had no input or nothing above its threshold" };
  }
  if (i === j) return { ...out, measurement: "not_computed", reason: "a disease is not compared with itself" };
  const a = slot(la, i, j), b = slot(la, j, i);
  if (a >= 0 || b >= 0) {
    const s = Math.max(a >= 0 ? la.norm[a] : -Infinity, b >= 0 ? la.norm[b] : -Infinity);
    return { ...out, raw: Math.max(a >= 0 ? la.raw[a] : -Infinity, b >= 0 ? la.raw[b] : -Infinity), score: s, retained: true };
  }
  const usable = pf !== null && (digest === null || pf.ids_digest === digest) && pf.key === la.key;
  if (usable && pf.kind === "sets") {
    const raw = jaccard(pf, i, j);
    return { ...out, raw, score: normalise(la, raw), reason: "outside both top-k lists; recomputed exactly" };
  }
  if (usable && pf.kind === "table") {
    const raw = tableValue(pf, i, j);
    if (raw !== null) return { ...out, raw, score: normalise(la, raw), reason: "outside both top-k lists; read from the layer's full pair table" };
    const outside = pf.outside_table ?? la.outside_table;
    if (outside === "zero") return { ...out, raw: 0, score: 0, reason: "measured zero: both diseases are in the complete table and share nothing" };
    if (outside === "below_cutoff") {
      const cut = pf.cutoff ?? la.cutoff ?? null;
      return { ...out, measurement: "below_cutoff", score: 0, bound: cut,
        reason: `computed and below the source's threshold (${cut}); the raw value was not kept, and it ranks below every retained pair` };
    }
  }
  return { ...out, measurement: "not_computed", bound: bound(la, i, j),
    reason: pf !== null && !usable ? "the pair file belongs to another disease list, so the value outside the top-k lists is not known"
      : "in neither disease's top-k list and not recomputable here: the value is not known" };
}

// ------------------------------------------------------------------------------------------------ the whole pair
export interface LayerRow extends Measured {
  key: string; label: string; evidence: string; class: EvidenceClass; measure: string | null; units: string | null; direction: string;
  normalisation: { kind: string; population: string; pairs: number | null }; top_k: number; cutoff: number | null;
  outside_table: string; absent_means: string; exact_recomputation: boolean; full_pair_table: boolean; ordering_verified: boolean;
  version: Record<string, unknown>; provenance: Record<string, unknown>; weight: number; included: boolean; contribution: number | null;
}
export interface Comparison {
  schema: string; method: string; a: { id: string; name: string | null }; b: { id: string; name: string | null }; weights_are: string;
  layers: LayerRow[]; result: FusedV2; statements: Statements;
  sensitivity: { legacy_method: string; legacy_score: number | null; legacy_coverage: number; score: number | null; difference: number | null; note: string };
  scale_note: string;
}
export interface PairInput { ids: string[]; names: string[]; digest: string | null; pairsOf: (key: string) => PairsFile | null; pairCounts?: Record<string, number> }

export function describe(la: LayerV2, pf: PairsFile | null, digest: string | null, pairs: number | null) {
  const p = (la.provenance ?? {}) as Record<string, unknown>;
  const m = typeof p.measure === "string" ? p.measure : null;
  const ok = pf !== null && (digest === null || pf.ids_digest === digest);
  const version: Record<string, unknown> = {};
  for (const k of ["model_id", "revision", "template", "collection", "source"]) if (k in p) version[k] = p[k];
  return {
    key: la.key, label: la.label, evidence: la.evidence, class: classOf(la), measure: m,
    units: typeof p.weight === "string" ? p.weight : m ? UNITS[m] ?? m : null, direction: "higher means more similar",
    normalisation: { kind: "percentile", population: "the pairs this layer retained (top-k lists)", pairs },
    top_k: la.k, cutoff: la.cutoff ?? null, outside_table: la.outside_table ?? "unknown",
    absent_means: la.absent_means ?? (classOf(la) === "biological" ? "unknown" : "absent"),
    exact_recomputation: ok && pf.kind === "sets", full_pair_table: ok && pf.kind === "table",
    ordering_verified: la.ids_digest !== undefined && digest !== null && la.ids_digest === digest, version, provenance: p,
  };
}

export function measureAll(layers: LayerV2[], inp: PairInput, i: number, j: number): Record<string, Measured> {
  const parts: Record<string, Measured> = {};
  for (const la of layers) parts[la.key] = measure(la, inp.pairsOf(la.key), i, j, inp.digest);
  return parts;
}
const classesOf = (layers: LayerV2[]) => Object.fromEntries(layers.map((la) => [la.key, classOf(la)])) as Record<string, EvidenceClass>;

/** The exportable comparison of the diseases at rows i and j over `layers` (the requested ones). */
export function comparePairV2(layers: LayerV2[], inp: PairInput, i: number, j: number, weights: Record<string, number>): Comparison {
  checkWeights(weights);
  const parts = measureAll(layers, inp, i, j);
  const result = fuseMeasured(parts, weights, classesOf(layers));
  const legacyParts = Object.fromEntries(layers.map((la) => [la.key, legacyPair(la, i, j)]));
  const legacy = legacyFuse(legacyParts, Object.fromEntries(layers.map((la) => [la.key, weights[la.key] ?? 1])));
  const rows: LayerRow[] = layers.map((la) => ({
    ...describe(la, inp.pairsOf(la.key), inp.digest, inp.pairCounts?.[la.key] ?? null), ...parts[la.key],
    weight: weights[la.key] ?? 1, included: result.contributions[la.key] !== null, contribution: result.contributions[la.key],
  }));
  return {
    schema: EXPORT_SCHEMA, method: METHOD,
    a: { id: inp.ids[i], name: inp.names[i] ?? null }, b: { id: inp.ids[j], name: inp.names[j] ?? null },
    weights_are: layers.some((la) => (weights[la.key] ?? 1) !== 1) ? "exploratory (chosen by hand, not validated)" : "equal",
    layers: rows, result, statements: statements(result),
    sensitivity: {
      legacy_method: LEGACY_METHOD, legacy_score: legacy.score, legacy_coverage: legacy.coverage, score: result.score,
      difference: result.score === null || legacy.score === null ? null : result.score - legacy.score,
      note: "dig-fusion/1 counts a pair outside both top-k lists as 0 even where its value was never retained; dig-comparison/2 leaves such a layer out and says so.",
    },
    scale_note: SCALE_NOTE,
  };
}

export interface NeighbourV2 extends FusedV2 { row: number; parts: Record<string, Measured> }
/** Candidates: the union of i's stored neighbours in the weighted layers, scored under dig-comparison/2. */
export function fusedNeighboursV2(layers: LayerV2[], inp: PairInput, i: number, weights: Record<string, number>, limit = 50): NeighbourV2[] {
  const cand = new Set<number>(), cls = classesOf(layers);
  for (const la of layers) {
    if ((weights[la.key] ?? 1) <= 0 || !hasData(la, i)) continue;
    for (let c = 0; c < la.k; c++) { const j = la.nbr[i * la.k + c]; if (j >= 0) cand.add(j); }
  }
  const rows: NeighbourV2[] = [];
  for (const j of cand) {
    const parts = measureAll(layers, inp, i, j);
    const f = fuseMeasured(parts, weights, cls);
    if (f.score !== null) rows.push({ row: j, parts, ...f });
  }
  return rows.sort((a, b) => (b.score! - a.score!) || ((b.coverage ?? 0) - (a.coverage ?? 0)) || (a.row - b.row)).slice(0, limit);
}

/** First-screen summary of a comparison: what carries the score and what limits it most. */
export function headline(c: Comparison): { strongest: LayerRow | null; limitation: string } {
  const inc = c.layers.filter((r) => r.included && (r.score ?? 0) > 0).sort((x, y) => (y.contribution! - x.contribution!) || x.key.localeCompare(y.key));
  const ex = [...c.result.exclusions].sort((x, y) => y.weight - x.weight);
  const label = (k: string) => c.layers.find((r) => r.key === k)?.label ?? k;
  let limitation: string;
  if (c.result.layers_requested === 0) limitation = "No layer is switched on.";
  else if (c.result.by_class.biological.included === 0) limitation = NO_BIOLOGY;
  else if (ex.length) limitation = `${ex.length} of ${c.result.layers_requested} requested layers could not be used (${ex.map((e) => label(e.layer)).join(", ")}).`;
  else if (c.layers.some((r) => r.included && !r.ordering_verified)) limitation = "The files of this build carry no ordering digest, so row order was not verified.";
  else limitation = "Every requested layer was measured. The layers are still a sample of what is known about each disease.";
  return { strongest: inc[0] ?? null, limitation };
}

export const MEASUREMENT_TEXT: Record<Measurement, string> = {
  exact: "measured", below_cutoff: "below the source cut-off (counted as 0)", not_computed: "not computed", absent_input: "no input",
  unknown: "coverage unknown", unmapped: "not in this build", incompatible_version: "incompatible file",
};
export function statusText(m: Measured): string {
  if (m.measurement !== "exact") return MEASUREMENT_TEXT[m.measurement];
  if (m.retained) return "measured (in a top-k list)";
  return m.raw === 0 ? "measured zero" : "measured (outside the top-k lists)";
}

/** SHA-256 of the ids joined by newlines, hex: the same digest as dig/digest.py. Null where Web Crypto is unavailable. */
export async function orderingDigest(ids: string[]): Promise<string | null> {
  try {
    const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(ids.join("\n")));
    return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
  } catch { return null; }
}
