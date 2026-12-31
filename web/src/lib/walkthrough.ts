// Worked example for one disease (roadmap R9 item 1): pure selection over the disease files, so the walk-through
// shows the same numbers the deeper tabs do. It computes no statistic and makes no new claim.
import type { Disease, Enrichment, Hyp, Row } from "./data";
import { topGenes, topHyps } from "./glance";

/** The diseases offered as worked examples (the roadmap's choice). Which of them forms a module is read from the
 *  data on the page, never stated here: it can change with a rebuild. */
export const EXAMPLES: { id: string; name: string }[] = [
  { id: "MONDO:0004979", name: "asthma" },
  { id: "MONDO:0005002", name: "chronic obstructive pulmonary disease" },
];

export const MODULE_FDR = 0.05;      // the threshold the module report and the NDEx export use

export type ModuleVerdict =
  | { kind: "significant" | "not_significant"; genes: number; lcc: number; random: number | null; z: number; fdr: number }
  | { kind: "untested"; genes: number; reason: string }
  | { kind: "none" };

export function moduleVerdict(d: Disease): ModuleVerdict {
  const m = d.module;
  if (!m) return { kind: "none" };
  if (!m.tested) return { kind: "untested", genes: m.nGenes, reason: m.reason };
  if (m.z === undefined || m.lcc === undefined || m.fdr === undefined) return { kind: "untested", genes: m.nGenes, reason: "the module statistics are not in this file" };
  return { kind: m.fdr < MODULE_FDR ? "significant" : "not_significant", genes: m.nGenes, lcc: m.lcc, random: m.lccRandom ?? null, z: m.z, fdr: m.fdr };
}

export interface GeneStep { curated: number; statistical: number; textMined: number; predicted: number; top: Row[] }
export function geneStep(d: Disease): GeneStep {
  const t = d.geneTotals;
  return { curated: t.curated ?? 0, statistical: t.statistical ?? 0, textMined: t.text_mined ?? 0, predicted: t.predicted ?? 0, top: topGenes(d, 5) };
}

export interface PathwayStep { pathways: number; groups: number | null; top: string[]; genes: number | null; minOverlap: number }
/** null = this build has no pathway map for the disease (not the same as "no pathway is enriched"). */
export const pathwayStep = (e: Enrichment | null): PathwayStep | null =>
  (e ? { pathways: e.pathways, groups: e.groups, top: e.nodes.slice(0, 3).map((n) => n[1]), genes: e.genes, minOverlap: e.rules.min_overlap } : null);

export interface DrugStep { approved: number; trials: number; contraindicated: number; top: Row[] }
export function drugStep(d: Disease): DrugStep {
  return { approved: d.counts.approved ?? d.drugs.approved.length, trials: d.counts.trials ?? d.drugs.trials.length,
    contraindicated: d.counts.contraindicated ?? d.drugs.contraindicated.length, top: d.drugs.approved.slice(0, 4) };
}

export interface HypStep { total: number; top: Hyp[]; inTrials: number; approvedForRelative: number }
/** Hypotheses by proximity z. A hypothesis already in trials or approved for a related disease is a rediscovery. */
export function hypStep(d: Disease): HypStep {
  return { total: d.hyps.length, top: topHyps(d, 3), inTrials: d.hyps.filter((h) => h.inTrials).length,
    approvedForRelative: d.hyps.filter((h) => h.approvedInLineage).length };
}

export const fdrText = (f: number) => (f < 0.001 ? "below 0.001" : f.toFixed(3));
