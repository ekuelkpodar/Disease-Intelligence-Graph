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
