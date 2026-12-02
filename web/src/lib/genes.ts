import type { Disease } from "./data";

export type Basis = { basis: "c" | "g" | "i"; l2g: number | null };

/** Disease genes with how they are linked: module genes if the disease was module-tested (curated, GWAS
 *  L2G >= l2gMin, or inherited from a subclass), plus direct curated/GWAS genes from the gene list. */
export function diseaseGeneBasis(d: Disease, l2gMin: number): Map<string, Basis> {
  const m = new Map<string, Basis>();
  if (d.module?.tested) for (const [id, , , , b, l2g] of d.module.genes) { if (b !== "D") m.set(id, { basis: b as Basis["basis"], l2g }); }
  for (const r of d.genes) {
    if (r[2] === "CAUSED_BY_GENE") m.set(r[0], { basis: "c", l2g: null });
    else if (r[2] === "GWAS_LOCUS" && (r[4] ?? 0) >= l2gMin && m.get(r[0])?.basis !== "c") m.set(r[0], { basis: "g", l2g: r[4] });
  }
  return m;
}

export function geneSymbols(d: Disease): Map<string, string> {
  const m = new Map<string, string>();
  if (d.module?.tested) for (const [id, sym] of d.module.genes) m.set(id, sym);
  for (const r of d.genes) m.set(r[0], r[1]);
  return m;
}
