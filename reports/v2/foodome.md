# Foodome: polyphenol targets and disease modules

**Finding.** EGCG: AUROC 0.66 over 72 CTD therapeutic diseases (37 targets). Across 30 polyphenols with >= 5 curated therapeutic
diseases, the median AUROC is 0.58 and 70% are above 0.5. Do et al. (2021) reported the same direction with
STITCH targets; the effect here is a test of whether it holds with ChEMBL targets and the current graph.

| Polyphenol | targets | CTD therapeutic diseases | AUROC |
|---|---|---|---|
| Xanthotoxin | 5 | 18 | 0.77 |
| Myricetin | 35 | 10 | 0.76 |
| Morin | 19 | 21 | 0.76 |
| Daidzein | 5 | 7 | 0.71 |
| Flavones | 10 | 25 | 0.71 |
| Epigallocatechin-3-gallate | 37 | 72 | 0.66 |
| Baicalein | 12 | 34 | 0.65 |
| Kaempferol | 30 | 25 | 0.65 |
| Genistein | 24 | 77 | 0.63 |
| trans-p-Coumaric acid | 8 | 15 | 0.62 |
| Luteolin | 41 | 15 | 0.61 |
| trans-Ferulic acid | 6 | 22 | 0.60 |

**Coverage.** 1,437 FooDB polyphenols are reported in foods; 338 map to ChEMBL
by InChIKey; 111 have human targets at pChEMBL >= 5; 57 have >= 3
interactome targets and are scored against 1,039 diseases (3,666 proximal pairs, z <= -2).

**Licensing.** FooDB is CC BY-NC 4.0 and CTD forbids redistribution: food names and CTD labels stay on this machine.
The public app shows compound-level proximity only.

**Caveats.** Most polyphenols have few measured targets, and the measured ones are biased to screening panels (kinases,
CYPs). CTD "therapeutic" links come from literature curation and include animal and cell studies. Bioavailability of
dietary polyphenols is low, so target engagement in people is uncertain. Nothing here is dietary advice.
