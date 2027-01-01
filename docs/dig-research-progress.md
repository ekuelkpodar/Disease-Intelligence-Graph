# DIG research workflow: implementation ledger

Milestones M0 to M8 of the comparison-first specification (2026-12-23). One entry per milestone: what changed, test
evidence, data requirements, next executable step. Status words are used strictly and never promoted without evidence:

- **implemented**: the code exists and type-checks or lints.
- **fixture-tested**: it passes tests on synthetic data (`web/e2e/fixtures`, toy graphs). This says nothing about real data.
- **tested on real data**: it ran on real inputs in the place named, and the output was read.
- **externally validated**: checked against an outside source or by people outside the project. Nothing here has this status.
- **blocked**: cannot be done in this environment; the reason and the command to run elsewhere are given.
- **deployed**: live on diseaseintelligencegraph.com. Nothing from this ledger is deployed; nothing was pushed.

All work is local commits on `feature/v4-multimodal-biomedical-intelligence`, starting from `7c84e04`.

## M0. Baseline (inspection only)

Found before any change:

- A layer loaded from disk (`dig/v4/similarity.load`) lost its exact-recomputation callback, so the service and the
  exporter approximated every pair outside both top-20 lists as 0. The browser did the same.
- Projection layers (genes, GWAS, drugs, phenotypes, pathways) mark a disease as "has data" only if it appears in the v1
  table. A disease outside the table may have no input or nothing above the threshold; the table cannot tell.
- `dig/netsci/diseasome.py` keeps every gene and drug pair with a shared count of 1 or more, so a pair of two listed
  diseases outside those tables shares nothing: a true zero. The other three tables keep IDF-cosine >= 0.3, so a pair
  outside them is below 0.3, value not kept.
- No file carried the disease ordering it was built on; a layer from another build would have been read row by row.
- The app printed "likely therapeutic" and "likely harmful" for direction labels that `reports/v3/signed_proximity.md`
  says did not predict held-out outcomes.
- Baseline checks at `7c84e04`: `make test` 263 passed, 1 skipped (before this work); fixture browser specs passed.

## M1. One complete, trustworthy disease comparison

Status: **implemented**, **fixture-tested**, and **tested on real data** for the MONDO text, ontology and v1 projection
layers in this cloud container (no assembled graph here). Not deployed.

What changed

- Pair data contract (`dig/multiplex/layers.py`): source coverage per disease (`present | absent | unknown`), pair
  measurement (`exact | below_cutoff | not_computed | absent_input | unknown | unmapped | incompatible_version`) and
  evidence class (`text | ontology | biological`) are separate. `Layer.measure` returns raw value, percentile, whether
  the pair was retained, a bound and a reason. Layers keep their full pair table (`table`), what a pair outside it means
  (`outside_table`: `zero | below_cutoff | unknown`) and the source cut-off.
- Method `dig-comparison/2` (`dig/multiplex/comparison.py`, `web/src/lib/comparison.ts`): a layer enters the weighted
  mean only when its measurement carries a score; coverage = included weight / requested positive weight; no score when
  nothing is eligible; weights must be finite and >= 0. `dig-fusion/1` (the first rule) is unchanged and still
  available: `mode=legacy` in the app, `sensitivity` in every export, the old keys of `service.compare`.
- Decision recorded: "unresolved truncated values" are pairs with measurement `not_computed` (in neither top-k list,
  nothing to recompute with) and they are excluded. `below_cutoff` is included with score 0, because the source
  computed the pair and it ranks below every retained pair; its raw value stays null and the cut-off is shown as a
  bound. This is my reading of the specification; change `ELIGIBLE` in both files if it should be excluded too.
- Statements (`statements()` in both languages): "No biological comparison available for these layers." when no
  biological layer is included; a text-against-biology disagreement is stated only when every requested biological
  layer was measured. The concordance step gives a pair with an unknown value the quadrant "U" and leaves it out of
  the counts A to D and the rank correlation (`dig/multiplex/concordance.py`, the Concordance page).
- Artifacts (`dig/web_v4.py`): every v4 file that indexes diseases by row carries `ids_digest` (SHA-256 of the ids,
  `dig/digest.py`); layers are `dig-layer/2`; `v4/pairs/<key>.json.gz` (`dig-pairs/1`) holds the sparse full pair table
  or, for the ontology layer, the ancestor sets, and is fetched only when a pair or ranking is opened. No dense matrix.
  A file with another digest is refused (`incompatible_version`); a file without one (the build now live) loads with a
  notice and reports pairs outside the lists as not computed.
- App: `web/src/components/WhyRelated.tsx` ("Why are these diseases related?") on the Compare page for two diseases and
  in the Similarity laboratory: first screen with score, coverage as included against requested weight, contributing
  layers, strongest evidence, biggest limitation and a link to sources; layer table; exclusions with reasons; method
  switch; weights and layer switches with reset; JSON and CSV export; copy link; state in the URL (`w`, `off`, `sem`,
  `mode`, `why`); loading, failed, stale, legacy and unmapped states. The neighbour ranking uses the same method.
- Direction wording (`web/src/lib/direction.ts`): the codes `likely_therapeutic | likely_harmful | direction_unknown`
  stay in data and URLs; the app prints "risk-lowering direction (model)", "risk-raising direction (model)" and
  "direction unresolved", with the sentence that the labels did not predict held-out outcomes. Sign convention checked
  in `dig/v3/signed.py`: consistency = mean of propagated sign x (-1) x genetic risk direction.

Test evidence (all run in this container on 2026-12-23)

- `tests/test_comparison_v4.py`: 27 tests, including the required case (weights 2, 1, 1 with 0.8, a measured zero and a
  missing layer give 1.6/3 and 75% coverage), no eligible layer gives None, invalid weights, symmetry, exact value beyond
  top-k, truncated projection, unknown coverage, ordering mismatch, legacy files. Shared cases:
  `tests/fixtures/comparison_cases.json`, also run by `web/e2e/comparison_unit.spec.ts` (17 tests) against the browser code.
- `web/e2e/comparison.spec.ts`: 8 browser tests on fixtures (pick two diseases, read the first screen, change a weight,
  inspect exclusions, reload, export and read the saved file, keyboard only, 390 px, stale and legacy files, no
  disagreement or efficacy wording from missing data).
- `web/e2e/v4_fixtures.spec.ts`: 22 pass. Three older tests were pinned to `mode=legacy&off=ontology`: they now show
  that the first method still gives the numbers it gave before (the fixture gained an ontology layer).
- Real data: `python -m dig.v4.similarity` (59 s), `python -m dig.web_v4`, `python -m dig.web_audit web/public/data`
  (clean, 22 files), and the asthma and Alzheimer disease pair opened in a headless browser against the local bundle
  (ready in about 1.3 s, no error). Pair files total 1.2 MB gzip. `reports/v4/similarity.*` were regenerated: the
  quadrant counts moved because pairs outside the lists are now read from the tables instead of scored 0, and no pair
  is unresolved.

Known limits

- Text layers cannot be recomputed in the browser (vectors do not ship), so a pair outside both lists is "not
  computed" there; the Python service recomputes it from the embedding collection.
- Shipped raw values are rounded to 4 decimals, so a browser percentile can differ from Python's by one tied entry.
- For the five projection layers, coverage of a disease outside the table stays "unknown" until the exporter can read
  the graph's node sets (needs `data/graph`).
- Not checked on a real phone; Chromium emulation only.

Data requirements: `data/processed/diseases.parquet`, the embedding collections and `reports/netsci/projection_*.parquet`
(all present here). The assembled graph is needed only for true availability masks.

Next executable step: on the data machine `make v4-similarity && make v4-web && make web-audit`, read
`reports/v4/web_export.json`, then publish with `scripts/deploy_cloudflare.sh data` and the app workflow (needs Ekue's go).

## M2. Benchmark integrity

Status: **implemented, fixture-tested. Not tested on real data** (no assembled graph in the cloud session, so no
benchmark has run). The leakage audit's static part ran on the real scorer registry.

What changed

- `dig/eval/metrics.py`, `bench.py`, `report.py`: `hits_at_k` is labelled Recall@K and sklearn's score "average
  precision"; historical field names are kept. Added Precision and Recall at 5, 10 and 25, NDCG, MRR, candidate counts,
  eligible disease counts and exclusions. The legacy stable-sort ranking stays available beside the tie-aware one.
- `dig/eval/stats.py`: paired permutation tests; paired differences with intervals against popularity and against the
  strongest simple baseline on identical candidate pools; macro mean, median and paired mean reported separately;
  strata by attention, coverage and disease family; shortlist uncertainty; a related-disease sensitivity analysis;
  unobserved labels kept apart from known negatives; trial failures as a separate sensitivity analysis.
- `dig/eval/leakage.py` (`python -m dig.eval.leakage`): audit of graph time leaks, ontology relatives, duplicate studies,
  literature counts, embedding training cut-offs and tuning on test labels.
- `report.py --compare OLD NEW` compares two benchmark files; `DIG_BENCH_OUT` writes a run to an isolated folder.

Test evidence: `tests/test_ranking_metrics.py`, `tests/test_eval_stats.py` (14), `tests/test_leakage_audit.py` (11), all
on synthetic data with hand-worked answers. Real registry audit: 46 scorers; both ensembles are contaminated on every
time split (text scorers among their components); `pathnet` is not cleared; no disease-family or forward evaluation
exists yet.

Data requirements: `data/processed`, `data/graph`, the `learn` extra for the path model.

Next executable step (data machine): `docs/runbook_bench.md`, starting with
`DIG_BENCH_OUT=reports/v3/bench_new make bench && python -m dig.eval.report --compare reports/v3/benchmark.json reports/v3/bench_new/benchmark.json`.
No improvement is claimed for any scorer.

## M3. Evidence provenance and counter-evidence

Status: **implemented, fixture-tested.** The hypothesis dossier export is **tested on real data** (committed
tables). Claim-level evidence records are **blocked** on the assembled graph.

What changed

- `dig/provenance.py`: `Claim` and `Evidence` records with stable ids (`dig-claim/1`), unknown kept as "unknown",
  independence groups (two aggregators citing one study count once), conflicts shown in context, retractions,
  ambiguous mappings and missing URLs. `reconcile_sets` and `ratio_across_sets` refuse to compare denominators of two
  hypothesis sets without matching ids.
- `dig/web_dossier.py` (`make web-dossier`): `v3/hypotheses_dossier.json.gz` and, when a graph exists,
  `v3/evidence.json.gz`. It refuses a dossier that is not shippable; the trial note is the same sentence on every
  hypothesis, so no trial detail leaves the machine.
- App: `EvidenceDrawer`, `HypothesisDossier`, the `#/evidence` page, a dossier button on every hypothesis card.
  "2 of 2 assessed, 2 unavailable" is shown apart from "2 of 4"; a failed trial is described as context, not as proof
  that a drug does not work; unavailable counter-evidence reads "not assessed".

Test evidence: `tests/test_provenance.py` (52), `tests/test_web_dossier.py` (5, including a planted trial column and a
negative audit test), `web/e2e/dossier.spec.ts` (19). Real run: 10,320 hypotheses; the two hypothesis sets hold 7,315
and 9,445, with 6,440 in both. Web audit on the result: clean.

Next executable step (data machine): `make graph && make web-dossier && make web-audit`, then open `#/evidence`.

## M4. Research gaps, layer sensitivity, retrieval

Status: **implemented, fixture-tested, tested on real data** for the v4 layers present here (text, ontology and five
projection layers). The projection layers' coverage masks are approximate until the graph is available.

What changed

- `dig/v4/gaps.py`, `dig/v4/overlap.py` (`make v4-gaps`, `make v4-overlap`): coverage against publication attention by
  disease family; layer co-coverage and neighbour overlap on matched populations only; leave-one-layer-out with rank
  movement; threshold sensitivity; layers that share an input are marked. Constants are fixed at the top of each
  module. A missing layer is never filled in, and the page says that few papers is not proof of novelty.
- `dig/v4/retrieval_eval.py` (`make v4-retrieval`): 92 evaluation queries kept apart from a 9-query tuning list; exact
  search is retained as a system. **The query set was drafted by an AI assistant and has not been reviewed by a domain
  expert**; the report says so.
- App: research gaps on `#/attention` (every chart has a table), `#/intelligence/sensitivity`.

Test evidence: `tests/test_gaps_v4.py` (5), `tests/test_overlap_v4.py` (5), `tests/test_retrieval_eval.py` (18),
`web/e2e/gaps.spec.ts` (21). Real runs: `reports/v4/gaps.md`, `overlap.md`, `retrieval_eval.md` (8 of 9 systems;
EmbeddingGemma is "Pending model access"). Both pages were opened against the real local files: no error, no outside
request.

Not available: source diversity and age of evidence (need the graph).

Next executable step: Ekue or a domain expert reviews `tests/fixtures/retrieval_queries.json`; on the data machine
`make v4-similarity && make v4-gaps && make v4-overlap && make v4-web`.

## M5. Releases and prospective registry

Status: **implemented, fixture-tested.** The validator ran on the local partial bundle. **No release manifest
exists for a full bundle**, and nothing has been registered prospectively.

What changed

- `dig/release.py` (`make release-manifest`, `make release-validate`): manifest `dig-release/1` with file hashes,
  validation before anything is emitted, stale-cache detection through `ids_digest`, comparison of two releases. A
  folder without `meta.json` is "not a complete bundle" unless `--partial` is given; an empty folder exits with an error.
- `dig/prediction_registry.py` (`make registry-verify`): append-only, hash-chained registry. A reconstruction of past
  predictions is recorded as retrospective and can never be labelled prospective.
- The rollback procedure is in the module docstring of `dig/release.py` (`rollback_note()`): it works only if an
  earlier bundle was kept, and nothing here keeps one automatically.

Test evidence: `tests/test_release.py` and `tests/test_prediction_registry.py` (43 together). Local bundle: NOT VALID without
`--partial`, VALID FOR THE FILES PRESENT with it.

Next executable step (data machine): `make web && make web-audit && make release-manifest && make release-validate`.

## M6. Portable workspace

Status: **implemented, fixture-tested.** Browser storage only; no real-data dependency.

What changed: `web/src/lib/workspace.ts` (schema `dig-workspace/2`, migration from the first schema, projects,
annotated comparisons, `dig-workspace-export/1`). Private notes are left out of an export unless the reader ticks a
box. An import is validated, sanitised and size-bounded; an incompatible file is refused and never overwrites saved
work. Saved comparisons are marked when the data release has changed. Exports carry only identifiers and scores from
shippable layers.

Test evidence: `web/e2e/workspace.spec.ts` (10: export then import in a clean browser, old-schema migration, version
drift, deletion), `web/e2e/workspace_unit.spec.ts` (10).

Compatibility: a workspace saved by the current live site is migrated on first open; the old key is kept as a backup.
Rollback: the previous app reads its own key, which the migration does not delete.

## M7. Answer view and read-only jobs

Status: **implemented, fixture-tested.** The command-line answer ran on the real v4 layers. Store-backed answers are
**blocked** on the assembled graph. Optional generation has **never run** (no provider configured, off by default).

What changed

- `dig/assist/` (`python -m dig.cli answer "question"`): fixed rules read the question, resolve names, list evidence
  for and against with limits, or abstain with a reason (patient, dosing, treatment advice, diagnosis, no entity,
  insufficient evidence). Retrieved text is cleaned and treated as data. `citations.py` withholds any statement whose
  reference cannot be verified. `generation.py` is behind `DIG_GENERATION=1` and a server-side key; nothing calls it by
  default.
- `dig/jobs/` (`python -m dig.cli jobs list|run|queue`): read-only jobs with an audit record and a review queue. No job
  can write to the curated graph, send a message or publish.
- App: `#/intelligence/answer`, the same rules in the browser. The TypeScript and Python records are compared field
  for field on 26 shared questions (`tests/fixtures/answer_cases.json`, generated from the Python).

Test evidence: `tests/test_assist.py` (36: instructions hidden in documents, invented references, withdrawn
publications, insufficient evidence), `tests/test_jobs.py` (19), `web/e2e/answer_unit.spec.ts` (57),
`web/e2e/answer.spec.ts` (9). Opened against the real local files: a comparison, a neighbour list, an ambiguous name
and a declined treatment question all behaved as designed.

Known differences between browser and Python: the browser knows diseases only (no genes, synonyms or graph links),
orders neighbours as the Similarity page does, and a reference hash differs when the Python holds an integer where the
browser holds a float. Each is asserted in the unit spec.

Next executable step (data machine): `make store && python -m dig.cli answer "what is known about asthma?"`.

## M8. Guided entry, measurement, study protocol

Status: **implemented, fixture-tested.** One before/after measurement was taken in the cloud container on the real v4
files. **No participant has been studied.**

What changed

- `web/src/pages/intelligence/Guide.tsx`: four reasons for visiting (learn, explore, investigate, monitor) on the
  Intelligence overview, each leading to existing views; a three-step guided comparison; plain-language definitions
  with the technical statement behind a disclosure. No menu or route was added and every existing link still works.
- `web/scripts/measure_compare.mjs` and nine new entries in `web/scripts/perf.mjs` (unmeasured on the full bundle).
- `docs/researcher_study_protocol.md`: a protocol only.

Test evidence: `web/e2e/guide.spec.ts` (8: direct link, reload, keyboard, 320 and 390 px, no bundle, an older release
without the newer fields, slow responses).

Measurement (`reports/web_performance_comparison.json`; same container, same data, headless Chromium, loopback, seven
runs, median, the page's own clock): the pair comparison shows its score at 742 ms against 702 ms for the published
app; the one-disease ranking at 759 ms against 717 ms; the overview at 374 ms against 367 ms. The pair view transfers
7.05 MB of data in 25 requests against 5.84 MB in 16; the app shell is 241 kB against 197 kB; JS heap 68 MB against
63 MB; changing a weight takes 20 ms against 19 ms. So the new app is about 40 ms slower on these views and loads
1.2 MB more (the retained-pair files), inside the 1,000 ms budget in this container. No vector index is loaded.

A first measurement on 2026-12-24 showed the pair view at 1,377 ms. About 330 ms of that was real and is fixed
(2026-12-25): the explanation panel sat in a lazy Suspense boundary, and React holds back the content of a boundary
that has shown a fallback by about 300 ms; it is now imported directly, and pair files are requested alongside the
layer files. The rest was the test tool reporting late, so the script now records the page's own clock
(`in_page_ms`). Both measurements are kept in the JSON.

Next executable step: on the data machine `npm run perf` on the full bundle; a phone or a throttled network has not
been measured.

## Verification on 2026-12-24

| Check | Result |
|---|---|
| `make lint` | passed |
| `make test` | 521 passed, 1 skipped |
| `cd web && npm run typecheck && npm run build` | passed |
| 16 fixture browser specs, including `e2e/v4_fixtures.spec.ts` | 261 passed |
| `git diff --check` | clean |
| `make web-audit` on the local bundle | clean, but the bundle holds only the v4 files and one v3 file |
| Web audit and release validator on an empty folder | both exit with an error |
| Fixture tests and production | every fixture spec fails on any request outside the test server; none was made |

**The release audit is unverified**: no full bundle exists in the cloud session. Baseline failures: none; one
life-course test failed once in a parallel run and passed in every later run.

Nothing was pushed, deployed or published. No model terms were accepted and no billable resource was created.

## Follow-ups after the merge (2026-12-25)

Status: **implemented, fixture-tested.** The overlap report was re-run on the real v4 layers.

- **Evidence records on entity pages.** `web/src/components/EntityClaims.tsx`, mounted on the disease, gene and drug
  pages: the claims that name the entity, each opening the evidence drawer in place, with the open claim in the URL
  (`?claim=`). It shows nothing when the build has no evidence file, which is every real build so far, and asks for
  that file once per visit. Tests: three more in `web/e2e/dossier.spec.ts` (22 in the file). Not known: the size of
  the evidence file on the real graph; the panel loads the whole file, so read its size after `make web-dossier`
  and split it per entity if it is large.
- **One ranking rule.** `overlap.ranked` now orders equal scores by coverage and then row, as `fused_neighbours` and
  the app do. A known-answer test covers it. Re-run on the real layers: every leave-one-layer-out number is unchanged.
- **Report index.** `reports/v4/README.md` (generated) lists `gaps.md`, `overlap.md` and `retrieval_eval.md` when they
  exist; `docs/v4_progress.md` points to the retrieval evaluation.
- Also: `#/evidence` is in the all-routes check of `web/e2e/ux_fixtures.spec.ts`; the registry type declares `gaps`
  and `overlap`.

Checks: `make lint` passed; `make test` 522 passed, 1 skipped; 16 fixture browser specs, 265 passed.

## The merged app against the live data (2026-12-27, cloud container)

Status: **tested on real data** for the app's existing views; the new views that need files the live bucket lacks are
still fixture-tested only. Nothing was deployed and the bucket was only read.

The app from `main` was served locally with every data request answered from the live bucket (the 2026-12-03 bundle
with the 2026-12-18 v4 files) through a caching proxy.

- **Bundle-backed browser specs** (`pages`, `search`, `map`, `v2`, `a11y`, `mobile`, `stories`): 64 of 64 pass. One
  test was stale (it looked for a panel heading renamed in M1) and was updated; no app defect was found.
- **Files the live bundle lacks**, each answered by a plain message in the app: `v3/evidence`, `v3/hypotheses_dossier`,
  `v3/hypotheses_ensemble`, `v3/hypotheses_novelty`, `v3/lifecourse`, `v4/gaps`, `v4/overlap`.
- **First timing of all 49 views**: `reports/web_performance_live_data.json`. One run per view, warm local cache, so
  no network time to the bucket; not comparable with `reports/web_performance.json` from the data machine. Read the
  file for the numbers. Five views could not show their marker because their file is missing.
- `web/scripts/perf.mjs` now records a missing data file as `missing_data` instead of an error, takes `PERF_OUT` and
  `PERF_NOTE`, and uses `PW_CHROMIUM_PATH`. The page has an inline icon (the host answered `/favicon.ico` with the
  app's HTML).

Not done by this: a run on the data machine, a full new bundle, a real phone, a throttled network.

## Roadmap items done without input (2026-12-31, cloud container)

Branch `feature/v4-multimodal-biomedical-intelligence`. Nothing was merged or deployed.

| Item | Status | Evidence |
|---|---|---|
| R6 fusion of the disease-disease layers | **tested on real data** (committed projections) | `reports/v3/fusion_r6.md`; 16 known-answer tests |
| R1 pair-level evaluation with an edge prior | **fixture-tested** | `tests/test_eval_pairs.py` (8); first numbers come from `make bench` |
| R8.1 SSSOM validation and exact matches | **tested on real data** for the ICD-10 file | `reports/mappings/README.md`, `sssom_py.json` |
| R8.3 CX2 read by the ndex2 client | **fixture-tested** (toy graph) | `tests/test_ndex.py`, skipped without ndex2 |
| R7 second-country check on the life-course page | **fixture-tested** | `web/e2e/lifecourse.spec.ts` (6); the real file needs `make web` |
| R5 licence research | **blocked** at the licence gate | eight `candidate` entries in `sources.yaml` |

- **R6.** The pass rule, the universe and the settings were fixed before the run and one setting was tried. Read the
  numbers in the report. The edge-prior closed form in `dig/eval/pairs.py` is unrelated to this and is noted below.
  A follow-up check, added after the first results and counted as a second analysis, compared fusion with the same
  diffusion applied to the plain average: fusion does not pass that rule, so the gain is mostly diffusion. Quote the
  two results together. What the report cannot say: whether another fusion method would do better.
- **R1.** `pair_level` compares each scorer with a degree-preserving edge prior inside bins of that prior. The prior's
  closed form is the formula printed in Zietz et al. 2024 (checked on 2026-12-31 against the Methods text from PubMed
  Central; supplement not read). The paper calls it poorly calibrated, so only its ordering is used.
- **R8.1.** sssom-py is not a project dependency; the validation script runs in a separate environment and records a
  digest per file, so a stale validation is reported as stale. `mondo_xref.sssom.tsv` is held for Ekue's decision.
- **R5.** No official licence page could be opened, so no entry may change status until one is read in a browser.

Next commands: `make bench` on the data machine (first pair-level numbers); `make web` (life-course file with the
second-country block); a browser check of the eight R5 licence pages.

An independent review of this pass's analysis code (2026-12-31) found no wrong maths. It found that the fusion
report's "which layers it follows" table mostly reflected layer density (now shown with its ceiling), that one value
in the JSON had been written outside the module (now computed by `same_fused`), and several tests that would have
passed on broken code (added). Not re-verified by that review: the fused and diffused AUROCs themselves.

### R9 item 2, pathway enrichment map (2026-12-31, second pass)

Status: **fixture-tested**. `dig/v3/enrichment_map.py` (7 known-answer tests), the export `enrichment()` in
`dig/web_v3.py` (1 test), the panel `web/src/components/EnrichmentMap.tsx` (`web/e2e/enrichment.spec.ts`, 4 tests on a
synthetic fixture). Never run on real data: it needs `data/graph`. Next commands on the data machine:
`make v3-enrichment-map`, read `reports/v3/enrichment_map.md` (above all the rank correlation between enriched
pathways and gene count), then `make web`. The R5 licence pages were tried again through a second route and are
still unreachable from the cloud session.

### R9 item 1, worked examples (2026-12-31, second pass)

Status: **fixture-tested**, and opened once against the live data (read-only, cloud container) for asthma and COPD:
no page error, and the two diseases show the two module outcomes (asthma: largest connected group 90 of 387 genes,
z 6.2, FDR 0.002; COPD: 11 of 237, z 0.6, FDR 0.325; both read from the live disease files, built 2026-12-03).
`web/src/components/Walkthrough.tsx`, `web/src/lib/walkthrough.ts`, `web/e2e/walkthrough.spec.ts` (4 tests). The
pathway step says "missing file" until `make v3-enrichment-map` and `make web` run. Not deployed; no perf measurement
(two entries added to `web/scripts/perf.mjs`, unmeasured).

### R1 item 3 and review fixes (2026-12-31, second pass)

- R1 item 3 (results by how studied a candidate is): **implemented, synthetic tests only** (5 tests in
  `tests/test_eval.py`). No benchmark has run with it.
- An independent review of the pathway map and the walk-through found four defects, all fixed with tests: the report
  sentence about gene count ignored the sign of the correlation; a tested disease with nothing enriched was shown as
  a missing file; a kept q could be displayed as equal to its threshold; the chart's export file was named after a
  pathway. The walk-through now also says that steps 2 and 3 use a different gene set from step 1.
- R1 item 1 (similarity-adjusted proximity): **implemented, synthetic tests only** (3 known-answer tests on the
  function, 1 on the report section). The scorer class has never run.
- With this build and the live data (read-only), the 64 data-backed browser specs pass.
- A second independent review, of the benchmark additions, found three defects, fixed with tests: a crash when
  every proximal pair sits at the largest distance; "ahead of popularity" declared on a single disease (now needs
  10); a run without popularity reported as "none ahead".

### Third pass (2026-12-31, to 07:00 Eastern)

- The benchmark's end-to-end synthetic run now asserts the new outputs (`studied`, `development_level`, `pair_level`)
  in both the JSON and the markdown.
- Walk-through step 2 shows the module test per network: **fixture-tested**; the export function is tested and was
  read once on the committed table (1,116 diseases have rows). Needs `make web` for the real files.
- Methods page: columns and sentences for the R1 results (new candidates, little-studied candidates, connected gene
  sets). **Fixture-tested** with synthetic values injected in the test; they stay hidden until a benchmark run carries
  the fields.
- Pathway enrichment map: `run()` now has an end-to-end known-answer test on a toy graph. Still **never run on real
  data**.
- An independent review of this pass found three wording defects in the new app text (a "too few diseases" case read
  as a negative finding, a leaky scorer labelled "above chance", an FDR printed as 0.050 beside "yes"); all fixed with
  tests.
- Checks at the end of the pass: 576 Python tests, 279 fixture browser tests, and the 64 data-backed browser tests
  against the live data (read-only).
- `reports/web_performance_live_data.json` regenerated for this branch (one run, cloud container, live data read-only):
  first timing of the walk-through view (`disease-walkthrough` in the file, under the budget). The pathway map has no
  file in the live bundle, so it has no timing. Still not a data-machine measurement.
