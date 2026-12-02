// "Why is this connected?": the k best shortest paths through the protein interactome from a set of source
// genes (a drug's targets, or one gene) to a set of disease genes. Shortest = fewest interaction steps;
// among shortest paths, ranked by the geometric mean of their STRING scores, and only one path per
// (start gene, end gene) pair so the explainer shows different routes.
import type { InteractomeFull } from "./data";

export interface Hop { from: number; to: number; score: number }
export interface Path { nodes: number[]; hops: Hop[]; meanScore: number }

let adjCache: { I: InteractomeFull; start: Int32Array; nbr: Int32Array; sc: Float32Array } | null = null;

function adjacency(I: InteractomeFull) {
  if (adjCache?.I === I) return adjCache;
  const n = I.ids.length, m = I.edges.length / 2;
  const deg = new Int32Array(n + 1);
  for (let e = 0; e < m; e++) { deg[I.edges[2 * e]]++; deg[I.edges[2 * e + 1]]++; }
  const start = new Int32Array(n + 1);
  for (let i = 0; i < n; i++) start[i + 1] = start[i] + deg[i];
  const fill = start.slice(0, n);
  const nbr = new Int32Array(2 * m), sc = new Float32Array(2 * m);
  for (let e = 0; e < m; e++) {
    const a = I.edges[2 * e], b = I.edges[2 * e + 1], s = I.scores[e] / 255;
    nbr[fill[a]] = b; sc[fill[a]++] = s;
    nbr[fill[b]] = a; sc[fill[b]++] = s;
  }
  adjCache = { I, start, nbr, sc };
  return adjCache;
}

export function topPaths(I: InteractomeFull, sources: number[], targets: number[], k = 3, maxLen = 6): Path[] {
  if (!sources.length || !targets.length) return [];
  const { start, nbr, sc } = adjacency(I);
  const n = I.ids.length;
  const dist = new Int16Array(n).fill(-1);
  let frontier = [...new Set(sources)];
  frontier.forEach((s) => (dist[s] = 0));
  const tset = new Set(targets);
  let found = frontier.filter((s) => tset.has(s));
  for (let d = 0; !found.length && frontier.length && d < maxLen; d++) {
    const next: number[] = [];
    for (const u of frontier) for (let j = start[u]; j < start[u + 1]; j++) {
      const v = nbr[j];
      if (dist[v] < 0) { dist[v] = d + 1; next.push(v); }
    }
    frontier = next;
    found = next.filter((v) => tset.has(v));
  }
  if (!found.length) return [];
  // enumerate shortest paths backwards from each reached disease gene (capped)
  const out: Path[] = [];
  const edgeScore = (a: number, b: number) => {
    for (let j = start[a]; j < start[a + 1]; j++) if (nbr[j] === b) return sc[j];
    return 0;
  };
  for (const t of found) {
    const stack: number[][] = [[t]];
    let budget = 400;
    while (stack.length && budget-- > 0) {
      const p = stack.pop()!;
      const u = p[p.length - 1];
      if (dist[u] === 0) {
        const nodes = [...p].reverse();
        const hops = nodes.slice(1).map((v, i) => ({ from: nodes[i], to: v, score: edgeScore(nodes[i], v) }));
        const meanScore = hops.length ? Math.exp(hops.reduce((a, h) => a + Math.log(Math.max(h.score, 1e-3)), 0) / hops.length) : 1;
        out.push({ nodes, hops, meanScore });
        continue;
      }
      for (let j = start[u]; j < start[u + 1]; j++) if (dist[nbr[j]] === dist[u] - 1) stack.push([...p, nbr[j]]);
    }
  }
  const best = new Map<string, Path>();
  for (const p of out.sort((a, b) => b.meanScore - a.meanScore)) {
    const key = `${p.nodes[0]}-${p.nodes[p.nodes.length - 1]}`;
    if (!best.has(key)) best.set(key, p);
  }
  return [...best.values()].slice(0, k);
}
