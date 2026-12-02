# Endophenotype modules

**Finding.** Of 1,488 diseases with 10-1000 interactome
genes, 320 (22%) sit closer than chance
(z <= -2) to at least one of the four endophenotype modules and 0 to all
four. Most of that proximity comes from shared genes: without them, at most
3% of diseases are proximal to any one
module. This is weaker than the "common core" picture of Ghiassian et al. (2016), who used hand-curated modules
and a smaller set of complex diseases. Keyword sanity check (AUROC without shared genes >= 0.7):
passed by Thrombosis, Fibrosis;
worse than random for Oxidative stress.
Too few keyword diseases (< 5) for the check to mean much: Fibrosis.

| Endophenotype | genes in interactome | module LCC z | diseases proximal | proximal, no shared gene | keyword diseases | keyword AUROC | AUROC, no shared gene |
|---|---|---|---|---|---|---|---|
| Inflammation | 183 | 47.7 | 10% | 1% | 100 | 0.66 | 0.55 |
| Thrombosis | 102 | 34.5 | 7% | 3% | 16 | 0.94 | 0.79 |
| Fibrosis | 64 | 49.4 | 4% | 1% | 2 | 0.69 | 0.70 |
| Oxidative stress | 179 | 6.5 | 9% | 1% | 14 | 0.21 | 0.41 |

"Keyword AUROC" is a sanity check: do diseases whose names match the endophenotype (e.g. "thromb|coagul|hemophilia")
rank as more proximal? The no-shared-gene column repeats it after removing diseases that share any gene with the
module, because shared genes make proximity trivial.

**Method.** GO 2026-07-26, GOA human, evidence codes EXP, HDA, HEP, HGI, HMP, HTP, IC, IDA, IEP, IGI, IMP, IPI, TAS; true-path propagation
over is_a and part_of. Guney closest distance; 1,000 degree-matched random disease and module sets.

**Caveats.** GO process annotations follow research attention, so well-studied genes are over-represented in every
module. The modules are large and hub-rich, which makes many diseases "proximal". Proximity says nothing about
direction (a disease may suppress inflammation rather than drive it). These are predictions (`evidence_type:
predicted`) and are stored outside the curated graph.
