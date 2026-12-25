# Layer overlap and leave-one-layer-out

Generated from `reports/v4/overlap.json` (2026-12-25T18:58:52+00:00) by `dig/v4/overlap.py`. Do not edit by hand.

Overlap between layers is not validation: two layers built from the same records agree by construction, and a ranking that does not move when a layer is removed may only mean that the layer covers few of these diseases.

## Layers built from the same records

- **pathways** and **genes**: the pathway layer is the Reactome pathways of the disease's curated genes.
- **pathways** and **gwas**: the pathway layer also uses the disease's GWAS genes.

## Diseases with data in both layers

| | drugs | genes | gwas | ontology | pathways | phenotypes | semantic_pubmedbert | semantic_sapbert | semantic_tfidf |
|---|---|---|---|---|---|---|---|---|---|
| **drugs** | 1,137 | 225 | 280 | 1,137 | 667 | 265 | 1,137 | 1,137 | 1,137 |
| **genes** | 225 | 7,014 | 78 | 7,014 | 5,913 | 5,731 | 7,014 | 7,014 | 7,014 |
| **gwas** | 280 | 78 | 622 | 622 | 580 | 73 | 622 | 622 | 622 |
| **ontology** | 1,137 | 7,014 | 622 | 22,890 | 8,007 | 9,991 | 22,890 | 22,890 | 22,890 |
| **pathways** | 667 | 5,913 | 580 | 8,007 | 8,007 | 5,836 | 8,007 | 8,007 | 8,007 |
| **phenotypes** | 265 | 5,731 | 73 | 9,991 | 5,836 | 9,991 | 9,991 | 9,991 | 9,991 |
| **semantic_pubmedbert** | 1,137 | 7,014 | 622 | 22,890 | 8,007 | 9,991 | 22,890 | 22,890 | 22,890 |
| **semantic_sapbert** | 1,137 | 7,014 | 622 | 22,890 | 8,007 | 9,991 | 22,890 | 22,890 | 22,890 |
| **semantic_tfidf** | 1,137 | 7,014 | 622 | 22,890 | 8,007 | 9,991 | 22,890 | 22,890 | 22,890 |

## Overlap of neighbour lists, matched diseases only

For each disease with data in both layers, the Jaccard overlap of its two stored neighbour lists, counting only
neighbours that also have data in both layers. "Compared" leaves out diseases with no such neighbour in either list.
Lists hold each layer's top neighbours only, so a low overlap can also come from truncation.

| Layer A | Layer B | Diseases in both | Compared | Mean Jaccard | Median Jaccard |
|---|---|---|---|---|---|
| drugs | genes | 225 | 200 | 0.15 | 0.00 |
| drugs | gwas | 280 | 266 | 0.10 | 0.00 |
| drugs | ontology | 1,137 | 1,137 | 0.09 | 0.00 |
| drugs | pathways | 667 | 657 | 0.06 | 0.00 |
| drugs | phenotypes | 265 | 224 | 0.14 | 0.00 |
| drugs | semantic_pubmedbert | 1,137 | 1,137 | 0.14 | 0.09 |
| drugs | semantic_sapbert | 1,137 | 1,137 | 0.13 | 0.09 |
| drugs | semantic_tfidf | 1,137 | 1,137 | 0.04 | 0.00 |
| genes | gwas | 78 | 48 | 0.10 | 0.00 |
| genes | ontology | 7,014 | 7,014 | 0.11 | 0.04 |
| genes | pathways | 5,913 | 5,913 | 0.24 | 0.16 |
| genes | phenotypes | 5,731 | 5,702 | 0.07 | 0.00 |
| genes | semantic_pubmedbert | 7,014 | 7,014 | 0.07 | 0.05 |
| genes | semantic_sapbert | 7,014 | 7,014 | 0.08 | 0.05 |
| genes | semantic_tfidf | 7,014 | 7,014 | 0.03 | 0.00 |
| gwas | ontology | 622 | 622 | 0.12 | 0.00 |
| gwas | pathways | 580 | 577 | 0.33 | 0.25 |
| gwas | phenotypes | 73 | 43 | 0.15 | 0.00 |
| gwas | semantic_pubmedbert | 622 | 622 | 0.19 | 0.07 |
| gwas | semantic_sapbert | 622 | 622 | 0.18 | 0.00 |
| gwas | semantic_tfidf | 622 | 622 | 0.06 | 0.00 |
| ontology | pathways | 8,007 | 8,007 | 0.07 | 0.00 |
| ontology | phenotypes | 9,991 | 9,991 | 0.10 | 0.00 |
| ontology | semantic_pubmedbert | 22,890 | 22,890 | 0.16 | 0.11 |
| ontology | semantic_sapbert | 22,890 | 22,890 | 0.16 | 0.11 |
| ontology | semantic_tfidf | 22,890 | 22,890 | 0.06 | 0.00 |
| pathways | phenotypes | 5,836 | 5,835 | 0.06 | 0.00 |
| pathways | semantic_pubmedbert | 8,007 | 8,007 | 0.06 | 0.03 |
| pathways | semantic_sapbert | 8,007 | 8,007 | 0.06 | 0.03 |
| pathways | semantic_tfidf | 8,007 | 8,007 | 0.03 | 0.00 |
| phenotypes | semantic_pubmedbert | 9,991 | 9,991 | 0.11 | 0.06 |
| phenotypes | semantic_sapbert | 9,991 | 9,991 | 0.11 | 0.06 |
| phenotypes | semantic_tfidf | 9,991 | 9,991 | 0.05 | 0.00 |
| semantic_pubmedbert | semantic_sapbert | 22,890 | 22,890 | 0.33 | 0.29 |
| semantic_pubmedbert | semantic_tfidf | 22,890 | 22,890 | 0.14 | 0.08 |
| semantic_sapbert | semantic_tfidf | 22,890 | 22,890 | 0.11 | 0.05 |

## Removing one layer

Method `dig-comparison/2`, equal weights, biological layers only (drugs, genes, gwas, pathways, phenotypes). 300 diseases sampled (seed 0) from the 8,681 with at least two biological layers. Top 10. A row counts the sampled diseases that have data in the removed layer and in at least one other biological layer; the same diseases are ranked with and without it.

| Layer removed | Diseases | Mean top-list overlap | Top result changed | Median rank move | Top entries no longer ranked |
|---|---|---|---|---|---|
| drugs | 30 | 0.43 | 47% | 0.0 | 128 of 293 |
| genes | 218 | 0.65 | 45% | 2.0 | 202 of 2,107 |
| gwas | 30 | 0.82 | 27% | 1.0 | 4 of 291 |
| pathways | 265 | 0.44 | 58% | 2.0 | 1,002 of 2,611 |
| phenotypes | 226 | 0.42 | 69% | 2.0 | 929 of 2,211 |

## Raising a table's threshold

- **drugs** (shared items, source threshold 1.0): at 1: 13,001 pairs, 1,137 diseases; at 2: 5,057 pairs, 645 diseases; at 3: 3,179 pairs, 461 diseases; at 5: 1,394 pairs, 293 diseases.
- **genes** (shared items, source threshold 1.0): at 1: 19,850 pairs, 7,014 diseases; at 2: 972 pairs, 574 diseases; at 3: 375 pairs, 261 diseases; at 5: 99 pairs, 95 diseases.
- **gwas** (IDF-cosine, source threshold 0.3): at 0.3: 814 pairs, 622 diseases; at 0.4: 419 pairs, 435 diseases; at 0.5: 259 pairs, 313 diseases; at 0.6: 142 pairs, 207 diseases; at 0.7: 99 pairs, 152 diseases.
- **pathways** (IDF-cosine, source threshold 0.3): at 0.3: 154,808 pairs, 8,007 diseases; at 0.4: 98,958 pairs, 7,891 diseases; at 0.5: 68,190 pairs, 7,615 diseases; at 0.6: 49,429 pairs, 7,232 diseases; at 0.7: 35,831 pairs, 6,784 diseases.
- **phenotypes** (IDF-cosine, source threshold 0.3): at 0.3: 130,892 pairs, 9,991 diseases; at 0.4: 45,780 pairs, 7,536 diseases; at 0.5: 21,054 pairs, 4,815 diseases; at 0.6: 11,201 pairs, 2,923 diseases; at 0.7: 6,546 pairs, 1,839 diseases.
