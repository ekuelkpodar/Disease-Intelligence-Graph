# Off-targets and the proximity re-run

**Finding.** Adding measured off-targets (activity >= 6, i.e. <= 1 uM) raises the
median target count per drug from 1 to 2
(655 of 1,674 drugs gain targets). Proximity then ranks approved indications with
AUROC 0.653 vs 0.645 with mechanism targets only (AUPRC 0.0232 vs
0.0232; baseline 0.0110). On drugs that gained targets:
0.658 vs 0.643.

**Hypotheses** (z <= -2, no approval in the disease's lineage; **hypothesis, not a recommendation**):
7,343 with mechanism targets, 9,445 with full targets, 6,450 in
both. 893 mechanism-only hypotheses are no longer proximal once off-targets
count. Full table: `predictions/drug_repurposing_hypotheses_fulltargets.parquet`.

| Target source | drug-gene edges | drugs |
|---|---|---|
| mechanism | 11,905 | 4,178 |
| DrugCentral 2021-09-01 | 5,725 | 1,010 |
| ChEMBL 37 activity | 12,433 | 1,841 |

**Method.** Same drugs (1,674), diseases (531) and null model as v1; both target sets scored in one
pass with 1,000 permutations each.

**Caveats.** Activity data is biased to targets people screened, mostly kinases and GPCRs. A pChEMBL of 6 in an assay does
not mean the drug reaches that concentration in patients. Off-target binding can be the cause of side effects rather
than benefit; proximity cannot tell which.
