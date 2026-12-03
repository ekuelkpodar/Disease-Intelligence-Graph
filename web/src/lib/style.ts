// Visual tokens. Palette = dataviz reference palette (validated light-mode categorical order).
// Categorical hues are assigned in fixed slot order and never generated; anything past the slots folds into
// neutral "other". ACCENT is the darker step of the blue ramp so text and links meet WCAG AA (4.5:1) on white.

export const CAT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const OTHER = "#b9b9b9";
export const SEQ = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0",
  "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"];
export const DIVERGING = { neg: "#257de0", mid: "#efefef", pos: "#ec4647" };
export const INK = "#191919";
export const INK2 = "#5c5c5c";
export const ACCENT = "#1b64be";

// Evidence types are encoded three ways so no reading depends on colour: a marker shape, a line style
// and a text label. Curated = filled circle + solid line.
export type Shape = "circle" | "diamond" | "triangle" | "ring";
export const EVIDENCE_STYLE: Record<string, { label: string; short: string; shape: Shape; dash: string; color: string }> = {
  curated: { label: "curated", short: "curated", shape: "circle", dash: "", color: "#1f1f1f" },
  statistical: { label: "statistical", short: "statistical", shape: "diamond", dash: "6 4", color: "#1f1f1f" },
  text_mined: { label: "text-mined", short: "text-mined", shape: "triangle", dash: "8 3 2 3", color: "#1f1f1f" },
  predicted: { label: "predicted", short: "predicted", shape: "ring", dash: "1.5 3.5", color: "#1f1f1f" },
};

/** One-line reading of each evidence type (evidence key, evidence ladder). */
export const EVIDENCE_NOTE: Record<string, string> = {
  curated: "expert-reviewed (OMIM, Orphanet, ClinGen, drug labels…)",
  statistical: "measured association (GWAS, EWAS, expression, STRING)",
  text_mined: "co-mentioned in the literature",
  predicted: "computational prediction (e.g. mouse models)",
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
export const pct = (f: number, d = 0) => `${(100 * f).toFixed(d)}%`;

const PRED: Record<string, string> = {
  CAUSED_BY_GENE: "causal gene", GWAS_LOCUS: "GWAS locus", ASSOCIATED_WITH_GENE: "associated gene",
  HAS_PHENOTYPE: "has phenotype", NOT_HAS_PHENOTYPE: "excluded phenotype", TREATED_BY: "approved treatment",
  INVESTIGATED_FOR: "in clinical trials", CONTRAINDICATED_FOR: "contraindicated", OFF_LABEL: "off-label use",
  DRUG_TARGETS: "drug target", INTERACTS_WITH: "protein interaction", PARTICIPATES_IN: "in pathway",
  HAS_DIAGNOSTIC_SIGNAL: "diagnostic signal", CPG_ASSOCIATED: "CpG association (EWAS)", PROTEIN_BIOMARKER_OF: "plasma protein (pQTL coloc)",
  HAS_INFECTIOUS_AGENT: "infectious agent", LOCATED_IN: "located in", ION_ASSOCIATED: "ion",
  METABOLITE_ASSOCIATED: "metabolite", LIPID_ASSOCIATED: "lipid", IS_A: "subclass of",
};
export const predLabel = (p: string) => PRED[p] ?? pretty(p).toLowerCase();
export const stageLabel = (s: string | null) => (s ? pretty(s).toLowerCase().replace("approval", "approved") : "");
