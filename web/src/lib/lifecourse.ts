// Life-course view (v3 Phase 6): pure helpers over v3/lifecourse.json.gz (dig/web_v3.py lifecourse_payload).
// A code's state is its community in each age layer; -1 means it has no comorbidity link in that layer.
import type { Lifecourse } from "./data";

export const OTHER = -2; // row for communities too small to be reported (fewer than min_codes codes)

export interface Row { id: number; codes: number; perAge: number[]; first: number; trajectory: boolean; run: number }
export interface Flow { age: number; from: number; to: number; n: number }

/** Reported communities ordered by the first age layer they appear in, then by size; then one row for the rest. */
export function rows(d: Lifecourse): Row[] {
  const reported = new Set(d.communities.map((c) => c.id));
  const out: Row[] = d.communities.map((c) => ({ id: c.id, codes: c.codes, perAge: c.per_age, first: c.per_age.findIndex((n) => n > 0),
    trajectory: c.trajectory, run: c.run }));
  out.sort((a, b) => a.first - b.first || b.codes - a.codes || a.id - b.id);
  const per = d.ages.map(() => 0), seen = new Set<string>();
  for (const [icd, , , v] of d.codes) v.forEach((c, i) => { if (c >= 0 && !reported.has(c)) { per[i]++; seen.add(icd); } });
  if (seen.size) out.push({ id: OTHER, codes: seen.size, perAge: per, first: per.findIndex((n) => n > 0), trajectory: false, run: 0 });
  return out;
}

/** The row a community id is drawn on. */
export const rowOf = (d: Lifecourse, c: number) => (c < 0 ? null : d.communities.some((x) => x.id === c) ? c : OTHER);

/** Codes that are in community `c` in one age layer and in a different community in the next (out) or previous (in). */
export function flows(d: Lifecourse, c: number): Flow[] {
  const m = new Map<string, Flow>();
  const add = (age: number, from: number, to: number) => {
    const k = `${age}|${from}|${to}`, f = m.get(k);
    if (f) f.n++; else m.set(k, { age, from, to, n: 1 });
  };
  for (const [, , , v] of d.codes)
    for (let i = 0; i + 1 < v.length; i++) {
      const a = rowOf(d, v[i]), b = rowOf(d, v[i + 1]);
      if (a === null || b === null || a === b) continue;
      if (a === c || b === c) add(i, a, b);
    }
  return [...m.values()].sort((x, y) => x.age - y.age || y.n - x.n);
}

/** Codes of community `c` per age layer, split into those already there in the previous layer and those entering. */
export function membersByAge(d: Lifecourse, c: number): { age: number; staying: number[]; entering: number[] }[] {
  const out = d.ages.map((_, age) => ({ age, staying: [] as number[], entering: [] as number[] }));
  d.codes.forEach(([, , , v], k) => v.forEach((x, i) => {
    if (rowOf(d, x) !== c) return;
    (i > 0 && rowOf(d, v[i - 1]) === c ? out[i].staying : out[i].entering).push(k);
  }));
  return out.filter((o) => o.staying.length + o.entering.length > 0);
}

/** Index of the code matching a query: exact ICD code first, then code prefix, then a word in the label. */
export function findCode(d: Lifecourse, q: string): number {
  const s = q.trim().toLowerCase().split(/\s|—|·/)[0];
  if (!s) return -1;
  const exact = d.codes.findIndex((c) => c[0].toLowerCase() === s);
  if (exact >= 0) return exact;
  const full = q.trim().toLowerCase();
  return d.codes.findIndex((c) => c[0].toLowerCase().startsWith(s) || (full.length > 2 && c[1].toLowerCase().includes(full)));
}
