# Comorbidity across the life course and redundant disease layers (Phase 6)

## Age-layered comorbidity network

**Finding.** 530 ICD-10 codes form 2,900 (code, age group) state nodes over 8 ten-year age layers. Leiden
finds 83 communities, 30 with at least 3 codes; 30 of those span two or
more age layers and **29 span at least 3 consecutive age groups** ("population trajectories"). Among codes
present in two or more age layers, 36% sit in a different community at different ages.
Agreement between 5 random seeds: adjusted Rand index 0.74 (minimum 0.71).

Comorbidity pairs per age layer (0-9, 10-19, 20-29, 30-39, 40-49, 50-59, 60-69, 70-79): 173, 306, 591, 955, 1,267, 1,344, 1,353, 1,335. The network grows with age,
so most communities start in mid-life.

| Community | ICD codes | Ages | Codes at the first age | Codes entering later |
|---|---|---|---|---|
| 0 | 134 | 20-29 to 70-79 | I83, I87 | 30-39: B99, L97; 40-49: A09, A16, A41, B37; 50-59: A08, C90, F01, I08 |
| 1 | 148 | 10-19 to 60-69 | I47, I48, pneumothorax (J93), N45 | 20-29: A09, A16, A41, B17; 30-39: D35, D52, D53, D59 |
| 2 | 33 | 0-9 to 70-79 | E73, E74, K21, K22, K29 | 10-19: A49, K20, K25, K26; 20-29: D12, D13, D37, I84; 40-49: K55 |
| 3 | 175 | 40-49 to 70-79 | D47, E61, M13, ankylosing spondylitis (M45) | 50-59: E07, J13, L29; 60-69: A40, D35, D73, E22; 70-79: A08, A09, A16, A41 |
| 4 | 166 | 50-59 to 70-79 | Parkinson disease (G20), secondary Parkinson disease (G21), G83 | 60-69: A08, A09, A16, A41 |
| 5 | 34 | 10-19 to 70-79 | testicular cancer (C62), C77, D40 | 20-29: C50, C78, C79, C80; 30-39: C16, C18, C19, C20; 40-49: C09, C10, C13, C15 |
| 6 | 24 | 10-19 to 70-79 | G44, scoliosis (M41), M42, M43, M51 | 20-29: G43, G54, M19, M40; 30-39: M46, M80, M96; 40-49: G95, M15; 50-59: M70 |
| 7 | 45 | 0-9 to 70-79 | A08, A09, A41, B37, D50 | 10-19: J32, J33, J34, M95 |
| 8 | 25 | 0-9 to 70-79 | H50, H52, H53, H55 | 10-19: H25, H26, H33, H35; 20-29: H43; 30-39: H30, H34, H40, H47; 40-49: H16, H18, H27, H44; 50-59: D31, H02, H11, H17; 60-69: H04, H31 |
| 9 | 21 | 10-19 to 70-79 | D27, D39, K36, K66, N70 | 20-29: D25, E28, N84, N85; 30-39: N81; 40-49: C54, C55, N95 |
| 10 | 16 | 10-19 to 70-79 | M16, M22, M23, M24, M25 | 20-29: G56, M12, M17, M21; 30-39: M11 |
| 11 | 41 | 20-29 to 70-79 | B20, B23, B24 | 30-39: G31; 40-49: B17, B18, D52, D53; 50-59: F03, G30 |

**Sensitivity to the inter-layer coupling ω.** The number of trajectories depends on ω: weak coupling splits communities by age
layer and strong coupling ties each code to itself. ω = 1.0 is the reported setting; nothing was tuned against an outcome.

| ω | communities (≥ 3 codes) | spanning ≥ 2 ages | spanning ≥ 3 consecutive | codes changing community | seed ARI |
|---|---|---|---|---|---|
| 0.25 | 35 | 32 | 23 | 77% | 0.95 |
| 0.5 | 31 | 31 | 29 | 60% | 0.85 |
| 1.0 | 30 | 30 | 29 | 36% | 0.74 |
| 2.0 | 30 | 30 | 29 | 30% | 0.85 |

Without the backbone filter (all 12,568 significant pairs instead of 1,476): 14
communities, 10 spanning ≥ 3 consecutive age groups, seed ARI 0.88.

**Sex-specific networks.** **Not run:** raw contingency tables (data/raw/austrian_comorbidity) are not on this machine. The committed pair table pools the sexes.

**Genetic vs non-genetic share (s_AB).** **Not run:** the assembled graph (data/processed, consensus interactome) is not on this machine.

**Method.** Source: Dervic et al., Sci Data 2025 (figshare 27102553 v2, CC BY 4.0); DIG diseasome projections. A layer per age group; an edge when the pair is significant in that age group (Mantel-Haenszel
OR > 1, BH q < 0.01, from v2) and in the overall disparity backbone; weight ln OR scaled to mean 1 per layer. The same code in
consecutive age groups is linked with weight ω × Jaccard index of its partner sets. Communities: Leiden, modularity, on the
supra-graph. Row-level output: `reports/v3/trajectory_communities.parquet`.

**Caveats.** These are not patient trajectories. The public release has cross-sectional pair counts per stratum, so the order of
diagnoses within a patient is never observed; a community spanning age groups means the same codes stay comorbid as the
population ages, not that patients move through them. Austria only, hospital stays only, 1997 to 2014. Modularity has a
resolution limit and the result depends on ω (table above). Three-character ICD-10 codes are coarse. The largest
communities hold most of their codes in one or two age groups (figure `reports/figures/v3_trajectories.png`), so "spans
three age groups" can rest on a few persistent codes. Seed agreement is moderate: individual memberships are not stable.

## Which disease-disease layers are redundant?

**Finding.** Of 6 disease-disease layers on 10,176 diseases, structural reducibility is highest
(q = 0.2044) with **3 layer(s)**: gwas, drugs, genes + symptoms + pathways + diagnostics. Redundant groups (merged before the peak): genes + symptoms + pathways + diagnostics.
The closest pair of layers is genes and pathways (Jensen-Shannon distance 0.584); the most different is
gwas and diagnostics (0.998). A distance near 1 means two layers connect almost entirely different diseases.

| Layers left | Merge | Jensen-Shannon distance | q |
|---|---|---|---|
| 6 | (all layers separate) | – | 0.1240 |
| 5 | genes ∪ pathways | 0.584 | 0.1378 |
| 4 | symptoms ∪ genes+pathways | 0.670 | 0.1649 |
| 3 | diagnostics ∪ genes+symptoms+pathways | 0.778 | 0.2044 |
| 2 | gwas ∪ drugs | 0.840 | 0.1392 |
| 1 | genes+symptoms+pathways+diagnostics ∪ gwas+drugs | 0.959 | 0.0000 |

Layer sizes: genes 19,438 links over 6,859 diseases; gwas 748 links over 591 diseases; symptoms 94,552 links over 8,189 diseases; drugs 7,732 links over 756 diseases; pathways 145,323 links over 7,693 diseases; diagnostics 531,897 links over 5,305 diseases.
Layers too small to compare: epigenome.

**Does the choice of diseases change it?**

- Diseases in ≥ 3 layers (6,329): best at 3 layer(s) (gwas, drugs, genes + symptoms + pathways + diagnostics), q = 0.2390; first merge symptoms ∪ pathways (distance 0.570).
- Diseases in ≥ 4 layers (2,710): best at 3 layer(s) (gwas, drugs, genes + symptoms + pathways + diagnostics), q = 0.3110; first merge symptoms ∪ pathways (distance 0.550).

**Method.** De Domenico, Nicosia, Arenas and Latora (Nat Commun 2015). Each layer is an unweighted graph on the diseases present
in at least 2 layers; density matrix = Laplacian / trace; Von Neumann entropy; layers are merged greedily by
Jensen-Shannon distance (aggregate = sum of the adjacency matrices); q = 1 − mean layer entropy / entropy of the full aggregate.

**Caveats.** Layers differ in coverage by an order of magnitude, so part of every distance is "which diseases are annotated at
all", not different biology. Edges are unweighted because weights mean different things in different layers. The projection
thresholds (cosine ≥ 0.3, share ≥ 1) were fixed in v1 and not varied here. q measures distinguishability of structure, not
usefulness for prediction.
