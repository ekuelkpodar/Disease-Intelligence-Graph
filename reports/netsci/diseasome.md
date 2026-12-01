# The diseasome

**Finding.** Disease-disease networks built from shared genes, symptoms, drugs and other layers form
clear communities (modularity up to 0.94), but those communities
agree only partly with MONDO's top-level classification (best NMI: gwas,
0.54). 2,209 disease pairs are linked in at least
two layers yet share no MONDO ancestor below the top-level grouping axes.

| Layer | diseases | links | communities (>= 10) | modularity | ARI | NMI |
|---|---|---|---|---|---|---|
| genes | 7,014 | 19,850 | 54 | 0.90 | 0.10 | 0.35 |
| gwas | 622 | 814 | 11 | 0.94 | 0.08 | 0.54 |
| symptoms | 9,991 | 130,892 | 23 | 0.83 | 0.17 | 0.36 |
| drugs | 1,137 | 13,001 | 10 | 0.54 | 0.36 | 0.37 |
| pathways | 8,007 | 154,808 | 41 | 0.82 | 0.02 | 0.13 |
| diagnostics | 5,384 | 545,253 | 7 | 0.36 | 0.02 | 0.14 |

## "Seemingly unrelated" pairs (linked in >= 2 layers, far apart in MONDO)
| Disease A | Disease B | layers | shared genes |
|---|---|---|---|
| juvenile myelomonocytic leukemia (cancer_or_benign_tumor) | CBL-related disorder (genetic_other) | 4 | 1.0 |
| 8q24.3 microdeletion syndrome (cardiovascular) | intellectual disability-cardiac anomalies-short stature-joint laxity syndrome (syndromic) | 4 | 1.0 |
| autosomal recessive polycystic kidney disease (urinary) | Caroli disease (endocrine) | 3 | 2.0 |
| Haddad syndrome (digestive) | central hypoventilation syndrome, congenital, 1, with or without Hirschsprung disease (nervous_system) | 3 | 2.0 |
| adrenal cortex carcinoma (cancer_or_benign_tumor) | Carney complex, type 1 (genetic_other) | 3 | 1.0 |
| Cowden syndrome 1 (integumentary) | Lhermitte-Duclos disease (cancer_or_benign_tumor) | 3 | 1.0 |
| non-immune hydrops fetalis (developmental) | lymphatic malformation 8 (cardiovascular) | 3 | 1.0 |
| methemoglobinemia type 4 (hematologic) | 17,20-lyase deficiency, isolated (endocrine) | 3 | 1.0 |
| VACTERL with hydrocephalus (syndromic) | Fanconi anemia complementation group B (metabolic) | 3 | 1.0 |
| terminal osseous dysplasia-pigmentary defects syndrome (musculoskeletal) | congenital short bowel syndrome (digestive) | 3 | 1.0 |
| otopalatodigital syndrome type 2 (musculoskeletal) | congenital short bowel syndrome (digestive) | 3 | 1.0 |
| otopalatodigital syndrome type 1 (musculoskeletal) | congenital short bowel syndrome (digestive) | 3 | 1.0 |

Full list: `reports/netsci/diseasome_unrelated_pairs.parquet`. Pairs whose names contain one
another (e.g. a disease and its "symptomatic form") are excluded as naming gaps.
Layers too small to compare (< 50 diseases): epigenome (6 diseases).

**Method.** Goh et al. *PNAS* 2007 (shared genes), Zhou et al. *Nat Commun* 2014 (symptom
similarity), Leiden communities (Traag et al. 2019, seed 20261201). Projection rules in
`dig/netsci/diseasome.py`.

**Caveats.** NMI rewards fragmentation: a layer split into many tiny communities (the GWAS layer
has 155 communities for 622 diseases) scores a high NMI with a low ARI, so
read the two together. ARI/NMI depend on the single-label category rule from Phase 1, which forces one
label on diseases MONDO files under several branches. Shared-gene links are dominated by
pleiotropic genes; one gene can link dozens of diseases. HPO-based symptom links are dense for
rare syndromes and sparse for common disease. A shared gene or symptom is association, not a
shared mechanism.
