# Locus-to-gene vs nearest gene

**Finding.** Across 163,100 GWAS credible sets mapped to 1,337 MONDO diseases, the gene
Open Targets' L2G model ranks first is **not** the nearest protein-coding gene at
16% of loci (25,720). Among confident loci (top L2G
≥ 0.5) the share is 10%
(10,599 of 104,107). At 7,559 loci the
nearest gene is not among L2G's scored candidates at all. The lead variant lies inside a protein-coding gene
at 99,660 loci. With the TSS-only shortcut (ignoring gene bodies) the disagreement
would be 27% overall and
23% for confident loci: the definition of "nearest"
matters.

| Top L2G score | Loci | L2G gene ≠ nearest |
|---|---|---|
| 0–0.1 | 2,694 | 42% |
| 0.1–0.25 | 12,935 | 38% |
| 0.25–0.5 | 43,364 | 21% |
| 0.5–0.75 | 53,139 | 12% |
| 0.75–1 | 50,968 | 8% |

Disagreement falls as L2G confidence rises: L2G uses distance as one of its features, so confident calls
often *are* the nearest gene. Disagreement is therefore not evidence that L2G is right; it marks loci where
"nearest gene" and a learned, multi-feature assignment point to different genes.

## Obesity disorder (story card)

1,756 loci; 1,126 confident, of which 107
have an L2G gene that is not the nearest gene. Most confident example: 5_153779126_G_T
(−log10 p = 10.6): nearest gene **GRIA1**
(289.5 kb), L2G gene **GALNT10** (0.95).

**The FTO locus is not an example of disagreement in this data.**

| Lead variant | −log10 p | L2G gene | Nearest gene (body-aware) | Nearest TSS only |
|---|---|---|---|---|
| 16_53767042_T_C | 290.2 | FTO (0.99) | FTO (in gene body) | RPGRIP1L |
| 16_53767042_T_C | 245.4 | FTO (0.99) | FTO (in gene body) | RPGRIP1L |
| 16_53768582_C_T | 161.3 | FTO (0.99) | FTO (in gene body) | RPGRIP1L |

The IRX3/IRX5 mechanism (Claussnitzer et al., NEJM 2015) came from functional follow-up that L2G does not
capture, so it cannot be shown with L2G vs nearest gene.

## Method and caveats
L2G gene = highest-scoring gene per credible set in `evidence_gwas_credible_sets`; nearest gene = the
protein-coding gene containing the credible set's lead variant, else the closest protein-coding TSS (GRCh38, OT
`target`). One credible set can map to several
MONDO diseases and one disease has loci from many studies, so loci are (credible set, disease) pairs, not
independent genomic regions. L2G is itself a prediction (trained on gold-standard genes), so neither column is
ground truth.
