# DIAMOnD module expansion

**Finding.** Expanding each disease module by 200 genes recovers hidden known disease
genes at a median 4x the rate of random genes
(median recall 6% of the hidden 10% after 200 additions).

| Disease | seed genes | hidden / fold | recovered (mean) | random expectation | enrichment |
|---|---|---|---|---|---|
| Parkinson disease | 138 | 14 | 1.3 | 0.20 | 6x |
| Crohn disease | 255 | 26 | 2.4 | 0.38 | 6x |
| asthma | 387 | 39 | 3.6 | 0.57 | 6x |
| rheumatoid arthritis | 414 | 41 | 3.2 | 0.60 | 5x |
| breast cancer | 277 | 28 | 1.8 | 0.41 | 4x |
| schizophrenia | 377 | 38 | 2.3 | 0.56 | 4x |
| coronary artery disorder | 501 | 50 | 2.6 | 0.74 | 4x |
| multiple sclerosis | 166 | 17 | 0.7 | 0.25 | 3x |
| Alzheimer disease | 398 | 40 | 1.5 | 0.59 | 3x |
| type 2 diabetes mellitus | 966 | 97 | 3.5 | 1.48 | 2x |

**Method.** Ghiassian et al., *PLoS Comput Biol* 2015; hypergeometric connectivity p-value, alpha = 1.
10 folds per disease hiding 10% of seeds. Expanded modules (seeds + ranked additions) are in
`reports/netsci/diamond_modules.parquet`; added genes are candidates, not disease genes.

**Caveats.** Hidden genes are often GWAS L2G genes or genes inherited from subtypes; some sit in
the same well-studied neighbourhoods as the kept seeds, which favours recovery. The interactome's
study bias inflates connectivity around famous genes.
