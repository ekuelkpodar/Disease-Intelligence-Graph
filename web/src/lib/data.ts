// Typed, cached loaders for the static files written by dig/web_export.py + dig/web_entities.py.
// Every number the app shows comes from these files.
import { pageOf, type EntityPage } from "./router";

// Where the data bundle is served from. Default: next to the app (./data/, as on a local build). A deployment that
// keeps the bundle on another host (scripts/deploy_cloudflare.sh puts it in an R2 bucket) sets VITE_DATA_BASE at
// build time to that host's URL. The host must allow cross-origin GET from the app's origin.
const BASE = ((import.meta.env.VITE_DATA_BASE as string | undefined)?.trim() || "./data").replace(/\/+$/, "") + "/";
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
  /** a trial record on a broader or narrower disease term; absent in bundles built before the field existed */
  trialsInLineage?: boolean;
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
  /** reviewed UniProt accession when the gene maps to exactly one (bundles built before the structure view have none) */
  uniprot?: string | null;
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
export type Direction = "likely_therapeutic" | "likely_harmful" | "direction_unknown";
// v3 signed evidence: a disease risk gene (risk +1 = higher activity raises risk) and one SIGNOR path to it;
// path[0] carries the drug's action sign on that target, later entries the sign of the edge into that gene.
export interface SignedChain { gene: string; symbol: string; risk: number; path: [string, string, number][] }
export interface Hypotheses {
  repurposing: Table<string> & { auroc: number; pairs: number; threshold: number; signed?: Record<string, SignedChain[]>; signedValidated?: boolean | null };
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

// ------------------------------------------------------------------ v2 (Phase 2 science), written by dig/web_v2.py
/** Loads a file that exists only for some entities; resolves to null on 404. */
const optional = <T,>(p: string) => json<T>(p).catch((e) => { if (e instanceof NotFound) return null; throw e; });

/** [ICD-10, name, OR, CI lo, CI hi, q, co-occurring patients, OR by age group, significant by age group,
 *  shared genes (null = no gene data), s_AB, mean-age difference (partner minus this code), MONDO ids] */
export type ComorbPartner = [string, string, number, number, number, number, number, (number | null)[], boolean[],
  number | null, number | null, number, string[]];
export interface ComorbCode { icd: string; name: string; match: "exact" | "narrower"; meanAge: number; prev: number[];
  nPartners: number; partners: ComorbPartner[] }
export interface V2Disease {
  endo?: Record<string, [number, number, number]>;          // key -> [z, shared genes, d_c]
  comorb?: ComorbCode[];
  cells?: [string, number, number, number, number][];       // cell, k, n, fold, q
  attention?: { papers: number; genes: number; residual: number | null; pct: number | null; concept: string; shared: boolean; prev: number | null };
  foods?: [string, string, number, number][];               // ChEMBL id, name, z, targets
  gwasLoci?: number;
}
export const v2Disease = (id: string) => optional<V2Disease>(`v2/disease/${fileOf(id)}.json.gz`);

// v3 "where does the genetics act" (Phase 3): genetics-weighted cell types (Tabula Sapiens), enhancer biosamples
// enriched for GWAS loci, top enhancer-linked genes (ENCODE-rE2G).
export interface V3Disease {
  cells?: [string, number, number][];          // cell type, z, q
  cellGenes?: number;
  biosamples?: [string, number, number][];     // biosample, z, enrichment
  loci?: number;
  genes?: [string, string, number, string][];  // gene id, symbol, rE2G support, biosample of the strongest link
  factors?: [number, number][];                // MOFA+ factor, score standardised over the 330 fitted diseases
  /** v3 Phase 1 module test per network: network, null model, genes in the network, largest connected group, z, FDR */
  modules?: [string, string, number, number, number, number][];
}
export const v3Disease = (id: string) => optional<V3Disease>(`v3/disease/${fileOf(id)}.json.gz`);

// v3 Phase 4d: MOFA+ factor summaries.
export interface MofaFactor {
  factor: number; r2: number; eta2: number; views: Record<string, number>;
  features: Record<string, string[]>; high: string[]; low: string[];
}
export const v3Factors = () => json<{ diseases: number; factors: MofaFactor[] }>("v3/factors.json.gz");

export interface DrugSafety {
  warnings?: { type: string; class: string | null; country: string | null; year: number | null }[];
  targetLiabilities?: { gene: string; symbol: string; event: string; source: string; offTarget: boolean }[];
  targetLiabilitiesTotal?: number;
  labelEffects?: { labels: number; total: number; top: [string, number, boolean][] };
  faers?: { total: number; top: [string, number, number][] };
  aeProximity?: [string, string, number][];
}
export interface V2Drug {
  targetsFull?: [string, string, string, number | null][];  // gene, symbol, source, activity (-log10 M)
  proxFull?: [string, string, number, number, boolean, boolean][]; // disease, name, z (mechanism), z (full), approved, in trials
  nTargets?: [number, number];
  safety?: DrugSafety;
}
export const v2Drug = (id: string) => optional<V2Drug>(`v2/drug/${fileOf(id)}.json.gz`);

export interface GwasLoci { cols: string[]; rows: [string, number, string | null, string | null, number, string | null, string | null, boolean][] }
export const gwasLoci = (id: string) => optional<GwasLoci>(`v2/gwas/${fileOf(id)}.json.gz`);

export interface Netlab { endo: Record<string, { label: string; genes: number[] }>; diseases: { ids: string[]; names: string[]; genes: number[][] } }
export const netlab = () => json<Netlab>("v2/netlab.json.gz");

export interface HypFull { cols: string[]; rows: [string, string, string, string, number, number, number, number, boolean, [number, number, number, number]][]; safetyCols: string[] }
export const hypothesesFull = () => json<HypFull>("v2/hypotheses_full.json.gz");

export interface Foodome {
  compounds: [string, string, number, string[], [string, string, number][], [number, number] | null, string[] | null][];
  summary: Record<string, unknown>; foodsIncluded: boolean;
}
export const foodome = () => json<Foodome>("v2/foodome.json.gz");
export interface Attention { cols: string[]; rows: [string, string, number, number, number, string, boolean, boolean][]; fit: { fit_slope: number; fit_intercept: number; spearman_papers_genes: number } }
export const attention = () => json<Attention>("v2/attention.json.gz");
export interface ComorbNet { codes: [string, string, number, string[]][]; edges: [number, number, number, number][]; ages: string[] }
export const comorbidityNet = () => json<ComorbNet>("v2/comorbidity.json.gz");
export const v2Summary = () => json<Record<string, Record<string, unknown>>>("v2/summary.json");

// ------------------------------------------------------------------ Phase 3 map (dig/web_v2.py map_files)
export interface MapRegion { id: number; size: number; category: string; category_share: number; x: number; y: number; genes: number;
  pathway: string | null; pathways: { name: string; hits: number; q: number }[]; label: string }
export interface MapEmbedding { ids: string[]; x: number[]; y: number[]; region: number[]; regions: MapRegion[] }
export interface MapNet { nodes: string[]; x: number[]; y: number[]; community: number[]; groups: MapRegion[];
  // multiplex edges carry a 6th element: bitmask over `layers` (the layers the link appears in)
  edges: [number, number, number, number, number | null, number?][]; layoutAlpha: number; alphaMax: number; edgesTotal: number;
  labelMin?: number; layers?: string[] }
export interface MapOverlays { ids: string[]; cols: string[]; rows: (number | null)[][]; names: string[]; cat: number[]; categories: string[] }
export interface MapSummary { ids: string[]; rows: [number[], number[], number[], number][]; genes: [string, string][]; pathways: string[]; drugs: [string, string][] }
export const mapEmbedding = () => json<MapEmbedding>("v2/map/embedding.json.gz");
export const mapNet = (layer: string) => json<MapNet>(`v2/map/net_${layer}.json.gz`);
export const mapOverlays = () => json<MapOverlays>("v2/map/overlays.json.gz");
export const mapSummary = () => json<MapSummary>("v2/map/summary.json.gz");

// ------------------------------------------------------------------ v3 Phase 5e / 8 (dig/web_v3.py), both optional
/** One supporting path of the path model: nodes as [id, name]; relations[i] joins nodes[i] and nodes[i+1]
 *  ("^-1" suffix = the edge is stored in the other direction). */
export interface EnsemblePath { score: number | null; nodes: [string, string][]; relations: string[] }
/** One repurposing hypothesis with its Phase 5e fields. null = the column or value is not in the file. */
export interface EnsembleRow {
  drug: string; disease: string; p: number | null; rank: number | null; in80: boolean | null; in90: boolean | null;
  nAgree: number | null; agree: string[]; contra: boolean | null; contraNames: [string, string][];
  safetyEvents: number | null; safetyExamples: string[]; paths: EnsemblePath[];
}
export interface EnsembleMeta {
  split: string; validated: boolean | null;
  deltaVsPopularity?: [number, number, number];             // mean, CI low, CI high (AUROC difference)
  ece?: number; baseRate?: number;
  coverage?: Record<string, [number, number, number]>;      // alpha -> [target, achieved, median set share]
  components?: string[]; thresholds?: Record<string, number>;
}
export interface Ensemble extends Table<string> { nComponents: number | null; meta: EnsembleMeta }
export const v3Ensemble = () => optional<Ensemble>("v3/hypotheses_ensemble.json.gz");

/** Rows keyed by "drug|disease". Columns are read by name, so a file without some columns still loads. */
export function ensembleIndex(e: Ensemble): Map<string, EnsembleRow> {
  const at = (k: string) => e.cols.indexOf(k);
  const ix = { drug: at("drug"), disease: at("disease"), p: at("p"), rank: at("rank"), in80: at("in80"), in90: at("in90"), nAgree: at("nAgree"),
    agree: at("agree"), contra: at("contra"), contraNames: at("contraNames"), safetyEvents: at("safetyEvents"),
    safetyExamples: at("safetyExamples"), paths: at("paths") };
  const out = new Map<string, EnsembleRow>();
  for (const r of e.rows) {
    const v = <T,>(i: number) => (i < 0 || r[i] == null ? null : (r[i] as T));
    const row: EnsembleRow = {
      drug: r[ix.drug] as string, disease: r[ix.disease] as string, p: v<number>(ix.p), rank: v<number>(ix.rank),
      in80: v<boolean>(ix.in80), in90: v<boolean>(ix.in90), nAgree: v<number>(ix.nAgree), agree: v<string[]>(ix.agree) ?? [],
      contra: v<boolean>(ix.contra), contraNames: v<[string, string][]>(ix.contraNames) ?? [], safetyEvents: v<number>(ix.safetyEvents),
      safetyExamples: v<string[]>(ix.safetyExamples) ?? [], paths: v<EnsemblePath[]>(ix.paths) ?? [],
    };
    out.set(`${row.drug}|${row.disease}`, row);
  }
  return out;
}

// Roadmap R9.3 (dig/v3/novelty.py): how well studied a hypothesis's targets and disease already are. Optional file.
/** null = no paper count (a mapping gap, not "unstudied"). Percentiles: share of genes or diseases with fewer papers. */
export interface NoveltyRow {
  nT: number; medPapers: number | null; medPct: number | null; least: [string, string] | null; leastPapers: number | null;
  leastPct: number | null; nUnder: number; disPapers: number | null; disPct: number | null;
  tdl: [number, number, number, number] | null;             // targets at Tdark, Tbio, Tchem, Tclin
}
export interface Novelty extends Table<string> { meta: { hasTdl: boolean; hypotheses?: number; medPct?: number | null; allAboveMedian?: number; withTargetPapers?: number } }
export const v3Novelty = () => optional<Novelty>("v3/hypotheses_novelty.json.gz");
export function noveltyIndex(n: Novelty): Map<string, NoveltyRow> {
  const at = (k: string) => n.cols.indexOf(k);
  const ix = { drug: at("drug"), disease: at("disease"), nT: at("nT"), medPapers: at("medPapers"), medPct: at("medPct"), least: at("least"),
    leastPapers: at("leastPapers"), leastPct: at("leastPct"), nUnder: at("nUnder"), disPapers: at("disPapers"), disPct: at("disPct"), tdl: at("tdl") };
  const out = new Map<string, NoveltyRow>();
  for (const r of n.rows) {
    const v = <T,>(i: number) => (i < 0 || r[i] == null ? null : (r[i] as T));
    out.set(`${r[ix.drug]}|${r[ix.disease]}`, { nT: v<number>(ix.nT) ?? 0, medPapers: v<number>(ix.medPapers), medPct: v<number>(ix.medPct),
      least: v<[string, string]>(ix.least), leastPapers: v<number>(ix.leastPapers), leastPct: v<number>(ix.leastPct), nUnder: v<number>(ix.nUnder) ?? 0,
      disPapers: v<number>(ix.disPapers), disPct: v<number>(ix.disPct), tdl: v<[number, number, number, number]>(ix.tdl) });
  }
  return out;
}

export type Verdict = "beats" | "worse" | "same" | "baseline";
export interface BenchRow {
  scorer: string; kind: string; leaky: boolean; median: number; ci: [number, number]; delta: number | null;
  dci: [number, number] | null; share: number | null; coverage: number; auprc: number; hits: number; verdict: Verdict; about: string | null;
  /** among candidates with no training label (popularity is at chance there): diseases, median AUROC, CI low, CI high, verdict */
  new?: [number, number, number, number, "above" | "not_above" | "too_few"];
  /** among little-studied candidates, paired difference against popularity: diseases, median difference, CI low, CI high, verdict */
  few?: [number, number, number, number, "ahead" | "not_ahead" | "too_few"];
}
export interface BenchSplit { key: string; title: string; task: string; k: number; diseases: number; candidates: number; positives: number; rows: BenchRow[];
  /** disease gene sets with at least half (mostly) or all (fully) of their genes in one connected piece of the interactome */
  connectivity?: { sets: number; mostly: number; fully: number }; minAhead?: number }
export const v3Benchmark = () => optional<{ splits: BenchSplit[] }>("v3/benchmark.json.gz");

// ------------------------------------------------------------------ v3 Phase 6 (dig/web_v3.py lifecourse), optional
/** Age-layered comorbidity communities. codes: [ICD-10 code, label, MONDO id of an exact cross-reference or null,
 *  community per age layer (-1 = no comorbidity link in that layer)]. Every number in `stats` comes from
 *  reports/v3/trajectories.json. */
export interface Lifecourse {
  source: string; ages: string[]; omega: number; min_codes: number; min_span: number;
  stats: { codes: number; state_nodes: number; communities: number; reported: number; trajectories: number; changing: number | null;
    seed_ari: number | null; seed_ari_min: number | null; seeds: number; pairs_per_age: number[] };
  not_run: Record<string, string>;
  communities: { id: number; codes: number; per_age: number[]; run: number; trajectory: boolean }[];
  codes: [string, string, string | null, number[]][];
  /** Roadmap R7, optional: the second-country check copied from reports/v3/comorbidity_replication.json. */
  replication?: LifecourseReplication;
}
export type ReplicationStatus = "reproduced" | "not_reproduced" | "not_testable";
export interface LifecourseReplication {
  country: string; source: string; not_done: string[];
  pairs: { austrian: number; listed: number; reproduced: number; share: number | null; not_listed_share: number | null;
    comparison_share: number | null; odds_ratio: number | null; size_rank_correlation: number | null };
  communities: { all: number; testable: number; reproduced: number; reproduced_strict: number; min_listed: number };
  /** community id -> [pairs listed, of those reproduced, status, passes the stricter test] */
  by_community: Record<string, [number, number, ReplicationStatus, boolean]>;
}
/** Roadmap R9 item 2. nodes: [pathway id, name, genes in the pathway, disease genes in it, expected by chance, q,
 *  group of overlapping pathways, disease gene names]; links: [node, node, overlap coefficient]. `pathways` is the
 *  number enriched in all; the file draws the strongest ones. */
export interface Enrichment {
  rules: { min_size: number; max_size: number; min_overlap: number; q_max: number; min_coef: number };
  genes: number | null; pathways: number; groups: number | null;
  nodes: [string, string, number, number, number, number, number, string[]][];
  links: [number, number, number][];
}
export const v3Enrichment = (id: string) => optional<Enrichment>(`v3/enrichment/${fileOf(id)}.json.gz`);
export const v3Lifecourse = () => optional<Lifecourse>("v3/lifecourse.json.gz");
