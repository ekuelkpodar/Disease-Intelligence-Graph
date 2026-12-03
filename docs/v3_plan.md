# Disease Intelligence Graph v3: research brief + Claude Code implementation prompt

Prepared 2026-12-02 for github.com/ekuelkpodar/Disease-Intelligence-Graph (HEAD `44ea22d`, "Phase 3 (v2): finish leftovers").

How to use this file: Part 1 is the study: what the repo is today, what the two researcher lists hold, and which recent methods and datasets are relevant. Part 2 is the prompt. Paste **Part 2** into Claude Code at the repo root, or save this whole file as `docs/v3_plan.md` and tell Claude Code: *"Read docs/v3_plan.md and execute Part 2."* Part 1 gives it the reasoning behind each task.

---

# PART 1 — Research brief

## 1.1 What the repo already is (honest assessment)

DIG is already well beyond a hobby knowledge graph. Here is what's in place:

- **Graph.** 231,968 nodes and 7.2M edges, anchored on MONDO (v2026-11-03), with a strict schema (`dig/schema.py`: 24 predicates, each with domain/range rules and Biolink mapping). Every edge keeps its source, version, licence and an `evidence_type` (curated / statistical / text_mined / predicted), and the evidence types are never merged. Phase 3 validation fails the build on hard errors. Exports are KGX TSV and Neo4j bulk CSV.
- **Sources.** Pinned in `sources.yaml` with licence, redistribution and approval status: Monarch KG, GenCC, Open Targets 26.09, HPO, ChEMBL 37 (via REST), MeDIC v2, GTEx v10, HPA 26, STRING 12.5 (physical, score ≥ 700), Reactome 98, EWAS Catalog, UniChem, Austrian comorbidity (Klimek group, Sci Data 2025), PubTator3, GO, DrugCentral, OnSIDES, OT 21.09 (for the time split), FooDB and CTD (local validation only). HMDB is blocked (HTTP 403, manual download pending).
- **Network science.** Covers the canon: Menche 2015 modules (LCC z-score), separation s_AB, DIAMOnD, Guney 2016 drug proximity, the Goh/Zhou diseasomes, multiplex (Battiston), centrality and robustness, node2vec link prediction, and locus-to-gene vs nearest gene.
- **v2 science.** Comorbidity with Mantel–Haenszel ORs and a disparity backbone, a non-genetic comorbidity share, endophenotype modules (Loscalzo), off-target proximity, a safety lens, a GWAS module builder, an HPA single-cell cell-type lens, a research-attention "iceberg", a foodome/EGCG test (Menichetti/Barabási), a **time-split holdout (21.09 → 26.09)**, and a fused disease "Map" with a projection audit.
- **Web app.** Vite + React 19 + Sigma.js on a static, gzipped JSON bundle (GitHub Pages, under 1 GB). It has deep links, Playwright e2e tests including axe a11y, and perf budgets (data rendered in about 850 ms).

**The most important finding in the repo is in `reports/v2/timesplit.md`.** On associations discovered after 2021, *no network or embedding scorer beats gene popularity* (popularity median AUROC 0.745 vs 0.649 for the best network scorer). Only "multimodal + popularity" edges ahead (0.758). The node2vec 0.844 AUROC on random splits is optimistic for the same reason. This is exactly the literature/study-bias problem that the List/Baumbach group (both on the network-medicine list) has been documenting. **v3 should therefore aim to produce predictions that beat popularity on prospective holdouts, and to be honest wherever they don't. Adding more layers is secondary.**

Other gaps the repo itself admits in its caveats:

1. **Proximity has no direction.** It can't tell an activating drug from an inhibiting one, so a "proximal" drug may worsen the disease.
2. **One literature-biased interactome.** Everything runs on STRING physical ≥ 700, and modules, separation, DIAMOnD and proximity all inherit its hub/study bias.
3. **Lexical text embedding.** The Map's text block is TF-IDF.
4. **Missing enhancer→gene and context layers.** OT's `enhancer_to_gene` (ENCODE-rE2G, 1.7 GB) was skipped. The cell-type lens is bulk-like (HPA nTPM per cell type) and not genetics-weighted.
5. **Metabolomics is effectively missing** because HMDB is blocked.
6. **Hypotheses come with no counter-evidence or calibration.** Repurposing hypotheses are ranked by z-score only. There is no ensemble or calibration, and no "what argues against this" panel.

## 1.2 The two researcher spreadsheets

**Network medicine list (100 people, 2 sheets).** Ranked with a classification and an outreach priority. About 35 are "core" (Barabási, Loscalzo, Menche, Baumbach, Zitnik, Y.-Y. Liu, Cheng, Tang, Silverman, Glass, Paci, Guney, List, De Domenico, Menichetti, Maron, Schmidt…). After that it moves into interactomics (Vidal, Ideker, Krogan, Bader, Marcotte), network pharmacology (the Jing Tang Helsinki group: Tanoli, Jafari, Aldahdooh, Malyutina, Zheng, Zagidullin…), biomedical informatics (Butte, Altman, Tatonetti, Shah, Zou) and complex systems (Albert, Oltvai, Moreno, Boccaletti, Petri).

**Multi-omics list (100 people).** Covers single-cell integration (Satija, Theis, Stuart/Hao, Welch, Marioni), statistical integration (Stegle, Argelaguet/MOFA, Lê Cao/mixOmics), proteomics/proteogenomics (Aebersold, Mann, Uhlén, Lundberg, B. Zhang), spatial (Zhuang, Cai, Lundeberg/Ståhl, Fan, Nolan, Angelo, Bodenmiller), regulatory genomics and epigenomics (Kellis, Kundaje, Chang, Greenleaf, Ren, Ecker), metabolomics (Wishart/HMDB, Dorrestein/GNPS, Fiehn, Siuzdak, Suhre), and systems genetics (Lusis, Battle, Engelhardt).

**Quality notes on the lists** (worth fixing before any outreach):

- **20 people appear on both lists**: Califano, Kundaje, Ma'ayan, Regev, Haibe-Kains, Greene, Cheng, Bader, J. Tang, Quackenbush, Menche, Saez-Rodriguez, Hood, Zitnik, Snyder, Krogan, Troyanskaya, Bork, Sorger, Ideker. These people bridge networks and omics, so for DIG they are the highest-leverage group.
- **The "emerging specialists" block is real and coherent.** Kersting, Bucheron, Spindler, Aguirre-Plans, Manz, Pock, Tan, Delgado-Chaves, Nogales and Maier are co-authors, with Schmidt, Menche, Baumbach, Guney and List, of the 2026 *Bioinformatics* paper behind **nf-core/diseasemodulediscovery**. That's a reproducible Nextflow pipeline that runs and evaluates six module methods (DIAMOnD, DOMINO, ROBUST, bias-aware ROBUST, 1st neighbours, RWR). Across 50 disease–network combinations it found large variability driven by both network and algorithm choice, with no method consistently best. DIG should benchmark against it rather than reinvent it.
- **Entries to verify before outreach:** Sabrina Maniscalco (quantum physics; weak fit), Hava Siegelmann (neural computation), "Andreas Maier" (an FAU medical-imaging profile may be conflated with the network-medicine co-author of the same name), Rajat Gupta, Michael Kramer and Enrico Petrillo (generic or unverified affiliations), and Zhenyu Xie and Yinyin Wang (listed at China Pharmaceutical University, but at least Yinyin Wang's network-pharmacology work comes from the Helsinki Tang group). The sheets already say affiliations are indicative.
- **Notable absences, given what DIG already uses:** Peter Klimek and Stefan Thurner (DIG's comorbidity layer is their data), Deisy Morselli Gysi, Xiao Gan and Susan Ghiassian (Barabási-lab repurposing ensemble and DIAMOnD), David Blumenthal (ROBUST and the bias-aware work), Jesse Engreitz (ABC/rE2G), Alkes Price and Martin Zhang (scDRS), Qian Cong (2025 proteome-wide PPI prediction), Christina Theodoris (Geneformer), and Kasper Lage. Kellis appears only on the multi-omics list.

## 1.3 Research → concrete upgrades (the core of the study)

| Idea / dataset (who) | What it fixes in DIG | Status / licence (verify before download) |
|---|---|---|
| **Study-bias-aware module mining**: ROBUST bias-aware edge costs, DIGEST validation, nf-core/diseasemodulediscovery (List, Baumbach, Blumenthal, Menche, Guney, Kersting et al.) | Modules and proximity reward hubs and well-studied genes, which is why popularity wins the time split | ROBUST-Web added bias-aware edge costs to its Steiner-tree model to correct for study bias in PPI networks. Pipeline is open (nf-core); ROBUST code GPL-3.0 (don't vendor; call as an external tool) |
| **Multiple interactomes, including systematic and predicted ones**: HuRI (Vidal), BioPlex (Gygi/Harper), OmniPath (Saez-Rodriguez), **Cong/Baker 2025 predicted human PPIs** | A single literature-curated interactome | Zhang et al. screened about 190M human pairs and predicted 17,849 high-confidence PPIs at ~90% estimated precision, 3,631 of them not seen experimentally (Dryad). Check each licence |
| **Signed/directed networks**: OmniPath + CollecTRI (Saez-Rodriguez) | Proximity can't tell harm from benefit | OmniPath annotates interaction direction and effect sign (activation/inhibition) and covers intra- and intercellular signalling and transcriptional regulation. Licence varies by sub-resource; use the `omnipath` academic-free subset and record each upstream licence |
| **Directional genetics**: OT 25.x+ colocalisation, molQTL credible sets, UKB-PPP pQTL (Sun et al. 2023; Suhre co-author) | No causal direction; GWAS genes only via L2G | UKB-PPP mapped pQTLs for 2,923 proteins and found 14,287 primary associations, 81% previously undescribed. OT 25.12 introduced COLOC-PIP. CC0 through OT |
| **Enhancer→gene in cell context**: ENCODE-rE2G (Engreitz, Kundaje, Kellis-adjacent) | Skipped layer; GWAS→gene is a single L2G score | The 2025 resource has more than 92M enhancer–gene interactions across 1,458 biosamples covering 369 cell types and tissues. OT ingested it in 25.09 (the repo's skipped `enhancer_to_gene`) |
| **Genetics-weighted single-cell lens**: scDRS (Price, Zhang) + CELLxGENE Census / Tabula Sapiens | The cell-type lens is expression-only | scDRS scores individual cells for excess expression of GWAS-implicated genes, without needing cell-type labels. Census CC BY 4.0 |
| **Context-specific protein embeddings**: PINNACLE (Zitnik) | Context-free gene features | 394,760 protein representations across 156 cell-type contexts in 24 tissues. Check the data licence |
| **Path-based KG reasoning**: BioPathNet / NBFNet (Marsico, Tang; Zhu/Tang NBFNet) | Embeddings aren't interpretable; the app already has a PathExplainer | BioPathNet learns representations between node pairs from all relations along paths, and its influential paths can be visualised. Apache-2.0 code (verify) |
| **Zero-shot repurposing evaluation**: TxGNN (Zitnik) | Evaluation leaks across diseases with treatments | TxGNN treats repurposing as zero-shot prediction for diseases with few or no treatments. Use its *evaluation protocol* and published predictions as a comparator |
| **Ensemble of predictors with rank aggregation** (Morselli Gysi, do Valle, Zitnik, Gan, Loscalzo, Barabási, PNAS 2021) | A single z-score ranking | They ranked 6,340 drugs with AI, network-diffusion and proximity algorithms, then used a consensus algorithm to improve accuracy |
| **Signature reversal / perturbation atlases**: LINCS L1000 (Ma'ayan), **Tahoe-100M**, Replogle Perturb-seq | No transcriptional direction for drug or gene effects | Tahoe-100M has over 100M single-cell transcriptomes from 50 cancer cell lines exposed to about 1,100 small-molecule perturbations; the dataset is CC0 1.0. Use derived pseudobulk only |
| **Plasma proteome disease atlas** (Deng et al., Cell 2025) | No proteomics→disease layer beyond HPA tissue | 2,920 plasma proteins, 406 prevalent and 660 incident diseases, 53,026 UK Biobank participants, 168,100 protein–disease associations. The repository copy is CC BY-NC 4.0, so treat it like CTD/FooDB: local only, never in the bundle |
| **Trajectories** (Klimek/Thurner) | Comorbidity is pairwise and cross-sectional | Dervić et al. treat each 10-year age group as a layer of a multilayer comorbidity network and found 1,260 distinct trajectories. The public figshare release is pairwise per stratum, so only the age-layered multilayer network is reproducible, not patient-level trajectories |
| **Multi-omics factor integration**: MOFA+ (Argelaguet, Stegle) | Layers are shown side by side but never integrated | Disease × feature matrices per layer → shared latent factors, with variance explained per layer |
| **LLM text embeddings** (Zou's GenePT idea; biomedical sentence encoders) | TF-IDF text block | Embed MONDO definitions/synonyms and NCBI gene summaries with a local biomedical encoder |
| **Agent access**: Open Targets launched an official MCP server in Jan 2026 | Nothing for AI agents | Ship a DIG MCP server over the same static data (fits your agent stack) |

---

# PART 2 — Claude Code prompt (paste from here)

```
You are working in the Disease-Intelligence-Graph repository (Python package `dig/`, Vite/React app in `web/`).
Read README.md, sources.yaml, Makefile, dig/schema.py, reports/README files, reports/v2/timesplit.md and
docs/v3_plan.md (Part 1 is the research rationale) before changing anything.

GOAL
Build DIG v3: make the system's predictions measurably better than the popularity baseline on prospective
(time-split) and zero-shot holdouts, add direction (sign) to every therapeutic hypothesis, de-bias the network
layer, add the missing causal/regulatory/cell-context layers, and make the app answer questions rather than only
show data. Honesty beats headline numbers: if a method does not beat the baseline, report that.

NON-NEGOTIABLE CONVENTIONS (already in the repo; keep them)
1. Evidence types stay separate (curated | statistical | text_mined | predicted). Nothing predicted enters the
   curated graph; predictions live in predictions/ and reports/*/ parquet files, labelled as hypotheses.
2. Every new source gets a sources.yaml entry (version, URL, bytes, licence, redistribute, bundle, status,
   deviation). LICENCE GATE: before downloading ANY new source, write the candidate entries with
   status: candidate, print a licence table (source | licence | commercial OK | redistribute | what would ship in
   the web bundle | size) and STOP for my approval. Non-commercial or no-redistribution sources (CTD, FooDB, HMDB,
   anything CC BY-NC) may be used for local validation only and must never reach web/public/data or docs/.
3. Every analysis writes reports/<phase>/<name>.json (numbers), <name>.md (finding, method, caveats), and a figure
   in reports/figures/. Markdown numbers are read from the JSON by an index.py; never hand-type a number.
4. Pin versions; cache downloads resumably; stream large files (polars scan / pyarrow dataset / iterparse);
   never keep raw files over 5 GB; respect the existing data/raw layout.
5. Tests: add known-answer tests for every new algorithm (tiny synthetic graphs with analytically known results).
   `make test`, `npm run typecheck`, `npm run e2e` (including a11y) must pass at the end of each phase.
6. Web bundle stays static (GitHub Pages, < 1 GB total, gzip JSON); perf budget: data_rendered <= 1,000 ms on
   the existing perf script for every view; record results in reports/web_performance.json.
7. Work on a branch `v3`, one commit per task with a clear message; update README tables when headline numbers
   change. Ask before deleting or renaming any existing output file the web app reads.
8. Use a task list. After each phase print: what changed, new headline numbers, what did NOT work.

=====================================================================================================
PHASE 0 — Unified evaluation harness (do this first; everything else is judged by it)
=====================================================================================================
Create dig/eval/ with:
  splits.py
    - time_split_genes: OT 21.09 -> 26.09 gene-disease (reuse dig/v2/timesplit.py logic, refactor into here).
    - time_split_indications: drug-disease indications present in 26.09 (ChEMBL/OT clinical_indication with
      max phase) but absent in 21.09 `indication`. Positives = new approvals or new phase >= 3.
    - zero_shot_disease: TxGNN-style; hold out ALL indication edges of a disease AND of its MONDO
      descendants/ancestors (lineage leakage control), grouped by MONDO top-level category folds.
    - random_edge (legacy, for comparison only).
  negatives.py: uniform, degree/popularity-matched, and literature-matched (matched on PubTator paper count
    deciles; gene2pubtator3 already approved) negatives.
  metrics.py: per-disease AUROC/AUPRC, hits@k, mean reciprocal rank, "share of diseases where scorer beats
    popularity", calibration (ECE, reliability curve), bootstrap 95% CIs over diseases.
  baselines.py: popularity (degree in training graph), literature count, random, Adamic-Adar, RWR.
  registry.py: a Scorer protocol `score(disease_ids, candidate_ids, train_graph) -> DataFrame`. Every existing
    and new method registers here (proximity, DIAMOnD rank, node2vec, multimodal, and all v3 methods).
  report: reports/v3/benchmark.json + .md + figure: one leaderboard per split with CIs, plus a
    "residual over popularity" column (AUROC of the method's score after regressing out log popularity).
Make target: `make bench`. Acceptance: harness reproduces the existing timesplit.md numbers within +-0.005.

=====================================================================================================
PHASE 1 — De-biased, multi-interactome network layer
=====================================================================================================
1a. Licence-gate and ingest additional human interactomes as separate INTERACTS_WITH sources with qualifiers
    {network, method_class: binary_Y2H | APMS | literature | predicted_structure | signed_directed}:
      HuRI (+ Lit-BM) from interactome-atlas.org; BioPlex 3.0 (HEK293T + HCT116); OmniPath `omnipath` +
      `pathwayextra` + CollecTRI (keep consensus_direction / is_stimulation / is_inhibition);
      Cong/Baker 2025 predicted high-confidence PPIs (Dryad doi:10.5061/dryad.15dv41p84, final_predictions only);
      keep STRING physical >= 700 as is. Map everything to ENSG via the existing idmap.
1b. Study-bias covariates per gene: PubTator paper count (exists), number of times the protein was a bait in
    IntAct/BioGRID-derived literature (compute from OmniPath/IntAct provenance if available), degree per network.
1c. Bias-aware nulls: extend dig/netsci modules/separation/proximity/DIAMOnD so the random sets can be matched
    on (degree bin x literature bin), not only degree. Add parameter `null="degree"|"degree+literature"`.
1d. Run every netsci analysis on each network and on a "consensus" network (edges in >= 2 method classes, plus
    the predicted-structure edges flagged separately). Report cross-network concordance: Jaccard of significant
    modules, Spearman of proximity z, and how many repurposing hypotheses survive on >= 3 networks
    ("network-robust hypotheses").
1e. External benchmark: add scripts/run_nfcore_dmd.sh that runs nf-core/diseasemodulediscovery (DIAMOnD, DOMINO,
    ROBUST, ROBUST bias-aware, 1st neighbours, RWR + DIGEST) on 20 showcase diseases x {STRING, HuRI,
    consensus}. Do NOT vendor GPL code; call it as an external tool (docker/singularity) and ingest only its
    outputs into reports/v3/modules_benchmark.*. Skip gracefully if Nextflow/Docker are unavailable.
Acceptance: reports/v3/interactomes.md with the concordance table; the web app's module view gets a network
selector; hypotheses carry `n_networks_supporting`.

=====================================================================================================
PHASE 2 — Direction: signed therapeutic hypotheses
=====================================================================================================
2a. Direction of disease genes. For each disease-gene pair derive a risk direction when possible:
      - OT 26.09 colocalisation + molQTL credible sets (eQTL/pQTL incl. UKB-PPP) -> sign of (allele effect on
        expression/protein) x (allele effect on disease) => "higher_expression_increases_risk" | "decreases" |
        unknown. Use OT direction-of-effect fields if present in 26.09 (check the schema; document either way).
      - Gene burden / LoF evidence (OT gene_burden) => LoF increases risk => gene is protective when active.
      - Expression Atlas disease signatures (already ingested) => up/down in disease (weaker, label separately).
    Store as qualifiers on existing edges (no new evidence type), plus nodes_gene_direction.parquet.
2b. Direction of drugs: ChEMBL mechanism action_type (INHIBITOR, ANTAGONIST, BLOCKER, AGONIST, ACTIVATOR,
    MODULATOR, ...) mapped to -1 / +1 / 0 per drug-target edge.
2c. Signed proximity: on the OmniPath signed-directed subgraph, propagate drug effect sign along shortest signed
    paths to disease genes (path sign = product of edge signs; take the majority over all shortest paths, report
    the agreement fraction). Therapeutic consistency score = mean over reachable disease genes of
    (propagated drug sign x -1 x risk direction). Implement with a known-answer test on a 6-node toy graph.
2d. Re-label every repurposing hypothesis: likely_therapeutic | likely_harmful | direction_unknown, with
    the evidence chain. Validate: likely_harmful should be enriched for MeDIC contraindications and OnSIDES/FAERS
    adverse events matching the disease; likely_therapeutic enriched for indications in the time split.
Acceptance: reports/v3/signed.md showing the enrichments with CIs; the Hypotheses page shows a direction badge
and the signed path in PathExplainer.

=====================================================================================================
PHASE 3 — Regulatory and cell-context layers (Kellis / Kundaje / Engreitz / Price / Zitnik ideas)
=====================================================================================================
3a. Enhancer->gene: stream OT 26.09 enhancer_to_gene (ENCODE-rE2G) but keep only intervals overlapping
    variants in GWAS credible sets already loaded (credible_set). Output variant->gene->biosample links;
    aggregate to disease->gene "regulatory support" with the biosample's cell type (map to Cell Ontology).
    Compare with L2G: where do rE2G and L2G disagree, and which better predicts the time-split positives?
3b. Genetics-weighted cell types: implement an scDRS-style score (Zhang et al. 2022) using disease gene weights
    from L2G/MAGMA-like aggregation of credible sets (document the approximation), on Tabula Sapiens or a
    CELLxGENE Census subset (cellxgene-census python API; pull per-cell-type pseudobulk means and a sampled
    cell matrix, <= 2M cells, keep only derived per-cell-type statistics). Output disease x cell type z-scores
    with Monte-Carlo control gene sets; compare against the existing HPA cell-type lens on the 9 textbook pairs.
3c. Context features: if licence permits, download PINNACLE cell-type-contextual protein embeddings and use
    them as features in Phase 5 (cell-type-aware disease-gene scorer). Otherwise compute a simpler version:
    cell-type-specific interactomes = consensus PPI restricted to genes expressed in that cell type (Census).
Acceptance: reports/v3/regulatory.md, reports/v3/celltype_genetic.md; disease page gains a "where does the
genetics act" panel (cell types + tissues + top enhancer-linked genes).

=====================================================================================================
PHASE 4 — Omics layers that are currently missing or weak
=====================================================================================================
4a. Proteomics->disease: (licence-gate) Deng et al. Cell 2025 plasma proteome atlas supplementary tables
    (CC BY-NC => local validation + statistical evidence for analyses only, never bundled) and UKB-PPP pQTL via
    OT molQTL (CC0, bundle OK). New predicate PROTEIN_BIOMARKER_OF (gene->disease, statistical) only for the
    shippable source.
4b. Metabolomics without HMDB: evaluate (licence-gate, report only) GWAS Catalog metabolite traits mapped
    through ChEBI, MetaboLights study annotations, and the Nightingale/UK Biobank NMR biomarker atlas
    associations. Keep HMDB support for when the manual zip arrives.
4c. Perturbation signatures (Ma'ayan / Tahoe / Replogle): build drug signatures from LINCS L1000 level-5
    consensus (via SigCom LINCS or CLUE, licence-gate) and from Tahoe-100M (CC0; stream from Hugging Face,
    compute pseudobulk log-fold-change per drug x cell line vs DMSO; keep only the 1,000 most variable genes,
    store <= 1 GB derived). Disease signatures from Expression Atlas evidence already ingested. Score
    connectivity (signature reversal, weighted KS or cosine on ranks) as a new Scorer.
4d. Multi-omics integration: build disease x feature matrices per layer (genomics genes, phenotypes, tissues,
    cell types, CpGs, proteins, metabolites when available) and fit MOFA+ (mofapy2) on diseases with >= 3
    layers. Report variance explained per layer per factor, top features per factor, and whether factors
    separate MONDO categories or cut across them (cross-category factors are the interesting ones).
Acceptance: reports/v3/omics_integration.md; multi-omics hub shows factor membership for each disease.

=====================================================================================================
PHASE 5 — Learning layer: path-based reasoning, text embeddings, ensembles, calibration
=====================================================================================================
5a. Text: replace TF-IDF in the Map with a local biomedical sentence encoder (e.g. a SapBERT/BioLORD-class model
    from Hugging Face, CPU-friendly, licence-checked) over MONDO label+definition+synonyms; gene text from NCBI
    gene summaries (GenePT idea). Cache embeddings to parquet. Re-run map evaluation; keep TF-IDF as an ablation.
5b. Path-based KG completion: implement or wrap BioPathNet/NBFNet (PyTorch; CPU ok for the core graph, use a
    GPU if available) on the core biological graph with relation types. Tasks: disease-gene (time split) and
    drug-disease indication (zero-shot split). Export top paths per prediction for PathExplainer.
5c. Comparator: TxGNN published predictions (if downloadable and licence-compatible) evaluated on OUR splits;
    otherwise reproduce its zero-shot protocol only.
5d. Ensemble: rank aggregation (Borda + a learned stacker with popularity and literature count as explicit
    covariates, logistic regression with monotone constraints) across: proximity (best network), signed
    consistency, DIAMOnD rank, RWR, node2vec/multimodal, BioPathNet, signature reversal, rE2G support. Train
    the stacker only on the training side of each split (nested CV). Calibrate with isotonic regression; report
    ECE. Add split-conformal prediction sets so each hypothesis gets a calibrated "rank interval".
5e. Uncertainty and counter-evidence for every hypothesis: list (i) supporting paths, (ii) evidence against
    (contraindication in lineage, harmful direction, safety-event proximity, failed trials: see 5f),
    (iii) robustness (n networks, n scorers agreeing).
5f. Clinical-trial labels: (licence-gate) AACT/ClinicalTrials.gov snapshot -> drug-disease pairs with phase,
    status and why_stopped (efficacy/safety vs business). Use terminated-for-efficacy as hard negatives in
    evaluation; never as graph edges.
Acceptance: reports/v3/benchmark.md shows each new scorer and the ensemble on all splits with CIs and the
"beats popularity" share. The README states plainly whether v3 beats popularity on the prospective splits.

=====================================================================================================
PHASE 6 — Comorbidity and trajectories (Klimek / Thurner)
=====================================================================================================
6a. From the approved Austrian figshare data, build the age-layered multilayer comorbidity network (one layer
    per 10-year age group, inter-layer links between consecutive layers weighted by co-occurrence), following
    Dervić et al. npj Digit Med 2024 as far as pairwise strata allow. Document that patient-level trajectories
    are NOT reproducible from public data.
6b. Overlapping community detection on the multilayer network (e.g. multilayer Infomap); report communities
    that span age layers ("population trajectories"), with sex-specific versions.
6c. Genetic vs non-genetic decomposition per community using s_AB on the consensus interactome (Phase 1).
6d. Apply De Domenico's structural reducibility to DIG's six disease-disease layers: which layers are
    redundant and which add information?
Acceptance: reports/v3/trajectories.md; a "Life-course" view in the app (age layers as columns).

=====================================================================================================
PHASE 7 — Data platform and agent access
=====================================================================================================
7a. Analytics store: write the assembled graph also as partitioned parquet + a DuckDB file; add
    `dig query "<SQL>"` CLI. Keep KGX/Neo4j exports.
7b. Browser query lab: add a "Query" page using DuckDB-WASM over the published parquet subset (shippable
    sources only) with saved example queries (e.g. "diseases sharing >= 3 curated genes with asthma and a
    signed-therapeutic drug"). Must respect the bundle size and lazy-load the WASM only on that page.
7c. MCP server: dig/mcp_server.py (Python MCP SDK) exposing read-only tools: search_entity, get_disease_profile,
    get_module, get_hypotheses(filters), explain_path, compare_diseases, cite_sources. All responses carry
    evidence_type, source, version and the "hypothesis, not medical advice" label. Add tests and a README section.
7d. Data card + release: generate reports/v3/data_card.md (sources, licences, counts per evidence type, known
    biases, intended use), and a versioned release tarball with checksums (shippable data only).
7e. Biolink/KGX validation: run kgx validate on the export; fix any category/predicate violations.

=====================================================================================================
PHASE 8 — UX: question-first, evidence-honest interface
=====================================================================================================
Keep the existing design system, routes and e2e tests; extend them.
8a. Home becomes question-first: four entry cards ("Understand a disease", "Find drug hypotheses", "Compare two
    diseases", "What does this gene do in disease?") each launching a guided flow with a sensible default
    disease, plus the existing search.
8b. Evidence ladder component used everywhere: a compact stacked bar (curated / statistical / text-mined /
    predicted) with a "Why believe this?" popover listing sources, versions and licences.
8c. Hypothesis card v2: direction badge (Phase 2), calibrated score with interval (Phase 5d), robustness chips
    (n networks, n scorers), counter-evidence list, signed path, trial status, safety flags, and an
    "export citation / copy as markdown" button. Default sort = calibrated score; allow sort by robustness.
8d. Disease page: a 5-second summary at the top (top genes by evidence tier, cell types, tissues, top
    comorbidities by age, top signed-therapeutic hypotheses), then the existing deep panels.
8e. Glossary tooltips for every metric (z, s_AB, AUROC, ECE...) reusing web/src/lib/glossary.ts.
8f. Methods page lists every scorer with its benchmark row and links to the report markdown.
8g. Add Playwright tests for each new flow, axe a11y on new pages, mobile layout, and perf budgets.

=====================================================================================================
ORDER, STOP POINTS AND DELIVERABLES
=====================================================================================================
Order: 0 -> 1 -> 2 -> 5 (scorers available so far) -> 3 -> 4 -> 5 (rerun with all features) -> 6 -> 7 -> 8.
STOP and ask me at: every licence gate; before any download > 2 GB; if a phase's acceptance criterion cannot be
met (explain why and propose alternatives); before changing any public URL/route of the web app.
At the end produce reports/v3/README.md (index of findings with numbers from JSON), an updated top-level
README "At a glance" + findings table, and a short CHANGELOG entry for v3. Final message: which methods beat
popularity on which splits (with CIs), the most robust signed hypotheses (top 10, clearly labelled as
hypotheses), what failed, and suggested next steps.
```

---

## Sources

- Repository: https://github.com/ekuelkpodar/Disease-Intelligence-Graph (README, sources.yaml, dig/schema.py, reports/netsci, reports/v2)
- Uploaded workbooks: `top_100_network_medicine_researchers.xlsx`, `top_100_multiomics_researchers.xlsx`
- nf-core/diseasemodulediscovery: https://nf-co.re/diseasemodulediscovery/ ; paper record: https://portal.fis.tum.de/en/publications/inferring-and-evaluating-network-medicine-based-disease-modules-w/
- ROBUST-Web (bias-aware): https://pmc.ncbi.nlm.nih.gov/articles/PMC10246579
- Predicted human PPIs (Zhang, Cong, Baker et al., Science 2025): https://datadryad.org/dataset/doi:10.5061/dryad.15dv41p84
- OmniPath: https://bioconductor.org/packages/release/bioc/vignettes/OmnipathR/inst/doc/omnipath_intro.html
- UKB-PPP (Sun et al., Nature 2023): https://pmc.ncbi.nlm.nih.gov/articles/PMC10567551
- Plasma proteome atlas (Deng et al., Cell 2025): https://pubmed.ncbi.nlm.nih.gov/39579765/
- ENCODE-rE2G: https://blog.opentargets.org/open-targets-platform-25-09-release/
- Open Targets release notes / COLOC-PIP / MCP: https://platform-docs.opentargets.org/release-notes , https://blog.opentargets.org/open-targets-platform-25-12-has-been-released/ , https://blog.opentargets.org/official-open-targets-mcp/
- scDRS: https://www.nature.com/articles/s41588-022-01167-z
- PINNACLE: https://zitniklab.hms.harvard.edu/projects/PINNACLE
- BioPathNet: https://doi.org/10.1038/s41551-025-01598-z
- TxGNN: https://zitniklab.hms.harvard.edu/projects/TxGNN/
- Network medicine repurposing ensemble (PNAS 2021): https://pmc.ncbi.nlm.nih.gov/articles/PMC8126852
- Tahoe-100M / Arc Virtual Cell Atlas: https://arcinstitute.org/tools/virtualcellatlas
- Multilayer disease trajectories (Dervić et al. 2024): https://doaj.org/article/8ef9efff8f294d0b990682ce613b0837
