# v2 science results (Phase 2)

Each analysis has a JSON report (numbers), a markdown summary (finding, method,
caveats) and usually a figure in `reports/figures/`. Every number below is read from the JSON files by
`dig/v2/index.py`.

| Analysis | Headline | Report |
|---|---|---|
| Comorbidity (Austria, Klimek group data) | 1,476 backbone edges of 12,568 significant pairs; 38% of genetically annotated backbone pairs have no shared-gene basis | [comorbidity.md](comorbidity.md) |
| Endophenotype modules | 320 of 1,488 diseases proximal to >= 1 of 4 modules; 0 to all | [endophenotypes.md](endophenotypes.md) |
| Off-targets, proximity re-run | median targets 1 -> 2; AUROC 0.645 -> 0.653; hypotheses 7,343 -> 9,445 | [targets.md](targets.md) |
| Safety lens | AE-module proximity vs label AEs: median AUROC 0.57 over 14 events | [safety.md](safety.md) |
| GWAS module builder | type 2 diabetes in range at -log10 p >= 12, L2G >= 0.7: z = 11.7 (exploratory) | [gwas_builder.md](gwas_builder.md) |
| Cell-type lens (HPA single cell) | 1,399 of 2,198 diseases enriched; textbook cell type top-3 in 7/9 | [celltype.md](celltype.md) |
| Research attention iceberg | top 1% of diseases hold 39% of mentions; papers vs genes rho 0.57 | [attention.md](attention.md) |
| Foodome, EGCG test | EGCG AUROC 0.66; median 0.58 over 30 polyphenols | [foodome.md](foodome.md) |
| Time-split holdout (21.09 -> 26.09) | popularity 0.745 vs multimodal 0.649 vs RWR 0.616 median AUROC | [timesplit.md](timesplit.md) |
| The Map (Phase 3): fused embedding, regions, projection audit | 35 regions; fused 10-NN same category 0.65; shared-gene backbone at alpha 0.05 keeps 127 of 19,850 links | [map.md](map.md) |

Predictions stay in `predictions/` and the `*.parquet` files here, outside the curated graph. FooDB and CTD are
used on the build machine only (licences); their rows are never exported.
