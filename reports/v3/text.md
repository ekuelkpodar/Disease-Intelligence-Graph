# Text embeddings (Phase 5a): a biomedical sentence encoder replaces TF-IDF in the Map

**Finding.** On the Map's held-out-structure test (15,283 diseases), the PubMedBERT sentence
encoder changes the share of 10 nearest neighbours that share a curated gene by +0.044, the share in the
same MONDO category by +0.129, and the AUROC for gene-sharing disease pairs by
+0.026, relative to TF-IDF. The Map's text block now uses the encoder (PCA to 64-d); TF-IDF is kept
as an ablation.

| Text block | 10-NN share a curated gene | 10-NN same MONDO category | AUROC, gene-sharing pairs |
|---|---|---|---|
| tfidf | 0.035 | 0.594 | 0.777 |
| pubmedbert | 0.079 | 0.723 | 0.803 |
| sapbert | 0.083 | 0.710 | 0.792 |

**Gene text leakage audit.** For time-split positives (new 2021→2026 associations), the gene's text names the disease
(label or synonym) in 1.72% of pairs, against 0.10% of random
disease-gene pairs and 10.16% of training (pre-2021) pairs
(17.8× random). Gene summaries are a 2026 snapshot, so some of what a text scorer "predicts" on the
time split may be text written after the association was found.



**Method.** Encoders: pubmedbert = NeuML/pubmedbert-base-embeddings@b79526d (mean pooling), sapbert = cambridgeltl/SapBERT-from-PubMedBERT-fulltext@090663c (cls pooling); local
inference, 256 tokens, L2-normalised. Disease text: MONDO label, synonyms, definition. Gene text (19,331 genes; 18,817
with an NCBI Gene summary): symbol, approved name, NCBI summary, UniProt function (OT 26.09). Scorers: text_gene_centroid
(GenePT-style centroid of the disease's training genes), text_disease_gene (disease text vs gene text, no labels),
text_similar_diseases (drugs of the 25 nearest training diseases in text space, lineage excluded).

**Caveats.** BioLORD-2023 was not used (it needs UMLS and SNOMED CT licences). Text sees names, so category agreement is
partly lexical. The encoder was not fine-tuned on DIG.
