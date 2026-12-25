# DIG v4 progress

Status words: **done** (built, tested, and run on real data where that applies), **built, fixtures only** (code and
tests exist; never run on real data), **partly**, **pending model access**, **pending data**, **not built**.
Numbers are in `reports/v4/`; this page holds none.

Last updated: 2026-12-18. On `main` (merged from `feature/v4-multimodal-biomedical-intelligence` on 2026-12-18). Deployed 2026-12-18: the v4 data files are in the R2 bucket and the app was published with `.github/workflows/deploy-app.yml`.

## Foundation

| Item | Status | Notes |
|---|---|---|
| Audit, branch, baseline tests | done | `docs/v4_implementation_plan.md` |
| Model documentation read (card, terms, notebooks) | done | `docs/embeddinggemma_integration.md` |
| Licence gate entry `embeddinggemma_biomed` | done, **waiting for Ekue** | `sources.yaml`, status `candidate` |
| Provider interface and registry | done | `dig/embeddings/base.py`, `registry.py` |
| EmbeddingGemma provider | **pending model access** | written from the card, never run |
| PubMedBERT, SapBERT, TF-IDF providers | done | run on real MONDO diseases |
| Hashing fixture provider | done | tests only; never exported or reported |
| Templates with circularity flags | done | diseases, genes, drugs, phenotypes, pathways and generic types |
| Collection store, incremental and resumable builds | done | `data/embeddings/` (gitignored) |
| Embedding validation command | done | `dig embeddings validate` |

## Search and retrieval

| Item | Status | Notes |
|---|---|---|
| Exact vector index | done | memory-mapped, filters, space check |
| FAISS HNSW index | done | optional extra; staleness check |
| Qdrant, pgvector | not built | no need at 23,000 vectors; would add a service to run |
| Lexical index (identifier, exact, BM25) | done | |
| Hybrid search with a reason per result | done | reciprocal rank fusion; exact matches pinned |
| Free-text semantic search | partly | works from the CLI and the local API with a cached model; quality not evaluated (no query set) |
| Graph-aware reranking | built, fixtures only | needs graph edges |
| Literature index | partly | `dig literature index` embeds a local file the user supplies; no corpus is approved, nothing is exported |
| Evidence retrieval command | done | `dig research retrieve`: ranked items, no generated answer |
| Answer-writing assistant (GraphRAG) | not built | would call a language model; needs a decision on provider, cost and privacy |

## Similarity

| Item | Status | Notes |
|---|---|---|
| Layers kept separate, percentile normalisation, availability mask | done | `dig/multiplex/layers.py` |
| Masked weighted fusion with coverage | done | Python and browser; known-answer tests in both |
| Rank fusion | done | |
| Similarity Network Fusion | built, fixtures only | dense; for subsets |
| Learned fusion | not built | would need labels that are not circular; none available |
| Text layers on real data | done | PubMedBERT, SapBERT, TF-IDF |
| Ontology layer | done | MONDO ancestry |
| Genes, GWAS, phenotypes, drugs, pathways layers | done | from the committed v1 projections; availability is approximate (see `reports/v4/similarity.md`) |
| Comorbidity, PPI-module, expression, metabolite layers | pending data | need the graph or a MONDO mapping of hospital codes |
| Concordance quadrants | done | fixed thresholds |

## Evaluation

| Item | Status | Notes |
|---|---|---|
| Metrics, paired bootstrap | done | `dig/eval/embedding_benchmarks.py` |
| Disease benchmark on real data | done | PubMedBERT, SapBERT and two TF-IDF baselines |
| EmbeddingGemma against baselines | **pending model access** | |
| Matryoshka dimensions, query prompts | pending model access | |
| Template ablation | partly | compared on diseases with a definition |
| Reproduction of the v2 Map check | partly | same metric and disease list, different text block |
| Gene, drug, phenotype, pathway retrieval | pending data | needs the graph |
| Prospective (time-split) evaluation | pending data | and would be contaminated for a model with no cutoff |
| Free-text, paraphrase and negation tests | run on real data, query set unreviewed | `reports/v4/retrieval_eval.md` (`make v4-retrieval`): 92 queries drafted by an AI assistant and not yet reviewed by a domain expert; negation is not handled by any system |
| Leakage audit | done for what was run | `reports/v4/leakage_audit.md` |
| Resource measurements | done for what was run | CPU only |

## Multimodal

| Item | Status | Notes |
|---|---|---|
| Single-cell profile serialiser | built, fixtures only | matches the model card's worked example |
| Single-cell atlas embeddings and view | pending model access, pending data | no atlas subset approved |
| Image embeddings | pending model access, pending data | provider code written, never run; no image set approved |
| Image upload in the app | not built, on purpose | no patient image upload by default |
| Multi-omics explorer page | not built | the similarity laboratory shows the omics-derived layers that exist |

## App

| Item | Status | Notes |
|---|---|---|
| "Intelligence" navigation entry and hub | done | |
| Disease atlas | done | tried on the real bundle locally |
| Similarity laboratory | done | |
| Semantic vs network | done | |
| Semantic search page | done in static mode | backend mode written, not tested in a browser |
| Model evaluation dashboard | done | |
| Data and model registry | done | |
| Research workspace | done | browser storage only |
| Single-cell atlas, literature explorer, hypothesis explorer, research assistant pages | not built | no data or model behind them; no placeholder pages were added |
| Fixture tests (Playwright) | done | `web/e2e/v4_fixtures.spec.ts` |
| Real-bundle tests and perf budget | pending | entries added to `web/scripts/perf.mjs`, not measured |

## Interfaces and operations

| Item | Status | Notes |
|---|---|---|
| CLI (`dig embeddings`, `vectorstore`, `semantic`, `similarity`, `multimodal`, `literature`, `research`, `benchmark v4`, `export web`) | done | |
| Optional API (`/api/v4/*`) | done | read-only, tested with a test client; no authentication |
| Static export with shipping rules | done | `dig/web_v4.py` |
| Config and env templates | done | `configs/`, `.env.example` |
| Docs | done | plan, architecture, model integration, data model, validation, privacy, deployment section |
| Deployment | not done | nothing published; no paid service started |

## Open decisions for Ekue

1. Accept the Health AI Developer Foundations terms and approve `embeddinggemma_biomed` (download and local use)?
2. May embeddings, neighbour lists or map coordinates made with that model be published?
3. Approve a public image set and a single-cell atlas subset for the multimodal validation?
4. Approve a publication corpus for the literature index (and which licence terms)?
5. Should an answer-writing assistant exist at all, and with which model and where?
6. Publish the v4 files with the next deploy? (The merge into `main` was done on 2026-12-18.)
