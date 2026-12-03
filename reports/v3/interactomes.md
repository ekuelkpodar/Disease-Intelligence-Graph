# Interactomes: how much do DIG's network conclusions depend on the network?

**Finding.** Module significance and drug proximity change substantially with the interactome. Agreement on which
diseases form a significant module ranges from Jaccard 0.05 (huri vs consensus) to
0.43 (string vs consensus). Of the 7,315 v1 repurposing hypotheses (STRING,
z ≤ -2.0), 1,085 are supported on at least 3 of 4 networks
("network-robust"); 1,963 could be tested on all 4. Matching random gene sets on
literature as well as degree moves STRING's median module z from 4.13 to
3.03: 77 diseases are significant only under the degree null.
Recovering known indications by proximity works best on string (AUROC 0.650).

| Network | LCC genes | LCC edges | diseases tested (20-500 genes) | significant modules, degree null | significant, degree + literature null | median module z (degree → +literature) | proximity AUROC, known indications |
|---|---|---|---|---|---|---|---|
| STRING 12.5 physical ≥ 700 (integrated literature) | 13,996 | 145,498 | 1,039 | 70% | 63% | 4.13 → 3.03 | 0.650 |
| HuRI via IntAct (binary Y2H) | 7,562 | 46,747 | 696 | 4% | 5% | 0.07 → 0.12 | 0.562 |
| BioPlex 3.0 (AP-MS; local only) | 13,743 | 152,659 | 1,035 | 17% | 16% | 0.41 → 0.38 | 0.618 |
| Consensus (edge in ≥ 2 method classes) | 8,614 | 27,698 | 780 | 37% | 36% | 1.35 → 1.23 | 0.617 |

| Pair | diseases testable on both | significant (a / b) | significant on both | Jaccard | drug-disease pairs on both | Spearman of proximity z |
|---|---|---|---|---|---|---|
| string vs huri | 642 | 477 / 28 | 26 | 0.05 | 272,580 | 0.09 |
| string vs bioplex | 1,005 | 701 / 170 | 154 | 0.21 | 651,525 | 0.20 |
| string vs consensus | 749 | 537 / 278 | 247 | 0.43 | 282,555 | 0.33 |
| huri vs bioplex | 649 | 28 / 96 | 11 | 0.10 | 254,940 | 0.10 |
| huri vs consensus | 659 | 23 / 235 | 13 | 0.05 | 156,040 | 0.20 |
| bioplex vs consensus | 756 | 119 / 279 | 88 | 0.28 | 281,190 | 0.32 |

**Does network prediction survive leaving STRING?** (zero-shot split of `make bench`; each network compared with
popularity on the candidates it covers): proximity_closest +0.073 (+0.045 to +0.100; 100% of drugs); proximity_closest@huri +0.008 (-0.027 to +0.044; 39% of drugs); proximity_closest@bioplex +0.014 (-0.017 to +0.042; 75% of drugs); proximity_closest@consensus -0.030 (-0.063 to +0.003; 39% of drugs). On STRING the network scorers beat popularity; on the networks not
built from the literature the gain is within noise, so much of the zero-shot "network signal" travels through
literature-derived edges.

Hypotheses by number of supporting networks: 0 networks: 603 · 1 networks: 4,069 · 2 networks: 1,558 · 3 networks: 872 · 4 networks: 213. Per-hypothesis z on every network and `n_networks_supporting`
are in `predictions/drug_repurposing_hypotheses_v3_networks.parquet`.

**Method.** Each network's largest connected component; disease genes (curated + GWAS L2G ≥ 0.5, propagated up
MONDO) restricted to it. Module LCC z with 200 random gene sets per disease and null, BH-FDR per network and
null, computed on the one-sided normal p of z (the empirical p, floored at 1/(n+1), is kept in the parquet). Proximity: closest distance from approved drugs' targets to the disease genes, z against 200
degree-matched random target sets with the disease genes fixed (the faster null of the v3 benchmark, not v1's
two-sided one), on v1's 531 diseases and approved drugs. A hypothesis is supported on a network if z ≤ -2.0 there.

**Caveats.** HuRI covers about half the genome and BioPlex comes from two cell lines, so many diseases and drugs
cannot be tested on them; "not supported" often means "not testable" (see `n_networks_tested`). STRING's physical
subnetwork already includes much of BioPlex and HuRI through its experimental channel, so STRING agreement with them
is partly shared data, and the consensus network contains STRING edges, so it is not literature-free. BioPlex has no stated licence: it is used for these statistics only and never exported.
The predicted-structure network (Cong/Baker 2025, CC0) is approved but Dryad refuses automated downloads; it needs a
manual download into `data/raw/ppi_predicted_2025/`.
