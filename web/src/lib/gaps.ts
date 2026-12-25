// Research gaps (v4/gaps.json.gz, dig/v4/gaps.py) and layer overlap (v4/overlap.json.gz, dig/v4/overlap.py): typed
// loaders and the pure functions behind the two views. Nothing here is a score or a ranking of diseases: every
// aggregate is a count over disease rows, and `rowsFor` returns exactly the rows an aggregate counted, so the page can
// open the records behind any number. A missing value stays missing: no function here fills one in.
import { fusedNeighboursV2, orderingDigest, type EvidenceClass, type LayerV2, type PairInput } from "./comparison";
import { json } from "./data";
import { v4Diseases, type V4Diseases } from "./v4";

// ------------------------------------------------------------------------------------------------------- gaps file
export interface GapLayer {
  key: string; label: string; evidence: string; class: EvidenceClass; absent_means: "absent" | "unknown"; has: string; with_data: number;
}
export interface GapDenominators {
  diseases: number; with_a_mapped_count: number; no_mapped_count: number; not_in_attention_table: number; count_shared_with_another_disease: number;
}
export type GapAttention =
  | { status: "not available"; reason: string }
  | { status: "available"; source: string; papers: number[]; bin: number[]; genes: number[]; shared: string; denominators: GapDenominators; notes: string[] };
export interface GapsFile {
  schema: string; ids_digest: string; synthetic: boolean; generated?: string; diseases: number; layers: GapLayer[]; paper_bins: string[];
  attention: GapAttention; family?: (string | null)[]; not_available: { what: string; reason: string }[]; reading: string;
}
export const v4Gaps = () => json<GapsFile>("v4/gaps.json.gz");

export const OTHER_ORDER = "This file was built on another disease order and is not shown.";
export interface GapsData { g: GapsFile; d: V4Diseases; /** set when the rows of the gaps file cannot be matched to the disease list */ mismatch: string | null }

/** The gaps file with the disease list its rows refer to. The two must describe the same ordering: the digest the
 *  gaps file declares is compared with the one the disease list declares and with the one computed from its ids. */
export async function loadGaps(): Promise<GapsData> {
  const [g, d] = await Promise.all([v4Gaps(), v4Diseases()]);
  const computed = await orderingDigest(d.ids);
  const known = [d.ids_digest, computed].filter((x): x is string => typeof x === "string");
  const lengths = g.layers.every((la) => la.has.length === d.ids.length)
    && (g.attention.status !== "available" || (g.attention.papers.length === d.ids.length && g.attention.bin.length === d.ids.length))
    && (!g.family || g.family.length === d.ids.length);
  const ok = typeof g.ids_digest === "string" && known.length > 0 && known.every((x) => x === g.ids_digest) && lengths && g.diseases === d.ids.length;
  return { g, d, mismatch: ok ? null : OTHER_ORDER };
}

export const UNCATEGORISED = "uncategorised";
export const ALL = "*";
/** Which layers define "coverage": at least one biological layer, all of them, or one named layer. */
export type CoverageRule = string;       // "any" | "all" | a layer key

export interface GapModel {
  n: number; layers: GapLayer[]; bio: GapLayer[]; nBio: Uint8Array; fam: string[]; families: string[];
  /** where the family of each row came from */
  familySource: "gaps file" | "disease list";
  papers: number[] | null; bin: number[] | null; bins: string[];
}
const has = (la: GapLayer, i: number) => la.has.charCodeAt(i) === 49;

export function gapModel(g: GapsFile, d: V4Diseases): GapModel {
  const n = d.ids.length;
  const bio = g.layers.filter((la) => la.class === "biological");
  const nBio = new Uint8Array(n);
  for (const la of bio) for (let i = 0; i < n; i++) if (has(la, i)) nBio[i]++;
  // The file leaves `family` out when the attention table is missing; the disease list carries the same top category.
  const fam = g.family ? g.family.map((f) => f ?? UNCATEGORISED) : d.cat.map((c) => (c >= 0 ? d.cats[c] : UNCATEGORISED));
  const att = g.attention.status === "available" ? g.attention : null;
  return { n, layers: g.layers, bio, nBio, fam, families: [...new Set(fam)].sort(), familySource: g.family ? "gaps file" : "disease list",
    papers: att ? att.papers : null, bin: att ? att.bin : null, bins: att ? g.paper_bins : [] };
}

export const coverageRule = (m: GapModel, v: string | null): CoverageRule => (v === "all" || m.layers.some((la) => la.key === v) ? v! : "any");
export function covered(m: GapModel, rule: CoverageRule, i: number): boolean {
  if (rule === "any") return m.nBio[i] > 0;
  if (rule === "all") return m.bio.length > 0 && m.nBio[i] === m.bio.length;
  const la = m.layers.find((x) => x.key === rule);
  return la ? has(la, i) : false;
}
/** In words: what a disease lacks when it is "without coverage" under the rule. */
export function withoutText(m: GapModel, rule: CoverageRule): string {
  if (rule === "any") return "with no biological layer";
  if (rule === "all") return "without data in every biological layer";
  return `without data in ${m.layers.find((x) => x.key === rule)?.label ?? rule}`;
}

// An aggregate is named by a kind and a family ("*" = all families):
//   n        every disease of the family          nobio    no biological layer has data
//   allbio   every biological layer has data      L:<key>  the layer <key> has data
//   nopap    no mapped paper count                counted  a mapped paper count (what the median is taken over)
//   bin:<k>  paper bin k (matrix cell)            binx:<k> paper bin k, without coverage under the rule
//   tot      the family (matrix total column)     totx     the family, without coverage under the rule
// The paper-bin filter applies to the first six; a matrix cell names its own bin and ignores the filter.
export interface Selection { kind: string; family: string }
export const selKey = (s: Selection) => `${s.kind}|${s.family}`;
export function parseSel(v: string | null): Selection | null {
  if (!v) return null;
  const p = v.indexOf("|");
  return p > 0 && p < v.length - 1 ? { kind: v.slice(0, p), family: v.slice(p + 1) } : null;
}
const MATRIX = /^(bin|binx|tot|totx)(:|$)/;
export const isMatrixKind = (kind: string) => MATRIX.test(kind);

function test(m: GapModel, rule: CoverageRule, kind: string): ((i: number) => boolean) | null {
  if (kind === "n" || kind === "tot") return () => true;
  if (kind === "totx") return (i) => !covered(m, rule, i);
  if (kind === "nobio") return (i) => m.nBio[i] === 0;
  if (kind === "allbio") return (i) => m.bio.length > 0 && m.nBio[i] === m.bio.length;
  if (kind.startsWith("L:")) { const la = m.layers.find((x) => x.key === kind.slice(2)); return la ? (i) => has(la, i) : null; }
  const papers = m.papers, bin = m.bin;
  if (!papers || !bin) return null;                                   // attention kinds need the attention table
  if (kind === "nopap") return (i) => papers[i] === 0;
  if (kind === "counted") return (i) => papers[i] > 0;
  const k = Number(kind.split(":")[1]);
  if (!Number.isInteger(k) || k < 0 || k >= m.bins.length) return null;
  if (kind.startsWith("bin:")) return (i) => bin[i] === k;
  if (kind.startsWith("binx:")) return (i) => bin[i] === k && !covered(m, rule, i);
  return null;
}

/** The disease rows behind an aggregate, in file order; null when the aggregate does not exist in this build. */
export function rowsFor(m: GapModel, s: Selection, rule: CoverageRule, binFilter: number | null): number[] | null {
  const t = test(m, rule, s.kind);
  if (!t || (s.family !== ALL && !m.families.includes(s.family))) return null;
  const useBin = binFilter !== null && m.bin !== null && !isMatrixKind(s.kind);
  const out: number[] = [];
  for (let i = 0; i < m.n; i++) {
    if (s.family !== ALL && m.fam[i] !== s.family) continue;
    if (useBin && m.bin![i] !== binFilter) continue;
    if (t(i)) out.push(i);
  }
  return out;
}
export const countFor = (m: GapModel, s: Selection, rule: CoverageRule, binFilter: number | null) => rowsFor(m, s, rule, binFilter)?.length ?? null;

/** Median paper count among the given rows that have a mapped count; null when none has one. */
export function medianPapers(m: GapModel, rows: number[]): number | null {
  if (!m.papers) return null;
  const v = rows.map((i) => m.papers![i]).filter((p) => p > 0).sort((a, b) => a - b);
  if (!v.length) return null;
  const h = v.length >> 1;
  return v.length % 2 ? v[h] : (v[h - 1] + v[h]) / 2;
}

/** What a selection is, in words (the title of the list it opens). */
export function describeSel(m: GapModel, s: Selection, rule: CoverageRule, binFilter: number | null): string {
  const fam = s.family === ALL ? "all families" : s.family.replace(/_/g, " ");
  const k = Number(s.kind.split(":")[1]);
  const what = s.kind === "n" || s.kind === "tot" ? "every disease"
    : s.kind === "totx" ? withoutText(m, rule)
    : s.kind === "nobio" ? "with no biological layer"
    : s.kind === "allbio" ? "with data in every biological layer"
    : s.kind.startsWith("L:") ? `with data in ${m.layers.find((x) => x.key === s.kind.slice(2))?.label ?? s.kind.slice(2)}`
    : s.kind === "nopap" ? "with no mapped paper count"
    : s.kind === "counted" ? "with a mapped paper count"
    : s.kind.startsWith("binx:") ? `${binText(m, k)}, ${withoutText(m, rule)}`
    : binText(m, k);
  const f = binFilter !== null && m.bin !== null && !isMatrixKind(s.kind) ? `; only diseases with ${binText(m, binFilter)}` : "";
  return `${fam}: ${what}${f}`;
}
export const binText = (m: GapModel, k: number) => (k === 0 ? "no mapped paper count" : `${m.bins[k] ?? "?"} papers`);

// ---------------------------------------------------------------------------------------------------- overlap file
export interface OverlapLayer { key: string; label: string; class: EvidenceClass; with_data: number; k: number }
export interface NeighbourOverlap {
  a: string; b: string; diseases_in_both: number; diseases_compared: number; no_matched_neighbour: number;
  mean_jaccard: number | null; median_jaccard: number | null;
}
export interface LooRow {
  removed: string; diseases: number; mean_top_overlap: number | null; share_top1_changed: number | null; median_rank_move: number | null;
  top_entries_no_longer_ranked: number; top_entries_followed: number;
}
export type LeaveOneOut =
  | { status: "not available"; reason: string }
  | { status: "computed"; method: string; weights: string; k: number; seed: number; eligible_diseases: number; sampled: number;
      layers: string[]; population: string; rows: LooRow[] };
export type ThresholdBlock =
  | { layer: string; status: "not available"; reason: string }
  | { layer: string; status: "computed"; measure: string; source_cutoff: number | null; rows: { threshold: number; pairs: number; diseases: number }[] };
export interface OverlapFile {
  schema: string; synthetic: boolean; generated?: string; diseases: number; layers: OverlapLayer[];
  co_coverage: { keys: string[]; counts: number[][] }; neighbour_overlap: NeighbourOverlap[]; leave_one_out: LeaveOneOut;
  threshold: ThresholdBlock[]; shared_input: { layers: [string, string]; why: string }[]; reading: string;
}
export const v4Overlap = () => json<OverlapFile>("v4/overlap.json.gz");

export const sharedWhy = (o: OverlapFile, a: string, b: string) =>
  o.shared_input.find((s) => (s.layers[0] === a && s.layers[1] === b) || (s.layers[0] === b && s.layers[1] === a))?.why ?? null;
/** Neighbour-overlap rows by mean Jaccard, highest first; rows without a value last. */
export const byMeanJaccard = (rows: NeighbourOverlap[]) =>
  [...rows].sort((x, y) => ((y.mean_jaccard ?? -1) - (x.mean_jaccard ?? -1)) || x.a.localeCompare(y.a) || x.b.localeCompare(y.b));

// ---------------------------------------------------------------------------- one disease, one layer removed at a time
export interface Moved { row: number; before: number; after: number | null }       // ranks are 1-based; null = not ranked
export interface Removal {
  key: string; label: string;
  /** "no_data": the disease has no data in this layer, so removing it changes nothing and nothing is computed */
  status: "computed" | "no_data";
  top: Moved[]; stay: number; rankedAfter: number;
}
export interface OneDisease { layersWithData: string[]; base: number[]; top: number; removals: Removal[] }

/** Ranks the neighbours of row `i` with all `layers` (equal weights, dig-comparison/2) and with each one removed. */
export function leaveOneOutFor(layers: LayerV2[], inp: PairInput, i: number, k = 10): OneDisease {
  const ones = (ls: LayerV2[]) => Object.fromEntries(ls.map((la) => [la.key, 1]));
  const rank = (ls: LayerV2[]) => (ls.length ? fusedNeighboursV2(ls, inp, i, ones(ls), Infinity).map((r) => r.row) : []);
  const base = rank(layers), top = base.slice(0, k);
  const removals: Removal[] = layers.map((la) => {
    if (la.has.charCodeAt(i) !== 49) return { key: la.key, label: la.label, status: "no_data", top: [], stay: 0, rankedAfter: base.length };
    const alt = rank(layers.filter((x) => x.key !== la.key));
    const pos = new Map(alt.map((j, r) => [j, r + 1]));
    const moved = top.map((j, r) => ({ row: j, before: r + 1, after: pos.get(j) ?? null }));
    return { key: la.key, label: la.label, status: "computed", top: moved, rankedAfter: alt.length,
      stay: moved.filter((x) => x.after !== null && x.after <= k).length };
  });
  return { layersWithData: layers.filter((la) => la.has.charCodeAt(i) === 49).map((la) => la.key), base, top: top.length, removals };
}
