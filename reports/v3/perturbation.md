# Perturbation signatures: does reversing a disease's expression signature find its drugs?

**Finding.** No signature source beats the popularity baseline on either split.
Better than chance (AUROC CI above 0.5): LINCS L1000 consensus on zero-shot disease.
Signature reversal is a weak, largely independent signal, kept as one input for the Phase 5 ensemble rather than
a stand-alone predictor.

**Data.** 133 diseases have an Expression Atlas signature with ≥ 10 differentially expressed landmark
genes (of 978 L1000 landmarks). Drugs: LINCS 1,099 (ChEMBL-mapped DrugBank consensus
signatures); Tahoe-100M 379 drugs over 50 cancer cell lines from 1,026 streamed
shards, 255 matched to ChEMBL by name (249 with a signature after merging salts).

| Split | Drug signatures | diseases / drugs evaluated | reversal AUROC (95% CI) | popularity AUROC | Δ vs popularity (95% CI) |
|---|---|---|---|---|---|
| Time split (new late-phase indications, 21.09 → 26.09) | LINCS L1000 consensus | 23 / 572 | 0.527 (0.449–0.569) | 0.780 (0.675–0.807) | -0.210 (-0.305 to -0.126) |
| Time split (new late-phase indications, 21.09 → 26.09) | Tahoe-100M pseudobulk | 15 / 152 | 0.692 (0.405–0.752) | 0.544 (0.282–0.741) | +0.015 (-0.195 to +0.229) |
| Zero-shot disease (category held out) | LINCS L1000 consensus | 63 / 551 | 0.568 (0.529–0.627) | 0.601 (0.497–0.689) | +0.004 (-0.070 to +0.077) |
| Zero-shot disease (category held out) | Tahoe-100M pseudobulk | 51 / 136 | 0.559 (0.493–0.668) | 0.504 (0.437–0.593) | +0.053 (-0.027 to +0.134) |

**Do the two drug sources agree?** For the 93 drugs profiled by both, the same drug's LINCS and Tahoe
signatures have median cosine 0.034, against -0.003 for random drug pairs;
23% of same-drug pairs exceed the 95th percentile of random pairs
(one-sided Mann–Whitney p = 1.6e-06). Different cell lines, platforms and doses, so low agreement is expected.

**Method.** Disease signature = mean log2 fold change per landmark gene over Expression Atlas contrasts (OT 26.09 evidence;
genes not called differentially expressed = 0). LINCS: consensus moderated z (Himmelstein et al., figshare 3085426,
from GSE92742 level 5). Tahoe: DESeq2 Wald statistic vs DMSO at each drug × cell line's highest dose, averaged over cell
lines; the 88.9 GB table was streamed shard by shard and only landmark rows kept. Drug signatures are z-scored across
genes. Reversal = −cosine(disease, drug). Each source is evaluated only on the drugs it covers and on diseases with a
signature and ≥ 1 positive among those drugs, against popularity on the same restricted split.

**Caveats.** Expression Atlas gives only significant genes, so disease signatures are sparse. Tahoe profiles cancer
cell lines and LINCS mostly cancer lines too: non-cancer disease tissue is not modelled. Drug name matching to ChEMBL
can miss or mis-map salts and synonyms. Few diseases pass all filters on the time split, so CIs are wide.
