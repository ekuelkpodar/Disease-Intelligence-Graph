# Cell-type lens

**Finding.** 1,399 of 2,198 diseases (>= 5 genes) have at
least one cell type whose specific genes are enriched among the disease's genes (FDR < 0.05 over
340,690 tests). In the textbook sanity check the expected cell type ranks in the top 3 for 7 of
9 testable diseases and in the top 10 for 9.

| Disease | expected cell type | rank of expected | top cell type |
|---|---|---|---|
| retinitis pigmentosa | rod photoreceptor | 1 of 155 (rod photoreceptor cells) | rod photoreceptor cells |
| Alzheimer disease | microglia | 1 of 155 (microglia) | microglia |
| type 1 diabetes mellitus | T-cells|pancreatic endocrine|beta | 1 of 155 (t-cells) | t-cells |
| atrial fibrillation | cardiomyocyte | 1 of 155 (cardiomyocytes) | cardiomyocytes |
| celiac disease | T-cells | 1 of 155 (t-cells) | t-cells |
| familial hypercholesterolemia | hepatocytes | 1 of 155 (hepatocytes) | hepatocytes |
| nephronophthisis | proximal tubule|collecting duct|distal convoluted|connecting tubule | 8 of 155 (renal connecting tubule cells) | respiratory ciliated cells |
| epidermolysis bullosa | basal keratinocytes|keratinocytes | 4 of 155 (basal keratinocytes) | epididymal basal cells |
| congenital myasthenic syndrome | myonuclei|myosatellite | 1 of 155 (myonuclei) | myonuclei |
| Hirschsprung disease | enteric neurons|enteric glia | expected cell type not in HPA | |

**Method.** HPA 155 cell types; specific gene = z >= 2 on log2 nCPM across cell
types and nCPM >= 10 (median 374 specific genes
per cell type). One-sided hypergeometric test; Benjamini-Hochberg.

**Caveats.** HPA cell types are pooled across tissues and donors; rare and disease-state cell types are missing.
Enrichment of expression is not evidence that the cell type causes the disease. Large GWAS gene sets dilute enrichment;
small Mendelian sets are noisy.
