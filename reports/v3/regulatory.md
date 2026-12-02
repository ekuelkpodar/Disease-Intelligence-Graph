# Enhancer → gene (ENCODE-rE2G) on GWAS loci: does it add to L2G?

**Finding.** On new gene-disease associations from non-GWAS evidence (the fair test), L2G beats rE2G
(per-disease AUROC difference -0.024, 95% CI -0.040 to -0.011, 219 diseases).
Neither beats the popularity baseline.
At loci scored by both, the top rE2G gene is the top L2G gene in 67% (59,676 of
88,438); where they disagree, the rE2G gene has an L2G score in 13,794 loci
(median L2G 0.16). The expected cell type or tissue ranks in the top 10 biosamples for
8 of 9 textbook diseases.

**Coverage.** 89,272 of 161,325 GWAS credible sets mapped to MONDO have a
95%-set variant inside an rE2G enhancer (256,916 locus-gene links to 16,363 genes over
322 biosamples); 602,223 disease-gene pairs over 1,826 diseases after
propagation up MONDO.

**Time split, new associations from non-GWAS sources** (219 diseases,
2,695 positives)

| Scorer | median AUROC (95% CI) | median AUPRC | Δ AUROC vs popularity (95% CI) | residual AUROC over popularity | positives with a score |
|---|---|---|---|---|---|
| Popularity (21.09 degree) | 0.800 (0.784–0.829) | 0.003 |  |  | 78% |
| L2G (max over loci) | 0.530 (0.513–0.550) | 0.001 | -0.219 (-0.245 to -0.189) | 0.527 | 12% |
| rE2G support (max over loci) | 0.522 (0.506–0.541) | 0.001 | -0.243 (-0.270 to -0.211) | 0.520 | 7% |
| max(rE2G, L2G) | 0.530 (0.516–0.555) | 0.001 | -0.219 (-0.245 to -0.190) | 0.527 | 12% |

**Time split, all new associations** (277 diseases; circular for L2G, shown for completeness)

| Scorer | median AUROC (95% CI) | median AUPRC | Δ AUROC vs popularity (95% CI) | residual AUROC over popularity | positives with a score |
|---|---|---|---|---|---|
| Popularity (21.09 degree) | 0.756 (0.742–0.775) | 0.007 |  |  | 74% |
| L2G (max over loci) | 0.779 (0.671–0.873) | 0.126 | -0.003 (-0.036 to +0.028) | 0.775 | 47% |
| rE2G support (max over loci) | 0.685 (0.631–0.726) | 0.018 | -0.075 (-0.102 to -0.048) | 0.681 | 34% |
| max(rE2G, L2G) | 0.778 (0.670–0.872) | 0.083 | -0.003 (-0.036 to +0.027) | 0.775 | 48% |

**Where does the genetics act? Textbook check** (biosamples ranked by enrichment z of the disease's locus PP mass in
their enhancers)

| Disease | expected (pattern) | rank of best matching biosample | top 3 biosamples |
|---|---|---|---|
| type 2 diabetes mellitus | pancrea | 2 of 322 | heart left ventricle; pancreas; dorsolateral prefrontal cortex |
| Alzheimer disease | microglia|brain|macrophage | 51 of 322 | lower lobe of right lung; left ventricle myocardium; upper lobe of right lung |
| Crohn disease | T cell|T-cell|lymph | 1 of 322 | central memory CD8-positive, alpha-beta T cell; suppressor macrophage; activated CD8-positive, alpha-beta T cell |
| type 1 diabetes mellitus | pancrea|islet|T cell | 2 of 322 | T follicular helper cell; naive thymus-derived CD8-positive, alpha-beta T cell; activated CD4-positive, alpha-beta T cell |
| asthma | lung|airway|T cell|eosinophil | 2 of 322 | natural killer cell; naive thymus-derived CD4-positive, alpha-beta T cell; CD4-positive, CD25-positive, alpha-beta regulatory T cell |
| multiple sclerosis | T cell|B cell|lymph | 1 of 322 | T cell; CD4-positive, alpha-beta T cell; central memory CD8-positive, alpha-beta T cell |
| rheumatoid arthritis | T cell|lymph|synovial | 3 of 322 | GM12864; T-helper 17 cell; CD4-positive, alpha-beta T cell |
| coronary artery disorder | heart|coronary|aort|endothel|liver | 2 of 322 | tibial artery; right lobe of liver; upper lobe of right lung |
| hypertensive disorder | heart|aort|kidney|vascular|endothel | 5 of 322 | dorsolateral prefrontal cortex; pancreas; adrenal gland |

**Method.** support(locus, gene) = Σ over 95%-set variants of PP × the best rE2G score of an enhancer of that gene
containing the variant; disease support = max over loci, propagated up MONDO. Disease × biosample enrichment = share of
the disease's locus PP mass inside the biosample's enhancers ÷ the fraction of the genome those enhancers cover (merged
intervals); z from a binomial approximation over loci. Scores are compared within each disease, excluding genes
already associated in 21.09; zero-score ties are broken at random; CIs bootstrap diseases.

**Caveats.** Both L2G and rE2G use 26.09 GWAS, which includes studies published after 21.09, so neither is a clean
prospective test; the comparison between them is like for like. The all-associations split is circular for L2G (its
GWAS positives are L2G ≥ 0.5). OT keeps only rE2G links at score ≥ 0.6. Biosample enrichment is a heuristic, not
S-LDSC; enhancer-dense biosamples (immune cells) have more power. Biosamples are ENCODE samples (cell lines,
primary cells, tissues), not single-cell types; Phase 3b adds the single-cell view.
