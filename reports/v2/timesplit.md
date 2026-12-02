# Time-split holdout: predicting genetic associations found after 2021

**Finding.** Trained only on Open Targets 21.09 and scored on 8,254 genetic
associations that are new in 26.09 (277 diseases), no network or embedding scorer beats gene popularity on AUROC: popularity (how many diseases a gene was already linked to) reaches a median of 0.745, the best network scorer, multimodal, 0.649. For recall in the top 100 candidates the best is multimodal+popularity (mean hits@100 0.116 vs 0.078 for popularity). Combining multimodal embeddings with popularity (exploratory, added after seeing this result) gives 0.758. v1 evaluated on random edge splits, which cannot show whether a scorer predicts discoveries made later.

| Scorer | median AUROC | mean AUROC | mean hits@100 | diseases where it beats popularity |
|---|---|---|---|---|
| popularity | 0.745 | 0.742 | 0.078 |  |
| RWR | 0.616 | 0.629 | 0.104 | 18% |
| PPI | 0.591 | 0.594 | 0.036 | 12% |
| expression | 0.642 | 0.641 | 0.053 | 27% |
| pathways | 0.617 | 0.630 | 0.076 | 18% |
| multimodal | 0.649 | 0.650 | 0.072 | 25% |
| multimodal+popularity | 0.758 | 0.749 | 0.116 | 55% |

**Method.** Genetic sources present in both releases, datasource score >= 0.5; a "new" pair had no
genetic evidence at any score in 21.09. RWR restart 0.5; embeddings of dimension 64
(expression 32). Candidates are all interactome genes not associated with the disease in 21.09.

**Caveats.** The interactome (STRING 12.5), GTEx v10 and Reactome 98 are newer than 2021 and partly built from the
literature, so some future knowledge leaks in through the features; the popularity baseline shares that advantage.
New GWAS associations favour genes near already-known loci, which makes the task easier than discovering a new
mechanism. Hits@100 is recall among roughly 17,000 candidate genes.
