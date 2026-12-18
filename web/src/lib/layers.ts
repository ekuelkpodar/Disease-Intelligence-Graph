// Adapters from the entity files to the layer stack (components/LayerStack.tsx). A layer is one kind of link an
// entity has (genes, phenotypes, drugs, ...). Counts come from the build's own totals where the file has them
// (the disease fingerprint, per-evidence totals); the nodes are the links the entity file lists, strongest first.
// Predictions (repurposing hypotheses, DIAMOnD, link prediction) are never a layer here: they are not graph edges.
import { EVIDENCE, type Disease, type Drug, type Evidence, type Gene, type Row } from "./data";
import { href } from "./router";

export interface StackNode { id: string; name: string; ev: Evidence; score: number | null; rels: string[]; sources: string[]; flag?: "contra" }
export type Counts = [number, number, number, number];           // curated, statistical, text-mined, predicted
export interface StackLayer {
  key: string; label: string; counts: Counts; total: number; nodes: StackNode[];
  /** where the full table for this layer lives */
  more?: { href: string; label: string };
}

export const LAYER_LABEL: Record<string, string> = {
  genes: "Genes", phenotypes: "Phenotypes", drugs: "Drugs", epigenome: "Epigenome (CpG)", molecules: "Ions / metabolites",
  signals: "Diagnostic signals", pathogens: "Pathogens", anatomy: "Anatomy",
};

const RANK: Record<string, number> = { curated: 0, statistical: 1, text_mined: 2, predicted: 3 };

/** One node per linked entity: the strongest evidence type wins, every relation is kept for the tooltip. */
export function nodesOf(rows: Row[], flag?: (r: Row) => boolean): StackNode[] {
  const m = new Map<string, StackNode>();
  for (const r of rows) {
    const cur = m.get(r[0]);
    if (!cur) { m.set(r[0], { id: r[0], name: r[1], ev: r[3], score: r[4], rels: [r[2]], sources: [...r[5]], ...(flag?.(r) ? { flag: "contra" as const } : {}) }); continue; }
    if (!cur.rels.includes(r[2])) cur.rels.push(r[2]);
    for (const s of r[5]) if (!cur.sources.includes(s)) cur.sources.push(s);
    if (RANK[r[3]] < RANK[cur.ev]) { cur.ev = r[3]; cur.score = r[4]; }
    if (flag?.(r)) cur.flag = "contra";
  }
  return [...m.values()];
}

export function countsOf(nodes: StackNode[]): Counts {
  const c: Counts = [0, 0, 0, 0];
  for (const n of nodes) c[EVIDENCE.indexOf(n.ev)]++;
  return c;
}
const sum = (c: Counts) => c[0] + c[1] + c[2] + c[3];
const fromTotals = (t: Partial<Record<Evidence, number>>): Counts => EVIDENCE.map((e) => t[e] ?? 0) as Counts;

function layer(key: string, label: string, rows: Row[], counts?: Counts, more?: StackLayer["more"], flag?: (r: Row) => boolean): StackLayer {
  const nodes = nodesOf(rows, flag);
  const c = counts && sum(counts) > 0 ? counts : countsOf(nodes);
  return { key, label, counts: c, total: Math.max(sum(c), nodes.length), nodes, more };
}

export function diseaseLayers(d: Disease): StackLayer[] {
  const tab = (t: string, label: string) => ({ href: href("disease", d.id, { tab: t }), label });
  const rows: Record<string, [Row[], StackLayer["more"]]> = {
    genes: [d.genes, tab("genes", "Open the Genes & module tab")],
    phenotypes: [d.phenotypes, tab("phenotypes", "Open the Phenotypes tab")],
    drugs: [[...d.drugs.approved, ...d.drugs.trials, ...d.drugs.offLabel, ...d.drugs.contraindicated], tab("treatments", "Open the Treatments tab")],
    epigenome: [d.cpg, tab("evidence", "Open the Evidence tab")],
    molecules: [d.molecules, tab("evidence", "Open the Evidence tab")],
    signals: [d.signals, tab("evidence", "Open the Evidence tab")],
    pathogens: [d.pathogens, tab("evidence", "Open the Evidence tab")],
    anatomy: [d.anatomy, tab("evidence", "Open the Evidence tab")],
  };
  const keys = [...new Set([...Object.keys(d.fp), ...Object.keys(rows)])].filter((k) => rows[k]);
  return keys.map((k) => layer(k, LAYER_LABEL[k] ?? k, rows[k][0], d.fp[k] as Counts | undefined, rows[k][1],
    k === "drugs" ? (r) => r[2] === "CONTRAINDICATED_FOR" : undefined));
}

export function geneLayers(g: Gene): StackLayer[] {
  const tab = (t: string, label: string) => ({ href: href("gene", g.id, { tab: t }), label });
  const inter = layer("interactions", "Protein interactions", g.interactors, undefined, tab("interactions", "Open the Interactions tab"));
  inter.total = Math.max(inter.total, g.nInteractors);
  return [
    layer("diseases", "Diseases", g.diseases, fromTotals(g.diseaseTotals), tab("diseases", "Open the Diseases tab")),
    layer("drugs", "Drugs", g.drugs, undefined, tab("drugs", "Open the Drugs tab")),
    inter,
    layer("pathways", "Pathways", g.pathways, undefined, tab("pathways", "Open the Pathways tab")),
  ];
}

export function drugLayers(d: Drug): StackLayer[] {
  const tab = (t: string, label: string) => ({ href: href("drug", d.id, { tab: t }), label });
  const ind = tab("indications", "Open the Indications tab");
  return [
    layer("targets", "Targets", d.targets, undefined, tab("targets", "Open the Targets tab")),
    layer("approved", "Approved for", d.indications.approved, undefined, ind),
    layer("trials", "In clinical trials for", d.indications.trials, undefined, ind),
    layer("offLabel", "Off-label use", d.indications.offLabel, undefined, ind),
    layer("contraindicated", "Contraindicated for", d.indications.contraindicated, undefined, ind, () => true),
  ];
}

// ------------------------------------------------------------------ geometry (pure, tested through the e2e fixtures)
export type Mode = "iso" | "flat" | "slab";
export interface Disc { key: string; i: number; cx: number; cy: number; rx: number; ry: number; mode: Mode; empty: boolean; label: string }
export interface Pt { key: string; layer: string; i: number; node: StackNode; x: number; y: number; hx: number; hy: number; size: number;
  label: { x: number; anchor: "start" | "end" } | null }

const GOLDEN = Math.PI * (3 - Math.sqrt(5));
export const CAP: Record<Mode, number> = { iso: 36, flat: 140, slab: 0 };

/** Where each layer's disc sits. No selection: a stack of tilted discs, one per row of height `row`.
 *  With a selection: that layer opens into a top-down circle and the others fold into thin slabs above and below. */
/** Row heights of the closed stack: a layer with no evidence gets a short row, so the layers that have links are
 *  not pushed off the screen by empty ones. The total stays near 460 px when most layers have evidence. */
export const EMPTY_ROW = 40;
export function rowHeights(layers: StackLayer[]): number[] {
  const empty = layers.filter((l) => l.total === 0).length, full = layers.length - empty;
  const row = full ? Math.max(68, Math.min(140, Math.ceil((460 - empty * EMPTY_ROW) / full))) : 0;
  return layers.map((l) => (l.total === 0 ? EMPTY_ROW : row));
}

export function discs(layers: StackLayer[], sel: string | null, W: number, row: number | number[]): Disc[] {
  const rows = Array.isArray(row) ? row : layers.map(() => row);
  const tops: number[] = []; let acc = 0;
  for (const r of rows) { tops.push(acc); acc += r; }
  const n = layers.length, H = acc, cx = W / 2;
  const s = layers.findIndex((l) => l.key === sel);
  return layers.map((l, i) => {
    const base = { key: l.key, i, empty: l.total === 0, label: l.label };
    if (s < 0) {
      const rx = Math.max(60, Math.min(W / 2 - 14, 330));
      return { ...base, cx, cy: tops[i] + rows[i] / 2, rx, ry: Math.min(rows[i] * 0.4, rx * 0.2), mode: "iso" as const };
    }
    const GAP = 14, top = 10 + s * GAP, bot = H - 10 - (n - 1 - s) * GAP;
    if (i === s) {
      const r = Math.max(40, Math.min(W / 2 - 14, (bot - top) / 2 - 6));
      return { ...base, cx, cy: (top + bot) / 2, rx: r, ry: r, mode: "flat" as const };
    }
    return { ...base, cx, cy: i < s ? 12 + i * GAP : H - 12 - (n - 1 - i) * GAP, rx: Math.max(50, Math.min(110, W / 2 - 112)), ry: 6, mode: "slab" as const };
  });
}

/** Node positions on a disc. Tilted disc: a sunflower spiral, strongest link nearest the hub. Open disc: one wedge
 *  per evidence type (curated first, clockwise from the top), strongest nearest the hub within each wedge. */
export function place(l: StackLayer, d: Disc, on: Set<Evidence>): Pt[] {
  const nodes = l.nodes.filter((n) => on.has(n.ev)).slice(0, CAP[d.mode]);
  const sc = nodes.map((n) => n.score).filter((x): x is number => x !== null);
  const lo = Math.min(...sc), hi = Math.max(...sc);
  const t = (n: StackNode) => (n.score === null ? 0 : hi > lo ? (n.score - lo) / (hi - lo) : 0.5);
  const [sMin, sMax] = d.mode === "flat" ? [38, 150] : [22, 80];
  const pts: Pt[] = [];
  const push = (n: StackNode, r: number, a: number) => pts.push({
    key: `${l.key}|${n.id}`, layer: l.key, i: d.i, node: n, x: d.cx + r * d.rx * Math.cos(a), y: d.cy + r * d.ry * Math.sin(a),
    hx: d.cx, hy: d.cy, size: sMin + t(n) * (sMax - sMin), label: null });
  if (d.mode !== "flat") {
    nodes.forEach((n, k) => push(n, 0.14 + 0.78 * Math.sqrt((k + 0.5) / nodes.length), k * GOLDEN - Math.PI / 2));
    return pts;
  }
  const groups = EVIDENCE.map((e) => nodes.filter((n) => n.ev === e)).filter((g) => g.length);
  const weight = groups.map((g) => Math.max(g.length, nodes.length * 0.08));
  const W = weight.reduce((a, b) => a + b, 0);
  let a0 = -Math.PI / 2;
  groups.forEach((g, gi) => {
    const span = (weight[gi] / W) * 2 * Math.PI, pad = groups.length > 1 ? Math.min(0.12, span * 0.15) : 0;
    g.forEach((n, j) => push(n, 0.16 + 0.78 * Math.sqrt((j + 0.5) / g.length), a0 + pad + ((j * 0.618034) % 1) * (span - 2 * pad)));
    a0 += span;
  });
  // labels: largest first, drawn towards the hub so they stay inside the disc, skipped when they would overlap
  const boxes: [number, number, number, number][] = [];
  for (const p of [...pts].sort((a, b) => b.size - a.size)) {
    if (boxes.length >= 18) break;
    const w = Math.min(p.node.name.length, 22) * 5.7 + 10, right = p.x <= d.cx;
    const b: [number, number, number, number] = right ? [p.x + 7, p.y - 7, p.x + 7 + w, p.y + 7] : [p.x - 7 - w, p.y - 7, p.x - 7, p.y + 7];
    if (boxes.some((o) => b[0] < o[2] && o[0] < b[2] && b[1] < o[3] && o[1] < b[3])) continue;
    boxes.push(b);
    p.label = { x: right ? 8 : -8, anchor: right ? "start" : "end" };
  }
  return pts;
}

/** Start angle and span of each evidence wedge of an open disc (same arithmetic as place). */
export function wedges(l: StackLayer, on: Set<Evidence>): { ev: Evidence; a0: number; span: number; n: number }[] {
  const nodes = l.nodes.filter((n) => on.has(n.ev)).slice(0, CAP.flat);
  const groups = EVIDENCE.map((e) => ({ ev: e, n: nodes.filter((x) => x.ev === e).length })).filter((g) => g.n);
  const weight = groups.map((g) => Math.max(g.n, nodes.length * 0.08));
  const W = weight.reduce((a, b) => a + b, 0);
  let a0 = -Math.PI / 2;
  return groups.map((g, i) => { const span = (weight[i] / W) * 2 * Math.PI; const w = { ...g, a0, span }; a0 += span; return w; });
}
