// In-browser network analyses for the GWAS module builder and the reticulotype sandbox. Runs in a Web Worker so
// the page stays responsive. Nothing here makes a network request: the worker receives the interactome and gene
// sets from the page and posts results back. User input never leaves the browser.
//
// Methods mirror dig/netsci/common.py: degree-binned random gene sets (bins merged until >= 100 nodes), largest
// connected component (Menche 2015), closest-distance proximity (Guney 2016). The random generator is seeded so a
// run is reproducible; fewer permutations than the Python reports, so z-scores differ slightly.

interface Net { n: number; off: Int32Array; nbr: Int32Array; deg: Int32Array; binOf: Int32Array; bins: Int32Array[] }
let net: Net | null = null;
const UNREACH = 127;

function build(edges: Uint16Array, n: number): Net {
  const deg = new Int32Array(n);
  for (let k = 0; k < edges.length; k++) deg[edges[k]]++;
  const off = new Int32Array(n + 1);
  for (let i = 0; i < n; i++) off[i + 1] = off[i] + deg[i];
  const fill = off.slice(0, n), nbr = new Int32Array(off[n]);
  for (let k = 0; k < edges.length; k += 2) {
    const a = edges[k], b = edges[k + 1];
    nbr[fill[a]++] = b;
    nbr[fill[b]++] = a;
  }
  const order = Array.from({ length: n }, (_, i) => i).sort((a, b) => deg[a] - deg[b] || a - b);
  const binOf = new Int32Array(n), bins: number[][] = [];
  let cur: number[] = [], i = 0;
  while (i < n) {
    let j = i;
    while (j < n && deg[order[j]] === deg[order[i]]) j++;
    for (let k = i; k < j; k++) cur.push(order[k]);
    i = j;
    if (cur.length >= 100) { bins.push(cur); cur = []; }
  }
  if (cur.length) { if (bins.length) bins[bins.length - 1].push(...cur); else bins.push(cur); }
  bins.forEach((b, k) => b.forEach((x) => (binOf[x] = k)));
  return { n, off, nbr, deg, binOf, bins: bins.map((b) => Int32Array.from(b)) };
}

function rng(seed: number) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

function randomSet(set: Int32Array, r: () => number): Int32Array {
  const N = net!, out = new Int32Array(set.length), used = new Set<number>();
  for (let k = 0; k < set.length; k++) {
    const pool = N.bins[N.binOf[set[k]]];
    let x: number, tries = 0;
    do { x = pool[Math.floor(r() * pool.length)]; } while (used.has(x) && ++tries < 50);
    used.add(x);
    out[k] = x;
  }
  return out;
}

function lcc(set: Int32Array): number {
  const N = net!, inSet = new Set(set), seen = new Set<number>();
  let best = 0;
  for (const s of set) {
    if (seen.has(s)) continue;
    let size = 0;
    const stack = [s];
    seen.add(s);
    while (stack.length) {
      const x = stack.pop()!;
      size++;
      for (let k = N.off[x]; k < N.off[x + 1]; k++) {
        const y = N.nbr[k];
        if (inSet.has(y) && !seen.has(y)) { seen.add(y); stack.push(y); }
      }
    }
    best = Math.max(best, size);
  }
  return best;
}

function bfs(set: Int32Array): Int8Array {
  const N = net!, D = new Int8Array(N.n).fill(UNREACH);
  let frontier: number[] = [];
  for (const s of set) { D[s] = 0; frontier.push(s); }
  let d = 0;
  while (frontier.length && d < 100) {
    d++;
    const next: number[] = [];
    for (const x of frontier) for (let k = N.off[x]; k < N.off[x + 1]; k++) {
      const y = N.nbr[k];
      if (D[y] === UNREACH) { D[y] = d; next.push(y); }
    }
    frontier = next;
  }
  return D;
}

const meanSd = (v: number[]) => {
  const m = v.reduce((a, b) => a + b, 0) / v.length;
  const sd = Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / Math.max(v.length - 1, 1));
  return [m, sd];
};

function moduleTest(set: Int32Array, nPerm: number, seed: number) {
  const r = rng(seed), obs = lcc(set), rand: number[] = [];
  for (let k = 0; k < nPerm; k++) rand.push(lcc(randomSet(set, r)));
  const [m, sd] = meanSd(rand);
  return { n: set.length, lcc: obs, lccRandom: m, z: sd > 0 ? (obs - m) / sd : null, p: (rand.filter((x) => x >= obs).length + 1) / (nPerm + 1), nPerm };
}

/** Closest distance from each gene set in `targets` to the user set, with a null from random versions of the user
 *  set (degree-matched). Returns [d_c, z] per target set. */
function proximityTo(user: Int32Array, targets: Int32Array[], nPerm: number, seed: number) {
  const r = rng(seed), obs = bfs(user), rand: Int8Array[] = [];
  for (let k = 0; k < nPerm; k++) rand.push(bfs(randomSet(user, r)));
  const dc = (D: Int8Array, t: Int32Array) => { let s = 0, c = 0; for (const x of t) if (D[x] !== UNREACH) { s += D[x]; c++; } return c ? s / c : Infinity; };
  return targets.map((t) => {
    const o = dc(obs, t);
    const [m, sd] = meanSd(rand.map((D) => dc(D, t)));
    return [o, sd > 0 ? (o - m) / sd : 0];
  });
}

type Msg =
  | { type: "init"; edges: Uint16Array; n: number }
  | { type: "module"; id: number; set: number[]; nPerm: number; seed: number }
  | { type: "sandbox"; id: number; set: number[]; nPerm: number; seed: number; endo: Record<string, number[]>; diseases: number[][] };

self.onmessage = (e: MessageEvent<Msg>) => {
  const m = e.data;
  if (m.type === "init") { net = build(m.edges, m.n); (self as unknown as Worker).postMessage({ type: "ready" }); return; }
  if (!net) return;
  const set = Int32Array.from(new Set(m.set));
  if (m.type === "module") {
    (self as unknown as Worker).postMessage({ type: "result", id: m.id, result: moduleTest(set, m.nPerm, m.seed) });
  } else if (m.type === "sandbox") {
    const mod = set.length >= 2 ? moduleTest(set, m.nPerm, m.seed) : null;
    const keys = Object.keys(m.endo);
    const all = [...keys.map((k) => Int32Array.from(m.endo[k])), ...m.diseases.map((g) => Int32Array.from(g))];
    const prox = set.length ? proximityTo(set, all, m.nPerm, m.seed + 1) : [];
    const user = new Set(set);
    const shared = m.diseases.map((g) => g.reduce((a, x) => a + (user.has(x) ? 1 : 0), 0));
    (self as unknown as Worker).postMessage({ type: "result", id: m.id, result: {
      module: mod, endo: keys.map((k, i) => [k, ...prox[i]]),
      diseases: m.diseases.map((_, i) => [i, ...prox[keys.length + i], shared[i]]),
    } });
  }
};
