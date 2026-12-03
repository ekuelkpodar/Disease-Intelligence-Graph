# Plasma proteins → disease: cis-pQTL × GWAS colocalisation

**Finding.** 2,495 protein–disease pairs (609 proteins, 451 diseases) share a causal
variant between a cis-pQTL and a GWAS credible set. 2,479 ship as the new `PROTEIN_BIOMARKER_OF` edges (gene → disease,
statistical; 16 pairs dropped because Open Targets maps them to MONDO terms absent from DIG's MONDO release). 2.4% of these pairs are disease genes already known from non-GWAS evidence,
6.9× the rate with disease labels shuffled (eQTL coloc: 6.2×). Including
trans-pQTLs gives 72,002 pairs but only 2.0× enrichment, because trans hubs move
hundreds of proteins at once, so they are not shipped. 6 of 8 textbook protein–disease pairs colocalise; where
the literature fixes the direction, 5 of 5 match it. As a predictor of *new* disease genes it is no better than chance
(scores 1.1% of positives). Read it as a mechanism label on known
associations, not a discovery tool.

**Known disease genes among colocalising pairs** (non-GWAS Open Targets 26.09 evidence, score ≥ 0.5;
1,000 permutations of disease labels)

| Pairs | n | already known | expected (shuffled) | fold | p |
|---|---|---|---|---|---|
| cis-pQTL coloc (shipped) | 2,495 | 2.44% | 0.36% | 6.9× | 0.001 |
| cis + trans pQTL coloc | 72,002 | 0.15% | 0.08% | 2.0× | 0.001 |
| eQTL coloc | 39,779 | 0.50% | 0.08% | 6.2× | 0.001 |

**Textbook pairs** (direction: effect on disease risk of alleles that raise the plasma protein)

| Protein | Disease | max CLPP | direction | expected |
|---|---|---|---|---|
| PCSK9 | coronary artery disease | 1.00 | ↑ risk | ↑ risk |
| LPA | coronary artery disease | 1.00 | ↑ risk | ↑ risk |
| APOE | Alzheimer disease | 1.00 | ↓ risk | ↓ risk |
| IL6R | coronary artery disease | 0.08 | ↓ risk | ↓ risk |
| IL1RL1 | asthma | not colocalising | | not settled |
| TYK2 | Crohn disease | not colocalising | | not settled |
| CFH | age-related macular degeneration | 1.00 | ↓ risk | ↓ risk |
| SORT1 | coronary artery disease | 0.20 | ↓ risk | not settled |

**Time split, new associations from non-GWAS sources** (219 diseases, 2,695 positives)

| Scorer | median AUROC (95% CI) | Δ AUROC vs popularity (95% CI) | positives with a score |
|---|---|---|---|
| Popularity (21.09 degree) | 0.800 (0.784–0.829) |  | 78.0% |
| L2G (max over loci) | 0.530 (0.513–0.550) | -0.219 (-0.245 to -0.189) | 11.7% |
| eQTL coloc (max CLPP) | 0.516 (0.500–0.532) | -0.256 (-0.282 to -0.227) | 3.3% |
| cis-pQTL coloc (max CLPP) | 0.512 (0.494–0.525) | -0.264 (-0.292 to -0.235) | 1.1% |
| cis + trans pQTL coloc | 0.512 (0.496–0.529) | -0.257 (-0.287 to -0.225) | 3.1% |

**Coverage.** 3,213 proteins have pQTL studies (UKB-PPP EUR, Sun 2018). Of the 609 colocalising
proteins, 451 also colocalise through an eQTL for some disease and 158 only
through the pQTL; 1,094 of the 2,495 pairs are also eQTL-coloc pairs. Direction: 1,232
pairs raise risk with higher protein, 1,262 lower it.

**Observational check (Deng et al., Cell 2025).** Deng et al. Cell 2025 tables not present (manual download; CC BY-NC, local only).
That source is CC BY-NC: it can only validate locally and never ships.

**Method.** eCAVIAR CLPP = Σ over shared 95%-set variants of PP_GWAS × PP_pQTL; pairs with CLPP ≥ 0.01. cis = Open Targets
`isTransQtl` false. Edge score = max CLPP over locus pairs; direction = sign of the CLPP-weighted product of effect signs.
Time-split scores are propagated up MONDO (max).

**Caveats.** Colocalisation is not Mendelian randomisation: LD with a nearby causal gene, and pQTLs that are really
protein-altering variants changing antibody binding (epitope effects on the Olink assay), both give colocalisation
without the protein level mattering. UKB-PPP is European-ancestry Olink; plasma levels need not reflect tissue
levels. The GWAS side uses 26.09 credible sets, so the time split is not fully prospective.
