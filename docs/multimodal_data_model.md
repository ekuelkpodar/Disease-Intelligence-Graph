# v4 data model

## Embedding space

A vector means something only inside its **space**:

```
space = (model_id, revision, dim, task, normalisation, corpus)
```

`corpus` is set only for models fitted on the data (TF-IDF). Two vectors are compared only when every field matches;
`dig.embeddings.base.assert_comparable` raises `IncompatibleSpaces` otherwise. A truncated vector is a different
space from the full one.

## Collection

One collection = one entity type, one template, one space. On disk under `data/embeddings/` (gitignored):

```
<entity>__<template>__<model>__<dim>__<task>/
  vectors.npy      float32 [n, dim], unit length, memory-mapped
  meta.parquet     one row per entity (below)
  manifest.json    space, template and version, source table and version, licence status, build time and cost
  partial/         chunks of an unfinished build (resume)
  faiss.index      optional approximate index, with faiss.json recording what it was built from
```

`meta.parquet` columns: `entity_id`, `row`, `input_hash` (text + template version + space), `chars`, `entity_type`,
`source_id`, `source_version`, `template`, `model_id`, `model_revision`, `dim`, `task`, `normalisation`,
`license_status`, `evidence_status`, `generated`, `vector_ref`. A rebuild re-encodes only entities whose
`input_hash` changed.

## Template

`Template(entity_type, name, version, describe, render, needs, circular_for)`. `render` turns a record into text and
returns nothing when the record lacks what the template needs: an entity is never embedded from its identifier alone.
`circular_for` names the evaluation tasks the text would give away (a drug template that lists indications is
circular for indication prediction).

## Similarity layer

`dig.multiplex.layers.Layer`: a top-k neighbour graph over the shared disease list.

| Field | Meaning |
|---|---|
| `key`, `label` | identity |
| `evidence` | what a high score means: `semantic_similarity`, `ontology`, `curated`, `statistical`, `text_mined`, `predicted`, `mixed` |
| `nbr`, `raw` | neighbour rows and the layer's own measure |
| `norm` | the raw value's percentile among the layer's stored pairs; the only scale layers are combined on |
| `has` | which diseases have data in the layer |
| `provenance` | source table or model, measure, parameters |

Reading a pair: not available when either disease lacks data (never zero); the stored percentile when the pair is a
neighbour; zero flagged `below_top_k` when both have data and the pair is in neither list.

Fusion (`dig.multiplex.fusion`): `S = Σ w·m·s / Σ w·m`, `coverage = Σ w·m / Σ w`, `None` with
`insufficient_evidence` when the denominator is zero. Only one semantic layer takes part at a time.

## Evidence types

`semantic_similarity` is a property of text. It is not one of DIG's four evidence types and never becomes one. No code
path writes a similarity score into the graph, the store or a predictions table.

## Web bundle (`web/public/data/v4/`)

| File | Content |
|---|---|
| `registry.json.gz` | models with status, collections, layers, pending items with reasons, `synthetic` flag |
| `diseases.json.gz` | the row index: ids, names, category, rare flag |
| `atlas_<model>.json.gz` | 2-D UMAP coordinates |
| `layers/<key>.json.gz` | one layer: `has` bitmap, flat `nbr`, `raw`, `norm` |
| `concordance.json.gz` | quadrant counts and a sample of pairs per network layer |
| `benchmark.json.gz` | `reports/v4/benchmark.json` |

## Not modelled yet

Image records, single-cell atlases, publication chunks, patient-level data, generated hypotheses and saved server-side
workspaces have no schema here because nothing produces them yet. Add the schema with the first real producer, not
before.
