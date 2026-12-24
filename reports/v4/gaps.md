# Research gaps: coverage and attention by disease family

Generated from `reports/v4/gaps.json` (2026-12-24T05:07:43+00:00) by `dig/v4/gaps.py`. Do not edit by hand.

Attention and coverage are different things. Few papers is not proof of novelty, no mapped paper count is not proof that a disease is unstudied, and a layer with data is not evidence strength.

## Layers

| Layer | Class | Diseases with data | A disease without data means |
|---|---|---|---|
| drugs | biological | 1,137 | not known (no input, or nothing above the table threshold) |
| genes | biological | 7,014 | not known (no input, or nothing above the table threshold) |
| gwas | biological | 622 | not known (no input, or nothing above the table threshold) |
| ontology | ontology | 22,890 | no input |
| pathways | biological | 8,007 | not known (no input, or nothing above the table threshold) |
| phenotypes | biological | 9,991 | not known (no input, or nothing above the table threshold) |
| semantic_pubmedbert | text | 22,890 | no input |
| semantic_sapbert | text | 22,890 | no input |
| semantic_tfidf | text | 22,890 | no input |

Diseases by number of biological layers with data (5 biological layers: drugs, genes, gwas, pathways, phenotypes): 0 layers: 10,167, 1 layers: 4,042, 2 layers: 3,526, 3 layers: 4,964, 4 layers: 170, 5 layers: 21.

## Publication attention

Of 22,890 diseases, 8,790 have a mapped paper count and 14,100 have none; 0 share their count with another MONDO class. A count of 0 means no PubTator concept is mapped to this MONDO class: a mapping gap, not a measured zero. A shared count belongs to a concept that several MONDO classes map to, so it over-counts each of them. Gene counts are curated causal and GWAS (L2G >= 0.5) genes from the v2 attention analysis.

## By disease family

Each row's denominator is the number of diseases in the family. The median counts only diseases that have a mapped
paper count.

| Family | Diseases | No biological layer | All biological layers | No mapped paper count | Median papers (counted only) |
|---|---|---|---|---|---|
| auditory ent | 329 | 89 | 0 | 157 | 89 |
| breast | 25 | 17 | 0 | 19 | 8,210 |
| cancer or benign tumor | 4,697 | 3,755 | 13 | 3,962 | 3,882 |
| cardiovascular | 1,142 | 449 | 0 | 642 | 1,092 |
| connective tissue | 89 | 30 | 0 | 62 | 2,392 |
| developmental | 656 | 118 | 0 | 358 | 86 |
| digestive | 277 | 144 | 1 | 149 | 5,932 |
| endocrine | 764 | 224 | 1 | 418 | 756 |
| genetic other | 1,804 | 765 | 0 | 984 | 103 |
| hematologic | 386 | 109 | 1 | 203 | 561 |
| immune | 883 | 303 | 1 | 531 | 883 |
| infectious | 1,064 | 780 | 0 | 517 | 4,112 |
| integumentary | 765 | 248 | 0 | 405 | 324 |
| metabolic | 1,379 | 314 | 0 | 789 | 452 |
| mouth | 33 | 24 | 0 | 9 | 3,286 |
| musculoskeletal | 1,494 | 451 | 0 | 748 | 232 |
| nervous system | 4,346 | 1,087 | 2 | 2,525 | 136 |
| nutritional | 24 | 14 | 0 | 6 | 6,082 |
| other | 164 | 128 | 0 | 126 | 8,269 |
| psychiatric | 269 | 178 | 1 | 126 | 8,016 |
| reproductive | 338 | 126 | 0 | 231 | 2,454 |
| respiratory | 401 | 170 | 1 | 220 | 1,720 |
| syndromic | 525 | 197 | 0 | 303 | 79 |
| urinary | 390 | 138 | 0 | 233 | 1,254 |
| visual | 646 | 309 | 0 | 377 | 356 |

## Not available in this build

- **source diversity by database**: needs the per-edge sources of the assembled graph, which this build did not have; the number of biological layers with data is shown instead and is a weaker thing.
- **age of evidence**: the similarity layers carry no observation or publication dates, so nothing can be said about how old the evidence is.
