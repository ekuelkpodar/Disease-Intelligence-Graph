# Hypotheses with uncertainty and counter-evidence (Phase 5e)

**Finding.** Of 7,315 drug-repurposing hypotheses (438 diseases), the ensemble scores 7,315;
median calibrated probability 0.0070. 7,102 fall inside the disease's 90% conformal set and
5,940 inside the 80% set. 569 carry at least one strong piece of counter-evidence
(harmful direction 519; contraindicated in the disease lineage 25; a trial in the lineage
failed for efficacy 20 or stopped for safety 5). Median probability with counter-evidence
0.0066, without 0.0088. 5,868 hypotheses involve a drug whose targets have a recorded safety
liability (common; shown, not counted as evidence against).

**Robustness.** Components (of 11) ranking the drug in the disease's top 10%: 0: 407 · 1: 1,901 · 2: 1,732 · 3: 1,613 · 4: 946 · 5: 464 · 6: 177 · 7: 53 · 8: 20 · 9: 2. Interactomes supporting
(Phase 1): 0: 603 · 1: 4,069 · 2: 1,558 · 3: 872 · 4: 213. Supporting paths from the path model exported for 1,784 hypotheses (top 5 per disease).

**Method.** Production split: current graph, every current indication as a training label. Components:
proximity_z, diamond, rwr, multimodal, similar_diseases, signed_consistency, signature_reversal, text_gene_centroid, text_disease_gene, text_similar_diseases, pathnet. Calibration and conformal thresholds come from the zero-shot split's cross-fitted stacker
(thresholds: 90% set p ≥ 0.0032, 80% set p ≥ 0.0042). Counter-evidence: MeDIC
contraindications (text-mined), Phase 2 signed label, OT target safety events, ClinicalTrials.gov (local only).

**Caveats.** The conformal guarantee is marginal over zero-shot held-out positives, not per hypothesis, and assumes
production diseases resemble the zero-shot ones. The covariates are standardised on the production split. Paths
are gradient-importance paths of one model, an explanation of the model, not of biology.
