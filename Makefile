PY := .venv/bin/python

.PHONY: web-dossier v4-gaps v4-overlap release-manifest release-validate registry-verify v4-retrieval v4-embeddings v4-similarity v4-bench v4-web v4-fixtures v4-api store v3-trajectories data-card kgx-validate setup backbone fetch fetch-v2 fetch-v3 fetch-r2 r2-ingest data graph analyze analyze-v2 bench v3-networks v3-signed fetch-r3 r3-ingest r3-signed fetch-r4 r4-ingest r4-graph r4-links v3-hypotheses v3-novelty web web-dev web-audit deploy sssom ndex fetch-r8 fetch-r7 v3-replication r6-fusion v3-enrichment-map test lint

setup:
	uv venv --python 3.11 .venv && uv pip install -e ".[dev]" --python $(PY)

backbone:            ## Phase 1: MONDO disease backbone + xref index
	$(PY) -m dig.backbone

fetch:               ## download every raw file (cached, resumable)
	$(PY) scripts/fetch_all.py

data: backbone fetch ## Phase 2: ingest every relation layer
	$(PY) -m dig.ingest

graph:               ## Phase 3: assemble, validate (fails on hard errors), export KGX + Neo4j
	$(PY) -m dig.graph.assemble

analyze:             ## Phase 4: network-science analyses -> reports/netsci, reports/figures, predictions/
	$(PY) -m dig.netsci

fetch-v2:            ## v2 sources approved 2026-12-01 (FooDB is a manual browser download into data/raw/foodb/)
	$(PY) -m scripts.fetch_v2

analyze-v2:          ## v2 science: comorbidity, endophenotypes, off-targets, safety, GWAS builder, cells, attention, foodome, time split
	$(PY) -m dig.v2

bench:               ## v3: every scorer on every split (time, zero-shot, random) -> reports/v3/benchmark.*
	$(PY) -m dig.eval

fetch-v3:            ## v3 sources approved 2026-12-02 (HuRI via IntAct, BioPlex, SIGNOR, OT study + gene burden)
	$(PY) -m scripts.fetch_v3

fetch-r2:            ## roadmap R2 sources approved 2026-12-03 (gnomAD constraint, TCRD levels, FinnGen credible sets; about 165 MB)
	$(PY) -m scripts.fetch_r2

r2-ingest:           ## roadmap R2: gene constraint + development level tables, FinnGen tables (local only) -> data/processed
	$(PY) -m dig.ingest.genetics_r2
	$(PY) -m dig.ingest.finngen_map

v3-networks:         ## v3 Phase 1: modules + proximity on every interactome -> reports/v3/interactomes.*
	$(PY) -m dig.v3.interactomes

v3-signed:           ## v3 Phase 2: gene/drug direction, signed proximity, direction labels -> reports/v3/signed.*
	$(PY) -m dig.v3.signed

fetch-r3:            ## roadmap R3 sources approved 2026-12-04 (OmniPath + CollecTRI, DepMap 24Q4, SynLethDB pairs, Repurposing Hub; about 450 MB)
	$(PY) -m scripts.fetch_r3

r3-ingest:           ## roadmap R3: OmniPath and CollecTRI signed edges (local only); DepMap dependency, SynLethDB pairs, Repurposing Hub (local only)
	$(PY) -m dig.ingest.omnipath
	$(PY) -m dig.ingest.mechanism_r3

r3-signed:           ## roadmap R3: the Phase 2 direction test on every signed graph, shortest paths and walk counts -> reports/v3/signed_r3.*
	$(PY) -m dig.v3.signed_r3

fetch-r4:            ## roadmap R4 sources approved 2026-12-04 (Human-GEM, ChEBI, Rhea, Reactome small molecules; about 570 MB)
	$(PY) -m scripts.fetch_r4

r4-ingest:           ## roadmap R4: open metabolite tables (metabolite-gene, metabolite-metabolite, metabolite-pathway) -> data/processed/metabolites_r4
	$(PY) -m dig.ingest.metabolites_r4

v3-novelty:          ## roadmap R9.3: how well studied each hypothesis's targets and disease are (runs on a fresh clone) -> reports/v3/novelty.*
	$(PY) -m dig.v3.novelty

fetch-r7:            ## roadmap R7 sources approved 2026-12-07 (two Danish comorbidity tables, CC BY; phecode map, local only; 17 MB)
	$(PY) scripts/fetch_r7.py

v3-replication:      ## roadmap R7: Austrian comorbidity pairs and communities against Denmark -> reports/v3/comorbidity_replication.*
	$(PY) -m dig.v3.replication

v3-enrichment-map:   ## roadmap R9.2: enriched Reactome pathways per disease and their overlaps -> reports/v3/enrichment_map.* (needs the graph)
	$(PY) -m dig.v3.enrichment_map

r6-fusion:           ## roadmap R6: fuse the disease-disease layers, leave one layer out -> reports/v3/fusion_r6.* (no downloaded data)
	$(PY) -m dig.v3.fusion_r6

fetch-r8:            ## roadmap R8 source approved 2026-12-04 (Bioregistry registry export, pinned commit; about 4 MB)
	$(PY) scripts/fetch_r8.py

sssom:               ## roadmap R8.1: cross-reference mappings as SSSOM files -> reports/mappings (ICD-10 file runs on a fresh clone)
	$(PY) -m dig.sssom
ndex:                ## roadmap R8.3: disease modules as NDEx CX2 files -> data/export/ndex (needs the graph; uploads nothing)
	$(PY) -m dig.ndex

r4-graph:            ## roadmap R4: put the open metabolite edges where `make graph` reads them (opt-in; changes the graph), then re-merge
	$(PY) -m dig.ingest.metabolites_r4 --into-graph
	$(PY) -m dig.ingest.merge

r4-links:            ## roadmap R4 step 1: specificity filter on metabolite-GWAS colocalisation -> reports/v3/metabolite_links.*
	$(PY) -m dig.v3.metabolite_links

v3-hypotheses:       ## v3 Phase 5e: calibrated score, counter-evidence, robustness per hypothesis (run `make bench` first)
	$(PY) -m dig.v3.hypotheses

v3-trajectories:     ## v3 Phase 6: age-layered comorbidity communities + structural reducibility -> reports/v3/trajectories.*
	$(PY) -m dig.v3.trajectories

store:               ## v3 Phase 7a: partitioned parquet + DuckDB under data/store; then `dig query "<SQL>"`
	$(PY) -m dig.cli store

data-card:           ## v3 Phase 7d: reports/v3/data_card.* from sources.yaml and reports/graph_stats.json
	$(PY) -m dig.v3.datacard

kgx-validate:        ## v3 Phase 7e: Biolink validation of the KGX export (needs `pip install kgx`; skipped if absent)
	@if command -v kgx >/dev/null 2>&1; then kgx validate -i tsv data/export/kgx/dig_nodes.tsv data/export/kgx/dig_edges.tsv -o reports/v3/kgx_validate.json; \
	else echo "kgx not installed: skipped (pip install kgx)"; fi

web:                 ## Phase 5: export static data and build the app -> web/dist
	$(PY) -m dig.web_export
	cd web && npm ci && npm run build

web-audit:           ## check the web data bundle for local-only sources (exit 1 if any is found)
	$(PY) -m dig.web_audit

release-manifest:    ## write release.json into the web bundle (refuses a failed audit, an empty or a partial bundle)
	$(PY) -m dig.release manifest

release-validate:    ## check the web bundle against its release.json (or say whether it could be released)
	$(PY) -m dig.release validate

registry-verify:     ## check the append-only prediction registry (predictions/registry) for edits
	$(PY) -c "import sys; from pathlib import Path; from dig import prediction_registry as r; d = Path('predictions/registry'); p = r.verify(d) if d.exists() else ['no registry at predictions/registry: nothing has been frozen']; print('\n'.join(p) or 'registry verifies: ' + str(r.head(d))); sys.exit(1 if p and d.exists() else 0)"

deploy:              ## publish to Cloudflare: data bundle -> R2, app -> Pages (see docs/deploy.md; needs make web first)
	bash scripts/deploy_cloudflare.sh all

web-dev:             ## dev server with hot reload
	cd web && npm run dev

v4-embeddings:       ## v4: embed MONDO diseases with the approved local encoders (CPU; about 30 min per BERT-size model on 4 cores)
	$(PY) -m dig.cli embeddings build --entity-type disease --model tfidf
	$(PY) -m dig.cli embeddings build --entity-type disease --model pubmedbert
	$(PY) -m dig.cli embeddings build --entity-type disease --model sapbert

v4-similarity:       ## v4: similarity layers, concordance and atlas -> data/v4, reports/v4/similarity.json
	$(PY) -m dig.cli similarity build

v4-bench:            ## v4: embedding benchmark -> reports/v4/benchmark.json and the generated markdown
	$(PY) -m dig.cli benchmark v4

web-dossier:         ## hypothesis dossiers for the app from the committed tables -> web/public/data/v3/hypotheses_dossier.json.gz
	$(PY) -m dig.web_dossier

v4-retrieval:        ## v4: search evaluation on the unreviewed query set -> reports/v4/retrieval_eval.json and .md
	$(PY) -m dig.v4.retrieval_eval

v4-gaps:             ## v4: coverage and attention by disease family -> reports/v4/gaps.json and gaps.md
	$(PY) -m dig.v4.gaps

v4-overlap:          ## v4: layer overlap, leave-one-layer-out, threshold sensitivity -> reports/v4/overlap.json and overlap.md
	$(PY) -m dig.v4.overlap

v4-web:              ## v4: write web/public/data/v4 (shippable, non-synthetic artifacts only)
	$(PY) -m dig.cli export web

v4-fixtures:         ## v4: regenerate the synthetic app fixtures (web/e2e/fixtures/v4__*.json)
	$(PY) -c "from pathlib import Path; from dig import web_v4; print(web_v4.fixture(Path('web/e2e/fixtures')))"

v4-api:              ## v4: optional read-only backend on localhost:8000 (needs the api extra)
	.venv/bin/uvicorn dig.api.app:app --host 127.0.0.1 --port 8000 --no-access-log

test:
	$(PY) -m pytest -q

lint:
	.venv/bin/ruff check dig tests
