# Changelog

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
- **App: linked selection, pins and per-view provenance.** `web/src/lib/selection.ts` holds two stores keyed by
  stable identifiers: pinned entities (versioned JSON in the browser, ringed wherever the same identifier is drawn,
  exportable as CSV or JSON from a tray) and the layer being pointed at (the evidence fingerprint and the layer stack
  highlight together). An open layer now shows its evidence ladder with source, version and licence, names the source
  in each tooltip, and exports its links as CSV; the stack exports as SVG or PNG. Tested on synthetic fixtures only.
- **Phase 6** `dig/v3/trajectories.py` (`make v3-trajectories`): age-layered comorbidity network, communities across
  age layers, structural reducibility of the disease-disease layers. Runs from committed tables; the sex-specific
  networks and the genetic share need the raw data and the graph.
- **Phase 7** `dig/store.py` and the `dig` command (`dig store`, `dig query "<SQL>"`, `dig tables`, `dig release`);
  read-only MCP server (`dig mcp`, `dig/mcp_server.py`); data card (`reports/v3/data_card.md`, `make data-card`);
  `make kgx-validate`.
- **Phase 8** Hypothesis card v2, evidence ladder, question-first home, benchmark table on the Methods page, new
  glossary entries; Playwright tests that run on in-repo fixtures without the data bundle.

### Fixed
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
