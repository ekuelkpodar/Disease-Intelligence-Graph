# Disease Intelligence Graph: notes for Claude

This file is the briefing for any Claude session working in this repository. Read it fully before changing anything. Then read `README.md`, `docs/v3_plan.md`, `sources.yaml`, `dig/schema.py` and `reports/v3/benchmark.md`.

## What Ekue is building

Disease Intelligence Graph (DIG) is a research-grade disease knowledge graph and a web app on top of it. It is anchored on the MONDO Disease Ontology and links 22,890 diseases to genes, phenotypes, drugs, pathways, tissues, cell types, CpG sites and other omics layers (about 232,000 nodes and 7.2 million edges). On top of the graph it runs network-medicine analyses (disease modules, network separation, DIAMOnD, drug proximity, diseasomes, comorbidity, embeddings) and produces drug-repurposing and gene-discovery hypotheses.

The project has three parts that must stay in step:

1. **The graph.** `dig/` ingests pinned public sources, assembles and validates the graph, and exports KGX TSV and Neo4j CSV.
2. **The science.** `dig/netsci`, `dig/v2`, `dig/v3` and `dig/eval` run analyses and write reports. Each analysis is a JSON file of numbers, a markdown write-up and a figure.
3. **The app.** `web/` is a static Vite + React + Sigma.js site (GitHub Pages) that lets a person explore a disease, compare diseases and read hypotheses with their evidence.

It is a research tool. It is not for clinical decisions, and every hypothesis must be labelled as a hypothesis.

## The goal that matters most

The most important result in the repository is negative. On gene–disease associations discovered after 2021, no network or embedding method beats ranking genes by popularity (how well studied they already are). The same holds for new drug indications. Methods only beat popularity on the zero-shot split, where a disease and its MONDO relatives have all their indications hidden.

So the aim of v3 is **predictions that measurably beat the popularity baseline on prospective and zero-shot holdouts, reported honestly where they don't**. Adding layers is secondary. Ekue values a true negative result over an inflated headline number. If a method fails, the report says it failed and explains why. Never tune, select or describe results to make them look better than they are, and flag any leakage you find (a feature built from data newer than the split is leaky and must be marked so).

The longer-term direction, from `docs/v3_plan.md`: hypotheses that carry a direction (helps or harms), calibrated uncertainty, counter-evidence and robustness across networks; a question-first app; and read-only access for AI agents through an MCP server.

## Rules that are not negotiable

1. **Evidence types stay separate**: `curated | statistical | text_mined | predicted`. Nothing predicted enters the curated graph. Predictions live in `predictions/` and in `reports/*/` parquet files.
2. **Licence gate.** Before downloading any new source, add a `sources.yaml` entry with `status: candidate`, print a licence table (source, licence, commercial use, redistribution, what would ship in the web bundle, size) and stop for Ekue's approval. Every entry needs `name`, `license` and `status` (a test checks this).
3. **Local-only data never ships.** CTD, FooDB, HMDB, the Deng plasma proteome atlas and ClinicalTrials.gov data are non-commercial, no-redistribution or unconfirmed. They may be used for local validation and report statistics. They must never reach `web/public/data`, `docs/`, `predictions/` or any committed file with row-level content. The repository is public on GitHub.
4. **Numbers are never typed by hand.** Each analysis writes `reports/<phase>/<name>.json`. The markdown is generated from that JSON by `dig/v2/index.py`, `dig/v3/index.py` or `dig/eval/report.py`. To change a sentence in a report, change the generator.
5. **Known-answer tests.** Every new algorithm gets a test on a small synthetic graph with an analytically known result. Tests must run without any downloaded data.
6. **The web bundle is static**: under 1 GB, gzip JSON, `data_rendered` ≤ 1,000 ms per view on `web/scripts/perf.mjs`, results recorded in `reports/web_performance.json`.
7. **Pin versions, cache downloads, stream large files.** Never keep a raw file over 5 GB.
8. **One commit per task on the `v3` branch**, with a message like `v3 Phase 5d: ...`. Update the README tables when headline numbers change.

Stop and ask Ekue at every licence gate, before any download over 2 GB, when a phase's acceptance criterion can't be met (explain and propose alternatives), and before renaming or deleting any output file the web app reads or changing a public route.

## Where things are

```
dig/backbone.py, obo.py, idmap.py   MONDO backbone and identifier mapping
dig/ingest/                         one module per source layer
dig/graph/                          assemble, validate, export
dig/schema.py                       predicates with domain/range rules and Biolink mapping
dig/netsci/                         v1 network-medicine analyses
dig/v2/                             comorbidity, endophenotypes, safety, time split, the Map
dig/v3/                             one module per v3 task; index.py generates the markdown
dig/eval/                           benchmark harness: splits, negatives, metrics, baselines, registry, bench, report
dig/web_export.py, web_v2.py, web_v3.py   build the static data bundle
dig/store.py, cli.py, mcp_server.py       parquet + DuckDB store, the `dig` command, read-only MCP server
web/                                the app (src/pages, src/components, src/lib, e2e/)
reports/netsci, reports/v2, reports/v3    findings; start with each README.md and v3/benchmark.md
predictions/                        hypothesis tables
sources.yaml                        every source: version, URL, licence, redistribution, status
docs/v3_plan.md                     Part 1 research rationale, Part 2 the phase-by-phase specification
```

Commands: `make setup`, `make test`, `make lint`, `make bench`, `make v3-networks`, `make v3-signed`, `make v3-hypotheses`, `make web`. In `web/`: `npm run typecheck`, `npm run e2e`, `npm run perf`. Optional Python extras: `.[learn]` (torch, sentence-transformers), `.[singlecell]`, `.[mofa]`.

Adding a scorer: subclass `Scorer` from `dig/eval/baselines.py` (`name`, `tasks`, `score(split)` returning a diseases × candidates matrix), then register it in `dig/eval/registry.py`. `make bench` evaluates every registered scorer on every split with bootstrap confidence intervals and the comparison against popularity.

## Data is not in the repository

`data/` (about 16 GB: 14 GB raw downloads plus processed tables, the assembled graph and caches) and `web/public/data/` (605 MB) are gitignored. A fresh clone has code, tests, reports and predictions only.

- `make test` works on a fresh clone (about 110 tests; the path-model and MCP tests are skipped without the `learn` and `agent` extras).
- `make bench`, every `dig.v3.*` analysis, `make web`, `npm run e2e` and `npm run perf` need the data.
- A full rebuild is `make setup && make backbone && make data && make graph && make analyze && make fetch-v2 && make analyze-v2 && make fetch-v3`, then the v3 modules. It takes hours, needs outbound access to many hosts, and three sources need a manual browser download (FooDB, HMDB, the 2025 predicted-PPI set on Dryad).

Before starting work, check whether `data/processed` and `data/graph` exist. If they don't, do not start a multi-gigabyte download on your own. Either work on tasks that need no data, or ask Ekue how to get the data into the environment. Never invent or estimate a number that needs data you don't have. Write the code and the tests, and state clearly which commands still have to be run on a machine with the data.

## State of v3 (as of 2026-12-03, after the Phase 5 to 8 code pass)

Finished and reported:

| Phase | What | Outcome |
|---|---|---|
| 0 | Evaluation harness (`dig/eval`, `make bench`) | Reproduces the v2 time split within 0.0017 AUROC |
| 1 | HuRI and BioPlex added; consensus network; degree + literature null; nf-core wrapper | Conclusions depend heavily on the network; 1,085 of 7,315 hypotheses hold on ≥ 3 of 4 networks |
| 2 | Gene and drug direction, signed proximity on SIGNOR, direction labels | Labels do not predict held-out outcomes; kept as exploratory |
| 3 | ENCODE-rE2G, scDRS-style cell types, PINNACLE features | rE2G does not beat L2G; cell-type lens roughly matches the expression-only one |
| 4 | `PROTEIN_BIOMARKER_OF` edges, metabolomics evaluation, LINCS and Tahoe signature reversal, MOFA+ | Biomarker edges shipped; nothing beats popularity as a predictor |
| 5a | PubMedBERT text embeddings in the Map, GenePT-style text scorers | Map neighbours improve over TF-IDF |
| 5f | ClinicalTrials.gov labels (local only) | 1,735 efficacy-failure pairs as hard negatives |

Deviations from the plan worth knowing: OmniPath is still `candidate` and SIGNOR is used for signed paths instead. The 2025 predicted-PPI set is `manual` and not ingested. TxGNN predictions are `rejected` because no bulk file is published, so Phase 5c reduces to the zero-shot protocol, which the harness already follows. BioLORD was rejected because it needs UMLS and SNOMED licences.

Written and tested on synthetic data, but not yet run on the full graph (no `data/` where they were written):

- **5b** `dig/v3/pathnet.py`: an NBFNet/BioPathNet re-implementation in plain PyTorch, with path extraction. On the zero-shot split it trains zero-shot style (each training query hides the indications of the query disease's MONDO lineage). Cached models and scores are keyed on a fingerprint (`cache_tag`: graph, labels, hyper-parameters, zero-shot mode and `CACHE_TAG`); bump `CACHE_TAG` when the training code changes in a way the fingerprint cannot see.
- **5d** `dig/v3/ensemble.py`: wrapped Phase 2 to 4 signals, a Borda ensemble, a monotone logistic stacker with popularity and literature as covariates, isotonic calibration and split-conformal sets. The stacker is cross-fitted over disease groups, not strictly prospective, and on gene tasks its literature covariate is leaky (2026 paper counts). Both deviations are in the module docstring and must stay visible in the report.
- **5e** `dig/v3/hypotheses.py`: calibrated score, counter-evidence and robustness for each of the 7,315 hypotheses; `dig/web_v3.py` exports the fields through an allow-list (`ENSEMBLE_COLS`), so trial-derived columns cannot ship.
- **7** `dig/store.py` (partitioned parquet + DuckDB, `edges_shippable` view, release tarball), `dig/cli.py` (`dig store | query | tables | release | mcp`), `dig/mcp_server.py` (seven read-only tools, shippable edges only), `dig/v3/datacard.py` (run; `reports/v3/data_card.md`).
- **8** Hypothesis card v2, evidence ladder, question-first home, Methods benchmark table, glossary entries. `web/e2e/v3_fixtures.spec.ts` runs on in-repo fixtures without the bundle (`PW_CHROMIUM_PATH` selects an installed Chromium).
- **App layer view** `web/src/components/LayerStack.tsx` + `web/src/lib/layers.ts` (D3 modules, lazy chunk): the layer stack on the disease Overview and the gene and drug "Layer view" tabs, open layer in `?layer=`. `web/e2e/layers.spec.ts` runs on fixtures. Layer counts must come from the entity file's totals, and predictions must never be added as a layer. Views are linked through `web/src/lib/selection.ts` (pins and the pointed-at layer, always by CURIE or layer key, never by row position); a new view that draws entities should ring pinned ones. The visual refresh changed shared styles (`index.css`, `ui.tsx`, header), so the bundle-backed `npm run e2e` and `npm run perf` must be re-run and `reports/web_performance.json` regenerated.

- **App structure tab** `web/src/components/StructureView.tsx`, `MolViewer.tsx` (Mol*, lazy chunk of about 850 kB gzip, loaded only after consent), `web/src/lib/structures.ts`: AlphaFold DB (predicted) and RCSB PDB (experimental) structures on the gene page, fetched by the reader's browser at view time and never shipped. These are the app's only third-party requests: nothing may be requested before the reader clicks the notice, and no other view may call a third party without the same kind of notice and a `sources.yaml` approval. `web/e2e/structure.spec.ts` checks this with mocked, synthetic responses. The tab needs the `uniprot` field that `dig/web_entities.py` now writes, so it appears only after `make web` is re-run. It has not been tried against the live providers (the AlphaFold file URL answered 403 to a plain command-line request from the build container), so open one gene in a browser and confirm both sources load. The genome-track view was dropped (`igv_reference_tracks: skipped`).

- **App life-course view** `web/src/pages/LifeCourse.tsx` + `web/src/lib/lifecourse.ts` (route `#/lifecourse?c=&code=`, linked from Tools): age layers as columns, comorbidity communities as rows, code moves between communities and one code's path. Data: `v3/lifecourse.json.gz`, written by `lifecourse()` in `dig/web_v3.py` from `reports/v3/trajectory_communities.parquet` and `trajectories.json` (Austrian hospital data, CC BY 4.0); every headline number is copied from the report JSON. The page must keep the "not patient trajectories" caveat and the list of analyses not run. `web/e2e/lifecourse.spec.ts` runs on a synthetic fixture. Not run against the real bundle and it has no perf budget yet; ICD codes are not graph entities, so they cannot be pinned (only an exact-match MONDO disease is marked when pinned).

- **App five-second summary** (Phase 8d) `web/src/components/DiseaseGlance.tsx` + `web/src/lib/glance.ts`: five cells at the top of the disease Overview (top genes by evidence tier, cell types, tissues, comorbidities with peak age, drug hypotheses), read from the entity file and the v2/v3 disease files already fetched by other panels. It adds no statistic. Deviation from the plan: hypotheses are ranked by proximity z, not by "signed-therapeutic" labels, because the direction labels did not predict held-out outcomes; keep that wording. Text-mined and predicted gene links are left out of the strip. `web/e2e/glance.spec.ts` runs on fixtures; no perf measurement on the real bundle yet.

- **Deployment** (Ekue chose Cloudflare Pages + R2 for `diseaseintelligencegraph.com` on 2026-12-03): `scripts/deploy_cloudflare.sh`, `make deploy`, `deploy/r2-cors.json`, `docs/deploy.md`. The app reads the data location from `VITE_DATA_BASE` (`web/src/lib/data.ts`; default `./data/`). Written without the bundle or Cloudflare access and never run; R2 was not enabled on the account. `dig/web_audit.py` (`make web-audit`, also the first step of `make deploy`) fails if the bundle holds a local-only source as an edge source, identifier, named field, file name or the FooDB flag; tested on synthetic bundles only, never on the real one. The exporter filters too (`shippable_edges` in `dig/web_entities.py`, approved by Ekue 2026-12-03): links whose only sources are local-only are not exported, mixed links keep their shippable sources, and phenotype files no longer carry LOINC codes. Neither has run on real data: re-run `make web`, read the filter's counts (`local_only_filter` in `reports/web_export.json`) and the audit output, and expect the metabolite and diagnostic-signal layers to shrink. Any new exporter that reads graph edges must go through `shippable_edges`.

A leakage audit on 2026-12-03 fixed one time leak in `pathnet.py` (the drug-task graph on a time split now uses `split.genes_all`, the training-release genes, not current ones) and keyed the model cache on a fingerprint of the graph, labels, hyper-parameters and training mode. Any new scorer that builds its own graph must take disease genes and labels from the `Split` object, never from the current graph, on a time split.

Run and reported from committed tables: **6** `dig/v3/trajectories.py` (`reports/v3/trajectories.md`). Its sex-specific networks and genetic share are skipped, and reported as skipped, without the raw data and the graph.

The committed `reports/v3/benchmark.json` predates the Phase 5 scorers; `benchmark.md` and the README table say "not run" for them. `reports/v3/hypotheses.*` and `predictions/drug_repurposing_hypotheses_v3_ensemble.parquet` do not exist yet.

A new source that may not be redistributed must be added to `RESTRICTED` in `dig/store.py` (a test fails otherwise). The store's `edges_shippable` view follows the real collapsed edge table (list column `sources`): it drops links whose only sources are local-only and strips local-only sources from mixed links, the same rule as `shippable_edges`. It is tested on a synthetic graph passed through `collapse()`, never on the real graph: after `make store`, compare `edges` with `edges_shippable` in `data/store/store.json` and read `source_counts`. It needs DuckDB 1.3 or later.

**After v3: `docs/roadmap_after_v3.md`** (items R1 to R9, from Ekue's list of 200 researchers; nothing in it is verified against the papers or licences). R1 is mostly written in `dig/eval/r1.py`: scorers `l3`, `heat`, `multiplex_rwr` (STRING, HuRI and BioPlex stacked; `stacked_layers()` re-indexes each network through `nc.use_network` and has never run on real networks), `dwpc_direct`, `dwpc_ppi` and `gene_classifier` (all registered; none is in the ensemble's component list), `novelty_strata` (each scorer's AUROC among candidates with no training label, where popularity is exactly 0.5; written to `benchmark.json` under `novelty` and reported by `novelty()` in `dig/eval/report.py`) and `connected_share`. Tested on synthetic graphs; not run on the real graph, so the next `make bench` produces their first numbers. Still open in R1: similarity-adjusted proximity (needs proximity significance for every drug-disease pair), the outside benchmarks (licence gate), and a pair-level evaluation for the edge-prior null. All hyper-parameters are fixed constants at the top of the module; do not tune them against a split. Diffusion state distance was dropped for memory (dense N x N).

R2 has a first step in `dig/eval/r2.py`: four registered scorers built only from Open Targets 21.09 (`ot2021_animal_models`, `ot2021_literature`, `ot2021_other_evidence`, `ot2021_relatives_genetics`), so they are not leaky on the time split. The datasource identifiers (`phenodigm`, `impc`, `europepmc`, `chembl`) were written without the file: `load_2021` raises if none is found, and `benchmark.json` records what each scorer read under `evidence_2021`. Known drugs are left out because they are the indication labels. Not run on real data. Licence gate decided by Ekue on 2026-12-03: gnomAD v4.1 constraint and the current Pharos/TCRD development-level table are approved as shippable (TCRD is CC BY-SA: attribution and share-alike; it is current data, so leaky on a time split); FinnGen manifests, credible sets and endpoint definitions are approved for local analysis only (never the full summary statistics); eQTLGen and the UK Biobank genetic-correlation set are held; OpenGWAS, EpiGraphDB and GWAS Atlas are rejected, so Mendelian randomisation has no ready public table. The ingest is written: `scripts/fetch_r2.py` (`make fetch-r2`, about 165 MB) and `dig/ingest/genetics_r2.py` (`make r2-ingest`) write `gene_constraint.parquet`, `gene_tdl.parquet` and, local only, `data/processed/finngen/` (endpoints, credible sets, burden hits, endpoint-gene pairs new in R13). The readers were run once on the real files in a cloud session, but with a stand-in symbol map, so the first real counts come from `make r2-ingest` on the data machine (`data/processed/genetics_r2.json`). Known limits: the TCRD file's `ensembl_id` holds protein ids, so genes come from the UniProt accession and then the symbol; a credible set's gene is the lead variant's consequence gene, not a causal call; FinnGen endpoints are mapped to MONDO by `dig/ingest/finngen_map.py` (second step of `make r2-ingest`; output `data/processed/finngen/endpoint_mondo.parquet`, local only; counts in `data/processed/finngen_map.json`): endpoint ICD-10 patterns from the definition spreadsheets, joined to MONDO's ICD-10 cross-references, each row marked `exact` or `narrower` and `who` or `cm_subcode`. Exclusion columns and CONDITIONS are flagged, not applied. `strict()` is the subset fit for labels (one endpoint, one class, exact, every code mapped, no exclusions or conditions, definition unchanged between the freezes); only use that subset as benchmark labels and report its size. It was run once in a cloud session against the raw MONDO file, not the backbone table, so the build machine's counts may differ. Most endpoints do not map because MONDO carries few ICD-10 cross-references. The FinnGen prospective split is written in `dig/eval/finngen_split.py` (`time_split_finngen`): seeds from Open Targets 21.09; positives are genes with a good credible set in R13 and none in R6, on strictly mapped endpoints whose ICD-10 definition is unchanged since R6 (`strict(mapping, since="R6")`); R6 and 2021 genes are not ranked. Ekue chose an older baseline on 2026-12-04 because R12 to R13 was too small; R6 (early 2022) is the oldest usable one, since R5's small files carry no lead variant or gene, so the label window starts a few months after the 21.09 training date. `make fetch-r2` and `make r2-ingest` now cover R6, R12 and R13 (R6 has other manifest column names, another folder layout and no burden list; pair files are `new_pairs_<old>_R13.parquet`). It is an optional split (`OPTIONAL_SPLITS`: skipped and reported as skipped when the FinnGen tables are missing) and a local-only one (`LOCAL_ONLY_SPLITS`: per-disease rows go to `data/processed/finngen/benchmark_per_disease.parquet`, never to `reports/`; only aggregates reach `benchmark.json`). It has not run through `make bench`. A provisional count in a cloud session (stand-in gene map, raw MONDO file, no 2021 exclusion or training-gene minimum) gave 33 diseases with at least 3 new genes against 14 with R12 as baseline, so expect a few dozen diseases at most and wide intervals; say so wherever its results are quoted. Not done: the non-strict mapping, burden hits as labels, pooled pair-level evaluation. Nothing is in the graph, the store or the web bundle yet, and no new predicate has been added.

R3 (direction and mechanism) has its no-new-data step in `dig/v3/signed_r3.py` (`make r3-signed`, report `reports/v3/signed_r3.md` generated by `signed_r3_md` in `dig/v3/index.py`). It re-runs the Phase 2 direction test unchanged on every signed graph (SIGNOR, any `data/processed/networks/<name>_signed.parquet` an ingest writes, and their merge with sign conflicts dropped) under two counting rules (`shortest` = Phase 2, `walks` = every directed walk up to `MAX_LEN`), and reports coverage for each. The pass rule is fixed in the module docstring (both held-out odds-ratio intervals above 1: new late-phase indications and contraindications); do not change it or the parameters after seeing results, and keep the count of settings tried in the report. Until another signed source is approved it cannot test the "larger graph" idea, and the report says so. Tested on a toy graph; never run on real data. R3 licence gate decided by Ekue on 2026-12-04: DepMap 24Q4 (per-gene summaries) and SynLethDB 3.0 curated pairs are approved as shippable with attribution; OmniPath and CollecTRI are approved for local analysis only, and nothing from them ships until the per-edge licence filter's counts have been shown to Ekue; the Repurposing Hub file is local-only (non-commercial); ClinPGx and GRAND are held; INDRA, Pathway Commons and SignaLink are rejected. OmniPath's own `license=commercial` filter was found not to work on 2026-12-04, so any OmniPath or CollecTRI use needs a local per-edge licence filter built from its `/resources` records, and nothing from them ships until that filter's output has been read. The filter is written: `scripts/fetch_r3.py` (`make fetch-r3`) and `dig/ingest/omnipath.py` (`make r3-ingest`) write `omnipath_signed.parquet` and `collectri_signed.parquet` under `data/processed/networks/` with a `tier` per edge (`free`, `alike`, `restricted`, `unknown`; the most restrictive of the edge's resources), which `make r3-signed` then picks up as extra graphs; counts go to `data/processed/omnipath_filter.json`. Complexes are dropped, as for SIGNOR, which removes most rows. A check on the real files at protein level (no gene map in the cloud session): 20,003 signed protein-protein edges in OmniPath, of which 6,816 have only commercial-use resources; every CollecTRI edge is `restricted` under that rule because the `CollecTRI` resource itself is recorded as composite. Ekue decided on 2026-12-04: OmniPath and CollecTRI stay local-only (nothing ships, whatever the tier) and complexes stay dropped; revisit only if the direction re-test shows the larger graph is worth it. The DepMap, SynLethDB and Repurposing Hub ingests are not written yet (the fetch script already downloads them).

Next steps, in order:

1. On the machine with the data: `make bench`, `make v3-hypotheses`, `make v3-trajectories`, `make store`, `make kgx-validate`, `make web`, then `npm run e2e` and `npm run perf` in `web/`, then `python -m dig.v3.index`. State plainly in the README whether the path model or the ensemble beats popularity on each split (the table is generated).
2. Phase 6 app view "Life-course": built (see above); needs `make web`, then a perf budget in `web/scripts/perf.mjs`.
3. Phase 7b: DuckDB-WASM query page over a published parquet subset. This adds an npm dependency, a new route and bundle size, so ask Ekue first.
4. Phase 8d summary: built (see above). Perf budgets for the new views (`web/scripts/perf.mjs`) still to add, on the data machine.
5. Close out: update the findings table, then a pull request to `main`.

## How Ekue likes the work done

- Use a task list. After each phase report three things: what changed, the new headline numbers, and what did not work.
- Write reports and README text in plain, direct language. Every finding comes with its method and its caveats.
- Resource budget: the build machine is an 8 GB laptop. Prefer CPU-friendly methods and streaming, and say so when a choice was made for that reason.
- Don't vendor GPL code (ROBUST, for example). Call it as an external tool and ingest only its outputs.
- Don't commit generated bundles, raw data, model weights or anything from a local-only source.
