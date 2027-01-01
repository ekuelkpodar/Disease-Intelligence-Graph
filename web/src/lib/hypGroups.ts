// One card per drug on the hypotheses page. Network proximity gives near-identical scores to a drug against a
// disease and its MONDO parents and subtypes, so a list sorted by score repeats one drug many times. Grouping
// keeps the first row of each drug in the order the rows arrive (so the current sort decides which disease
// leads) and hangs the rest under it. Nothing is dropped and no score is combined.
export interface HypGroup<T> { lead: T; others: T[] }

export function groupByDrug<T>(rows: readonly T[], drugOf: (r: T) => string): HypGroup<T>[] {
  const at = new Map<string, HypGroup<T>>();
  const out: HypGroup<T>[] = [];
  for (const r of rows) {
    const k = drugOf(r), g = at.get(k);
    if (g) g.others.push(r);
    else { const n = { lead: r, others: [] as T[] }; at.set(k, n); out.push(n); }
  }
  return out;
}
