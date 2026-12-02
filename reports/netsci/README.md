# Network-science results (Phase 4)

Each analysis has a JSON report (numbers), a markdown summary (finding, method, caveats) and a figure
in `reports/figures/`. All numbers below are read from those JSON files by `dig/netsci/index.py`.

| # | Analysis | Headline | Report |
|---|---|---|---|
| 1 | Disease modules (Menche 2015) | 620 of 1,039 diseases (60%) form significant interactome modules (FDR < 0.05) | [disease_modules.md](disease_modules.md) |
| 2 | Network separation s_AB (Menche 2015) | overlapping modules share 4.1x more drugs; symptom similarity 2.74x higher for curated-gene pairs but 0.89x pooled (GWAS confounding) | [separation.md](separation.md) |
| 3 | DIAMOnD (Ghiassian 2015) | hidden disease genes recovered at a median 4x the random rate | [diamond.md](diamond.md) |
| 4 | Drug proximity (Guney 2016) | known indications ranked with AUROC 0.65; 7,315 proximal unapproved pairs (hypotheses) | [drug_proximity.md](drug_proximity.md) |
| 5 | Diseasome (Goh 2007, Zhou 2014) | NMI vs MONDO categories 0.13-0.54; 2,209 cross-category pairs linked in >= 2 layers | [diseasome.md](diseasome.md) |
| 6 | Multiplex (Battiston 2014) | highest layer overlap Jaccard 0.084; 10 diseases linked in all 6 layers | [multiplex.md](multiplex.md) |
| 7 | Centrality & robustness | 10% hub removal leaves 71% giant component vs 85% for random removal | [centrality.md](centrality.md) |
| 8 | Embeddings & link prediction | AUROC 0.844 (logistic regression, random negatives); 0.810 (cosine, popularity-matched negatives) vs Adamic-Adar 0.586 | [embeddings.md](embeddings.md) |
| 9 | Locus-to-gene vs nearest gene (Mountjoy 2021) | L2G top gene ≠ nearest gene at 16% of 163,100 GWAS loci (10% of confident loci); 27% with the TSS-only shortcut | [locus_to_gene.md](locus_to_gene.md) |

Predictions (`predictions/`) are hypotheses, kept out of the curated graph:
`drug_repurposing_hypotheses.parquet`, `gene_disease_link_predictions.parquet`.
