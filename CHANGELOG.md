# Changelog

## Hypothesis trust pass (2027-01-01, branch `claude/hypothesis-trust-fixes`; not merged or deployed)

Fixture-tested only. Nothing here was run on the real graph or bundle.

### Changed
- **No more "untested".** The status chip on a repurposing hypothesis (cards, table, disease page, five-second
  summary, copied markdown) now reads "no trial record here" when the pair has no clinical-indication record, with
  a note that this is not the same as untested (`web/src/lib/trialStatus.ts`). `in_trials` is an exact match on
  the disease term and trial registries are not in the public build.
- **One card per drug** on the hypotheses page, on by default (`web/src/lib/hypGroups.ts`). A drug that is proximal
  to a disease and to its broader and narrower terms gets one card; the other diseases are listed on it and
  "Show each as a card" ungroups. Nothing is dropped and no score is combined. Grouping is by drug identifier only:
  a prodrug and its parent (two identifiers) are still two cards, and diseases are not merged along MONDO.
- **Default card order** without the ensemble file is now robustness (how many of the four protein networks agree,
  ties in file order), not raw proximity z. With the ensemble file it is still the calibrated score.

### Added
- **Trial record on a related disease** (`dig/trial_lineage.py`, known-answer test): a drug with an
  `INVESTIGATED_FOR` edge to an ancestor or descendant of the disease (never a sibling). `dig/web_entities.py`
  writes it as `trialsInLineage` (a new last column of the repurposing rows in `hypotheses.json.gz`, and a field on
  each disease-file hypothesis); the app shows "in trials for a related disease". Read from the export's shippable
  edges. **Needs `make web` on the data machine**: until then the field is absent and the chip falls back to
  "no trial record here". The exporter change has not run on real data, so how many hypotheses change is unknown.

## v4 (in progress; first pass merged into `main` on 2026-12-18)

Goal: a model-agnostic embedding and similarity layer beside the graph, with every similarity kept separate from
curated evidence and every comparison reported against a lexical baseline. Numbers are in `reports/v4/` (start with
`reports/v4/README.md`); status of every item is in `docs/v4_progress.md`. Deployed 2026-12-18: data files in the R2 bucket, app published
with the manual workflow `.github/workflows/deploy-app.yml`.

### Added
- **Embedding providers** (`dig/embeddings`): one interface, a registry (EmbeddingGemma for Biomedicine, PubMedBERT,
  SapBERT, TF-IDF, a hashing provider for tests), entity text templates with circularity flags, an incremental
  collection store with provenance. The EmbeddingGemma provider is written from the model card and has **never been
  run**: the model is gated under the Health AI Developer Foundations terms and its `sources.yaml` entry is
  `candidate`, waiting for approval.
- **Vector store and search** (`dig/vectorstore`, `dig/semantic`): exact memory-mapped index, optional FAISS HNSW,
  lexical index, hybrid search with reciprocal rank fusion and a stated reason per result.
- **Multiplex disease similarity** (`dig/multiplex`, `dig/v4/similarity.py`): layers kept separate, percentile
  normalisation, an availability mask so that missing data is never read as zero similarity, masked weighted fusion
  with coverage, rank fusion, Similarity Network Fusion, and the text-against-network quadrants.
- **Benchmark** (`dig/v4/bench.py`, `dig/eval/embedding_benchmarks.py`, `make v4-bench`): MONDO-derived reference
  labels, retrieval metrics with bootstrap intervals, paired model comparisons, hubness, template ablation, leakage
  audit, resource measurements. Run on the real MONDO diseases for PubMedBERT, SapBERT and two TF-IDF baselines.
- **App: Intelligence section** (`#/intelligence`): hub, disease atlas, similarity laboratory, text-against-network
  view, semantic search, evaluation, model registry and a workspace. Static files only; tested on synthetic fixtures
  (`web/e2e/v4_fixtures.spec.ts`), which the pages label as synthetic.
- **CLI and optional local API**: `dig embeddings | vectorstore | semantic | similarity | multimodal | literature |
  research | benchmark v4 | export web`; `dig/api/app.py` (FastAPI, GET only, local use).

### Not built or not run
- EmbeddingGemma itself, its image and single-cell inputs, Matryoshka dimensions and query prompts (model access).
- Gene, drug, phenotype and pathway retrieval, prospective evaluation, comorbidity and expression layers (need the
  assembled graph).
- Answer-writing assistant, literature corpus, image module, Qdrant and pgvector, learned fusion, hosted backend.

## Roadmap after v3 (in progress; first part merged into `main` on 2026-12-31, the rest on the feature branch)

Items from `docs/roadmap_after_v3.md` that needed no new data and no decision. Status of each is in
`docs/dig-research-progress.md`. Nothing here is deployed, and nothing enters the graph, the store or `predictions/`.

### Added
- **R6, fusing the disease-disease layers** (`dig/v3/fusion_r6.py`, `make r6-fusion`, `reports/v3/fusion_r6.md`): run
  on the committed projections. Fusion beats a plain average and a degree baseline on held-out layers, but a
  follow-up check shows the gain is mostly diffusion; the report states both.
- **R1, benchmark**: pair-level evaluation against a degree-preserving edge prior (`dig/eval/pairs.py`); results
  among little-studied and well-studied candidates, and by development level (`studied_strata`, `level_strata`);
  a similarity-adjusted proximity scorer (a re-implementation of SAveRUNNER). **None has run on real data.**
- **R7 in the app**: the life-course page shows the second-country (Danish) check with its caveats.
- **R8**: the ICD-10 to MONDO mapping file validated with sssom-py; 317 exact matches confirmed.
- **R9**: a pathway enrichment map per disease (`dig/v3/enrichment_map.py`, `make v3-enrichment-map`, the "Pathway
  themes" panel) and a "Walk-through" tab on every disease page, with asthma and COPD as worked examples. The
  enrichment analysis **has never run on real data** (it needs the graph); the walk-through reads existing files.
- **R5**: eight sources recorded as `candidate`; no licence page could be read, nothing downloaded.
- **App polish pass**: quieter links in tables and entity lists, one style for form fields and small buttons, a
  full-width hypotheses table, tidier hypothesis cards, a shorter disease header on phones, a section list on the
  Methods page, a search icon and example chips on the home page, and a structured footer. No new route or data.
- **App, from committed tables**: the walk-through and the module panel show the Phase 1 module test on each protein
  network (`modules` in the v3 disease file). The Methods page shows the benchmark's results on new and little-studied
  candidates and the share of connected gene sets, but only once a benchmark run carries them. Fixture-tested.

## v3 (in progress)

Goal: predictions that measurably beat the popularity baseline on prospective and zero-shot holdouts, reported
honestly where they do not. Numbers are in `reports/v3/` (start with `reports/v3/README.md` and `benchmark.md`).

### Added
- **Phase 0** Evaluation harness (`dig/eval`, `make bench`): time, zero-shot and random splits, matched negatives,
  bootstrap confidence intervals, paired comparison against popularity.
- **Phase 1** HuRI and BioPlex interactomes, a consensus network, a degree + literature null.
- **Phase 2** Gene and drug direction, signed proximity on SIGNOR, direction labels on hypotheses (exploratory).
- **Phase 3** ENCODE-rE2G regulatory support, genetics-weighted cell types, PINNACLE features.
- **Phase 4** `PROTEIN_BIOMARKER_OF` edges, metabolomics evaluation, LINCS and Tahoe signature reversal, MOFA+ factors.
- **Phase 5** Text embeddings in the Map and text scorers (5a); path model (5b), ensemble with calibration and
  conformal sets (5d), counter-evidence per hypothesis (5e): code and tests, full benchmark run still pending;
  ClinicalTrials.gov labels, local only (5f).
- **App: layer stack and visual refresh.** `web/src/components/LayerStack.tsx` (D3): every kind of link a disease,
  gene or drug has, drawn as a stack of discs around a shared spine; a layer opens into a top-down view with one wedge
  per evidence type, an evidence filter, tooltips and a keyboard-reachable list of the same links. The open layer is
  in the URL (`?layer=genes`). Counts come from the build's totals; predictions are never drawn as a layer. Home gets
  a D3 bubble view of node types. New header, typography (self-hosted Inter), cards, tabs and loading states.
  `web/e2e/layers.spec.ts` covers it on synthetic fixtures. Not yet run against the real data bundle: `npm run e2e`
  and `npm run perf` still have to be run on the data machine.
- **Roadmap R3, DepMap, SynLethDB and Repurposing Hub ingests** (`dig/ingest/mechanism_r3.py`, second step of
  `make r3-ingest`): per-gene dependency summary from DepMap 24Q4; SynLethDB pairs with each evidence kind mapped to a
  DIG evidence type and predicted-only pairs kept in a separate file; Repurposing Hub drug table (local only). Tables
  only: no graph edge, predicate, scorer or web export yet.
- **Roadmap R3, OmniPath and CollecTRI** (`dig/ingest/omnipath.py`, `scripts/fetch_r3.py`, `make fetch-r3`,
  `make r3-ingest`): signed, directed edges with a licence tier computed per edge from OmniPath's resource records,
  because the service's own licence filter does not work. Local-only output, used by `make r3-signed`.
- **Roadmap R3, direction re-test** (`dig/v3/signed_r3.py`, `make r3-signed`): the Phase 2 direction test on every
  signed graph, with shortest-path and walk counting, a coverage table and a pass rule fixed in advance. Not run on
  real data; no new signed source is approved yet.
- **Roadmap R2, FinnGen prospective split** (`dig/eval/finngen_split.py`, split `time_split_finngen`): genes with a
  new credible set between FinnGen R6 (early 2022) and R13 (2026) on strictly mapped endpoints. Optional and local-only in `make bench`
  (per-disease rows stay under `data/`). Not yet run through the benchmark; expect a few dozen diseases.
- **Roadmap R2, FinnGen endpoint to MONDO mapping** (`dig/ingest/finngen_map.py`): ICD-10 patterns from the endpoint
  definitions joined to MONDO's ICD-10 cross-references, with the match quality on every row and a strict subset for
  benchmark labels. Local-only output.
- **Roadmap R2 ingest** (`dig/ingest/genetics_r2.py`, `scripts/fetch_r2.py`, `make fetch-r2`, `make r2-ingest`): gnomAD
  v4.1 gene constraint and Pharos/TCRD development levels as gene tables, and FinnGen R12/R13 endpoints, credible
  sets and burden hits as local-only tables. Not yet joined to the graph, the app or a benchmark split.
- **Roadmap R2, first step** (`dig/eval/r2.py`): four scorers frozen at the split date, built only from the Open
  Targets 21.09 release (`ot2021_animal_models`, `ot2021_literature`, `ot2021_other_evidence`,
  `ot2021_relatives_genetics`). The benchmark records the datasources each one read. Not run on real data.
- **Roadmap after v3** (`docs/roadmap_after_v3.md`) and the first R1 batch (`dig/eval/r1.py`): scorers `l3`,
  `heat`, `multiplex_rwr`, `dwpc_direct`, `dwpc_ppi` and `gene_classifier`, a new-versus-known-candidates section in the benchmark, and the share of connected disease gene sets.
  Tested on synthetic graphs; no numbers until `make bench` runs on the data machine.
- **App: five-second disease summary** (Phase 8d). Five cells at the top of the disease Overview: top genes by
  evidence tier, cell types, tissues, comorbidities with peak age, drug hypotheses (ranked by proximity, labelled
  as hypotheses). Tested on synthetic fixtures.
- **App: life-course comorbidity view** (`#/lifecourse`, Phase 6). Age layers as columns, communities as rows,
  code moves between communities, one code's path, CSV export. `dig/web_v3.py` writes `v3/lifecourse.json.gz` from
  the committed trajectory tables. Tested on a synthetic fixture; not yet run against the real bundle.
- **Store: the shippable filter follows the real edge table.** `edges_shippable` assumed a scalar `source` column,
  but the assembled graph has one row per link with the list column `sources`. The view now drops links whose only
  sources are local-only and strips local-only sources (versions, scores, qualifiers, `n_sources`, `score`) from
  mixed links; `source_counts` counts per source. Tests build their graph through `collapse()`. Not yet run on the
  real graph. Needs DuckDB 1.3 or later.
- **Roadmap R4: open metabolite tables.** Human-GEM, Rhea, three Reactome small-molecule files and ChEBI (CC BY 4.0
  or CC0, approved 2026-12-04) are read by `dig/ingest/metabolites_r4.py` into metabolite-gene, metabolite-metabolite
  and metabolite-pathway tables with ChEBI ids (`make fetch-r4`, `make r4-ingest`). Tables only: no edge, predicate
  or export. About 46% of the metabolites Human-GEM uses have no ChEBI id and are left out. No open
  metabolite-to-disease source was found.
- **Schema: three predicates for the open metabolite layer.** `ACTS_ON_METABOLITE` (gene to metabolite),
  `METABOLITE_REACTION` (metabolite to metabolite) and `METABOLITE_IN_PATHWAY` (metabolite to Reactome pathway; ATP,
  water and other currency metabolites are not removed from it), all curated only. The R4 ingest writes them in the graph's edge
  schema, outside the folder `make graph` reads, so no edge is in the graph until metabolite nodes move to ChEBI ids.
- **MCP server: `query_path` and `explain_hypothesis` (roadmap R8.2).** Follow a chain of up to three predicates from
  an entity, and collect everything the graph holds for and against one drug-disease hypothesis. Shippable edges only,
  predicates checked against the schema, no SQL accepted. Tested on synthetic stores; not run on the real store.
- **"How novel is this?" on every hypothesis card (roadmap R9.3).** `make v3-novelty` describes each repurposing
  hypothesis by the paper percentile of its mechanism targets and of its disease; the card shows it, with a sort by
  least-studied target. It is a description, not a score. Development levels appear once `gene_tdl.parquet` exists.
- **Metabolite nodes move from HMDB ids to ChEBI ids.** The HMDB ingest writes a ChEBI id (pH 7.3 form) when HMDB
  gives a current one, named by ChEBI; other records keep their HMDB id. HMDB links stay local-only. `make r4-graph`
  (opt-in, never run) puts the open metabolite edges where `make graph` reads them. Needs `make fetch-r4` before
  `make data` when the HMDB file is present.
- **Store: the shippable view is checked after it is built.** `make store` and `dig release` read `edges_shippable`
  back with the Python rule (`is_local_only`) and stop if a local-only source name or qualifier key is left, or if
  an edge's per-source lists are not parallel. `store.json` gains `local_only_filter` (edges in, dropped, stripped,
  by source), the same keys as the web export's report. A test compares the view with the exporter's
  `shippable_edges` row by row on synthetic edges; to make them agree, the exporter now recounts `n_sources` on a
  stripped link instead of keeping the original count. Not yet run on the real graph.
- **App: linked selection, pins and per-view provenance.** `web/src/lib/selection.ts` holds two stores keyed by
  stable identifiers: pinned entities (versioned JSON in the browser, ringed wherever the same identifier is drawn,
  exportable as CSV or JSON from a tray) and the layer being pointed at (the evidence fingerprint and the layer stack
  highlight together). An open layer now shows its evidence ladder with source, version and licence, names the source
  in each tooltip, and exports its links as CSV; the stack exports as SVG or PNG. Tested on synthetic fixtures only.
- **App: protein structure tab on gene pages.** `web/src/components/StructureView.tsx` + `MolViewer.tsx` (Mol*, MIT,
  its own lazy chunk) + `web/src/lib/structures.ts`. Predicted structures come from AlphaFold DB (CC BY 4.0) and
  experimental ones from RCSB PDB (CC0), both approved on 2026-12-03 and both fetched by the reader's browser at view
  time: nothing is added to the bundle. These are the app's only third-party requests, so nothing is requested until
  the reader clicks through a notice naming both hosts. Predicted and experimental structures are listed apart and
  labelled in text. Gene files gain a `uniprot` field (one-to-one reviewed accessions only), so the tab appears after
  the next `make web`. Tested with mocked, synthetic provider responses only; not yet tried against the live
  providers. The genome-track view was dropped (reference-track licence unverified; `igv_reference_tracks: skipped`).
- **Local-only sources are filtered out of the web bundle.** `shippable_edges` in `dig/web_entities.py`: a link whose
  only sources are local-only (HMDB, LOINC and the rest of `LOCAL_ONLY_EDGE_SOURCES`) is not exported; a link with
  other sources keeps those, with its score recomputed from them; phenotype files no longer carry LOINC codes. The
  graph totals shown on the site still count those links, and a caveat says so. Not yet run on the real graph.
- **Bundle audit.** `dig/web_audit.py` (`make web-audit`): parses every JSON file in the web data bundle and fails if
  a local-only source appears as an edge source, identifier, named field, file name or the FooDB flag. `make deploy`
  runs it first and uploads nothing on failure. Known-answer tests on synthetic bundles; not yet run on the real one.
- **Deployment tooling for Cloudflare (not yet run).** `scripts/deploy_cloudflare.sh` and `make deploy`: the data
  bundle goes to an R2 bucket, the app to Cloudflare Pages; `VITE_DATA_BASE` tells the app where the bundle is
  (default `./data/`, unchanged for local builds). Steps and open checks are in `docs/deploy.md`.
- **Phase 6** `dig/v3/trajectories.py` (`make v3-trajectories`): age-layered comorbidity network, communities across
  age layers, structural reducibility of the disease-disease layers. Runs from committed tables; the sex-specific
  networks and the genetic share need the raw data and the graph.
- **Phase 7** `dig/store.py` and the `dig` command (`dig store`, `dig query "<SQL>"`, `dig tables`, `dig release`);
  read-only MCP server (`dig mcp`, `dig/mcp_server.py`); data card (`reports/v3/data_card.md`, `make data-card`);
  `make kgx-validate`.
- **Phase 8** Hypothesis card v2, evidence ladder, question-first home, benchmark table on the Methods page, new
  glossary entries; Playwright tests that run on in-repo fixtures without the data bundle.
- **Roadmap R8.1** `dig/sssom.py` (`make sssom`): cross-reference mappings as SSSOM files under `reports/mappings/`.
  The ICD-10 to MONDO file is written; the MONDO and EFO files need the data. Prefix check against Bioregistry
  (`make fetch-r8`, approved 2026-12-04) run: all 15 identifier prefixes found.
- **Roadmap R8.4** `docs/comparison_knowledge_graphs.md`: DIG beside SPOKE, RTX-KG2, PrimeKG and the Clinical
  Knowledge Graph, every outside claim with its source.
- **Roadmap R9.4** Eight v3 views added to `web/scripts/perf.mjs`, with a per-view marker and a budget summary. Not
  measured yet.
- **Roadmap R8.3** `dig/ndex.py` (`make ndex`): disease modules as NDEx CX2 files, written locally from shippable
  gene links; no predicted genes, no upload. Tested on a toy graph, not run on the real graph.
- **Roadmap R7** `dig/v3/replication.py` (`make fetch-r7`, `make v3-replication`): the Austrian comorbidity pairs and
  life-course communities checked against two Danish tables (CC BY 4.0); phecode roll-up, local only. Report:
  `reports/v3/comorbidity_replication.md`. Other candidates stay held in `sources.yaml`.
- App: the Evidence key no longer covers content on a phone; the status pill in the hypotheses table stays on one line.

### Fixed
- App on phones and tablets: the header no longer overflows between 768 and 1024 px (Menu button below 1024 px); no page
  is wider than a 320 px screen; form fields no longer make iOS zoom; small controls have finger-sized hit areas; the
  tissue and life-course charts scroll sideways instead of shrinking their labels; a wide table says that it scrolls.
- App: the home page, the compare page and the network sandbox no longer show a skeleton or spinner for ever when a
  data file fails to load; the missing-data message no longer blames an identifier on tool pages; the life-course
  chart can be scrolled from the keyboard. Found by `web/e2e/ux_fixtures.spec.ts`, a whole-app check that runs without
  the data bundle.
- Ensemble: production scoring re-standardised the covariates on its own distribution instead of the scale the
  weights were learned on; a covariate that was constant when fitted could move production scores.
- Path model: on the zero-shot split it was trained with the query disease's other indications visible, which never
  holds at test time. Training queries now hide the whole MONDO lineage's indications.
- The `literature` scorer (2026 paper counts) is flagged leaky; the stacker's literature covariate is reported as such.
- Structural reducibility uses LAPACK's divide-and-conquer driver; the default took minutes per layer.

### Changed
- `reports/v3/benchmark.md` states per split whether the path model and the ensembles beat popularity, or that they
  have not been run. The README table "Does it beat popularity?" is generated from `benchmark.json`.
- `reports/v3/README.md` is generated (`python -m dig.v3.index`).

### Not done
- Full benchmark with the Phase 5 scorers, `make v3-hypotheses`, and everything else that needs `data/` (see README,
  "What still has to run on the data machine").
- Phase 5c comparator (no TxGNN prediction file is published), 7b browser query page (DuckDB-WASM), the Life-course
  view (6), the disease-page summary (8d), perf budgets for the new views (8g).
