# Disease Intelligence Graph

A disease knowledge graph built around the [MONDO Disease Ontology](https://mondo.monarchinitiative.org/). It links every disease to genes, symptoms, drugs, pathogens, organs, diagnostic signals and multi-omics layers, runs network-medicine analyses on top, and ships an interactive web app for exploring the results.

> **Research tool, not for clinical decision-making.** Edges come from public databases and computational methods. Many are statistical associations or predictions, not established causes, and drug-repurposing pairs are hypotheses.

![Multi-omics hub](docs/screenshots/02.png)

## At a glance

| | |
|---|---|
| Nodes | **231,968** (22,890 diseases · 40,292 genes · 19,894 phenotypes · 10,483 drugs · 134,237 CpG sites · 2,889 pathways · …) |
| Edges | **7,208,015** |
| Evidence types | curated 853,420 · statistical 914,680 · text-mined 2,078,050 · predicted 3,361,865 |
| Exports | KGX TSV (Biolink predicates) and Neo4j bulk-import CSVs |

Every edge keeps its source, version, licence and evidence type. Curated, statistical, text-mined and predicted evidence are never merged together.

## The web app

Eight views, all deep-linkable through the URL hash, with **Export PNG** on every chart.

### Multi-omics hub
Evidence for a disease across each omics layer (genomics, transcriptomics, proteomics, interactomics, epigenomics, metabolomics, …). Circle area is the number of evidence edges. Click a layer to open its subgraph.

| Overview | Genomics layer | Transcriptomics layer |
|---|---|---|
| ![](docs/screenshots/01.png) | ![](docs/screenshots/02.png) | ![](docs/screenshots/03.png) |

### Disease explorer
The disease's ego network, with edges styled by evidence type (solid = curated, dashed = statistical, dash-dot = text-mined, dotted = predicted). A side panel lists genes, drugs, contraindications, symptoms and CpG sites with their sources.

| Asthma | Neuroblastoma |
|---|---|
| ![](docs/screenshots/04.png) | ![](docs/screenshots/05.png) |

### Diseasome map
Disease–disease networks projected through shared genes (Goh 2007), shared symptoms (Zhou 2014), shared approved drugs, or a multiplex view. Coloured by Leiden community and compared against MONDO categories.

![Diseasome map](docs/screenshots/06.png)

### Interactome modules
Disease modules on the STRING physical interactome: largest connected component z-score against 1,000 degree-matched random sets (Menche 2015), DIAMOnD candidate genes (Ghiassian 2015), and network separation s_AB between two diseases.

| Asthma module + DIAMOnD | Disease picker | Bone cancer |
|---|---|---|
| ![](docs/screenshots/07.png) | ![](docs/screenshots/08.png) | ![](docs/screenshots/09.png) |

### Drug repurposing
Drug–disease network proximity (Guney 2016). It ranks known indications with AUROC 0.65 and lists 7,315 close-but-unapproved pairs **as hypotheses**, each shown with its shortest drug → target → disease-gene path.

| Acamprosate → epilepsy | Isosorbide mononitrate → tuberculosis |
|---|---|
| ![](docs/screenshots/10.png) | ![](docs/screenshots/11.png) |

### Tissue lens
Where each disease's genes are expressed: mean GTEx v10 z-scores across 68 tissues, for the top modules in a MONDO category.

| Cancer | Visual | Immune | Nervous system |
|---|---|---|---|
| ![](docs/screenshots/12.png) | ![](docs/screenshots/13.png) | ![](docs/screenshots/14.png) | ![](docs/screenshots/15.png) |

### Embedding space
A UMAP of node2vec embeddings for 19,283 diseases, trained on the core graph with the MONDO hierarchy edges left out. Highlight a category, or lasso a region to list the diseases in it.

| Nervous system | Cancer or benign tumour | Respiratory |
|---|---|---|
| ![](docs/screenshots/16.png) | ![](docs/screenshots/17.png) | ![](docs/screenshots/18.png) |

### About / Methods
Graph statistics, methods, and every source with its version, licence and status.

![About / Methods](docs/screenshots/19.png)

## Network-science findings

Full write-ups with methods and caveats are in [`reports/netsci/`](reports/netsci/README.md).

| Analysis | Headline |
|---|---|
| Disease modules (Menche 2015) | 620 of 1,039 diseases (60%) form significant interactome modules (FDR < 0.05) |
| Network separation s_AB | Diseases with overlapping modules share 4.1× more drugs |
| DIAMOnD (Ghiassian 2015) | Hidden disease genes recovered at a median 4× the random rate |
| Drug proximity (Guney 2016) | Known indications ranked with AUROC 0.65; 7,315 proximal unapproved pairs |
| Diseasome (Goh 2007, Zhou 2014) | NMI vs MONDO categories 0.13–0.54; 2,209 cross-category pairs linked in ≥ 2 layers |
| Multiplex (Battiston 2014) | 10 diseases linked in all 6 layers |
| Centrality & robustness | Removing the top 10% of hubs leaves a 71% giant component, vs 85% for random removal |
| Embeddings & link prediction | AUROC 0.844 (0.810 with popularity-matched negatives) vs Adamic-Adar 0.586 |

## Data sources

MONDO, Monarch KG, GenCC, Open Targets Platform, Human Phenotype Ontology, ChEMBL, MeDIC, PrimeKG, GTEx, Human Protein Atlas, STRING, Reactome, HMDB, EWAS Catalog, ClinVar (via Monarch), LOINC and UniChem. Versions, URLs and licence terms are listed in [`sources.yaml`](sources.yaml) and on the app's About page. Each source keeps its own licence. Check those terms before you redistribute any data.

## Running it

Requires Python 3.11 with [uv](https://github.com/astral-sh/uv), and Node.js.

```bash
make setup      # create .venv and install the package
make backbone   # Phase 1: MONDO disease backbone + xref index
make data       # Phase 2: download every source (cached, resumable) and ingest each layer
make graph      # Phase 3: assemble, validate (fails on hard errors), export KGX + Neo4j
make analyze    # Phase 4: network-science analyses -> reports/netsci, reports/figures, predictions/
make web        # Phase 5: export the static data bundle and build the app -> web/dist
make web-dev    # dev server with hot reload at http://localhost:5173
make test       # pytest
```

Raw downloads, the assembled graph and the web data bundle (`web/public/data/`) are generated files and are not committed.

## Repository layout

```
dig/            Python package: backbone, ingest/, graph/, netsci/, web_export
scripts/        fetch_all.py (download every source)
tests/          backbone, ingest schema, graph validation, netsci known-answer tests
reports/        stats, validation, ingest summaries, netsci reports and figures
predictions/    repurposing and link-prediction hypotheses (kept out of the curated graph)
web/            Vite + React + TypeScript + Sigma.js app
docs/           README screenshots
```

## Licence

Code: MIT. Data: each source's own licence (see above).
