# DIG v4 implementation report

Date: 2026-12-18. Written on branch `feature/v4-multimodal-biomedical-intelligence`, merged into `main` the same day. Not deployed, no
paid service started.

This is the close-out of the first v4 pass. It says what was built, what was run on real data, what was only tested
on synthetic fixtures, and what was not built. Scientific numbers are quoted from `reports/v4/benchmark.json` and
`reports/v4/similarity.json`; the full tables are in [`reports/v4/`](../reports/v4/README.md).

## The short version

- The model the project was written around, Google's EmbeddingGemma for Biomedicine, **was not run**. It is gated
  under the Health AI Developer Foundations terms. Accepting those terms is the account holder's decision, and under
  this repository's licence gate a new source needs approval before anything is downloaded. The provider is written
  from the model card and is untested against the real weights. Every report marks it "Pending model access".
- Everything that does not need that model is built: providers, vector store, hybrid search, multiplex similarity,
  the benchmark harness, the reports, a command line, an optional local API and a new section of the app.
- The pipeline was run on the real MONDO diseases with open encoders and TF-IDF baselines.

- Result: PubMedBERT and SapBERT beat plain word overlap at grouping diseases by category and by shared drug, and
  do not beat it at finding diseases with the same parent or causal gene (section 8). These are agreement checks, not
  prospective tests.

- No assembled graph was available in the build container, so gene, drug, phenotype and pathway retrieval and every
  prospective test are "Pending data". Nothing in v4 has been tested against the popularity baseline on a time split,
  which is the test that matters most in this project.

## 1. Architecture

See [`v4_architecture.md`](v4_architecture.md) (with diagrams). In one paragraph: a provider turns text (or, for one
model, images and single-cell profiles) into vectors; a collection stores vectors with the model, revision, dimension,
task, template and a content hash per entity; an index answers nearest-neighbour queries inside one embedding space;
a layer is a top-k neighbour graph with percentile scores and an availability mask; fusion combines layers with
explicit coverage; the exporter writes static files for the app after checking that each one may be published.

| Part | Module |
|---|---|
| Provider interface, registry, templates, collections | `dig/embeddings/` |
| Exact and FAISS indexes | `dig/vectorstore/` |
| Lexical index, rank fusion, hybrid search | `dig/semantic/` |
| Layers, fusion, Similarity Network Fusion, concordance | `dig/multiplex/` |
| Single-cell profile serialiser | `dig/multimodal/single_cell.py` |
| Reference labels, similarity build, atlas, benchmark, report generator, service | `dig/v4/` |
| Metrics and paired bootstrap | `dig/eval/embedding_benchmarks.py` |
| Static export with publication checks | `dig/web_v4.py` |
| Commands | `dig/cli_v4.py` (hooked into `dig/cli.py`) |
| Optional local API | `dig/api/app.py` |
| App | `web/src/pages/Intelligence.tsx`, `web/src/pages/intelligence/`, `web/src/lib/v4.ts`, `web/src/lib/multiplex.ts` |

## 2. What was read about the model

[`embeddinggemma_integration.md`](embeddinggemma_integration.md) records the model card, terms and notebooks as read
on 2026-12-18: revision, size, dimensions (768, with trained truncations to 512 and 256), token limit, document and
query prompt formats, the single-cell text format, the warning against float16, and the fact that no training cutoff
is published. That last point matters: on any time split the model has to be reported as possibly contaminated.

## 3. Providers

Five entries in the registry: `embeddinggemma-biomed` (never run), `pubmedbert`, `sapbert`, `tfidf`, and
`hashing-fixture` (tests only; the exporter refuses its output). The interface has `embed_documents`,
`embed_queries`, `embed_images`, `embed_single_cell`, `embed_multimodal`, `get_metadata` and `health_check`. A provider
that cannot do something raises a named error; it does not return zeros.

## 4. Entity embedding pipeline

Templates per entity type (name; definition; definition and synonyms; graph context), each flagged when its text
contains the labels a benchmark task uses. Builds are incremental (a hash per entity) and resumable. Each manifest
records provenance, timing, peak memory and how many entities had no input text.

Built on real data: MONDO diseases under three templates; see `reports/v4/resource_usage.md` for which collections
exist and what they cost. Gene, drug, phenotype and pathway collections were not built for the benchmark because
their reference labels need the graph.

## 5. Vector store and search

Exact search over memory-mapped vectors is the default; at 22,890 diseases it is fast enough that an approximate
index buys little (measured in `reports/v4/resource_usage.md`). FAISS HNSW is optional and checks that it is not
stale. Qdrant and pgvector were **not built**: nothing here needs a running service at this size.

Hybrid search combines identifier and exact-name matches (pinned first), BM25 and vector neighbours by reciprocal
rank fusion and returns a reason for each result. Free-text search works from the command line and the local API when
the model is cached. Its quality is **not evaluated**: there is no query set, and none was invented.

## 6. Multiplex disease similarity

Layers on real data: two or three text layers (one per model), ontology (MONDO ancestry), and genes, GWAS, phenotypes,
drugs and pathways from the committed v1 projections. The fused score is

    S = sum(w_k * m_k * s_k) / sum(w_k * m_k)

where `m_k` is 1 only when layer `k` has data for both diseases. When the denominator is zero the answer is
"insufficient evidence", not zero. Coverage is shown beside every fused score, and only one text layer enters a
fusion at a time. Rank fusion and Similarity Network Fusion are implemented; the second is dense and meant for
subsets, and has only run on fixtures.

Caveats that apply to the real layers: the projection files hold only pairs that share at least one item, so the
availability mask for those layers is approximate; phenotype similarity comes from the v1 "symptoms" projection, which
mixes evidence types and is marked `mixed`. Comorbidity, protein-module, expression and metabolite layers need the
graph and are pending.

## 7. Text against network

Each disease pair is placed in one of four groups by fixed thresholds: similar in text and in the network; similar
in text only; similar in the network only; neither. The "text only" and "network only" groups are leads to read, not
findings. Text-only pairs are often two names for related concepts; network-only pairs are often two well-studied
diseases that share popular genes. The page says both.

## 8. Benchmark and what it showed

Run on 22,890 MONDO diseases, nearest 10 neighbours, each model against plain TF-IDF cosine over the same text
(paired 95% bootstrap intervals; copied from `reports/v4/benchmark.json`, run of 2026-12-18):

| Task | TF-IDF cosine | PubMedBERT | SapBERT | Verdict against TF-IDF cosine |
|---|---|---|---|---|
| Same top category | 0.675 | 0.728 | 0.717 | both better |
| Shared approved drug | 0.080 | 0.122 | 0.110 | both better |
| Shared MONDO parent | 0.281 | 0.271 | 0.258 | both worse |
| Shared causal gene (MONDO axioms) | 0.033 | 0.022 | 0.029 | both worse |
| Shared causal gene, hard subset | 0.011 | 0.012 | 0.012 | no difference shown |
| Shared causal gene (v1 projection) | 0.096 | 0.089 | 0.093 | both worse |
| Shared phenotype profile | 0.231 | 0.231 | 0.226 | PubMedBERT no difference, SapBERT worse |

So the neural encoders group diseases by broad category and by shared treatment better than word overlap does, and
they are no better, or slightly worse, at finding diseases with the same parent or the same causal gene. On the one
task where the text does not state the answer (the hard causal-gene subset, 730 diseases) no model is separable from
word overlap. That is a mixed result, and on the question v4 cares about most it is a negative one.

The earlier v2 finding (PubMedBERT neighbours beat a 64-dimension TF-IDF) reproduces (0.724 against 0.722 reported),
but that baseline was weak: against plain TF-IDF cosine the gain on category shrinks to +0.053.

Full tables: `reports/v4/benchmark.md`, `embedding_comparison.md`, `retrieval_quality.md`.

How to read these: they are agreement checks. The labels come from the same ontology as the text, every label is
older than every model, and no task is prospective. They show whether an embedding space reproduces known structure.
They do not show that it can find anything new.

## 9. Leakage audit

`reports/v4/leakage_audit.md`. In short: no model has a published training cutoff; MONDO text and MONDO-derived
labels are circular for the category and sibling tasks; a share of causal-gene diseases name the gene in their own
text, so a "hard" subset without such mentions is reported separately; the graph-context template would leak graph
labels and is excluded from the graph tasks.

## 10. Multimodal parts

| Part | State |
|---|---|
| Single-cell profile serialiser | Written, tested against the model card's worked example. Never used with the model. |
| Single-cell atlas embeddings | Not run: no model access, no approved atlas subset. |
| Image embeddings | Provider code written, never run. No image set approved. |
| Image upload in the app | Not built, on purpose. |
| Multi-omics page | Not built as a separate page; the similarity laboratory shows the omics-derived layers that exist. |

Nothing multimodal is validated. `reports/v4/multimodal_validation.md` says so.

## 11. Literature and retrieval

`dig literature index` embeds a local file the user supplies and `dig research retrieve` returns ranked items with
their sources. No corpus is approved or indexed, and nothing from it is exported. The answer-writing assistant
(GraphRAG) was **not built**: it would call a language model, which raises provider, cost and privacy questions that
are Ekue's to decide. Retrieved text is treated as untrusted content and is only ever displayed.

## 12. Hypotheses

No hypothesis generator was added. The existing rule stands: predictions live in `predictions/` and never enter the
curated graph. v4 adds nothing to `predictions/`. The text-against-network view lists pairs worth reading and labels
them as leads.

## 13. The app

A new "Intelligence" entry in the navigation, with eight views under `#/intelligence`: hub, disease atlas,
similarity laboratory, text against network, semantic search, evaluation, model registry and workspace. They read
static files; the browser downloads no model. When a file is missing a view says so. Fixture data is labelled as
synthetic in a banner.

Checked: type check and build; 21 Playwright tests on synthetic fixtures (desktop and phone); the existing fixture
suites still pass; on the locally exported real bundle every view rendered at 1440 and 390 px with no console error,
no sideways overflow and no outside request. Not checked: any real phone, performance (`web/scripts/perf.mjs` has six
new entries, unmeasured), and the search page's backend mode in a browser.

Known limits: the browser computes fused scores from top-k neighbour lists, so a pair that is outside both lists is
approximated (the page says so); the atlas has no wheel zoom.

## 14. Command line and API

`dig embeddings status | download | build | validate | benchmark`, `dig vectorstore build | status`,
`dig semantic search`, `dig similarity build | compare`, `dig multimodal status`, `dig literature index`,
`dig research retrieve`, `dig benchmark v4`, `dig export web`.

The API (`make v4-api`) is read-only (GET), has no authentication and is meant for a local machine. It was tested
with the framework's test client, not as a deployed service.

## 15. Deployment modes

1. **Static** (default, unchanged): the app reads pre-computed files. Works today.
2. **Local backend**: the static app plus the local API for free-text search. Written; browser path untested.
3. **Hosted backend**: not built. It would add a recurring cost and a public interface, so it needs a decision.

## 16. Privacy and licences

[`privacy_and_licensing.md`](privacy_and_licensing.md). No patient data is involved anywhere in v4. No telemetry,
no outside request from the app, no credential in the repository (`.env.example` holds names only). Embeddings are not
assumed to be anonymous. The exporter refuses a layer whose model outputs are not approved for publication, whose
provider is the test fixture, or whose provenance names a local-only source; the existing web audit was run on the v4
files and reported them clean. No claim of regulatory compliance is made.

The EmbeddingGemma terms restrict use and redistribution; whether vectors computed with it may be published in the
static bundle is undecided (`outputs_shippable: pending`), and the exporter treats undecided as no.

## 17. Tests

Python: known-answer tests for providers, the store, the indexes, layers and fusion, concordance, metrics, the
single-cell serialiser, the export rules, the command line and the API, all on synthetic data and runnable on a
fresh clone. Web: `web/e2e/v4_fixtures.spec.ts`.

Last full run: `make lint` clean, 244 Python tests passed and 1 skipped, web type check clean.

## 18. Resource use

`reports/v4/resource_usage.md` (measured, CPU only, 4 cores). The base-size encoders fit comfortably in 8 GB.
EmbeddingGemma is larger (about 1.5 GB of weights) and was not measured.

## 19. What did not work or was not done

- EmbeddingGemma: not run (model access and licence gate).
- The first baseline (TF-IDF reduced to 64 dimensions) was too weak and made the neural encoder look better than it
  is. A plain TF-IDF cosine baseline was added and is now the reference; both stay in the tables and the report says
  when and why the baseline changed.
- The first concordance implementation was too slow (it did not finish in 25 minutes) and was rewritten.
- No prospective evaluation, no popularity comparison, no gene or drug retrieval (no graph in the container).
- Not built: answer-writing assistant, literature corpus, image module, single-cell atlas page, multi-omics page,
  Qdrant and pgvector, learned fusion, hosted backend.

## 20. Decisions waiting for Ekue, and next steps

1. Accept the Health AI Developer Foundations terms and approve `embeddinggemma_biomed` (and the canonical gene
   list), or decline. With approval and a token: `dig embeddings download`, `make v4-embeddings`, `make v4-bench`.
2. May vectors or neighbour lists computed with that model be published in the static bundle?
3. Which, if any, of these to open a licence gate for: a literature corpus, a single-cell atlas subset, an image set.
4. Whether to build the answer-writing assistant, and with which provider.
5. Whether a hosted backend is wanted at all.
6. Deployment (the merge into `main` was done on 2026-12-18).

On the data machine, in order: `make v4-embeddings`, `make v4-similarity`, `make v4-bench`, `make v4-web`,
`make web-audit`, then `npm run e2e` and `npm run perf` in `web/`. With the graph present the pending-data tasks
(gene, drug, phenotype and pathway retrieval; the prospective splits with popularity as the baseline) can be added
to the benchmark; that code is not written yet.
