# Science gaps: what v1 already has vs. the v2 plan (Barabási, Loscalzo, Klimek, Kellis)

Audited 2026-12-01 against commit fcda5cd, the built graph (`data/graph/`, 231,968 nodes / 7,205,536 edges) and
`reports/`. Every count below was queried from those files during the audit.

Status key: **Done**: exists and only needs surfacing · **Partial**: some data or method exists · **Missing**: needs
new data and code · **Blocked?**: probably needs a licence decision or data that may not be openly available.

## Summary table

| Plan item | Status | What exists today | Main gap |
|---|---|---|---|
| 2A Foodome layer + compound proximity | Missing | Guney proximity code (`dig/netsci/proximity.py`) can be reused as-is | Food/compound nodes, compound→protein targets, licences |
| 2A EGCG known-answer test | Missing | — | Needs polyphenol target set + published disease list |
| 2A Research-attention iceberg | Partial | Per disease–gene Europe PMC co-mention counts (`evidence_count` qualifier); popularity-matched link-prediction negatives | Gene-level publication counts (gene2pubmed / PubTator) |
| 2A Popularity-bias correction in UI | **Done** (not surfaced) | `reports/netsci/embeddings.md`: AUROC 0.844 vs uniform negatives, 0.810 vs popularity-matched | Show it in the UI |
| 2B Endophenotype modules | Partial | Reactome (2,889 pathways), DIAMOnD, s_AB code | No GO; no fibrosis pathway in Reactome; seed lists needed |
| 2B Off-target / safety proximity | Partial | `DRUG_TARGETS` = mechanism-of-action only (4,178 drugs, **median 1 target**, max 79); OT `drug_warning` already downloaded (1,024 black-box, 985 withdrawn, 225 cardio/QT-related) | ChEMBL activity-level targets; safety modules; SIDER/OFFSIDES licence |
| 2B Repurposing cards | Partial | 7,315 hypotheses with z, d_c, n_targets, in_trials, one shortest path | Per-hop evidence/source, safety flags, comparator drugs, trial links |
| 2B GWAS module builder | Partial | L2G-scored GWAS genes; LCC z code | Lead-variant p-values not ingested; T2D is outside the module gene-count range |
| 2B Reticulotype sandbox | Partial | Interactome, modules, s_AB already in the web bundle | Client-side scoring code only (no new data) |
| 2C Clinical comorbidity layer | **Blocked?** | MONDO ICD xrefs: ICD10CM 2,041, ICD11 4,420, ICD10WHO 203 one-to-one | Openly licensed population comorbidity data; ICD-9/3-digit mapping coverage |
| 2C Non-genetic share | Missing | Shared-gene and shared-pathway projections exist | Depends on the comorbidity layer |
| 2C Trajectories | **Blocked?** | — | Age-stratified data |
| 2C FDR + backbone filter on projections | Missing | Fixed thresholds (≥ 1 shared gene; IDF-cosine ≥ 0.3); the web export keeps the strongest N edges per disease (an ad hoc backbone) | BH-FDR, disparity filter, slider |
| 2D L2G instead of nearest gene | **Done** (premise needs correcting) | `GWAS_LOCUS` score = max **L2G** per disease–gene; netsci uses L2G ≥ 0.5 | Nearest gene isn't stored, so disagreement can't be measured yet |
| 2D Variant→enhancer→gene→cell chain | Missing | — | Enhancer–gene maps (e.g. ENCODE-rE2G/ABC); licence check |
| 2D Cell-type lens | Missing | HPA tissue data; GTEx tissue lens | HPA single-cell-type file (same licence as HPA data already used) |
| 2D Multimodal embeddings | Partial | node2vec (p = q = 1), UMAP, logistic-regression link prediction | Text embeddings of definitions; fusion |
| 2D Time-split holdout | Partial | GWAS evidence has `publicationDate` (3.45M rows, 5 nulls, 2019–2026) | Curated edges (Monarch/GenCC) carry no dates |
| "Surprising pairs" | **Done** (not surfaced) | `reports/netsci/diseasome_unrelated_pairs.parquet` (linked in ≥ 2 layers, no shared MONDO ancestor below depth 2) | UI only |

## Where the science is weaker than the plan or the UI would suggest

These are the findings to settle **before** Phase 1 builds story cards on them.

### 1. The obesity / FTO → IRX3/IRX5 story card is contradicted by our own data
In this build (Open Targets 26.09), L2G assigns the FTO locus to **FTO**:

| Disease | FTO | IRX3 | IRX5 | MC4R |
|---|---|---|---|---|
| obesity disorder (MONDO:0011122) | 0.99 | 0.50 | 0.25 | 0.86 |
| morbid obesity (MONDO:0005139) | 0.99 | — | — | 0.68 |
| type 2 diabetes mellitus (MONDO:0005148) | 0.99 | 0.78 | — (text-mined only) | — |

The FTO→IRX3/IRX5 mechanism (Claussnitzer et al., NEJM 2015) comes from functional work that L2G doesn't capture,
and the FTO intronic signal's nearest gene *is* FTO. So "nearest gene is often not the causal target" can't be shown
with FTO using the graph as it stands. If anything, the graph would show L2G agreeing with the nearest gene.
Options:
- (a) Recast the card as "statistical gene assignment vs. functional follow-up disagree". That needs a curated
  functional source for IRX3/IRX5, which we don't have.
- (b) Pick a locus where L2G itself differs from the nearest gene, chosen from the genome-wide L2G-vs-nearest
  comparison once nearest genes are computed.
- (c) Drop the card.

Also, neither "obesity disorder" nor type 2 diabetes has an interactome module: both exceed the 500-gene cap
(T2D has 1,239 genes with L2G ≥ 0.5). "Morbid obesity" has a module, but it is **not significant**
(z = 0.12, FDR = 0.88).

### 2. The PAH / NEDD9 story card has weak support in the graph
- NEDD9–PAH exists only as a **text-mined** Europe PMC association (score 0.51), with no curated or statistical
  edge.
- The PAH module is significant (z = 7.24, FDR 0.002), but its largest connected component is **4 of 25 genes**.
  A high z on a tiny LCC is fragile, and a card that says "forms a significant module" overstates it.
- PAH has **0 HPO phenotype annotations** in this build, so the Phenotypes tab would be empty.
- A "fibrosis endophenotype" for PAH needs the fibrosis module from 2B, which doesn't exist yet.

Proposed fix: build this card only after 2B, label NEDD9 as literature-mined, and show LCC size next to z
everywhere.

### 3. Alzheimer's disease is the strongest showcase, but its repurposing hypotheses aren't
- Module: 398 genes, LCC 59, z = 4.12, FDR 0.002. APOE is curated (EVA) plus GWAS (L2G 0.98), and TREM2 is
  GWAS (L2G 0.96). That's good.
- Only **4** repurposing hypotheses, and the top three are EGFR-targeting cancer drugs (cetuximab sarotalocan
  z = −7.86, nimotuzumab, rociletinib), each with a single target. They are artefacts of one target gene sitting
  near the module, not a story to feature. The card should show the module, genes and tissue/cell lenses, and
  either omit hypotheses or show them with this caveat.

### 4. Drug–target sparsity undermines proximity and the planned safety work
`DRUG_TARGETS` has a median of **1** target per drug: Open Targets mechanism of action only, i.e. the intended
target. Guney proximity on one target reduces to one gene's distance to the module. This is why single-target
hypotheses dominate (see AD above). 2B's activity-level targets (ChEMBL pChEMBL ≥ 6) would change proximity
results for every drug, so **v1's 7,315 hypotheses and AUROC 0.65 would need re-running and re-reporting**, not
just extending.

### 5. Modules cover 1,039 diseases, and the cap hides the common complex ones
Module statistics exist only for diseases with 20–500 interactome genes. Most common complex diseases with large
GWAS gene sets (T2D, obesity disorder) are excluded, and many rare diseases have fewer than 20 genes. The "GWAS
module builder" (2B) for T2D needs its own rule (e.g. top-N loci by p-value), and lead-variant p-values aren't in
the ingested evidence table (`evidence_gwas_credible_sets` has `score`, `studyLocusId` and dates, but not p-values).
That means downloading the OT `credible_set` dataset.

### 6. Separation already shows the GWAS confound, so new projections need the same stratification
`reports/netsci/separation.md` found the pooled symptom-similarity result flips (0.89×) because the GWAS share of a
disease's genes correlates with s_AB (Spearman −0.64). The Compare view and the "surprising pairs" list will
inherit this: GWAS-heavy pairs look molecularly close because of pleiotropy. Compare should show the evidence
composition (curated vs GWAS share) of both gene sets next to s_AB.

### 7. Clinical comorbidity is the most likely blocker
- The Hidalgo et al. 2009 network (HuDiNe) uses ICD-9 3-digit codes. MONDO has no ICD-9 xref index in our
  backbone, and its ICD-10-CM xrefs (2,041 one-to-one) are mostly to specific codes, not 3-digit blocks. Expect low
  mapping coverage. The mapping rate has to be reported before any "non-genetic share" is computed, or that share
  will reflect mapping loss.
- Licence terms for HuDiNe and for Klimek-group supplementary tables are unverified. Per your instruction, if
  nothing suitable is openly licensed, I will stop and report.

## Licence pre-check (to be confirmed properly in the Phase 2 `sources.yaml` table)

I haven't verified these yet. They come from memory and must be checked against each source's current terms
before anything is downloaded:

| Source (candidate) | Use | Licence concern |
|---|---|---|
| FooDB | food → compound | believed CC BY-NC (non-commercial): keep out of any redistributed bundle |
| FoodAtlas | food → compound | unverified |
| STITCH | compound → protein | believed CC BY-NC-SA |
| ChEMBL activities | drug off-targets | CC BY-SA 3.0 (same as ChEMBL data already used) |
| gene2pubmed (NCBI) | publication counts | NCBI public data |
| PubTator3 | publication counts | NCBI public data; check bulk-use terms |
| GO annotations | endophenotype seeds | CC BY 4.0 |
| SIDER / OFFSIDES | adverse events | SIDER believed CC BY-NC-SA; OFFSIDES unverified |
| CTD | chemical–gene–disease | redistribution restricted without permission (to verify) |
| HPA single-cell type | cell-type lens | CC BY-SA 4.0 (same as HPA data already used) |
| CELLxGENE Census | cell-type lens | per-dataset licences, mostly CC BY 4.0 |
| HuDiNe / Klimek supplements / Danish trajectories | comorbidity | unverified; likely blocker |
| ENCODE-rE2G / ABC maps | enhancer → gene | unverified |

## Data already on disk that Phase 2 can reuse without downloading

- `data/raw/open_targets/drug_warning`: 1,024 black-box warnings and 985 withdrawals, with toxicity class. This
  is a ready-made validation set for safety flags.
- `data/raw/open_targets/target`: `genomicLocation`, for computing nearest genes once lead-variant positions are
  available.
- `data/raw/open_targets/evidence_gwas_credible_sets`: `publicationDate` on every row, for a GWAS time split.
- `data/raw/reactome`: inflammation and haemostasis/thrombosis seed pathways (fibrosis needs GO or a literature
  seed list).
- `reports/netsci/diseasome_unrelated_pairs.parquet`, for the "surprising pairs" list.
- `predictions/drug_repurposing_hypotheses.parquet`: all 7,315 hypotheses. The web app ships only the top 400.
