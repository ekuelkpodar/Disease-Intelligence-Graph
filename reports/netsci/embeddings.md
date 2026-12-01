# Embeddings and link prediction

**Finding.** Held-out curated gene-disease links are recovered with AUROC
0.844 against random genes and
0.779 against popularity-matched genes
(Adamic-Adar baseline: 0.586 / 0.581).
In embedding space, 53% of each disease's 10 nearest neighbours share its MONDO
top-level category (chance: 11%), although no MONDO hierarchy edge was used.

| Scorer | AUROC / AUPRC vs random genes | AUROC / AUPRC vs popularity-matched genes |
|---|---|---|
| embedding_cosine | 0.805 / 0.818 | 0.810 / 0.823 |
| embedding_logreg | 0.844 / 0.864 | 0.779 / 0.796 |
| adamic_adar | 0.586 / 0.586 | 0.581 / 0.581 |

1,233 held-out positives of 13,415; equal numbers of negatives.
Predictions: top 20 new genes for each of 860 diseases in
`predictions/gene_disease_link_predictions.parquet`, labelled "predicted link: hypothesis, not curated evidence". They never enter the curated graph.

**Method.** node2vec with p = q = 1 (equivalent to DeepWalk; Grover & Leskovec 2016, Perozzi et al.
2014), 10 walks x 40 steps per node, 64-d skip-gram.
Graph: 55,562 nodes, 519,313 edges (see `dig/netsci/core_graph.py`).
Every direct edge between held-out pairs is removed from the training graph.

**Caveats.** Literature bias: well-studied genes have more edges and are easier to predict,
which is why the popularity-matched benchmark is the more honest number. A held-out pair can
still be bridged through siblings (e.g. the same gene linked to a subtype). Predicted links
are hypotheses for follow-up, not evidence.
