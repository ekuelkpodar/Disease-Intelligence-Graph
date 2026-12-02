// Typed, cached loaders for the static files written by dig/web_export.py + dig/web_entities.py.
// Every number the app shows comes from these files.
import { pageOf, type EntityPage } from "./router";

const BASE = "./data/";
const cache = new Map<string, Promise<unknown>>();

function load<T>(path: string, kind: "json" | "bin"): Promise<T> {
  if (!cache.has(path)) {
    const p = fetch(BASE + path).then((res) => {
      let r = res;
      if (r.status === 404) throw new NotFound(path);
      if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
      // .gz files are stored compressed (keeps the site under GitHub Pages' 1 GB limit) and decompressed here
      if (path.endsWith(".gz")) r = new Response(r.body!.pipeThrough(new DecompressionStream("gzip")));
      return kind === "json" ? r.json() : r.arrayBuffer();
    });
    p.catch(() => cache.delete(path)); // allow a retry after a failure
    cache.set(path, p);
  }
  return cache.get(path) as Promise<T>;
}
export class NotFound extends Error {}
export const json = <T,>(p: string) => load<T>(p, "json");
export const bin = (p: string) => load<ArrayBuffer>(p, "bin");
export const fileOf = (id: string) => id.replace(/:/g, "_");

// ------------------------------------------------------------------ shared vocab
export type Evidence = "curated" | "statistical" | "text_mined" | "predicted";
export const EVIDENCE: Evidence[] = ["curated", "statistical", "text_mined", "predicted"];
export interface Vocab {
  tissues: string[]; hpoSystems: string[]; evidence: Evidence[]; fpLayers: string[]; showcase: string[];
  moduleRange: [number, number]; l2gMin: number;
}
export const vocab = () => json<Vocab>("vocab.json");

export interface Hist { lo: number; hi: number; counts: number[]; n: number; median: number }
export const dist = () => json<Record<string, Hist>>("dist.json");

// ------------------------------------------------------------------ rows
/** Compact edge row: [id, name, predicate, evidence, score, sources, detail, ...extra] */
export type Row = [string, string, string, Evidence, number | null, string[], string | null, ...unknown[]];

// ------------------------------------------------------------------ disease
export interface ModuleGene { id: string; sym: string; deg: number; inLcc: boolean; basis: "c" | "g" | "i" | "D"; l2g: number | null }
export interface ModuleTested {
  tested: true; nGenes: number; genes: [string, string, number, number, string, number | null][]; edges: number[]; xy?: number[];
  lcc?: number; lccRandom?: number; z?: number; p?: number; fdr?: number; zPct?: number; diamondRun: boolean;
}
export type Module = ModuleTested | { tested: false; nGenes: number; reason: string };
export interface Hyp {
  drug: string; name: string; z: number; dc: number; nTargets: number; inTrials: boolean; approvedInLineage: boolean;
  targets: string[];
}
export interface Disease {
  id: string; name: string; def: string | null; syn: string[]; xrefs: string[]; cat: string; cats: string[];
  rare: boolean; tier: string; lineage: [string, string][]; children: [string, string][]; nChildren: number;
  fp: Record<string, [number, number, number, number]>;
  genes: Row[]; geneTotals: Partial<Record<Evidence, number>>; phenotypes: Row[];
  drugs: { approved: Row[]; trials: Row[]; contraindicated: Row[]; offLabel: Row[] };
  signals: Row[]; cpg: Row[]; pathogens: Row[]; anatomy: Row[]; molecules: Row[];
  hyps: Hyp[];
  related: { sab: [string, string, number][]; sharedGenes: [string, string, number][];
    sharedSymptoms: [string, string, number][]; surprising: [string, string, number, string[], number | null][] };
  counts: Partial<Record<"causal" | "gwas" | "gwasConf" | "assoc" | "approved" | "trials" | "contraindicated" | "offLabel" | "phenotypes", number>>;
  gwasFrac: number | null; evTotal: number; module: Module | null;
  tissue?: { n: number; z: number[]; top: [number, [string, number][]][] };
}
export interface DiseaseEv { total: number; cap: number; rows: [string, string, string, Evidence, number | null, string[]][] }

export interface Gene {
  id: string; symbol: string; name: string | null; biotype: string | null; hgnc: string | null; tau: number | null;
  maxTissue: string | null; diseases: Row[]; diseaseTotals: Partial<Record<Evidence, number>>; drugs: Row[];
  interactors: Row[]; nInteractors: number; inInteractome: boolean; pathways: Row[];
  modules: [string, string, number | null, number | null][]; diamond: [string, string, number, number][];
  linkPred: [string, string, number, number][];
  gwas: [string, string, string, number, string, string, number, string, string, number][];
  expr?: number[];
}
export interface Drug {
  id: string; name: string; type: string | null; stage: string | null; targets: Row[];
  indications: { approved: Row[]; trials: Row[]; contraindicated: Row[]; offLabel: Row[] };
  proximity: [string, string, number, number, boolean, boolean][]; nScored: number;
  hyps: [string, string, number, boolean][];
}
export interface Phenotype {
  id: string; name: string; def: string | null; systems: number[]; parents: [string, string][];
  children: [string, string][]; nChildren: number; diseases: Row[]; nDiseases: number; loinc: string[];
}
export interface Pathway {
  id: string; name: string; parents: [string, string][]; children: [string, string][];
  genes: [string, string][]; nGenes: number; diseases: [string, string, number, number][];
}
export interface EntityOf { disease: Disease; gene: Gene; drug: Drug; phenotype: Phenotype; pathway: Pathway }

export function entity<K extends EntityPage>(kind: K, id: string): Promise<EntityOf[K]> {
  return json<EntityOf[K]>(`e/${kind}/${fileOf(id)}.json.gz`);
}
export const anyEntity = (id: string) => entity(pageOf(id), id);
export const diseaseEv = (id: string) => json<DiseaseEv>(`e/disease/${fileOf(id)}.ev.json.gz`);

// ------------------------------------------------------------------ home, search, hypotheses
export interface Story { key: string; disease: string; title: string; [k: string]: unknown }
export interface Home {
  built: string; nodes: number; edges: number; nodesByType: Record<string, number>;
  edgesByEvidence: Record<Evidence, number>; sources: string[]; stories: Story[];
}
export const home = () => json<Home>("home.json");

export interface SearchIndex {
  d: { ids: string[]; names: string[]; syn: string[][]; cat: number[]; rare: number[]; core: number[] };
  categories: string[];
  g: { ids: string[]; sym: string[]; name: string[] };
  c: { ids: string[]; names: string[] }; p: { ids: string[]; names: string[] }; w: { ids: string[]; names: string[] };
}
export const searchIndex = () => json<SearchIndex>("search.json.gz");
export const xrefs = () => json<Record<string, number>>("xrefs.json.gz");

export interface Table<C extends string> { cols: C[]; rows: unknown[][] }
export interface Hypotheses {
  repurposing: Table<string> & { auroc: number; pairs: number; threshold: number };
  linkPred: Table<string> & { eval: Record<string, Record<string, { auroc: number; auprc: number }>> };
  diamond: Table<string> & { eval: Record<string, unknown> };
}
export const hypotheses = () => json<Hypotheses>("hypotheses.json.gz");

// ------------------------------------------------------------------ networks
export interface Interactome { ids: string[]; symbols: string[]; nEdges: number }
export interface InteractomeFull extends Interactome { edges: Uint16Array; scores: Uint8Array; index: Map<string, number> }
let iCache: Promise<InteractomeFull> | null = null;
export function interactome(): Promise<InteractomeFull> {
  iCache ??= Promise.all([json<Interactome>("interactome.json"), bin("interactome_edges.bin"),
    bin("interactome_scores.bin")]).then(([m, e, s]) => ({
    ...m, edges: new Uint16Array(e), scores: new Uint8Array(s), index: new Map(m.ids.map((x, i) => [x, i])),
  }));
  return iCache;
}

export async function sab(): Promise<{ ids: string[]; pos: Map<string, number>; S: Int16Array; scale: number }> {
  const [m, b] = await Promise.all([json<{ ids: string[]; scale: number }>("sab_ids.json"), bin("sab.bin")]);
  return { ids: m.ids, pos: new Map(m.ids.map((x, i) => [x, i])), S: new Int16Array(b), scale: m.scale };
}

export interface DiseasomeLayer {
  layer: string; nodes: number[]; x: number[]; y: number[]; community: number[];
  edges: number[]; weights: number[]; edgeCap: number; edgesBeforeCap: number;
}
export const diseasome = (layer: string) => json<DiseasomeLayer>(`diseasome/${layer}.json`);
export interface Umap { nodes: number[]; x: number[]; y: number[] }
export const umap = () => json<Umap>("umap.json");

export interface Meta {
  built: string;
  sources: Record<string, { name: string; layer?: string; version?: string; license?: string; status?: string;
    note?: string; deviation?: string }>;
  graph: { nodes: number; edges: number; nodes_by_type: Record<string, number>;
    edges_by_evidence_type: Record<string, number>; edges_by_predicate: Record<string, number> };
  ingest_mapping: Record<string, Record<string, { distinct_ids: number; mapped: number; rate: number }>>;
  netsci: Record<string, Record<string, unknown>>;
  caveats: string[];
}
export const meta = () => json<Meta>("meta.json");
