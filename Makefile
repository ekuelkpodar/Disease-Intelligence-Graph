PY := .venv/bin/python

.PHONY: setup backbone fetch fetch-v2 fetch-v3 data graph analyze analyze-v2 bench v3-networks v3-signed v3-hypotheses web web-dev test lint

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

v3-networks:         ## v3 Phase 1: modules + proximity on every interactome -> reports/v3/interactomes.*
	$(PY) -m dig.v3.interactomes

v3-signed:           ## v3 Phase 2: gene/drug direction, signed proximity, direction labels -> reports/v3/signed.*
	$(PY) -m dig.v3.signed

v3-hypotheses:       ## v3 Phase 5e: calibrated score, counter-evidence, robustness per hypothesis (run `make bench` first)
	$(PY) -m dig.v3.hypotheses

web:                 ## Phase 5: export static data and build the app -> web/dist
	$(PY) -m dig.web_export
	cd web && npm ci && npm run build

web-dev:             ## dev server with hot reload
	cd web && npm run dev

test:
	$(PY) -m pytest -q

lint:
	.venv/bin/ruff check dig tests
