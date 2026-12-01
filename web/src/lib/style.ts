// Visual tokens. Palette = dataviz reference palette (validated light-mode categorical order).
// Categorical hues are assigned in fixed slot order and never generated; anything past the slots
// folds into neutral "other".

export const CAT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const OTHER = "#b9b9b9";
export const SEQ = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0",
  "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"];
export const DIVERGING = { neg: "#257de0", mid: "#efefef", pos: "#ec4647" };
export const INK = "#191919";
export const INK2 = "#666666";

// Relation groups in the explorer: 8 groups -> 8 categorical slots, fixed order.
export const GROUP_STYLE: Record<string, { label: string; color: string }> = {
  genes: { label: "Genes", color: CAT[0] },
  phenotypes: { label: "Symptoms / phenotypes", color: CAT[1] },
  drugs: { label: "Drugs", color: CAT[2] },
  signals: { label: "Diagnostic signals", color: CAT[3] },
  metabolites: { label: "Metabolites / lipids / ions", color: CAT[4] },
  pathogens: { label: "Pathogens", color: CAT[5] },
  anatomy: { label: "Organs / tissues", color: CAT[6] },
  cpg: { label: "CpG sites (EWAS)", color: CAT[7] },
};

// Evidence type -> edge dash pattern (SVG stroke-dasharray). Curated = solid.
export const EVIDENCE_DASH: Record<string, string> = {
  curated: "",
  statistical: "6 4",
  text_mined: "8 3 2 3",
  predicted: "1.5 3.5",
};
export const EVIDENCE_LABEL: Record<string, string> = {
  curated: "curated (solid)",
  statistical: "statistical (dashed)",
  text_mined: "text-mined (dash-dot)",
  predicted: "predicted (dotted)",
};

export function seqColor(t: number): string {
  const i = Math.max(0, Math.min(SEQ.length - 1, Math.round(t * (SEQ.length - 1))));
  return SEQ[i];
}

/** Diverging blue (<0) - gray - red (>0), symmetric around 0 with limit `lim`. */
export function divColor(v: number, lim: number): string {
  const t = Math.max(-1, Math.min(1, v / lim));
  const mix = (a: string, b: string, f: number) => {
    const pa = [1, 3, 5].map((k) => parseInt(a.slice(k, k + 2), 16));
    const pb = [1, 3, 5].map((k) => parseInt(b.slice(k, k + 2), 16));
    return "#" + pa.map((x, k) => Math.round(x + (pb[k] - x) * f).toString(16).padStart(2, "0")).join("");
  };
  return t < 0 ? mix(DIVERGING.mid, DIVERGING.neg, -t) : mix(DIVERGING.mid, DIVERGING.pos, t);
}

export const pretty = (s: string) => s.replace(/_/g, " ");
export const fmt = (n: number, d = 0) => n.toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
