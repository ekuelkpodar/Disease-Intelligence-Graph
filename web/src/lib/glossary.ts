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
  pathwayEnrichment: {
    term: "Enriched pathway",
    plain: () => "A pathway that holds more of this disease's curated and GWAS genes than a random draw of the same number of annotated genes would. q is that chance after correcting for every pathway tested for the disease. It shows where the known genes fall, and well-studied genes have more pathway annotations.",
    formula: "one-sided hypergeometric test per Reactome pathway among genes with any pathway; Benjamini-Hochberg q within the disease; pathways linked when the overlap coefficient of their gene sets is at least 0.5",
    ref: "Layout idea: Merico D et al., PLoS One 5:e13984 (2010), doi:10.1371/journal.pone.0013984; pathways: Reactome. The link threshold is this project's choice.",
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
  calP: {
    term: "Calibrated ensemble probability",
    plain: (v) => `${v === undefined ? "The" : `${(100 * v).toPrecision(2)}%: the`} stacked ensemble's estimate that the drug is a real indication for the disease, calibrated so that, on held-out diseases, pairs scored p were true about p of the time. It ranks hypotheses; it is not a probability of clinical benefit, and it is exploratory unless the ensemble beat popularity on the benchmark.`,
    formula: "isotonic regression of the stacker output (logistic regression on component rank percentiles, weights ≥ 0, plus popularity and literature covariates), cross-fitted over disease groups",
    ref: "Zadrozny B, Elkan C, KDD 2002 (isotonic calibration); reports/v3/benchmark.md, reports/v3/hypotheses.md", higherIs: "stronger",
  },
  conformal: {
    term: "Conformal set",
    plain: (v) => `Every drug scoring at or above a threshold chosen so that a held-out true indication falls inside the set about ${v === undefined ? "80% or 90%" : `${Math.round(100 * v)}%`} of the time. Being in the set means "not ruled out at that level", not "likely to work": sets can contain many drugs.`,
    formula: "split conformal: threshold = the α quantile of calibrated scores of held-out positives of other disease groups; set = candidates with score ≥ threshold (level 1 − α)",
    ref: "Vovk V, Gammerman A, Shafer G, Algorithmic Learning in a Random World (2005); Lei J et al., J Am Stat Assoc 113:1094 (2018)",
  },
  ece: {
    term: "Expected calibration error (ECE)",
    plain: (v) => `${v === undefined ? "The" : `ECE = ${f(v, 3)}: the`} average gap between the predicted probability and the observed share of true pairs, over probability bins, on held-out diseases. 0 = perfectly calibrated.`,
    formula: "ECE = Σ_b (n_b / n) · |mean predicted p in bin b − observed positive rate in bin b|, 10 equal-width probability bins",
    ref: "Naeini MP, Cooper GF, Hauskrecht M, AAAI 2015; Guo C et al., ICML 2017", higherIs: "weaker",
  },
  novelty: {
    term: "How novel is this? (paper percentile)",
    plain: (v) => `${v === undefined ? "The" : `${Math.round(100 * v)}%: the`} share of protein-coding genes (or of diseases) that have fewer papers than this one. Near 100% means very well studied, so the hypothesis is close to what is already known; a low value means it rests on a little-studied gene or disease. Drug targets are well studied almost by definition. This describes the hypothesis: it is not a score, not evidence for or against it, and it says nothing about whether the drug–disease pair itself has been studied.`,
    formula: "percentile = share of genes (diseases) with a paper count that have strictly fewer PubTator3 papers; targets = the drug's mechanism targets, summarised by their median and by the least-studied one; a count of 0 is a mapping gap and is left out",
    ref: "Wei C-H et al., Nucleic Acids Res 2024 (PubTator3); Pharos/TCRD development levels (CC BY-SA 4.0); reports/v3/novelty.md",
  },
  robustness: {
    term: "Robustness (networks and components agreeing)",
    plain: (v) => `${v === undefined ? "How" : `${f(v, 0)}: how`} many independent views support the hypothesis: interactomes (of 4) on which the drug is proximal to the disease (z ≤ −2), plus ensemble components that rank the drug in the disease's top 10%. Agreement means the result does not depend on one network or one method; it is not validation.`,
    formula: "networks with proximity z ≤ −2 (STRING, HuRI, BioPlex, consensus) + components with the drug's rank percentile ≥ 0.9 for the disease",
    ref: "reports/v3/networks.md; reports/v3/hypotheses.md", higherIs: "stronger",
  },
  deltaPop: {
    term: "Δ vs popularity",
    plain: (v) => v === undefined
      ? "How much better (positive) or worse (negative) a method ranks held-out pairs than simply ranking by popularity: how many diseases a gene, or indications a drug, already had in training. A method counts as beating popularity only if the whole 95% interval is above 0."
      : `Δ = ${v > 0 ? "+" : ""}${f(v, 3)}: per-disease AUROC is on average ${f(Math.abs(v), 3)} ${v > 0 ? "higher" : "lower"} than the popularity baseline's on the same diseases. A method counts as beating popularity only if the whole 95% interval is above 0.`,
    formula: "mean over diseases of (AUROC_method − AUROC_popularity), paired; 95% CI from 1,000 bootstrap resamples of diseases",
    ref: "reports/v3/benchmark.md", higherIs: "stronger",
  },
  zeroShot: {
    term: "Zero-shot split",
    plain: () => "A test where a disease and its MONDO relatives have every known indication hidden during training, so a method must rank drugs for a disease it has seen no treatments for. Popularity is weakest here, which is why methods can beat it on this split and not on the time splits.",
    formula: "per held-out disease group: remove all indication edges of the disease and its MONDO lineage; rank all candidate drugs; score against the hidden indications",
    ref: "Huang K et al., Nat Med 30:3601 (2024) (TxGNN zero-shot protocol); reports/v3/benchmark.md",
  },
  semanticSim: {
    term: "Text (semantic) similarity",
    plain: (v) => `${v === undefined ? "The" : `${f(v, 2)} is the`} cosine between the embeddings of two diseases' descriptions (name, definition, synonyms). It says the texts read alike. It is not evidence of a shared cause, mechanism or treatment.`,
    formula: "cos(e_a, e_b) for unit-length embedding vectors of one model; shown as a percentile among the layer's stored pairs when layers are combined",
    ref: "reports/v4/benchmark.md; docs/scientific_validation.md",
  },
  fusedSim: {
    term: "Fused similarity and coverage",
    plain: (v) => `${v === undefined ? "The" : `${f(v, 2)} is the`} weighted mean of the layers' percentile scores, over the layers in which both diseases have data. Coverage is the share of the weight that had data. A layer without data is left out, never counted as zero; with no layer available the result is "insufficient evidence". Hand-chosen weights are exploratory.`,
    formula: "S = Σ w·m·s / Σ w·m ; coverage = Σ w·m / Σ w (s = percentile score, m = 1 when both diseases have data, w ≥ 0)",
    ref: "dig/multiplex/fusion.py; reports/v4/similarity.md",
  },
  quadrant: {
    term: "Semantic vs network quadrant",
    plain: () => "Where a pair of diseases falls when text similarity is set against one network layer: A high in both, B high text only, C high network only, D low in both. A pair in B or C is an outlier of two measures and a place to look, not a finding.",
    formula: "high = at or above 0.5 on each layer's percentile scale (fixed threshold)",
    ref: "dig/multiplex/concordance.py; reports/v4/similarity.md",
  },
};

export const term = (k: string) => GLOSSARY[k];
