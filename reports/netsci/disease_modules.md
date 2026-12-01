# Disease modules in the interactome

**Finding.** 620 of 1,039 diseases
(60%) have disease genes that sit closer together in the
protein interaction network than degree-matched random genes (FDR < 0.05). Median z = 4.16.
Among the more specific diseases (20-100 genes) it is 353 of
691.

**Method.** Menche et al., *Science* 2015. LCC of each disease's genes in the STRING 12.5 physical
interactome (score >= 700, LCC: 13,996 genes, 145,498 edges)
vs 1,000 degree-matched random sets (seed 20261201).
Disease genes: CAUSED_BY_GENE + GWAS_LOCUS (L2G >= 0.5), propagated up MONDO.

| Disease | genes | LCC | random LCC | z |
|---|---|---|---|---|
| coagulation protein disease | 30 | 25 | 1.2 | 57.5 |
| inherited blood coagulation disorder | 61 | 33 | 1.9 | 54.7 |
| peroxisomal disease | 31 | 25 | 1.2 | 53.3 |
| hemorrhagic disease | 79 | 31 | 2.1 | 52.2 |
| complement deficiency | 26 | 26 | 1.4 | 49.7 |
| blood coagulation disease | 134 | 41 | 2.7 | 46.7 |
| inborn error of immunity | 157 | 88 | 4.8 | 43.9 |
| qualitative or quantitative protein defects in neuromuscular diseases | 41 | 22 | 1.7 | 36.7 |
| hearing loss, autosomal recessive | 60 | 22 | 1.9 | 36.1 |
| epidermal disease | 91 | 31 | 2.5 | 35.5 |

**Caveats.** The interactome is incomplete and biased toward well-studied proteins, which inflates
LCCs for well-studied diseases. GWAS genes (L2G) are predictions of the causal gene at a locus.
Grouping classes inherit their descendants' genes, so broad classes are not independent of their
children. ID mapping drops genes without an Ensembl match or outside the interactome LCC.
