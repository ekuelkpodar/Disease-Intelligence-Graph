// Plain-English definitions for every metric shown in the app. Each entry: a one-sentence reading that can
// include the value, the formula, the reference, and (optionally) the dist.json key for the
// "where does this value sit" histogram. The Methods page lists them all.

export interface Term {
  term: string;
  plain: (v?: number) => string;
  formula: string;
  ref: string;
  dist?: string;          // key in dist.json
  higherIs?: "stronger" | "weaker";
}

const f = (v: number | undefined, d = 1) => (v === undefined ? "" : v.toFixed(d));

export const GLOSSARY: Record<string, Term> = {
  moduleZ: {
    term: "Module z-score (LCC z)",
    plain: (v) => v === undefined
      ? "How much more tightly a disease's genes cluster in the protein network than random genes of the same degrees."
      : `z = ${f(v)} means this disease's genes form a connected cluster ${v > 0 ? f(v) + " standard deviations larger" : "no larger"} than random gene sets of matching degree would.`,
    formula: "z = (LCC − mean(LCC_random)) / sd(LCC_random), 1,000 degree-matched random gene sets",
    ref: "Menche J et al., Science 347:1257601 (2015)", dist: "moduleZ", higherIs: "stronger",
  },
  lcc: {
    term: "Largest connected component (LCC)",
    plain: (v) => `${v === undefined ? "The" : f(v, 0) + " genes are in the"} biggest group of this disease's genes that are directly linked to each other by protein interactions.`,
    formula: "size of the largest connected subgraph induced by the disease genes in the interactome",
    ref: "Menche J et al., Science 2015", dist: "lcc",
  },
  fdr: {
    term: "FDR (false discovery rate)",
    plain: (v) => `Adjusted for testing every module-tested disease at once; ${v !== undefined && v < 0.05 ? "below 0.05, so treated as significant" : "values below 0.05 are treated as significant"}.`,
    formula: "Benjamini–Hochberg adjustment of the permutation p-values",
    ref: "Benjamini Y, Hochberg Y, J R Stat Soc B 57:289 (1995)",
  },
  sab: {
    term: "Network separation s_AB",
    plain: (v) => v === undefined
      ? "Whether two diseases' gene modules overlap in the protein network (negative) or sit apart (positive)."
      : v < 0 ? `s_AB = ${f(v, 2)}: the two modules overlap in the protein network.` : `s_AB = ${f(v, 2)}: the two modules sit apart in the protein network.`,
    formula: "s_AB = ⟨d_AB⟩ − (⟨d_AA⟩ + ⟨d_BB⟩)/2, mean shortest distances between and within gene sets",
    ref: "Menche J et al., Science 2015", dist: "sab", higherIs: "weaker",
  },
  proxZ: {
    term: "Drug–disease proximity z",
    plain: (v) => v === undefined
      ? "How much closer a drug's targets sit to a disease's genes than random targets would."
      : `z = ${f(v, 2)}: the drug's targets are ${v < 0 ? "closer to" : "no closer to"} the disease genes than random targets of matching degree${v <= -2 ? " (proximal, z ≤ −2)" : ""}.`,
    formula: "z = (d_c − mean(d_random)) / sd(d_random); d_c = mean over targets of the distance to the nearest disease gene",
    ref: "Guney E et al., Nat Commun 7:10331 (2016)", dist: "proxZ", higherIs: "weaker",
  },
  dc: {
    term: "Closest distance d_c",
    plain: (v) => `On average a drug target is ${v === undefined ? "d_c" : f(v, 2)} protein-interaction steps from the nearest disease gene.`,
    formula: "d_c(T, S) = mean over targets t of min over disease genes s of dist(t, s)",
    ref: "Guney E et al., Nat Commun 2016", dist: "proxDc", higherIs: "weaker",
  },
  l2g: {
    term: "Locus-to-gene (L2G) score",
    plain: (v) => `${v === undefined ? "A" : `L2G = ${f(v, 2)}:`} machine-learned estimate (0–1) that this gene is the causal gene at a GWAS locus; the graph uses genes with L2G ≥ 0.5 as disease genes.`,
    formula: "gradient-boosted model over distance, QTL colocalisation, chromatin interaction and variant-effect features",
    ref: "Mountjoy E et al., Nat Genet 53:1527 (2021)", dist: "l2g", higherIs: "stronger",
  },
  string: {
    term: "STRING combined score",
    plain: (v) => `${v === undefined ? "A" : `Score ${f(v, 2)}:`} 0–1 confidence that two proteins physically interact, combining experiments, curated databases and text mining. Only edges ≥ 0.70 are used.`,
    formula: "STRING combined score (physical subnetwork), threshold 700/1000",
    ref: "Szklarczyk D et al., Nucleic Acids Res (2025), STRING 12.5", dist: "string", higherIs: "stronger",
  },
  tissueZ: {
    term: "Tissue expression z",
    plain: (v) => v === undefined
      ? "How much more (red) or less (blue) a disease's genes are expressed in a tissue than in their average tissue."
      : `Mean z = ${f(v, 2)}: this disease's genes are ${v > 0 ? "more" : "less"} expressed in this tissue than across their average tissue.`,
    formula: "per gene: z of log2(TPM+1) across all GTEx v10 tissues; averaged over the disease's genes",
    ref: "GTEx Consortium, Science 369:1318 (2020); GTEx v10", dist: "tissueMeanZ",
  },
  diamond: {
    term: "DIAMOnD candidate",
    plain: () => "A gene added to a disease module because it has significantly many interactions with the module's genes. A candidate, not a disease gene.",
    formula: "iteratively add the gene with the smallest hypergeometric p-value for links to the current module",
    ref: "Ghiassian SD et al., PLoS Comput Biol 11:e1004120 (2015)",
  },
  linkScore: {
    term: "Link-prediction score",
    plain: (v) => `${v === undefined ? "A" : `Score ${f(v, 2)}:`} logistic-regression probability that a gene–disease link exists, from node2vec graph embeddings. A hypothesis only.`,
    formula: "logistic regression on the Hadamard product of node2vec embeddings (p = q = 1)",
    ref: "Grover A, Leskovec J, KDD 2016", dist: "linkScore", higherIs: "stronger",
  },
  auroc: {
    term: "AUROC",
    plain: (v) => `${v === undefined ? "The" : `AUROC = ${f(v, 2)}: the`} probability that a randomly chosen true pair is ranked above a randomly chosen non-pair (0.5 = chance, 1 = perfect).`,
    formula: "area under the receiver operating characteristic curve",
    ref: "Hanley JA, McNeil BJ, Radiology 143:29 (1982)",
  },
  gwasFrac: {
    term: "GWAS share of disease genes",
    plain: (v) => `${v === undefined ? "The" : `${Math.round(100 * v)}% is the`} share of the disease's genes that come from GWAS (L2G) rather than curated Mendelian evidence. GWAS-heavy diseases look closer to each other in the network because GWAS genes are pleiotropic.`,
    formula: "GWAS-only genes / all disease genes (interactome)",
    ref: "reports/netsci/separation.md",
  },
};

export const term = (k: string) => GLOSSARY[k];
