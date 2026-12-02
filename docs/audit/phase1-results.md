# Phase 1 results (v2 information architecture)

Measured 2026-12-01 against the production build served with gzip (`web/scripts/serve.mjs`), as GitHub Pages would.

## Lighthouse 12 (mobile emulation, simulated slow 4G)

| Page | v1 perf | v2 perf | A11y | LCP | TBT | CLS |
|---|---|---|---|---|---|---|
| Home (v1: multi-omics hub) | 78 | **99** | 100 | 1.9 s | 0 ms | 0 |
| Disease page (v1: explorer) | 78 | **98** | 96 | 2.3 s | 0 ms | 0 |
| Disease · Genes & module tab | — | **91** | 97 | 2.6 s | 260 ms | 0 |
| Gene page | — | **97** | 100 | 2.1 s | 100 ms | 0 |
| Hypotheses (v1: repurposing) | 99 | **87** | 100 | 3.8 s | 150 ms | 0 |

Hypotheses is slower than v1's repurposing view because it now ships all 7,315 hypotheses, 17,200 link predictions
and 2,000 DIAMOnD candidates (v1 shipped the top 400 repurposing pairs only).

## Tests

* Playwright (`npm run e2e`): 36 passed. That covers the search examples (T2D, OMIM:125853, Alzheimer, APOE, the typo
  "alzhiemer"), the command palette, both story cards end-to-end, every page type, v1 link redirects, the
  unknown-entity empty state, axe-core (WCAG 2.1 AA, no serious or critical violations) on 11 pages, and
  content width at 390px on 4 pages.
* pytest: 47 passed (45 v1 tests plus 2 known-answer tests for the nearest-gene rules).

## Data bundle

111,821 files, 211 MB on disk: one gzip-compressed JSON file per disease, gene, drug, phenotype and pathway, plus
shared files. The Alzheimer disease page loads 17 KB (gzip) of entity data, where v1 loaded a 3.2 MB index on every view.
Raw numbers: `reports/web_export.json`, `reports/web_performance.json`; screenshots: `docs/screenshots/v2/`.
