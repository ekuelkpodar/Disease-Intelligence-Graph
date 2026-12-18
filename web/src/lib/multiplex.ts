// Fusion of disease similarity layers in the browser (the same rules as dig/multiplex/layers.py and fusion.py).
//
//   S(i, j) = Σ w·m·s / Σ w·m        coverage(i, j) = Σ w·m / Σ w
//
// s is a layer's percentile score ("norm"), m is 1 when BOTH diseases have data in the layer ("has"), w ≥ 0 is a weight.
// A layer without data for either disease is "no data" and leaves both sums: missing is never read as zero.
// A pair with data in the layer that is in neither disease's top-k list scores 0 and is flagged below-top-k: an
// approximation of a small value. A zero denominator means insufficient evidence, not zero similarity.
export interface LayerData {
  key: string; label: string; evidence: string; k: number; synthetic?: boolean;
  has: string; nbr: number[]; raw: number[]; norm: number[]; provenance?: Record<string, unknown>;
}
export interface PairPart { available: boolean; score: number | null; raw: number | null; belowTopK: boolean }
export interface Fused {
  score: number | null; coverage: number; available: number; enabled: number; insufficient: boolean;
  contributions: Record<string, number | null>;
}

const hasData = (la: LayerData, i: number) => la.has.charCodeAt(i) === 49;

/** Position of j in i's stored neighbour list, or -1. */
function slot(la: LayerData, i: number, j: number): number {
  const o = i * la.k;
  for (let c = 0; c < la.k; c++) if (la.nbr[o + c] === j) return o + c;
  return -1;
}

export function pair(la: LayerData, i: number, j: number): PairPart {
  if (!hasData(la, i) || !hasData(la, j)) return { available: false, score: null, raw: null, belowTopK: false };
  const a = slot(la, i, j), b = slot(la, j, i);
  if (a < 0 && b < 0) return { available: true, score: 0, raw: null, belowTopK: true };
  const s = Math.max(a >= 0 ? la.norm[a] : -Infinity, b >= 0 ? la.norm[b] : -Infinity);
  return { available: true, score: s, raw: a >= 0 ? la.raw[a] : la.raw[b], belowTopK: false };
}

/** `weights`: layer key -> weight, for the enabled layers only (a layer that is switched off is not passed). */
export function fuse(parts: Record<string, PairPart>, weights: Record<string, number>): Fused {
  let total = 0, den = 0, num = 0, available = 0, enabled = 0;
  for (const [k, p] of Object.entries(parts)) {
    const w = Math.max(0, weights[k] ?? 1);
    total += w;
    if (w > 0) enabled++;
    if (p.available) { den += w; num += w * (p.score ?? 0); if (w > 0) available++; }
  }
  const contributions: Record<string, number | null> = {};
  for (const [k, p] of Object.entries(parts)) {
    const w = Math.max(0, weights[k] ?? 1);
    contributions[k] = p.available && den > 0 ? (w * (p.score ?? 0)) / den : null;
  }
  return { score: den > 0 ? num / den : null, coverage: total > 0 ? den / total : 0, available, enabled, insufficient: den <= 0, contributions };
}

export function comparePair(layers: LayerData[], i: number, j: number, weights: Record<string, number>) {
  const parts: Record<string, PairPart> = {};
  for (const la of layers) parts[la.key] = pair(la, i, j);
  return { parts, fused: fuse(parts, weights) };
}

export function neighboursOf(la: LayerData, i: number): { row: number; raw: number; norm: number }[] {
  const out = [];
  for (let c = 0; c < la.k; c++) {
    const j = la.nbr[i * la.k + c];
    if (j >= 0) out.push({ row: j, raw: la.raw[i * la.k + c], norm: la.norm[i * la.k + c] });
  }
  return out;
}

export interface FusedRow extends Fused { row: number; parts: Record<string, PairPart> }

/** Candidates: the union of i's stored neighbours in the weighted layers. Sorted by score, then coverage, then row. */
export function fusedNeighbours(layers: LayerData[], i: number, weights: Record<string, number>, limit = 50): FusedRow[] {
  const cand = new Set<number>();
  for (const la of layers) if ((weights[la.key] ?? 1) > 0 && hasData(la, i)) for (const n of neighboursOf(la, i)) cand.add(n.row);
  const rows: FusedRow[] = [];
  for (const j of cand) {
    const { parts, fused } = comparePair(layers, i, j, weights);
    if (fused.score !== null) rows.push({ row: j, parts, ...fused });
  }
  return rows.sort((a, b) => (b.score! - a.score!) || (b.coverage - a.coverage) || (a.row - b.row)).slice(0, limit);
}

export interface RankRow { row: number; score: number; layers: string[] }

/** Reciprocal rank fusion of i's neighbour lists; a layer without data for i contributes nothing. */
export function rankFusion(layers: LayerData[], i: number, limit = 50, k = 60): { rows: RankRow[]; used: string[] } {
  const score = new Map<number, number>(), seen = new Map<number, string[]>();
  const used: string[] = [];
  for (const la of layers) {
    if (!hasData(la, i)) continue;
    used.push(la.key);
    neighboursOf(la, i).forEach((n, r) => {
      score.set(n.row, (score.get(n.row) ?? 0) + 1 / (k + r + 1));
      seen.set(n.row, [...(seen.get(n.row) ?? []), la.key]);
    });
  }
  const rows = [...score.entries()].sort((a, b) => (b[1] - a[1]) || (a[0] - b[0])).slice(0, limit)
    .map(([row, s]) => ({ row, score: s, layers: seen.get(row)! }));
  return { rows, used };
}

export const layerHas = hasData;
