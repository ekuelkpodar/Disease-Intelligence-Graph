# v4 privacy and licensing

DIG is a research tool. This page makes no claim of HIPAA, GDPR, clinical or regulatory compliance.

## Defaults

| Concern | What v4 does |
|---|---|
| Patient data | None is used. No upload control exists in the app. The API has no write route. |
| Outside AI providers | None is called. Models run locally from the local cache. |
| Telemetry | None. The static site makes no third-party request from the v4 pages; a test checks it. |
| Query logging | The API code logs nothing. A web server's access log would record query strings, so `make v4-api` starts it with `--no-access-log`; keep that flag. |
| Credentials | `HF_TOKEN` is read from the environment only. `.env` is gitignored; `.env.example` holds no value. `health_check` reports only whether a token is present. |
| Embeddings and anonymity | Embeddings are not assumed to be anonymous. Only embeddings of public ontology text are built. |
| Browser | No model or index is downloaded by the browser. The workspace page stores items in `localStorage` on the reader's device only. |
| Retrieved text | Treated as data, never as instructions. `dig research retrieve` returns evidence items and writes no answer. |

## Licences

| Item | Licence | May ship in the public bundle? |
|---|---|---|
| MONDO text (names, definitions, synonyms) | CC BY 4.0 | yes, with attribution |
| NCBI gene names | public domain | yes |
| PubMedBERT embeddings model (`NeuML/pubmedbert-base-embeddings`) | Apache-2.0 | neighbour lists and map coordinates: yes (approved 2026-12-02). Weights are not redistributed |
| SapBERT | Apache-2.0 | as above |
| EmbeddingGemma for Biomedicine | Health AI Developer Foundations Terms of Use | **undecided**. Weights: never redistributed by DIG. Outputs: the terms say they are not model derivatives but do not say in so many words that embeddings may be published, so the export refuses them until Ekue decides |
| `canonical_genes.tsv` | Apache-2.0 (notebooks repository) | not shipped |
| v1 projections in `reports/netsci/` | derived from the graph; already public in this repository | yes |
| FAISS | MIT | library, optional |

`sources.yaml` holds the authoritative entries. `embeddinggemma_biomed` is `candidate`: the licence gate is open and
waits for Ekue.

## Local-only sources

CTD, FooDB, HMDB, the Deng atlas, ClinicalTrials.gov, FinnGen, OmniPath, CollecTRI and the Repurposing Hub never enter a
v4 artifact. Three guards: v4 layers are built only from MONDO and the committed projections; context templates read
graph edges through `shippable_edges` and keep curated and statistical links only; `dig/web_v4.py` refuses a layer
whose provenance names a local-only source. A local document file indexed with `dig literature index` is marked local
only and is never exported.

## Things a deployer must decide, not the code

- Whether the Health AI Developer Foundations terms fit the intended use, including the prohibited-use policy.
- Whether to run the optional backend at all. It has no authentication and must not be exposed to the internet as is.
- Any use with patient-level or otherwise sensitive data. v4 was not designed or reviewed for it.

## Medical use

Nothing in v4 diagnoses, recommends treatment or interprets a patient's image or record. The model card itself says
outputs need independent verification. Every v4 page carries the research-tool notice.
