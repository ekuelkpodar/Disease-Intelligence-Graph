# The Map: fused embedding, regions, overlays and the projection audit

**Embedding.** 15,283 diseases. Nearest neighbours in the **graph** embedding share curated genes most
often; **text** best reproduces MONDO categories (expected for text: it reads the disease names).

| Embedding | 10-NN share a curated gene | 10-NN same MONDO category | AUROC, gene-sharing pairs |
|---|---|---|---|
| graph | 0.087 | 0.526 | 0.847 |
| text | 0.076 | 0.722 | 0.830 |
| phenotype | 0.032 | 0.380 | 0.600 |
| fused | 0.068 | 0.707 | 0.887 |
| text_tfidf | 0.035 | 0.594 | 0.777 |

**Regions.** Leiden on the 15-NN graph gives 32 regions (32 with >= 20 diseases);
32 carry a significantly enriched Reactome pathway in their label (FDR < 0.05). Median share of
the dominant MONDO category in regions of >= 20 diseases: 65%.

**Projection audit (2C).** Shared genes: 19,850 edges, 19,265 significant at FDR < 0.05
(hypergeometric overlap), 127 in the disparity backbone at alpha 0.05. Shared drugs:
13,001 edges, 10,143 significant, 428 in the backbone.
Shared symptoms (cosine, no exact test): 130,892 edges, 0 in the backbone.

How the shared-gene network's usefulness changes with the backbone threshold (the Map's slider):

| alpha <= | edges | diseases | FDR-significant | precision: pair shares an approved drug | precision: pair is clinically comorbid (testable edges) |
|---|---|---|---|---|---|
| 0.01 | 55 | 61 | 55 | 0.036 | n/a (0) |
| 0.05 | 127 | 130 | 127 | 0.039 | n/a (0) |
| 0.1 | 247 | 214 | 244 | 0.028 | 0.000 (1) |
| 0.2 | 660 | 484 | 648 | 0.014 | 0.000 (2) |
| 0.5 | 19,348 | 6,242 | 18,784 | 0.004 | 0.000 (9) |
| 1 | 19,850 | 7,014 | 19,265 | 0.004 | 0.000 (9) |

There is no single "true" network: stricter thresholds keep fewer, more specific edges, and the task decides which is useful.

**Understudied genes.** 4,790 of 19,684 protein-coding genes have <= 114 papers (bottom quartile of the 19,030 genes with a PubTator count; 654 have no NCBI-id link and are left out); 458 of 620 significant disease modules contain at least one. Most frequent: POU2AF3 (60 modules, 105 papers), RCCD1 (48 modules, 96 papers), FLACC1 (40 modules, 99 papers), SIRAL2 (38 modules, 99 papers), RNF207 (32 modules, 99 papers), HNRNPA1L3 (30 modules, 8 papers).

**Caveats.** The graph block was trained on a graph that contains the disease-gene edges, so its gene-sharing scores are
optimistic. The text block reads disease names and definitions, so its category agreement is partly lexical. UMAP distances between far-apart regions are not
meaningful. Region labels are automatic summaries.
