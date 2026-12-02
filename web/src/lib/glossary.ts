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
  endoZ: {
    term: "Endophenotype proximity z",
    plain: (v) => v === undefined
      ? "How close a gene set sits to a shared disease mechanism (inflammation, thrombosis, fibrosis, oxidative stress) in the protein network, compared with random genes."
      : `z = ${f(v, 2)}: ${v <= -2 ? "closer than chance to" : "not unusually close to"} this mechanism's module. Shared genes make proximity trivial, so check the overlap.`,
    formula: "Guney closest distance from the disease genes to the GO-defined module; z against degree-matched random sets",
    ref: "Ghiassian SD et al., Sci Rep 6:27414 (2016); Loscalzo J et al., Mol Syst Biol 3:124 (2007)", higherIs: "weaker",
  },
  comorbOR: {
    term: "Comorbidity odds ratio (Mantel-Haenszel)",
    plain: (v) => v === undefined
      ? "How much more often two diagnoses occur in the same hospital patients than expected, adjusted for age, sex and period."
      : `OR = ${f(v, 1)}: patients with one diagnosis had ${f(v, 1)} times the odds of also having the other, within the same age, sex and period group.`,
    formula: "Mantel-Haenszel OR over 96 strata (2 sexes × 8 age groups × 6 periods); Benjamini-Hochberg FDR; disparity-filter backbone",
    ref: "Dervić E et al., Sci Data 12:217 (2025); Serrano MA et al., PNAS 106:6483 (2009)", higherIs: "stronger",
  },
  cellFold: {
    term: "Cell-type enrichment",
    plain: (v) => `${v === undefined ? "How many times" : `${f(v, 1)} times`} more of the disease's genes are specific to this cell type than expected by chance.`,
    formula: "(disease genes specific to the cell type / disease genes) ÷ (specific genes / all genes); one-sided hypergeometric test, BH-FDR",
    ref: "Human Protein Atlas 26.0 single-cell types", higherIs: "stronger",
  },
  attention: {
    term: "Research attention residual",
    plain: (v) => v === undefined
      ? "Papers about a disease compared with what diseases with the same genetic evidence usually get."
      : `${f(v, 2)} on a log10 scale: about ${f(Math.pow(10, Math.abs(v)), 0)}× ${v < 0 ? "fewer" : "more"} papers than diseases with the same number of genes.`,
    formula: "log10(papers + 1) − (a + b·log10(genes + 1)), OLS fit over diseases with genes and papers",
    ref: "PubTator3 (NCBI); reports/v2/attention.md",
  },
  disparity: {
    term: "Disparity-filter backbone (α)",
    plain: (v) => `Keeps a link only if it carries an unusually large share of at least one disease's total link weight${v === undefined ? "" : `; at α ≤ ${v.toPrecision(2)} only links that would be unlikely under an even split of weight are kept`}. Smaller α = sparser, more specific network.`,
    formula: "α_ij = (1 − w_ij / s_i)^(k_i − 1), kept if min(α_ij, α_ji) ≤ threshold; s = strength, k = degree",
    ref: "Serrano MA, Boguñá M, Vespignani A, PNAS 106:6483 (2009)", higherIs: "weaker",
  },
  proxZFull: {
    term: "Proximity z with off-targets",
    plain: (v) => `Like the drug–disease proximity z, but the drug's target set includes measured off-targets (activity ≤ 1 µM)${v === undefined ? "" : `: z = ${f(v, 2)}`}.`,
    formula: "Guney closest-distance z; targets = mechanism targets ∪ DrugCentral and ChEMBL activities with pChEMBL ≥ 6",
    ref: "Guney E et al., Nat Commun 2016; ChEMBL 37; DrugCentral", higherIs: "weaker",
  },
};

export const term = (k: string) => GLOSSARY[k];
