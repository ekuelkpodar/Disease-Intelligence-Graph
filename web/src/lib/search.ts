// Search across diseases, genes, drugs, phenotypes and pathways.
// Ranking: exact > prefix > word-prefix > substring, on names and synonyms; disease cross-references
// (OMIM:125853, ORPHA:..., ICD10CM:E11) resolve through xrefs.json; when nothing matches literally, a
// typo-tolerant pass compares the query with the same-length prefix of each name (Damerau-Levenshtein,
// 1 edit for 4-7 characters, 2 for longer), so "alzhiemer" finds Alzheimer disease.
import { searchIndex, xrefs, type SearchIndex } from "./data";
import type { EntityPage } from "./router";

export interface Hit { id: string; name: string; kind: EntityPage; detail: string; via?: string; score: number }

const KIND_LABEL: Record<EntityPage, string> = {
  disease: "disease", gene: "gene", drug: "drug", phenotype: "phenotype", pathway: "pathway",
};
export const kindLabel = (k: EntityPage) => KIND_LABEL[k];

let idx: SearchIndex | null = null;
let loading: Promise<SearchIndex> | null = null;
let lower: { d: string[]; dsyn: string[][]; g: string[]; gn: string[]; c: string[]; p: string[]; w: string[] } | null = null;

export function loadSearch(): Promise<SearchIndex> {
  loading ??= searchIndex().then((ix) => {
    idx = ix;
    lower = {
      d: ix.d.names.map((s) => s.toLowerCase()), dsyn: ix.d.syn.map((a) => a.map((s) => s.toLowerCase())),
      g: ix.g.sym.map((s) => s.toLowerCase()), gn: ix.g.name.map((s) => s.toLowerCase()),
      c: ix.c.names.map((s) => s.toLowerCase()), p: ix.p.names.map((s) => s.toLowerCase()),
      w: ix.w.names.map((s) => s.toLowerCase()),
    };
    return ix;
  });
  return loading;
}
export const searchReady = () => idx !== null;

/** Literal match score for one string (0 = no match). */
function literal(s: string, q: string): number {
  if (s === q) return 100;
  if (s.startsWith(q)) return 80 - s.length / 200;
  const k = s.indexOf(q);
  if (k > 0 && /[\s\-,(/]/.test(s[k - 1])) return 65 - s.length / 200; // starts a word
  if (k > 0) return 40 - s.length / 200;
  return 0;
}

/** Damerau-Levenshtein (optimal string alignment) with early exit above `max`. */
export function dl(a: string, b: string, max: number): number {
  const n = a.length, m = b.length;
  if (Math.abs(n - m) > max) return max + 1;
  let prev2 = new Array(m + 1).fill(0), prev = Array.from({ length: m + 1 }, (_, j) => j), cur = new Array(m + 1).fill(0);
  for (let i = 1; i <= n; i++) {
    cur[0] = i;
    let rowMin = cur[0];
    for (let j = 1; j <= m; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) cur[j] = Math.min(cur[j], prev2[j - 2] + 1);
      rowMin = Math.min(rowMin, cur[j]);
    }
    if (rowMin > max) return max + 1;
    [prev2, prev, cur] = [prev, cur, prev2];
  }
  return prev[m];
}

const CURIE = /^([a-z][a-z0-9.]*):\s*(\S+)$/i;

export async function search(qRaw: string, limit = 12): Promise<Hit[]> {
  const ix = await loadSearch();
  const L = lower!;
  const q = qRaw.trim().toLowerCase().replace(/\s+/g, " ");
  if (q.length < 2) return [];
  const out: Hit[] = [];
  const cat = (i: number) => ix.categories[ix.d.cat[i]].replace(/_/g, " ");

  // identifiers first
  const m = CURIE.exec(qRaw.trim());
  if (m) {
    const id = `${m[1].toUpperCase()}:${m[2]}`;
    const di = ix.d.ids.indexOf(id);
    if (di >= 0) out.push({ id, name: ix.d.names[di], kind: "disease", detail: cat(di), score: 200 });
    const hp = ix.p.ids.indexOf(id);
    if (hp >= 0) out.push({ id, name: ix.p.names[hp], kind: "phenotype", detail: id, score: 200 });
    const xr = await xrefs();
    const xi = xr[id.toUpperCase()];
    if (xi !== undefined) out.push({ id: ix.d.ids[xi], name: ix.d.names[xi], kind: "disease", detail: cat(xi), via: id, score: 190 });
    if (out.length) return out.slice(0, limit);
  }
  const up = qRaw.trim().toUpperCase();
  if (/^ENSG\d+$/.test(up) || /^CHEMBL\d+$/.test(up)) {
    const gi = ix.g.ids.indexOf(up), ci = ix.c.ids.indexOf(up);
    if (gi >= 0) out.push({ id: up, name: ix.g.sym[gi], kind: "gene", detail: ix.g.name[gi], score: 200 });
    if (ci >= 0) out.push({ id: up, name: ix.c.names[ci], kind: "drug", detail: up, score: 200 });
    return out;
  }

  // literal pass
  for (let i = 0; i < L.d.length; i++) {
    let s = literal(L.d[i], q), via: string | undefined;
    if (s < 80) for (let k = 0; k < L.dsyn[i].length; k++) {
      const t = literal(L.dsyn[i][k], q) - 8;
      if (t > s) { s = t; via = ix.d.syn[i][k]; }
    }
    if (s > 0) out.push({ id: ix.d.ids[i], name: ix.d.names[i], kind: "disease", detail: cat(i), via,
      score: s + (ix.d.core[i] ? 6 : 0) });
  }
  for (let i = 0; i < L.g.length; i++) {
    const s = L.g[i] === q ? 110 : literal(L.g[i], q) * 0.9;
    const t = literal(L.gn[i], q) * 0.6;
    if (s > 0 || t > 0) out.push({ id: ix.g.ids[i], name: ix.g.sym[i], kind: "gene", detail: ix.g.name[i], score: Math.max(s, t) });
  }
  const simple = (key: "c" | "p" | "w", kind: EntityPage, w: number) => {
    const names = L[key];
    for (let i = 0; i < names.length; i++) {
      const s = literal(names[i], q) * w;
      if (s > 0) out.push({ id: ix[key].ids[i], name: ix[key].names[i], kind, detail: ix[key].ids[i], score: s });
    }
  };
  simple("c", "drug", 0.95);
  simple("p", "phenotype", 0.8);
  simple("w", "pathway", 0.75);

  // typo-tolerant pass when the literal pass found little
  if (out.length < 5 && q.length >= 4) {
    const max = q.length >= 8 ? 2 : 1;
    const fuzzy = (names: string[], kind: EntityPage, get: (i: number) => [string, string, string]) => {
      for (let i = 0; i < names.length; i++) {
        const s = names[i];
        if (s.length < q.length - max) continue;
        const d = Math.min(dl(q, s.slice(0, q.length), max), dl(q, s.slice(0, q.length + 1), max));
        if (d <= max) { const [id, name, detail] = get(i); out.push({ id, name, kind, detail, via: "spelling", score: 30 - 8 * d - s.length / 200 }); }
      }
    };
    fuzzy(L.d, "disease", (i) => [ix.d.ids[i], ix.d.names[i], cat(i)]);
    fuzzy(L.g, "gene", (i) => [ix.g.ids[i], ix.g.sym[i], ix.g.name[i]]);
    fuzzy(L.c, "drug", (i) => [ix.c.ids[i], ix.c.names[i], ix.c.ids[i]]);
  }
  const seen = new Set<string>();
  return out.sort((a, b) => b.score - a.score).filter((h) => !seen.has(h.id) && !!seen.add(h.id)).slice(0, limit);
}
