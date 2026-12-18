# DIG v4: implementation plan

Written 2026-12-18, at the start of the work, after the audit below. The living checklist is `docs/v4_progress.md`;
the end-of-pass summary is `docs/v4_implementation_report.md`.

## What the request asks for

Add a biomedical embedding layer to DIG, built around Google's EmbeddingGemma for Biomedicine, and use it for semantic
search, disease similarity in several layers, a semantic-against-network view, multi-omics and single-cell views,
literature retrieval, an evidence-first assistant and an evaluation that compares the new model with simple
baselines. Keep the static site working. Fabricate nothing.

## Audit (Phase 0)

| Question | Finding |
|---|---|
| Base branch | `origin/main` had moved ahead with R4, R8 and R9.3 from another session. v4 branches from it as `feature/v4-multimodal-biomedical-intelligence`. |
| Baseline | `make lint` clean, `make test` 200 passed and 4 skipped before any v4 file. |
| README figures | 22,890 diseases confirmed by rebuilding the backbone from the MONDO file in this environment (MONDO 2026-11-03). The node and edge totals (about 232,000 and 7.2 million) could not be re-counted: the assembled graph is not in this environment. |
| Model | `google/embeddinggemma-biomed`, released 2026-12-17. Card, terms and notebooks read on 2026-12-18; facts are in `docs/embeddinggemma_integration.md`. |
| Access | The weights are gated. No Hugging Face token exists here, so the model was **not** downloaded and has **never been run** in this work. |
| Data here | MONDO file and backbone tables, the NCBI gene table, the committed report tables. No assembled graph, no web bundle. |
| Existing pieces to reuse | `dig/v3/text.py` (PubMedBERT and SapBERT, already approved in `sources.yaml`), `dig/v2/map.py` (TF-IDF block and the neighbour check), `dig/eval` (bootstrap conventions), the committed v1 disease projections. |

## Decisions that follow from the audit

1. **The model is an optional provider behind an interface.** Everything is built and tested against the interface
   with a TF-IDF baseline, two approved biomedical encoders and a hashing test fixture. The EmbeddingGemma provider is
   written from the model card and reports that it cannot run.
2. **Real results come from what can run here**: PubMedBERT, SapBERT and TF-IDF on real MONDO diseases. Every
   EmbeddingGemma row is "Pending model access". No number is invented for it.
3. **Licence gate.** `embeddinggemma_biomed` is in `sources.yaml` as `candidate`. `dig embeddings download` refuses
   until it is approved. Whether embeddings made with it may be published is a separate, open decision;
   the web export refuses them until then.
4. **Similarity layers that exist today** come from MONDO and from the v1 projections already committed in
   `reports/netsci/`. Layers that need the graph are reported as pending.
5. **Static first.** The site reads precomputed files. Free-text semantic search needs a process that holds a model,
   so it lives behind an optional local backend; the static page says what it cannot do.

## Phases

| Phase | Content | Planned outcome in this pass |
|---|---|---|
| 0 | Audit, branch, baseline tests, model documentation | Done |
| 1 | Provider interface, registry, templates, collection store, incremental builds | Built and tested |
| 2 | Vector indexes (exact, optional FAISS), hybrid search with reasons | Built and tested |
| 3 | Similarity layers, masked weighted fusion with coverage, rank fusion, SNF | Built and tested; real layers from MONDO and committed projections |
| 4 | Semantic against network (quadrants) | Built; run on real layers |
| 5 | Benchmark against baselines, leakage audit, resource measurements | Built; run for the models that can run |
| 6 | Static export and app section | Built on fixtures; real bundle written locally |
| 7 | CLI and optional API | Built and tested |
| 8 | Single-cell serialiser | Built, checked against the model card example; no atlas run |
| 9 | Images, literature corpus, generated answers, hosted backend, Qdrant/pgvector, learned fusion | **Not built**; each has a stated reason in `docs/v4_progress.md` |

## What will not be done without Ekue

- Accepting the model's terms, downloading it, or publishing anything made with it.
- Any new data source (image sets, cell atlases, publication corpora): each needs a `sources.yaml` entry first.
- A hosted backend or any paid service.
- New graph predicates, or anything predicted entering the curated graph.
- Merging to `main` or deploying.
