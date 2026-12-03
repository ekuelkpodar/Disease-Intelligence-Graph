# Clinical-trial labels (Phase 5f): failed trials as hard negatives

**Finding.** 224,721 interventional drug/biological trials; 29,246 were terminated, suspended or
withdrawn (25,665 with a reason). Stop reasons: enrolment 7,914, other 7,630, business 6,159, none 3,581, efficacy 2,062, safety 1,900. 99,778 trials map to at least one
MONDO disease × ChEMBL drug pair (84,730 distinct pairs, 2,469 diseases, 7,028 drugs).
**1,735 hard negatives** (437 diseases, 687 drugs): a phase ≥ 2 trial stopped for efficacy and the pair
never reached phase ≥ 3 or approval. They are used in `benchmark.md` ("held-out positives vs trial failures") and as
counter-evidence in Phase 5e; never as graph edges.

**Method.** ClinicalTrials.gov API v2 bulk export, streamed from the zip (never unpacked). Conditions: CT.gov's derived
MeSH condition terms, mapped to MONDO through MONDO's MeSH cross-references (exact id). Interventions: name and other
names, mapped to ChEMBL parents through Open Targets 26.09 drug names, synonyms and trade names (exact,
case-insensitive, parenthetical dose text removed). why_stopped: keyword rules with precedence efficacy > safety >
business > enrolment > other; known-answer tests in `tests/test_trials_v3.py`.

**Caveats.** Keyword rules miss free-text reasons and cannot tell "futility for this dose" from "the drug does not
work". Exact MeSH and name matching under-maps (combination products, codes like ABC-123). A failed trial for one
population or line of therapy is not proof the drug never works for the disease. ClinicalTrials.gov terms were not
read in full, so the data stay local (data/processed, gitignored) and never reach the web bundle.
