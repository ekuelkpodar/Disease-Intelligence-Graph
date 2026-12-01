# Network separation and disease similarity

**Finding.** Of 537,162 disease pairs, 50,164
(9.3%) have overlapping interactome modules (s_AB < 0).

* Overlapping pairs share **4.1x** more approved drugs and have
  more similar tissue-expression profiles, across all pairs.
* **Symptoms: Menche et al.'s result reproduces only where the data are comparable.** Across all pairs,
  overlapping modules are *not* more symptom-similar (0.89x). Among pairs where both
  diseases' genes are mostly curated (Mendelian) links, overlapping pairs are **2.74x** more
  symptom-similar (one-sided Mann-Whitney p = 1.1e-183, 439
  overlapping of 39,689 pairs). With both diseases annotated by >= 20 HPO terms the
  overlapping pairs are 1.27x more similar (p = 4.0e-11), but the
  rank correlation across all s_AB values is positive (rho = +0.15), so that
  stratum is mixed. Among GWAS-dominated pairs the rank test finds no difference
  (p = 8.0e-01; the 1.42x mean ratio comes from a few outlying pairs).
* Why the pooled result flips: the GWAS share of a disease's genes correlates with s_AB
  (Spearman -0.64). Pleiotropic GWAS genes make common complex
  diseases look overlapping, and those diseases have sparse HPO annotation
  (rho(s_AB, min HPO terms) = +0.31). Pooling mixes two populations.

## All pairs
| Similarity | overlapping (s<0) | separated (s>=0) | ratio | Spearman rho vs s_AB | MW p (overlap > sep) |
|---|---|---|---|---|---|
| symptom similarity | 0.0424 | 0.0474 | 0.89x | +0.265 | 1.0e+00 |
| shared approved drugs (Jaccard) | 0.0206 | 0.0051 | 4.07x | -0.194 | 0.0e+00 |
| tissue co-expression (Pearson r) | 0.9082 | 0.7931 | 1.15x | -0.508 | 0.0e+00 |

## Both diseases mostly curated genes (GWAS share < 50%)
| Similarity | overlapping (s<0) | separated (s>=0) | ratio | Spearman rho vs s_AB | MW p (overlap > sep) |
|---|---|---|---|---|---|
| symptom similarity | 0.4351 | 0.1589 | 2.74x | -0.114 | 1.1e-183 |
| shared approved drugs (Jaccard) | 0.2428 | 0.0085 | 28.62x | -0.193 | 1.6e-238 |
| tissue co-expression (Pearson r) | 0.9163 | 0.6739 | 1.36x | -0.408 | 3.0e-172 |

## Both diseases mostly GWAS genes
| Similarity | overlapping (s<0) | separated (s>=0) | ratio | Spearman rho vs s_AB | MW p (overlap > sep) |
|---|---|---|---|---|---|
| symptom similarity | 0.0366 | 0.0258 | 1.42x | +0.033 | 8.0e-01 |
| shared approved drugs (Jaccard) | 0.0186 | 0.0061 | 3.06x | -0.157 | 0.0e+00 |
| tissue co-expression (Pearson r) | 0.9096 | 0.8486 | 1.07x | -0.358 | 0.0e+00 |

**Method.** 1,039 diseases with 20-500 interactome genes (8,719 distinct genes).
Ancestor/descendant pairs excluded (2,079). Definitions in the
module docstring of `dig/netsci/separation.py`.

**Caveats.** Tissue co-expression is computed on each disease's *mean* gene profile, which flattens
toward a common profile as gene sets grow (rho(co-expression, smaller gene-set size) =
+0.34); treat its absolute level with caution. Gene and
phenotype propagation make siblings share annotations by construction. HPO annotates rare disease far
more densely than common disease. A negative s_AB says two gene sets are close in an incomplete,
literature-biased interactome; it is not a mechanism.
