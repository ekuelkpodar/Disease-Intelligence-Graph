# Metabolomics without HMDB: what open data can supply (evaluation, report only)

**Finding.** Metabolite GWAS colocalisation is a usable open source of metabolite–disease links. 1,406 of
2,959 metabolite and lipid traits share a causal variant with at least one of 730 diseases
(85,955 trait–disease pairs; 38,495 with CLPP ≥ 0.5). It ranks the textbook disease in the top 3 for
3 of 5 classic analytes (top 10: 5). Two problems keep it out of the graph for now. First, it is dense:
each textbook trait reaches 360–496 diseases. Second, 0 of 3,079 EFO metabolite traits
carry a ChEBI cross-reference in the Open Targets export, so they cannot join DIG's ChEBI-keyed metabolite nodes. MetaboLights
cannot fill the gap: no disease annotation, no effect sizes.

**GWAS side.** 45,563 GWAS Catalog studies of 2,959 traits (descendants of EFO "metabolite measurement" and
"lipid measurement", plus urate, glucose, bilirubin and serum creatinine); 2,309 traits are a
single named metabolite (not a ratio or an unidentified "X-" feature).

**Textbook check** (expected disease's rank among all diseases colocalising with the trait, by distinct disease loci)

| Trait | Expected disease | rank | colocalising disease loci |
|---|---|---|---|
| urate measurement | gout | 1 of 370 | 999 |
| glucose measurement | type 2 diabetes mellitus | 1 of 401 | 2,517 |
| bilirubin measurement | cholelithiasis | 9 of 360 | 114 |
| serum creatinine amount | chronic kidney disease | 6 of 472 | 194 |
| total cholesterol measurement | coronary artery disorder | 2 of 496 | 675 |

**MetaboLights** (EB-eye dump, 3,751 studies). The `disease` field is filled in 0 studies.
1,079 are human; 429 of those name a MONDO disease in the title
(180 distinct diseases). 1,653 studies list ChEBI-identified metabolites
(63,776 distinct ChEBI ids), but without per-metabolite effect sizes or case/control direction.
Usable as a pointer to experimental data, not as metabolite–disease evidence.

**What would make this shippable.** (1) A trait → ChEBI map: the EFO OWL's logical definitions or ChEBI's own name
table (both need a licence-gate entry). (2) A specificity filter: keep a trait–disease pair only when it beats the
trait's background rate of colocalisation across diseases (as 4a's permutation does). (3) Direction, which the
coloc already records, checked against known biology (higher urate → gout).

**Caveats.** Colocalisation counts here are inflated by the many GWAS of the same trait (glucose: hundreds of studies)
and by large disease GWAS. Ranks use raw locus counts, so diseases with large GWAS are favoured. Not
Mendelian randomisation.
