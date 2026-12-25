// Typed loaders for the v4 files written by dig/web_v4.py (static mode: nothing here runs a model), the optional
// backend search call, and the browser-only research workspace.
import { useMemo, useSyncExternalStore } from "react";
import { json } from "./data";
import { NotFound } from "./data";
import { orderingDigest, type LayerV2, type PairsFile } from "./comparison";
import { getStore, setRelease, subscribe, type Release, type SourceRef, type WorkItem } from "./workspace";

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
  /** this build carries v4/gaps.json.gz and v4/overlap.json.gz (absent in builds from before those files) */
  gaps?: boolean; overlap?: boolean;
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

/** Loading the registry also tells the workspace which release this page runs on (recorded with each save). */
export const v4Registry = () => json<V4Registry>("v4/registry.json.gz").then((r) => { setRelease(releaseOf(r)); return r; });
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
  // Pair files are requested at the same time as the layer files, from the paths the registry gives, so they do not
  // wait for the larger layer files to arrive. A layer file that names another path wins (the loader caches by path).
  const early = keys.map((k) => { const path = reg.layers.find((l) => l.key === k)?.pairsFile ?? null; return path ? v4Pairs(path) : null; });
  early.forEach((p) => p?.catch(() => {}));       // a failure is reported by the await below, not as an unhandled rejection
  const [d, layers] = await Promise.all([v4Diseases(), Promise.all(keys.map(v4Layer))]);
  const digest = await digestOf(d);
  const files = await Promise.all(layers.map((la, i) => {
    const path = la.pairs ?? reg.layers.find((l) => l.key === la.key)?.pairsFile ?? null;
    return path ? v4Pairs(path) : early[i] ?? Promise.resolve(null);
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
// The store, its migrations and the import/export live in lib/workspace.ts (no React). Here: the hooks, and what a save
// records about the build it was made on.
export { clearWork, inWorkspace, removeWork, saveWork, workspaceJson, type WorkItem } from "./workspace";
/** The whole store: projects, items, and whether it is read-only or not persisting. */
export const useWorkspaceStore = () => useSyncExternalStore(subscribe, getStore, getStore);
/** The items of the current project. */
export function useWorkspace(): WorkItem[] {
  const s = useWorkspaceStore();
  return useMemo(() => s.data.items.filter((x) => x.projectId === s.data.current), [s]);
}
export const releaseOf = (reg: V4Registry, digest?: string | null): Release =>
  ({ generated: reg.generated ?? null, source: reg.source ?? null, ids_digest: digest ?? reg.ids_digest ?? null, synthetic: reg.synthetic === true });
/** A layer as a machine-readable evidence reference: its key and the version fields of the files it was read from. */
export function layerRef(la: LayerV2, reg: V4Registry): SourceRef {
  const e = reg.layers.find((l) => l.key === la.key);
  const ref: SourceRef = { key: la.key, label: la.label, evidence: la.evidence };
  const set = (k: Exclude<keyof SourceRef, "key">, v: unknown) => { if (typeof v === "string" && v) ref[k] = v; };
  set("class", la.class ?? e?.class); set("source", e?.source); set("model", e?.model); set("revision", e?.revision);
  set("template", e?.template); set("measure", e?.measure); set("schema", la.schema); set("ids_digest", la.ids_digest);
  return ref;
}
