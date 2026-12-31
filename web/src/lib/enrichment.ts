// Pathway enrichment map (roadmap R9 item 2): pure helpers over v3/enrichment/<disease>.json.gz
// (dig/web_v3.py enrichment_payload). Nothing here computes a statistic; it only places what the file holds.
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from "d3-force";
import type { Enrichment } from "./data";

export interface Placed { i: number; id: string; name: string; size: number; overlap: number; expected: number; q: number;
  group: number; genes: string[]; x: number; y: number; r: number }

export const TICKS = 200;

/** Drawing height for a number of pathways: a small map does not need a tall empty box. */
export const heightFor = (n: number) => (n <= 6 ? 220 : n <= 16 ? 320 : 420);

/** Radius from the number of disease genes in the pathway (area is proportional to the count). */
export const radius = (overlap: number, max: number) => 6 + 16 * Math.sqrt(overlap / Math.max(max, 1));

/** Positions from a force layout run for a fixed number of steps. The start is a circle in file order and d3-force
 *  uses its own fixed random source, so the same file always gives the same picture. */
export function place(d: Enrichment, w: number, h: number): Placed[] {
  const max = Math.max(1, ...d.nodes.map((n) => n[3]));
  const nodes: Placed[] = d.nodes.map((n, i) => {
    const a = (2 * Math.PI * i) / Math.max(d.nodes.length, 1);
    return { i, id: n[0], name: n[1], size: n[2], overlap: n[3], expected: n[4], q: n[5], group: n[6], genes: n[7],
      x: w / 2 + (w / 3) * Math.cos(a), y: h / 2 + (h / 3) * Math.sin(a), r: radius(n[3], max) };
  });
  const links = d.links.map(([a, b, c]) => ({ source: a, target: b, c }));
  const sim = forceSimulation(nodes)
    .force("link", forceLink(links).distance(84).strength((l) => 0.3 + 0.5 * (l as { c: number }).c))
    .force("charge", forceManyBody().strength(-260))
    .force("collide", forceCollide<Placed>().radius((n) => n.r + 10))
    .force("center", forceCenter(w / 2, h / 2))
    .force("x", forceX(w / 2).strength(0.05)).force("y", forceY(h / 2).strength(0.12))
    .stop();
  for (let t = 0; t < TICKS; t++) sim.tick();
  for (const n of nodes) { n.x = Math.min(w - n.r - 2, Math.max(n.r + 2, n.x)); n.y = Math.min(h - n.r - 2, Math.max(n.r + 2, n.y)); }
  return nodes;
}

/** Groups of overlapping pathways, largest first: group number -> node positions in file order. */
export function groups(d: Enrichment): Map<number, number[]> {
  const m = new Map<number, number[]>();
  d.nodes.forEach((n, i) => m.set(n[6], [...(m.get(n[6]) ?? []), i]));
  return new Map([...m].sort((a, b) => b[1].length - a[1].length || a[0] - b[0]));
}

/** q as text: never "0". */
export const qText = (q: number) => (q < 1e-300 ? "below 1e-300" : q < 0.001 ? q.toExponential(1) : q.toFixed(3));
