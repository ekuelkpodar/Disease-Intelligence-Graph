# Multiplex disease network

**Finding.** Each evidence layer draws a largely different disease network. Edge overlap between
layers is small (highest Jaccard: genes & pathways 0.084, symptoms & pathways 0.028, symptoms & diagnostics 0.027). Of 10,176 diseases with any link,
10 are connected in all 6 layers and
69 in only one. Median participation coefficient:
0.48.

## Diseases connected across the most layers
| Disease | layers | participation | total links |
|---|---|---|---|
| myelodysplastic syndrome | 6 | 0.85 | 101 |
| sickle cell disease | 6 | 0.83 | 93 |
| cystic fibrosis | 6 | 0.83 | 109 |
| gastric cancer | 6 | 0.82 | 217 |
| essential thrombocythemia | 6 | 0.77 | 115 |
| hepatocellular carcinoma | 6 | 0.74 | 204 |
| head and neck squamous cell carcinoma | 6 | 0.71 | 70 |
| B-cell chronic lymphocytic leukemia | 6 | 0.68 | 144 |
| retinitis pigmentosa | 6 | 0.65 | 354 |
| autoimmune disease | 6 | 0.63 | 155 |

**Method.** Battiston et al., *Phys Rev E* 2014. Layers: genes, gwas, symptoms, drugs, pathways, diagnostics (projection rules in
`dig/netsci/diseasome.py`), restricted to the 10,176 diseases annotated in
at least two layers.

**Caveats.** Layers differ hugely in size and in which diseases they cover (EWAS covers a few dozen
diseases, HPO about ten thousand), so low overlap partly reflects coverage, not only biology. The
cosine threshold (0.3) and the share->=1 rule are choices; overlap shifts with them.
