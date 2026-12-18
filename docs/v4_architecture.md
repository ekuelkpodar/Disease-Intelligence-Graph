# DIG v4 architecture

v4 adds an embedding layer beside the graph. It does not change the graph, the store or any v1 to v3 output.

## Pieces

```mermaid
flowchart TD
  subgraph Sources["Local tables (read only)"]
    M[MONDO backbone tables]
    G[NCBI gene table]
    P[reports/netsci projections]
    KG[(assembled graph, when present)]
  end
  subgraph Embeddings["dig/embeddings"]
    T[templates: record to text] --> S[collection store: vectors + provenance]
    R[registry: pinned models] --> PR[providers]
    PR --> S
  end
  subgraph Providers["providers"]
    EG[EmbeddingGemma for Biomedicine: gated, not run]
    PB[PubMedBERT, SapBERT]
    TF[TF-IDF baseline]
    HX[hashing fixture: tests only]
  end
  M --> T
  G --> T
  KG -. context templates .-> T
  PR --- EG & PB & TF & HX
  S --> VS[dig/vectorstore: exact index, optional FAISS]
  S --> L[dig/multiplex: similarity layers]
  M --> L
  P --> L
  VS --> HS[dig/semantic: hybrid search with reasons]
  L --> F[fusion with coverage, rank fusion, concordance quadrants]
  S --> B[dig/v4/bench: benchmark, leakage, resources]
  F --> X[dig/web_v4: static export with shipping rules]
  B --> X
  B --> RP[reports/v4/*.json then *.md]
  X --> W[web app: Intelligence section]
  HS --> CLI[dig CLI]
  HS --> API[optional read-only API]
  API -. only when VITE_API_BASE is set .-> W
```

## From a record to a neighbour list

```mermaid
sequenceDiagram
  participant Rec as records.load
  participant Tpl as template.render
  participant Prov as provider
  participant Store as collection store
  participant Lay as layer builder
  Rec->>Tpl: disease record (name, definition, synonyms)
  Tpl->>Store: text, or nothing if the record lacks the template's inputs
  Store->>Store: input_hash = text + template version + space; skip unchanged entities
  Store->>Prov: changed texts, in chunks (checkpointed)
  Prov->>Store: unit-length float32 vectors
  Store->>Lay: vectors + manifest (model revision, template, source version)
  Lay->>Lay: cosine top-k, percentile normalisation, availability mask
```

## Three ways to run it

```mermaid
flowchart LR
  subgraph A["A. Static (default)"]
    A1[make v4-similarity, v4-bench, v4-web] --> A2[v4/*.json.gz] --> A3[browser]
  end
  subgraph B["B. Static + local backend"]
    B1[uvicorn dig.api.app:app] --> B3[browser]
    B2[v4/*.json.gz] --> B3
  end
  subgraph C["C. Hosted backend"]
    C1[not built: needs a decision on cost, authentication and who may query]
  end
```

| | A. Static | B. Local backend | C. Hosted |
|---|---|---|---|
| Atlas, similarity laboratory, quadrants, evaluation, registry | yes | yes | n/a |
| Search by name and "more like this" | yes | yes | n/a |
| Free-text semantic search | **no** (no model in the browser) | yes, when a cached model is named | n/a |
| Model in the browser | never | never | n/a |
| Outside requests | none | none | n/a |

## Rules the code enforces

- **Spaces are not mixed.** A query vector carries its space; an index refuses a query from another space.
- **Missing is not zero.** Fusion divides by the weight that had data and reports coverage.
- **One semantic layer at a time.** Text layers of two models are never fused together.
- **Similarity is not evidence.** No function writes a similarity score into the graph, the store or `predictions/`.
- **Shipping.** `dig/web_v4.py` refuses a layer from a model whose outputs are not approved for publication, anything
  synthetic, and any layer whose provenance names a local-only source. Synthetic bundles exist only as test fixtures
  and say `synthetic: true` in every file; the app shows a banner for them.
- **No silent downloads.** Providers load from the local cache only; `dig embeddings download` is the one command
  that uses the network, and it checks `sources.yaml` first.
- **Never float16** for EmbeddingGemma.

## Module map

| Path | Role |
|---|---|
| `dig/embeddings/base.py` | `BiomedicalEmbeddingProvider`, `ModelSpec`, spaces |
| `dig/embeddings/hf.py`, `simple.py`, `registry.py` | providers and the pinned model list |
| `dig/embeddings/templates.py`, `records.py` | record to text, and where records come from |
| `dig/embeddings/store.py`, `pipeline.py` | collections, incremental builds, status, download, validation |
| `dig/vectorstore/` | exact index over a memory map; optional FAISS HNSW |
| `dig/semantic/` | lexical index, rank fusion, hybrid search with a reason per result |
| `dig/multiplex/` | layers, fusion, rank fusion, SNF, concordance quadrants, layer overlap |
| `dig/multimodal/single_cell.py` | the single-cell text profile |
| `dig/eval/embedding_benchmarks.py` | metrics and paired bootstrap |
| `dig/v4/truth.py`, `bench.py`, `similarity.py`, `atlas.py`, `index.py`, `service.py` | reference labels, benchmark, layers, map, reports, shared service |
| `dig/web_v4.py` | static export and the synthetic test fixture |
| `dig/cli_v4.py`, `dig/api/app.py` | commands and the optional API |
| `web/src/pages/Intelligence*.tsx`, `web/src/lib/v4.ts`, `multiplex.ts` | the app section |

## Not in the architecture

Qdrant and pgvector adapters, a publication index, image storage, an answer-writing assistant, a learned fusion model
and a hosted service are not built. `docs/v4_progress.md` gives the reason for each.
