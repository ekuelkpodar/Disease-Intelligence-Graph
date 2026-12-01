// Typed, cached loaders for the static files written by dig/web_export.py.
// Every number the app shows comes from these files.

const BASE = "./data/";
const cache = new Map<string, Promise<unknown>>();

function load<T>(path: string, kind: "json" | "bin"): Promise<T> {
  if (!cache.has(path)) {
    const p = fetch(BASE + path).then((r) => {
      if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
      return kind === "json" ? r.json() : r.arrayBuffer();
    });
    cache.set(path, p);
  }
  return cache.get(path) as Promise<T>;
}
export const json = <T,>(p: string) => load<T>(p, "json");
export const bin = (p: string) => load<ArrayBuffer>(p, "bin");

// ------------------------------------------------------------------ disease index
export interface DiseaseIndex {
  ids: string[];
  names: string[];
  cat: number[];
  categories: string[];
  rare: number[];
  core: number[];
  syn: string[][];
  hubLayers: string[];
  hub: number[][];
  otherLayers: string[];
  other: number[][];
  codes: { pred: string[]; ev: string[]; src: string[] };
  itemFields: string[];
}
export const diseaseIndex = () => json<DiseaseIndex>("diseases.json");

let posCache: Map<string, number> | null = null;
export async function indexOf(id: string): Promise<number> {
  const ix = await diseaseIndex();
  if (!posCache) posCache = new Map(ix.ids.map((d, i) => [d, i]));
  return posCache.get(id) ?? -1;
}

// ------------------------------------------------------------------ disease detail
export type Evidence = "curated" | "statistical" | "text_mined" | "predicted";
export interface Item {
  id: string;
  name: string;
  predicate: string;
  evidence: Evidence;
  score: number | null;
  sources: string[];
  detail: string | null;
}
type RawItem = [string, string, number, number, number | null, number[], string | null];
export const ITEM_GROUPS = [
  "genes", "phenotypes", "approved", "trials", "contraindicated", "offLabel",
  "pathogens", "anatomy", "signals", "metabolites", "cpg",
] as const;
export type ItemGroup = (typeof ITEM_GROUPS)[number];
export interface DiseaseDetail {
  def: string | null;
  xrefs: string[];
  depth: number | null;
  cats: string[];
  parents: string[];
  lineage: [string, string][];
  totals: Record<ItemGroup, number>;
  items: Partial<Record<ItemGroup, Item[]>>;
}

export async function diseaseDetail(id: string): Promise<DiseaseDetail | null> {
  const k = Number(id.split(":")[1]) % 64;
  const [chunk, ix] = await Promise.all([json<Record<string, Record<string, unknown>>>(`disease/${k}.json`),
    diseaseIndex()]);
  const raw = chunk[id];
  if (!raw) return null;
  const items: Partial<Record<ItemGroup, Item[]>> = {};
  for (const g of ITEM_GROUPS) {
    const arr = raw[g] as RawItem[] | undefined;
    if (!arr) continue;
    items[g] = arr.map(([iid, name, p, e, s, src, x]) => ({
      id: iid, name, predicate: ix.codes.pred[p], evidence: ix.codes.ev[e] as Evidence, score: s,
      sources: src.map((j) => ix.codes.src[j]), detail: x,
    }));
  }
  return {
    def: raw.def as string | null, xrefs: raw.xrefs as string[], depth: raw.depth as number | null,
    cats: raw.cats as string[], parents: raw.parents as string[], lineage: raw.lineage as [string, string][],
    totals: raw.totals as Record<ItemGroup, number>, items,
  };
}

// ------------------------------------------------------------------ other datasets
export interface Meta {
  built: string;
  sources: Record<string, { name: string; layer?: string; version?: string; license?: string; status?: string;
    note?: string; deviation?: string }>;
  graph: { nodes: number; edges: number; nodes_by_type: Record<string, number>;
    edges_by_evidence_type: Record<string, number>; edges_by_predicate: Record<string, number> };
  id_mapping: Record<string, { one_to_one_kept: number; kept_rate_of_equivalence: number | null }>;
  ingest_mapping: Record<string, Record<string, { distinct_ids: number; mapped: number; rate: number }>>;
  netsci: Record<string, Record<string, unknown>>;
  caveats: string[];
  export_stats: { bytes_total: number };
}
export const meta = () => json<Meta>("meta.json");

export interface DiseasomeLayer {
  layer: string; nodes: number[]; x: number[]; y: number[]; community: number[];
  edges: number[]; weights: number[]; edgeCap: number; edgesBeforeCap: number;
}
export const diseasome = (layer: string) => json<DiseasomeLayer>(`diseasome/${layer}.json`);

export interface Interactome { ids: string[]; symbols: string[]; nEdges: number }
/** Gene ids/symbols only (no edge list) for views that just need names. */
export const interactomeNames = () => json<Interactome>("interactome.json");
export async function interactome(): Promise<Interactome & { edges: Uint16Array }> {
  const [m, b] = await Promise.all([json<Interactome>("interactome.json"), bin("interactome_edges.bin")]);
  return { ...m, edges: new Uint16Array(b) };
}

export interface Modules {
  diseases: number[]; genes: number[][]; lcc: number[]; z: number[]; fdr: number[]; dAA: number[];
  diamond: Record<string, number[]>; showcase: number[];
}
export const modules = () => json<Modules>("modules.json");
export async function sab(): Promise<Int16Array> { return new Int16Array(await bin("sab.bin")); }

export interface Proximity {
  label: string; auroc: number; pairs: number; hypotheses: number; shown: number;
  rows: { drug: string; drugName: string; disease: number; z: number; dc: number; nTargets: number;
    inTrials: boolean; path: string[]; pathIds: string[] }[];
}
export const proximity = () => json<Proximity>("proximity.json");

export interface Tissue { tissues: string[]; genes: number[]; scale: number }
export async function tissue(): Promise<Tissue & { z: Int8Array }> {
  const [m, b] = await Promise.all([json<Tissue>("tissue.json"), bin("tissue_z.bin")]);
  return { ...m, z: new Int8Array(b) };
}

export interface Umap { nodes: number[]; x: number[]; y: number[] }
export const umap = () => json<Umap>("umap.json");
