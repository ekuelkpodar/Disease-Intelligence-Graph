"""Versioned embedding collections on disk, built incrementally and resumably.

One collection = one entity type, one template, one model space (model, revision, dimension, task):

  data/embeddings/<entity>__<template>__<model>__<dim>__<task>/
      vectors.npy     float32, L2-normalised, one row per entity (memory-mapped on read)
      meta.parquet    entity_id, row, input_hash, text length and the provenance columns
      manifest.json   the space, the template version, the source, counts, timings
      partial/        chunks written during a build, so an interrupted build resumes

A rebuild re-encodes only entities whose input hash changed (the hash covers the text, the template version and the
space). Removing an entity from the input removes its row. Nothing is ever compared across collections whose spaces
differ: `assert_comparable(manifest_a["space"], manifest_b["space"])`.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl

from ..config import DATA
from .base import BiomedicalEmbeddingProvider, space_of
from .templates import Template

ROOT = DATA / "embeddings"


def collection_name(entity_type: str, template: str, meta: dict) -> str:
    return f"{entity_type}__{template}__{meta['model_key']}__{meta['dim']}__{str(meta['task']).lower()}"


def input_hash(text: str, template: Template, meta: dict) -> str:
    h = hashlib.sha256()
    for part in (template.key, json.dumps(space_of(meta), default=str), text):
        h.update(part.encode())
        h.update(b"\x1e")
    return h.hexdigest()[:24]


def estimate(n: int, dim: int) -> dict:
    """Storage for n float32 vectors, before metadata and any index."""
    b = n * dim * 4
    return {"vectors": n, "dim": dim, "bytes": b, "megabytes": round(b / 1e6, 1)}


class Collection:
    def __init__(self, path: Path):
        self.path = Path(path)

    # -- reading --------------------------------------------------------------------------------------------
    @property
    def exists(self) -> bool:
        return (self.path / "manifest.json").exists()

    @property
    def manifest(self) -> dict:
        return json.loads((self.path / "manifest.json").read_text())

    def meta(self) -> pl.DataFrame:
        return pl.read_parquet(self.path / "meta.parquet")

    def vectors(self, mmap: bool = True) -> np.ndarray:
        return np.load(self.path / "vectors.npy", mmap_mode="r" if mmap else None)

    def ids(self) -> list[str]:
        return self.meta().sort("row")["entity_id"].to_list()

    def stale(self, texts: dict[str, str], template: Template, meta: dict) -> dict:
        """How far this collection is from the inputs given: rows to add, re-encode and drop."""
        have = dict(self.meta().select("entity_id", "input_hash").iter_rows()) if self.exists else {}
        want = {i: input_hash(t, template, meta) for i, t in texts.items()}
        return {"unchanged": sum(have.get(i) == h for i, h in want.items()),
                "changed": sum(i in have and have[i] != h for i, h in want.items()),
                "new": sum(i not in have for i in want), "removed": sum(i not in want for i in have)}


def build(entity_type: str, template: Template, texts: dict[str, str], provider: BiomedicalEmbeddingProvider,
          source: dict, task: str = "Document", root: Path | None = None, chunk: int = 512, resume: bool = True,
          dry_run: bool = False, max_records: int | None = None, log=print) -> dict:
    """Embed `texts` ({entity id: text}) into a collection; returns the manifest (or the plan, with dry_run)."""
    meta = provider.get_metadata(task)
    ids = sorted(texts)[:max_records] if max_records else sorted(texts)
    col = Collection((root or ROOT) / collection_name(entity_type, template.name, meta))
    hashes = {i: input_hash(texts[i], template, meta) for i in ids}
    old_rows, old_V = {}, None
    # the TF-IDF space depends on the corpus, so its rows can never be reused across builds
    reusable = col.exists and meta.get("corpus") is None and provider.spec.key != "tfidf"
    if reusable:
        old = col.meta()
        old_rows = {i: (r, h) for i, r, h in old.select("entity_id", "row", "input_hash").iter_rows()}
        old_V = col.vectors()
    todo = [i for i in ids if old_rows.get(i, (None, None))[1] != hashes[i]]
    plan = {"collection": col.path.name, "entities": len(ids), "reused": len(ids) - len(todo), "to_encode": len(todo),
            "storage": estimate(len(ids), provider.dim), "space": {k: meta.get(k) for k in ("model_id", "revision", "dim", "task")}}
    if dry_run:
        return {**plan, "dry_run": True}
    part = col.path / "partial"
    part.mkdir(parents=True, exist_ok=True)
    if not resume:
        shutil.rmtree(part)
        part.mkdir()
    t0, encoded, resumed = time.time(), 0, 0
    fit_all = provider.spec.key == "tfidf"            # fitted models must see the whole corpus at once
    step = len(todo) or 1 if fit_all else chunk
    for k in range(0, len(todo), step):
        batch = todo[k:k + step]
        tag = hashlib.sha256("".join(hashes[i] for i in batch).encode()).hexdigest()[:16]
        f = part / f"{tag}.npy"
        if f.exists():
            resumed += len(batch)
            continue
        V = provider.embed_documents([texts[i] for i in batch], task=task)
        if V.shape != (len(batch), provider.dim) or not np.isfinite(V).all():
            raise ValueError(f"{provider.spec.key} returned a bad batch: shape {V.shape}, finite {bool(np.isfinite(V).all())}")
        np.save(f, V.astype(np.float32))
        (part / f"{tag}.json").write_text(json.dumps(batch))
        encoded += len(batch)
        log(f"  {col.path.name}: {min(k + step, len(todo))}/{len(todo)} encoded")
    meta = provider.get_metadata(task)                                  # the corpus hash exists only after fitting
    out = np.lib.format.open_memmap(col.path / "vectors.tmp.npy", mode="w+", dtype=np.float32, shape=(len(ids), provider.dim))
    row, todo_set = {i: r for r, i in enumerate(ids)}, set(todo)
    for i in ids:
        if i not in todo_set and i in old_rows:
            out[row[i]] = old_V[old_rows[i][0]]
    for f in sorted(part.glob("*.json")):
        V = np.load(f.with_suffix(".npy"))
        for j, i in enumerate(json.loads(f.read_text())):
            if i in todo_set:
                out[row[i]] = V[j]
    out.flush()
    del out, old_V
    (col.path / "vectors.tmp.npy").replace(col.path / "vectors.npy")
    now = datetime.now(UTC).isoformat(timespec="seconds")
    pl.DataFrame({"entity_id": ids, "row": list(range(len(ids))), "input_hash": [hashes[i] for i in ids],
                  "chars": [len(texts[i]) for i in ids]}).with_columns(
        pl.lit(entity_type).alias("entity_type"), pl.lit(source.get("source")).alias("source_id"),
        pl.lit(str(source.get("source_version"))).alias("source_version"), pl.lit(template.key).alias("template"),
        pl.lit(meta["model_id"]).alias("model_id"), pl.lit(meta["revision"]).alias("model_revision"),
        pl.lit(meta["dim"]).alias("dim"), pl.lit(meta["task"]).alias("task"), pl.lit("l2").alias("normalisation"),
        pl.lit(source.get("license_status")).alias("license_status"), pl.lit("semantic_similarity").alias("evidence_status"),
        pl.lit(now).alias("generated"), pl.lit("vectors.npy").alias("vector_ref")).write_parquet(col.path / "meta.parquet")
    shutil.rmtree(part)
    seconds = round(time.time() - t0, 2)
    manifest = {**plan, "space": meta, "template": template.key, "circular_for": list(template.circular_for), "source": source,
                "encoded": encoded, "resumed_from_checkpoint": resumed, "seconds": seconds, "generated": now,
                "per_second": round(encoded / seconds, 1) if seconds and encoded else None,
                "synthetic": provider.spec.synthetic}
    (col.path / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str))
    return manifest


def collections(root: Path | None = None) -> list[Collection]:
    root = root or ROOT
    return [Collection(p) for p in sorted(root.glob("*")) if (p / "manifest.json").exists()] if root.exists() else []


def find(entity_type: str, model: str, template: str | None = None, dim: int | None = None, task: str | None = None,
         root: Path | None = None) -> Collection:
    hits = []
    for c in collections(root):
        e, t, m, d, k = c.path.name.split("__")
        if e == entity_type and m == model and template in (None, t) and dim in (None, int(d)) and task in (None, k):
            hits.append(c)
    if not hits:
        raise FileNotFoundError(f"no embedding collection for {entity_type} / {model}; run `dig embeddings build`")
    if len(hits) > 1:
        raise ValueError("more than one collection matches; give template, dim and task: " + ", ".join(h.path.name for h in hits))
    return hits[0]
