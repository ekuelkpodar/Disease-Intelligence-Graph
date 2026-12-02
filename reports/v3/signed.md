# Signed therapeutic hypotheses: does the drug push disease genes the right way?

**Finding.** The direction labels do not predict any held-out outcome: they are exploratory, not validated. Do the labels point the right way (odds-ratio 95% CI above 1)? MeDIC / curated contraindications: not significant; OnSIDES label adverse events: reversed; FAERS significant ADRs: reversed; Approved indications: yes; OnSIDES adverse events, excluding pairs approved in the disease lineage: reversed; FAERS significant ADRs, excluding pairs approved in the disease lineage: reversed; New phase ≥ 3 indications after 21.09: not significant.
Of 2,622,939 drug-disease pairs with at least one informative gene, 532,010 are labelled
likely_therapeutic, 541,445 likely_harmful and 1,549,484 direction_unknown. Of the
7,315 v1 repurposing hypotheses: direction_unknown 6,389, likely_harmful 519, likely_therapeutic 407
(network-robust subset: direction_unknown 988, likely_harmful 43, likely_therapeutic 54).

| Outcome | comparison (a vs b) | pairs a / b | outcome rate a / b / unknown | odds ratio a vs b (95% CI) | diseases with both labels |
|---|---|---|---|---|---|
| MeDIC / curated contraindications | harmful vs therapeutic | 541,445 / 532,010 | 0.07% / 0.08% / 0.22% | 0.95 (0.75–1.24) | 1,450 |
| OnSIDES label adverse events | harmful vs therapeutic | 541,445 / 532,010 | 0.62% / 0.72% / 1.73% | 0.86 (0.78–0.94) | 1,450 |
| FAERS significant ADRs (OT) | harmful vs therapeutic | 541,445 / 532,010 | 0.43% / 0.61% / 1.43% | 0.71 (0.65–0.78) | 1,450 |
| Approved indications (sanity check, not held out) | therapeutic vs harmful | 532,010 / 541,445 | 0.36% / 0.28% / 0.91% | 1.26 (1.11–1.42) | 1,450 |
| OnSIDES adverse events, excluding pairs approved in the disease lineage | harmful vs therapeutic | 539,918 / 530,117 | 0.55% / 0.62% / 1.44% | 0.87 (0.78–0.96) | 1,450 |
| FAERS significant ADRs, excluding pairs approved in the disease lineage | harmful vs therapeutic | 539,918 / 530,117 | 0.36% / 0.49% / 1.07% | 0.74 (0.67–0.81) | 1,450 |
| New phase ≥ 3 indications after 21.09 (time split) | therapeutic vs harmful | 37,079 / 35,925 | 0.24% / 0.23% / 0.26% | 1.06 (0.68–1.70) | 155 |

**Sensitivity** (odds ratios: harmful vs therapeutic for contraindications, therapeutic vs harmful for approved indications):

| Setting | contraindication | approved indication |
|---|---|---|
| main (depth 3, ≥ 1 gene, genetic direction) | 0.95 (0.75–1.24) | 1.26 (1.11–1.42) |
| depth 1 | 1.17 (0.99–1.41) | 0.95 (0.85–1.07) |
| depth 2 | 1.20 (0.98–1.48) | 1.22 (1.08–1.38) |
| min genes 3 | 0.86 (0.53–1.21) | 1.18 (0.95–1.48) |
| expression direction | 1.00 (0.78–1.26) | 1.28 (1.07–1.58) |

**Inputs.**
- Signed network: SIGNOR, 18,505 directed protein → protein edges over 6,161 genes
  (12,133 activating, 6,372 inhibiting; 180 pairs with both signs dropped).
- Gene risk direction (genetic): 102,078 disease-gene calls from GWAS × molecular-QTL colocalisation
  (1,043,135 colocalising credible-set pairs, CLPP ≥ 0.01) and 2,030 from LoF gene burden;
  103,874 combined. Where both exist they agree on 102 of 168 pairs.
  After propagation up MONDO: 341,579 pairs over 1,681 diseases.
  Expression direction (Expression Atlas) agrees with the genetic direction on 24,646 of 46,927 pairs
  (53%); it is used only as a sensitivity analysis.
- Drug direction: 11,032 of 11,905 drug-target edges signed from ChEMBL action type
  (8,326 inhibiting, 2,706 activating).
- Coverage: 1,538 diseases have a directed risk gene in SIGNOR; 3,573 drugs
  have a signed target in it.

**Method.** A drug sets its targets' activity to its action sign; the sign is propagated along shortest directed
SIGNOR paths (≤ 3 edges; per gene, the majority over all shortest paths, with the agreement fraction).
Therapeutic consistency = mean over reached genes with a genetic risk direction r of (propagated sign × −1 × r).
Labels were fixed before validation: likely_therapeutic if consistency ≥ 0.5, likely_harmful if
≤ −0.5, otherwise direction_unknown. Outcomes count for a disease when recorded for it or a MONDO
subtype. Odds ratios use a 0.5 Haldane correction; 95% CIs come from 1,000 bootstrap resamples of diseases.

**Caveats.** Coverage is the main limit: SIGNOR is curated signalling, so most drug-disease pairs are not reachable,
and "direction_unknown" usually means "not testable". The GWAS × QTL colocalisation is a lightweight eCAVIAR CLPP on
the 95% credible sets, not OT's coloc/COLOC-PIP table, and its eQTL direction is tissue-agnostic. Adverse-event
outcomes match MedDRA terms to disease names exactly and miss most synonyms, and they are confounded by indication
(a label or FAERS report often names the disease the drug is given for); the "excluding pairs approved in the
disease lineage" rows remove the known indications and were added after the first run showed this pattern. Approved indications are not held out
(the drugs were often developed against these genes), so that row is a sanity check, not a test.
