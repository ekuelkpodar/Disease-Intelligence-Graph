# Population comorbidity (Austrian hospital data)

**Finding.** Of 36,303 ICD-10 code pairs with at least 10 co-occurring
patients, 12,568 (35%) are positively associated at
FDR < 0.01 after adjusting for age, sex and period. Significance is cheap with 8.9M patients, so the
disparity-filter backbone keeps 1,476 edges (median OR 4.0 vs
2.4 for all significant pairs).

**Non-genetic share.** Among 373 backbone pairs where both codes have disease genes,
38% share no gene and have non-overlapping interactome modules
(s_AB >= 0); 39% share no gene at all (module overlap counted or not).
Over all 9,295 tested pairs with genes on both sides, genetically linked pairs co-occur
more strongly (median OR 0.80 vs
0.75; both are below 1, plausibly because every patient was hospitalised, which induces
negative associations (Berkson's bias); one-sided Mann-Whitney p = 3.1e-04) and are
more often in the backbone (5% vs
3%).

**Age ordering.** 564 backbone edges join codes whose prevalence-weighted mean age
differs by at least one 10-year group; the web app shows them as "usually diagnosed earlier / later".

**Method.** Mantel-Haenszel OR over 96 strata (sex x 8 age groups x 6 periods) from the published 2x2
tables; Robins-Breslow-Greenland CI; CMH test; Benjamini-Hochberg; disparity filter alpha 0.05
on co-occurrence counts. 83 ICD-10 asterisk and agent codes ("... in diseases classified
elsewhere", B95-B98) are excluded: coding rules force them to appear with their underlying condition, which produced
odds ratios in the thousands before the fix. ICD-10 to MONDO: 325 codes map exactly (a MONDO class carries the code),
357 only through finer codes (the ICD category is broader than the MONDO classes);
370 codes have interactome disease genes.

**Caveats.**
* Austria only, hospital stays only, 2003-2014. Outpatient-only conditions are missing or undercounted.
* Three-character ICD-10 codes are coarse; "narrower" mappings attach a whole ICD category to MONDO subclasses.
* "Non-genetic" means no shared gene *in this graph* (curated causal + GWAS L2G >= 0.5) and no module overlap;
  missing genetics, shared environment, treatment side effects and coding practice all land here.
* Age ordering is population-level and cross-sectional. It is not a patient trajectory and not causal.
* Codes without genes (most injuries, infections) are excluded from the genetic comparison.
