PY := .venv/bin/python

.PHONY: setup backbone fetch data graph graph analyze web test lint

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

test:
	$(PY) -m pytest -q

lint:
	.venv/bin/ruff check dig tests
