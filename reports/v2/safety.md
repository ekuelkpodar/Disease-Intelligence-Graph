# Safety lens: adverse-event proximity and per-drug safety records

**Finding.** Proximity of a drug's targets to an adverse-event disease module is a weak predictor of that event on its
label: median AUROC 0.57 across 14 adverse events, above 0.6 for
4. Treat the "close to an adverse-event module" flag as a prompt to check, not as a prediction.

| Adverse event | module genes | label-positive drugs | AUROC (mechanism) | AUROC (+ off-targets) | FAERS-positive drugs | AUROC FAERS |
|---|---|---|---|---|---|---|
| QT prolongation | 18 | 46 / 934 | 0.56 | 0.62 | 154 | 0.60 |
| Cholestasis | 15 | 30 / 934 | 0.66 | 0.60 | 44 | 0.44 |
| Hepatitis / liver injury | 21 | 255 / 934 | 0.57 | 0.57 | 88 | 0.53 |
| Interstitial lung disease | 51 | 108 / 934 | 0.38 | 0.38 | 104 | 0.46 |
| Peripheral neuropathy | 431 | 43 / 934 | 0.55 | 0.58 | 50 | 0.61 |
| Hypothyroidism | 509 | 51 / 934 | 0.66 | 0.66 | 35 | 0.72 |
| Pancreatitis | 30 | 161 / 934 | 0.55 | 0.53 | 37 | 0.49 |
| Heart failure | 207 | 89 / 934 | 0.49 | 0.55 | 73 | 0.62 |
| Seizures | 219 | 256 / 934 | 0.65 | 0.63 | 92 | 0.71 |
| Myopathy | 239 | 104 / 934 | 0.51 | 0.52 | 91 | 0.51 |
| Neutropenia | 40 | 273 / 934 | 0.54 | 0.57 | 182 | 0.52 |
| Thrombocytopenia | 93 | 252 / 934 | 0.56 | 0.57 | 127 | 0.59 |
| Pulmonary hypertension | 26 | 19 / 934 | 0.39 | 0.48 | 29 | 0.59 |
| Osteoporosis | 53 | 24 / 934 | 0.52 | 0.53 | 19 | 0.59 |

**Per-drug safety records** (shown on drug pages and repurposing cards, by evidence type): drug warnings for
1,260 drugs; target safety liabilities for 2,751 drugs; label adverse
events (OnSIDES, text-mined) for 1,045 drugs (74,674 drug-event pairs);
FAERS disproportionality signals for 3,799 drugs (118,247 pairs).

**Method.** Guney closest distance, 1,000 degree-matched random sets. Label positives: OnSIDES any
section; negatives: other drugs with an OnSIDES label. FAERS positives: Open Targets' significant reports (LLR above
the critical value).

**Caveats.** Label adverse events are extracted by a model and include very common, non-specific terms. FAERS reports
are voluntary and confounded by indication. Many adverse events (e.g. QT prolongation via hERG) depend on one target,
which proximity to a multi-gene disease module captures poorly. Nothing here is clinical advice.
