"""v4: a 2-D picture of each disease embedding space (UMAP, cosine). `python -m dig.v4.atlas`

A map for browsing. Distances on it are distorted, and cluster shapes depend on the fixed parameters below, so
nothing is measured from the coordinates: the benchmark works in the full space.
Outputs: data/v4/atlas_<model>.parquet (id, x, y) and .json (parameters, model revision).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import polars as pl

from ..embeddings import store
from .similarity import OUT, SEMANTIC_MODELS, TEMPLATE

PARAMS = {"n_neighbors": 15, "min_dist": 0.1, "metric": "cosine", "random_state": 0}


def project(V: np.ndarray) -> np.ndarray:
    import umap
    return umap.UMAP(n_components=2, **PARAMS).fit_transform(np.asarray(V, dtype=np.float32))


def run(models: tuple[str, ...] = SEMANTIC_MODELS, root: Path | None = None, out: Path | None = None, log=print) -> list[dict]:
    out = out or OUT
    out.mkdir(parents=True, exist_ok=True)
    done = []
    for model in models:
        try:
            col = store.find("disease", model, TEMPLATE, root=root)
        except FileNotFoundError:
            continue
        m = col.manifest
        if m.get("synthetic"):
            continue
        f = out / f"atlas_{model}.parquet"
        meta_f = f.with_suffix(".json")
        if f.exists() and meta_f.exists() and json.loads(meta_f.read_text()).get("built_from") == m["generated"]:
            done.append(json.loads(meta_f.read_text()))
            continue
        t0 = time.perf_counter()
        xy = project(col.vectors())
        pl.DataFrame({"id": col.ids(), "x": xy[:, 0], "y": xy[:, 1]}).write_parquet(f)
        meta = {"model": model, "modelId": m["space"]["model_id"], "revision": m["space"]["revision"], "template": m["template"],
                "points": len(xy), "method": "UMAP", "params": PARAMS, "built_from": m["generated"], "synthetic": False,
                "seconds": round(time.perf_counter() - t0, 1)}
        meta_f.write_text(json.dumps(meta, indent=1))
        log(f"  atlas {model}: {len(xy):,} points in {meta['seconds']}s")
        done.append(meta)
    return done


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
