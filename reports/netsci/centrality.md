# Centrality and robustness

**Finding.** Both networks are robust to random failure and fragile to hub attack. Removing 10% of
nodes at random leaves a giant component of 85% of the core knowledge graph
(88% of the interactome); removing the 10% best-connected nodes leaves
71% (83%).

| Type | top by PageRank | top by betweenness (sampled) |
|---|---|---|
| genes | TRIM28, TP53, RPS27A, GNB1, EGFR, UBC, MAPT, GNG2 | TP53, EGFR, GNB1, MAPT, ANLN, CTNNB1, EP300, NPM1 |
| diseases | type 2 diabetes mellitus, hypertensive disorder, cardiovascular disorder, diabetes mellitus, bacterial infectious disease, atrial fibrillation, stroke disorder, neoplasm | type 2 diabetes mellitus, preeclampsia, atrial fibrillation, major depressive disorder, ovarian neoplasm, hypertensive disorder, stroke disorder, diabetes mellitus |
| drugs | DEXAMETHASONE, PREDNISOLONE, PREDNISONE, METHYLPREDNISOLONE, DOXYCYCLINE ANHYDROUS, MINOCYCLINE, HYDROCORTISONE, PENICILLIN G | POLATUZUMAB VEDOTIN, SOMATROPIN, CARMUSTINE, AMIFAMPRIDINE, PREDNISONE, DEXAMETHASONE, DEXAMETHASONE PHOSPHORIC ACID, METHYLPREDNISOLONE |

**Method.** Core graph: 55,562 nodes, 519,313 edges from
CAUSED_BY_GENE, GWAS_LOCUS, HAS_PHENOTYPE, TREATED_BY, DRUG_TARGETS, INTERACTS_WITH, PARTICIPATES_IN, HAS_INFECTIOUS_AGENT, LOCATED_IN (selection and reasons in `dig/netsci/core_graph.py`). PageRank
(d = 0.85); betweenness estimated from 256 sampled sources (Brandes & Pich 2007);
attack tolerance after Albert et al., *Nature* 2000.

**Caveats.** Centrality measures annotation, not importance: a gene is a hub because it is
well studied and well curated. Disease hubs are often broad or syndromic entries with many
phenotype annotations. Sampled betweenness is an estimate; ranks beyond the top few are noisy.
