// The five-second disease summary (v3 Phase 8d): pure selection rules, so the strip shows the same items the deeper
// tabs do. Nothing here computes a new statistic; every value is one already in the disease files.
import type { ComorbCode, Disease, Evidence, Hyp, Row, V2Disease, V3Disease } from "./data";

const TIER: Partial<Record<Evidence, number>> = { curated: 0, statistical: 1 };

/** Genes with curated or statistical evidence, curated first, then by score; one row per gene. Text-mined and
 *  predicted links are left out of the summary (they are on the Genes tab). */
export function topGenes(d: Disease, n = 4): Row[] {
  const seen = new Set<string>();
  return d.genes.filter((r) => r[3] in TIER)
    .sort((a, b) => TIER[a[3]]! - TIER[b[3]]! || (b[4] ?? -Infinity) - (a[4] ?? -Infinity) || a[1].localeCompare(b[1]))
    .filter((r) => !seen.has(r[0]) && !!seen.add(r[0])).slice(0, n);
}

/** Tissues where the disease's genes are most expressed (GTEx z), highest first. */
export function topTissues(d: Disease, tissues: string[], n = 2): { name: string; z: number }[] {
  if (!d.tissue) return [];
  return d.tissue.z.map((z, i) => ({ z, name: tissues[i] ?? `tissue ${i}` })).sort((a, b) => b.z - a.z).slice(0, n);
}

export interface CellPick { source: "genetics" | "expression"; cells: { name: string; value: number }[] }
/** Cell types at q < 0.05: genetics-weighted (v3, value = z) when available, else gene-set enrichment (v2, value =
 *  fold). null = neither file has a significant cell type. */
export function topCells(v2: V2Disease | null, v3: V3Disease | null, n = 2): CellPick | null {
  const g = (v3?.cells ?? []).filter((c) => c[2] < 0.05).sort((a, b) => b[1] - a[1]).slice(0, n);
  if (g.length) return { source: "genetics", cells: g.map((c) => ({ name: c[0], value: c[1] })) };
  const e = (v2?.cells ?? []).filter((c) => c[4] < 0.05).slice(0, n);
  return e.length ? { source: "expression", cells: e.map((c) => ({ name: c[0], value: c[3] })) } : null;
}

export interface ComorbPick { icd: string; name: string; or: number; peak: number | null; mondo: string | null }
/** Strongest comorbidities of the first mapped ICD-10 code by overall odds ratio. `peak` is the index of the age
 *  group with the highest odds ratio among the age groups where the pair is significant (null = none). */
export function topComorbidities(code: ComorbCode | undefined, n = 3): ComorbPick[] {
  if (!code) return [];
  return [...code.partners].sort((a, b) => b[2] - a[2]).slice(0, n).map((p) => {
    let peak: number | null = null;
    p[7].forEach((or, i) => { if (or !== null && p[8][i] && (peak === null || or > (p[7][peak] as number))) peak = i; });
    return { icd: p[0], name: p[1], or: p[2], peak, mondo: p[12][0] ?? null };
  });
}

/** Repurposing hypotheses with the most negative proximity z. */
export const topHyps = (d: Disease, n = 2): Hyp[] => [...d.hyps].sort((a, b) => a.z - b.z).slice(0, n);
