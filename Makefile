PY := .venv/bin/python

.PHONY: setup backbone data graph analyze web test lint

setup:
	uv venv --python 3.11 .venv && uv pip install -e ".[dev]" --python $(PY)

backbone:            ## Phase 1: MONDO disease backbone + xref index
	$(PY) -m dig.backbone

data: backbone       ## Phase 2: ingest every relation layer (added in Phase 2)

test:
	$(PY) -m pytest -q

lint:
	.venv/bin/ruff check dig tests
