// Typed loaders for the v4 files written by dig/web_v4.py (static mode: nothing here runs a model), the optional
// backend search call, and the browser-only research workspace.
import { useSyncExternalStore } from "react";
import { json } from "./data";
import { NotFound } from "./data";
import { orderingDigest, type LayerV2, type PairsFile } from "./comparison";

export interface V4Model {
  key: string; modelId: string; revision: string; license: string; gated: boolean; modalities: string[]; dim: number;
  truncateDims: number[]; maxTokens: number | null; cutoff: string | null; outputsShippable: string; status: string;
  collections: string[]; notes: string;
}
export interface V4Collection {
  name: string; entityType: string; template: string; model: string; dim: number; task: string; rows: number; generated: string;
  source: string; sourceVersion: string; license: string; circularFor: string[]; shippable: boolean;
}
export interface V4LayerEntry {
  key: string; label: string; evidence: string; k: number; withData: number; pairs: number; measure: string | null;
  source: string | null; weight: string | null; model: string | null; revision: string | null; template: string | null;
  availability: string | null; file: string; class?: string; pairsFile?: string | null;
}
export interface V4Registry {
  schema?: string; ids_digest?: string; comparison?: { method: string; legacy_method: string; scale_note: string };
  generated: string; synthetic: boolean; diseases: number; source: string; models: V4Model[]; collections: V4Collection[];
  layers: V4LayerEntry[]; pendingLayers: { key: string; status: string; reason: string }[];
  atlases: { model: string; file: string; points: number }[]; concordance: boolean; benchmark: boolean;
  coverage: { network_layers: number; diseases_by_number_of_network_layers_with_data: Record<string, number> } | null;
  participation: { layers: string[]; diseases_with_a_neighbour: number; mean: number | null; share_in_one_layer_only: number | null } | null;
  fusion: string;
}
export interface V4Diseases { ids_digest?: string; ids: string[]; names: string[]; cats: string[]; cat: number[]; rare: string }
export interface V4Atlas { model: string; points: number; synthetic?: boolean; method?: unknown; rows: number[]; x: number[]; y: number[] }
/** "U" (unresolved): one of the two values is not known, so the pair is not placed in a quadrant. */
export type Quadrant = "A" | "B" | "C" | "D" | "U";
export type ConcPair = [number, number, number | null, number | null, string, Quadrant, number];
export interface V4ConcLayer {
  summary: { pairs: number; diseases_with_both: number; by_quadrant: Record<Quadrant, number>; by_origin: Record<string, number>;
    background_spearman: number | null; approximate_pairs: number; unresolved_pairs?: number } | null;
  sampled: number; total: number; cols: string[]; pairs: ConcPair[];
}
export interface V4Concordance {
  semantic: string; thresholds: { semantic: number; network: number; scale?: string }; layers: Record<string, V4ConcLayer>;
  reading: Record<Quadrant, string>; synthetic?: boolean;
}
export interface CI { mean: number | null; lo: number | null; hi: number | null; n: number }
export interface V4Benchmark {
  synthetic?: boolean; generated: string; status_labels: string[]; parameters?: Record<string, unknown>;
  dataset?: Record<string, unknown>;
  models: Record<string, { model_id: string; status: string; reason?: string; license?: string; knowledge_cutoff?: string | null;
    gated?: boolean; revision?: string; collection?: string; dim?: number; rows?: number }>;
  tasks: Record<string, { description: string; caveat: string; status: string; queries?: number; metrics: Record<string, Record<string, CI>> }>;
  paired: { metric: string; a: string; b: string; mean: number | null; lo: number | null; hi: number | null; n: number; verdict: string }[];
  experiments: { name: string; status: string; reason?: string; models?: string[]; diseases?: number }[];
  rare?: Record<string, Record<string, CI>>;
  ablation?: { status: string; diseases?: number; missing?: string[]; rows?: Record<string, Record<string, CI>>; note?: string };
  reproduction?: { status: string; reason?: string; metric?: string; map_diseases?: number; differences?: string;
    rows?: Record<string, { reported: number; now: CI; diseases: number }> };
  hubness?: Record<string, Record<string, number>>;
  pair_auroc?: Record<string, Record<string, number | null>>;
  cluster?: Record<string, Record<string, number | null>>;
  index?: { status: string; collection?: string; rows?: number; dim?: number; vectors_megabytes?: number;
    exact?: Record<string, unknown>; faiss_hnsw?: Record<string, unknown>; machine?: Record<string, unknown> };
  resources?: { builds: Record<string, unknown>[]; note?: string; measured_on?: Record<string, unknown> };
  leakage?: { time_split?: string; tasks?: Record<string, string>; models?: Record<string, { knowledge_cutoff: string; treated_as: string }>;
    templates?: Record<string, string[]>; [k: string]: unknown };
}

export const v4Registry = () => json<V4Registry>("v4/registry.json.gz");
export const v4Diseases = () => json<V4Diseases>("v4/diseases.json.gz");
export const v4Atlas = (model: string) => json<V4Atlas>(`v4/atlas_${model}.json.gz`);
export const v4Layer = (key: string) => json<LayerV2>(`v4/layers/${key}.json.gz`);
/** The layer's pair file, or null when this build has none for it (a text layer, or a build from before pair files). */
export const v4Pairs = (path: string) => json<PairsFile>(path).catch((e) => { if (e instanceof NotFound) return null; throw e; });

/** Everything one comparison needs: the disease list with its computed ordering digest, the requested layers, and
 *  their pair files (loaded only here, when a pair or a ranking is opened). */
export interface CompareData {
  d: V4Diseases; digest: string | null; layers: LayerV2[]; pairs: Record<string, PairsFile | null>;
  /** the disease list itself does not match the digest it declares, or the registry's */
  stale: string | null;
}
const digests = new WeakMap<V4Diseases, Promise<string | null>>();
export function digestOf(d: V4Diseases): Promise<string | null> {
  if (!digests.has(d)) digests.set(d, orderingDigest(d.ids));
  return digests.get(d)!;
}
export async function v4CompareData(reg: V4Registry, keys: string[]): Promise<CompareData> {
  const [d, layers] = await Promise.all([v4Diseases(), Promise.all(keys.map(v4Layer))]);
  const digest = await digestOf(d);
  const files = await Promise.all(layers.map((la) => {
    const path = la.pairs ?? reg.layers.find((l) => l.key === la.key)?.pairsFile ?? null;
    return path ? v4Pairs(path) : Promise.resolve(null);
  }));
  const declared = [d.ids_digest, reg.ids_digest].filter((x): x is string => typeof x === "string");
  const stale = digest !== null && declared.some((x) => x !== digest)
    ? "The disease list and the registry of this build do not describe the same ordering. Reload the page; if this stays, the build is inconsistent." : null;
  return { d, digest, layers, pairs: Object.fromEntries(layers.map((la, i) => [la.key, files[i]])), stale };
}
export const v4Concordance = () => json<V4Concordance>("v4/concordance.json.gz");
export const v4Benchmark = () => json<V4Benchmark>("v4/benchmark.json.gz");

export const isSemantic = (key: string) => key.startsWith("semantic_");
export const EVIDENCE_TEXT: Record<string, string> = {
  semantic_similarity: "text similarity, not evidence", ontology: "ontology (MONDO ancestry)",
  mixed: "mixed (curated and text-mined)", curated: "curated", statistical: "statistical", text_mined: "text-mined", predicted: "predicted",
};

/** Case-insensitive match of every query token against the disease name; exact and prefix matches first. */
export function matchDiseases(d: V4Diseases, q: string, limit = 20): number[] {
  const s = q.trim().toLowerCase();
  if (!s) return [];
  const idRow = d.ids.findIndex((x) => x.toLowerCase() === s);
  const toks = s.split(/\s+/);
  const hits: [number, number][] = [];
  for (let i = 0; i < d.names.length; i++) {
    const n = d.names[i].toLowerCase();
    if (!toks.every((t) => n.includes(t))) continue;
    hits.push([i, n === s ? 0 : n.startsWith(s) ? 1 : n.includes(s) ? 2 : 3]);
  }
  hits.sort((a, b) => (a[1] - b[1]) || (d.names[a[0]].length - d.names[b[0]].length) || (a[0] - b[0]));
  const rows = hits.slice(0, limit).map((h) => h[0]);
  return idRow >= 0 ? [idRow, ...rows.filter((r) => r !== idRow)].slice(0, limit) : rows;
}

// ------------------------------------------------------------------ optional backend (deployment mode 2 and 3)
// Only the deployer's own API, only after the reader submits a query. Unset = static mode.
export const API_BASE = ((import.meta.env.VITE_API_BASE as string | undefined)?.trim() ?? "").replace(/\/+$/, "");
export interface ApiResult {
  id: string; name: string | null; type: string | null; score: number; methods: Record<string, number>; why: string; basis: string;
  cosine: number | null; relations: { with: string; predicate: string; evidence_type: string; sources?: string[] }[];
}
export interface ApiSearch {
  query: string; results: ApiResult[]; methods_used: string[]; notes: Record<string, string>;
  model: Record<string, unknown> | null; fusion: string;
}
export async function apiSearch(q: string, limit = 20): Promise<ApiSearch> {
  const r = await fetch(`${API_BASE}/api/v4/search?q=${encodeURIComponent(q)}&limit=${limit}`);
  if (!r.ok) throw new Error(`search backend: HTTP ${r.status}`);
  return (await r.json()) as ApiSearch;
}

// ------------------------------------------------------------------ research workspace (this browser only)
export interface WorkItem { id: string; kind: "disease" | "pair" | "search" | "view"; title: string; href: string; saved: string; data?: unknown }
interface StoredWork { v: 1; items: WorkItem[] }
const KEY = "dig-workspace";
const subs = new Set<() => void>();
function read(): WorkItem[] {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? "null") as StoredWork | null;
    return s && s.v === 1 && Array.isArray(s.items) ? s.items.filter((x) => typeof x.id === "string" && typeof x.href === "string") : [];
  } catch { return []; }
}
let items: WorkItem[] = read();
function commit(next: WorkItem[]) {
  items = next;
  try { localStorage.setItem(KEY, JSON.stringify({ v: 1, items } satisfies StoredWork)); } catch { /* blocked or full: memory only */ }
  subs.forEach((f) => f());
}
export const useWorkspace = () => useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => items);
export const inWorkspace = (id: string) => items.some((x) => x.id === id);
export function saveWork(item: Omit<WorkItem, "saved">) {
  commit([...items.filter((x) => x.id !== item.id), { ...item, saved: new Date().toISOString() }]);
}
export const removeWork = (id: string) => commit(items.filter((x) => x.id !== id));
export const clearWork = () => commit([]);
export const workspaceJson = () => JSON.stringify({ v: 1, exported: new Date().toISOString(), items }, null, 1);
