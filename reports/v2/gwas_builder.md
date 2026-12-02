# GWAS module builder

**Finding.** Diseases with very large GWAS gene sets (v1 excluded anything above 500 genes) can be tested by
building the module from stricter loci. For type 2 diabetes, the strongest module within v1's 20-500 gene range is at -log10 p >= 12 and L2G >= 0.7: 273 genes, LCC 27, z = 11.7. Across all 58 grid cells of the 5 diseases, L2G genes
give a higher module z than nearest genes in 45 (78%). L2G genes usually form the tighter interactome module, although the two rules pick the same gene at most strong loci, so the gap is modest.


### type 2 diabetes mellitus (7,695 loci)

| -log10 p >= | L2G >= | loci | L2G genes | LCC | z | nearest genes | z (nearest) |
|---|---|---|---|---|---|---|---|
| 8 | 0.5 | 4,794 | 871 | 247 | 4.9 | 864 | 2.9 |
| 8 | 0.7 | 3,110 | 546 | 91 | 7.7 | 545 | 5.9 |
| 8 | 0.9 | 754 | 142 | 5 | 2.7 | 144 | 2.1 |
| 12 | 0.5 | 2,419 | 421 | 68 | 8.5 | 418 | 7.9 |
| 12 | 0.7 | 1,694 | 273 | 27 | 11.7 | 271 | 13.1 |
| 12 | 0.9 | 464 | 76 | 2 | 0.0 | 76 | 0.0 |
| 20 | 0.5 | 1,072 | 193 | 8 | 2.6 | 194 | 5.1 |
| 20 | 0.7 | 827 | 133 | 7 | 5.2 | 130 | 8.1 |
| 20 | 0.9 | 281 | 41 | 2 | 1.1 | 40 | 0.9 |
| 30 | 0.5 | 545 | 93 | 4 | 3.2 | 94 | 2.8 |
| 30 | 0.7 | 436 | 67 | 4 | 3.8 | 67 | 3.5 |
| 30 | 0.9 | 168 | 23 | 2 | 2.3 | 22 | 2.4 |

### Alzheimer disease (1,797 loci)

| -log10 p >= | L2G >= | loci | L2G genes | LCC | z | nearest genes | z (nearest) |
|---|---|---|---|---|---|---|---|
| 8 | 0.5 | 1,036 | 374 | 51 | 3.8 | 369 | 2.3 |
| 8 | 0.7 | 606 | 183 | 26 | 12.3 | 183 | 8.5 |
| 8 | 0.9 | 198 | 48 | 6 | 6.4 | 48 | 6.4 |
| 12 | 0.5 | 458 | 131 | 13 | 7.0 | 135 | 6.3 |
| 12 | 0.7 | 298 | 67 | 12 | 16.4 | 70 | 14.5 |
| 12 | 0.9 | 123 | 20 | 4 | 8.0 | 21 | 7.8 |
| 20 | 0.5 | 200 | 42 | 8 | 11.2 | 44 | 9.1 |
| 20 | 0.7 | 137 | 25 | 8 | 13.2 | 26 | 12.4 |
| 20 | 0.9 | 87 | 10 | 4 | 11.3 | 12 | 13.0 |
| 30 | 0.5 | 132 | 20 | 7 | 14.6 | 23 | 10.0 |
| 30 | 0.7 | 99 | 15 | 7 | 16.5 | 17 | 13.5 |
| 30 | 0.9 | 75 | 8 | 4 | 17.1 | 10 | 15.5 |

### obesity disorder (1,756 loci)

| -log10 p >= | L2G >= | loci | L2G genes | LCC | z | nearest genes | z (nearest) |
|---|---|---|---|---|---|---|---|
| 8 | 0.5 | 1,038 | 437 | 80 | 8.1 | 441 | 4.7 |
| 8 | 0.7 | 591 | 261 | 15 | 4.7 | 263 | 5.0 |
| 8 | 0.9 | 111 | 46 | 2 | 1.0 | 46 | 0.8 |
| 12 | 0.5 | 327 | 124 | 2 | -0.7 | 116 | 4.0 |
| 12 | 0.7 | 192 | 77 | 2 | 0.2 | 74 | 0.1 |
| 12 | 0.9 | 55 | 19 | 1 | -0.3 | 19 | -0.3 |
| 20 | 0.5 | 90 | 29 | 1 | -0.6 | 29 | -0.6 |
| 20 | 0.7 | 66 | 19 | 1 | -0.3 | 19 | -0.3 |
| 20 | 0.9 | 25 | 4 | n/a | n/a | 4 | n/a |
| 30 | 0.5 | 24 | 5 | 1 | -0.1 | 5 | -0.0 |
| 30 | 0.7 | 21 | 5 | 1 | -0.1 | 5 | -0.0 |
| 30 | 0.9 | 12 | 2 | n/a | n/a | 2 | n/a |

### atrial fibrillation (4,897 loci)

| -log10 p >= | L2G >= | loci | L2G genes | LCC | z | nearest genes | z (nearest) |
|---|---|---|---|---|---|---|---|
| 8 | 0.5 | 3,068 | 566 | 178 | 4.2 | 569 | 4.4 |
| 8 | 0.7 | 1,885 | 380 | 77 | 9.9 | 385 | 8.8 |
| 8 | 0.9 | 403 | 118 | 4 | 1.0 | 119 | 0.0 |
| 12 | 0.5 | 1,685 | 317 | 87 | 8.0 | 319 | 6.9 |
| 12 | 0.7 | 1,045 | 219 | 47 | 11.7 | 222 | 10.4 |
| 12 | 0.9 | 244 | 71 | 4 | 3.4 | 71 | 1.7 |
| 20 | 0.5 | 854 | 169 | 27 | 10.8 | 164 | 7.7 |
| 20 | 0.7 | 529 | 115 | 5 | 1.9 | 112 | 1.1 |
| 20 | 0.9 | 136 | 45 | 3 | 2.4 | 43 | 0.7 |
| 30 | 0.5 | 477 | 102 | 7 | 2.6 | 95 | 2.3 |
| 30 | 0.7 | 294 | 71 | 4 | 3.0 | 67 | 3.2 |
| 30 | 0.9 | 74 | 28 | 3 | 3.5 | 26 | 1.7 |

### coronary artery disorder (3,433 loci)

| -log10 p >= | L2G >= | loci | L2G genes | LCC | z | nearest genes | z (nearest) |
|---|---|---|---|---|---|---|---|
| 8 | 0.5 | 2,254 | 406 | 27 | 5.5 | 431 | 3.0 |
| 8 | 0.7 | 1,562 | 261 | 16 | 8.7 | 273 | 6.0 |
| 8 | 0.9 | 577 | 94 | 11 | 16.4 | 102 | 10.7 |
| 12 | 0.5 | 1,098 | 195 | 17 | 8.8 | 199 | 5.4 |
| 12 | 0.7 | 773 | 131 | 15 | 15.9 | 136 | 9.4 |
| 12 | 0.9 | 345 | 57 | 11 | 16.5 | 61 | 15.2 |
| 20 | 0.5 | 471 | 91 | 10 | 12.1 | 92 | 7.8 |
| 20 | 0.7 | 315 | 74 | 10 | 14.6 | 76 | 9.5 |
| 20 | 0.9 | 154 | 39 | 10 | 15.2 | 40 | 11.8 |
| 30 | 0.5 | 229 | 51 | 8 | 11.6 | 54 | 7.1 |
| 30 | 0.7 | 132 | 40 | 8 | 11.6 | 43 | 8.5 |
| 30 | 0.9 | 73 | 24 | 8 | 15.6 | 26 | 10.9 |


**Method.** Lead-variant p-values from Open Targets 26.09 credible sets; one top-L2G gene per locus; nearest gene by the
body-aware rule. LCC z against 1,000 degree-matched random gene sets. Thresholds are a grid, so the
best cell is selected after looking: treat it as exploratory.

**Caveats.** Stricter p-values favour loci with large effects or large studies, not necessarily core biology. Many loci
share genes across studies, so locus counts overstate independent signals. The browser builder uses fewer permutations
(shown on screen) and its z will vary slightly between runs.
