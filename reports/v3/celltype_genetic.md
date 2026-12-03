# Genetics-weighted cell types (scDRS-style) on Tabula Sapiens

**Finding.** The expected cell type ranks in the top 3 for 6 of 10 textbook diseases (top 10: 7);
the expression-only HPA lens (v2) puts it in the top 3 for 7 of the same 10.
1,684 of 1,827 diseases have at least one cell type at FDR ≤ 5%
(16,930 of 297,801 disease × cell-type tests). The test is calibrated: for 100 random gene
sets, 5.4% of cell types have p < 0.05 (normal-tail p:
6.4%). So almost every disease has *some* cell type
where its genes are more specific than mean- and variance-matched control genes; read the ranking, not the p-value.

| Disease | rank of expected cell type | q | top 3 cell types (Tabula Sapiens) | HPA lens rank (v2) |
|---|---|---|---|---|
| retinitis pigmentosa | 1 of 163 | 0.001 | eye photoreceptor cell; Mueller cell; retinal pigment epithelial cell | 1 of 155 |
| Alzheimer disease | 6 of 163 | 0.001 | neuro-medullary thymic epithelial cell; male germ cell; taste receptor cell | 1 of 155 |
| type 1 diabetes mellitus | 1 of 163 | 0.001 | activated CD4-positive, alpha-beta T cell; regulatory T cell; T cell | 1 of 155 |
| atrial fibrillation | 14 of 163 | 0.001 | myo-medullary thymic epithelial cell; mural cell; fast muscle cell | 1 of 155 |
| celiac disease | 1 of 163 | 0.001 | activated CD4-positive, alpha-beta T cell; neuro-medullary thymic epithelial cell; innate lymphoid cell | 1 of 155 |
| familial hypercholesterolemia | 2 of 163 | 0.001 | hepatic stellate cell; hepatocyte; enterocyte of epithelium proper of duodenum | 1 of 155 |
| nephronophthisis | 79 of 163 | 1.000 | ciliated epithelial cell; lung multiciliated epithelial cell; epithelial cell of uterus | 8 of 155 |
| epidermolysis bullosa | not found (163 types) |  | myoepithelial cell; basal cell; conjunctival epithelial cell | 4 of 155 |
| congenital myasthenic syndrome | 1 of 163 | 0.001 | skeletal muscle satellite stem cell; tongue muscle cell; intestinal tuft cell | 1 of 155 |
| Hirschsprung disease | 3 of 163 | 0.083 | serous cell of epithelium of trachea; pulmonary ionocyte; neuron | – |

**Data.** Tabula Sapiens in CZ CELLxGENE Census 2025-11-08 (CC BY 4.0): 28,768 primary 10x cells sampled
(≤ 200 per cell type) over 163 cell types and 30 tissues; 19,654 protein-coding
genes; log1p counts per 10k.

**Method.** scDRS (Zhang et al. 2022) with two documented approximations: gene weights are curated causal genes
(1.0) and GWAS L2G scores (max over credible sets, propagated up MONDO; weight ≥ 0.1, top 1000),
instead of MAGMA z-scores; genes are standardised across cells instead of scDRS's technical-variance model. Per cell:
weighted mean standardised expression of the disease genes, normalised by 200 control gene sets matched on
mean and variance bins; per cell type: mean score, z and Monte-Carlo p against the same statistic for the control
sets, a pooled-null p (every control set's z in every cell type) and Benjamini-Hochberg over all tests. Third deviation: scDRS normalises every cell by its own control scores before
averaging; skipping that makes the cell-type mean linear, so it is computed from a cell type × gene pseudobulk
(seconds per disease instead of minutes). For the 10 textbook disease terms, the full per-cell scDRS normalisation and the pseudobulk shortcut give cell-type z-scores with Spearman ρ 0.997–1.000 (median 0.999) and the same top cell type in 10 of 10.

**Caveats.** Cells are sampled per cell type, so rare and common types weigh equally. Controls match genes on mean and variance, not on
cell-type specificity, so tissue-restricted disease genes produce many significant cell types; medullary thymic
epithelial cells, which express thousands of tissue-restricted antigens (AIRE), rank high for many diseases for that
reason. The textbook patterns were fixed before the
run: Tabula Sapiens has no "basal cell of epidermis", and its generic "basal cell" (2nd for epidermolysis bullosa) may
be airway or epidermal, so that pair counts as not found. Mendelian diseases are driven by their curated genes,
so for them this is a weighted expression lens rather than a GWAS one. Tabula Sapiens lacks some cell types (e.g. few
retinal and enteric neural cells), which caps what any lens can find there.
