"""Build, inspect and validate embedding collections (the functions behind `dig embeddings ...`)."""
from __future__ import annotations

import json
import os
import resource
from pathlib import Path

import numpy as np

from . import records, store, templates
from .base import ModelUnavailable
from .registry import SPECS, get_provider


def status(root: Path | None = None) -> dict:
    """Models (can each run here?) and collections on disk. Reads only; downloads nothing."""
    models = {}
    for key in SPECS:
        h = get_provider(key).health_check()
        models[key] = {"ok": h["ok"], "reason": h.get("reason"), "license": SPECS[key].license, "gated": SPECS[key].gated,
                       "outputs_shippable": SPECS[key].outputs_shippable, "synthetic": SPECS[key].synthetic}
    cols = []
    for c in store.collections(root):
        m = c.manifest
        cols.append({"collection": c.path.name, "entities": m["entities"], "dim": m["space"]["dim"], "model": m["space"]["model_id"],
                     "revision": m["space"]["revision"], "template": m["template"], "generated": m["generated"],
                     "megabytes": round((c.path / "vectors.npy").stat().st_size / 1e6, 1), "synthetic": m["synthetic"]})
    return {"models": models, "collections": cols}


def download(model: str) -> dict:
    """Fetch a model's weights into the local Hugging Face cache. The only function here that uses the network.
    A gated model needs its terms accepted on the model page and HF_TOKEN in the environment."""
    from ..config import source
    spec = SPECS[model]
    if spec.synthetic or spec.key == "tfidf":
        return {"model": model, "downloaded": False, "reason": "this model has no weights"}
    entry = source(spec.source_key) if spec.source_key else {}
    if entry.get("status") != "ok":
        raise ModelUnavailable(f"{model}: sources.yaml entry {spec.source_key!r} has status {entry.get('status')!r}; "
                               "a model is downloaded only after its licence entry is approved (status: ok)")
    if spec.gated and not os.environ.get("HF_TOKEN"):
        raise ModelUnavailable(f"{model} is gated: accept the terms at https://huggingface.co/{spec.model_id} and set HF_TOKEN")
    from huggingface_hub import snapshot_download
    skip = ["*.onnx", "onnx/*", "openvino/*", "*.gguf", "*.h5", "*.msgpack", "*.ot", "tf_model*", "rust_model*", "flax_model*"]
    path = snapshot_download(spec.model_id, revision=spec.revision, ignore_patterns=skip)
    size = sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())
    return {"model": model, "downloaded": True, "path": path, "megabytes": round(size / 1e6, 1), "revision": spec.revision}


def build(entity_type: str, model: str, template: str | None = None, dim: int | None = None, task: str = "Document",
          device: str | None = None, batch_size: int = 16, max_records: int | None = None, resume: bool = True,
          dry_run: bool = False, root: Path | None = None, precision: str = "auto", log=print) -> dict:
    tpl = templates.get(entity_type, template)
    recs, src = records.load(entity_type, tpl.needs)
    texts, missing = templates.render_all(tpl, recs)
    if not texts:
        raise FileNotFoundError(f"template {tpl.key} found no usable input: it needs {', '.join(tpl.needs) or 'text'} on the records")
    provider = get_provider(model, dim=dim, device=device, batch_size=batch_size, precision=precision)
    if not dry_run:
        h = provider.health_check()
        if not h["ok"]:
            raise ModelUnavailable(f"{model}: {h['reason']}")
    out = store.build(entity_type, tpl, texts, provider, src, task=task, root=root, resume=resume, dry_run=dry_run,
                      max_records=max_records, log=log)
    out["records"], out["without_input"] = len(recs), missing
    out["peak_rss_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    if not dry_run and out.get("encoded"):       # keep the measured cost with the collection (reports/v4/resource_usage.md)
        f = (root or store.ROOT) / out["collection"] / "manifest.json"
        m = json.loads(f.read_text())
        m.update(peak_rss_mb=out["peak_rss_mb"], device=getattr(provider, "device", None) or "cpu", batch_size=batch_size)
        f.write_text(json.dumps(m, indent=1))
    return out


def validate(root: Path | None = None) -> list[dict]:
    """Checks every collection: shape, finite values, unit norm, unique ids, duplicated vectors."""
    out = []
    for c in store.collections(root):
        m, V, meta = c.manifest, c.vectors(), c.meta()
        norms = np.linalg.norm(np.asarray(V[: min(len(V), 50_000)]), axis=1)
        sample = np.asarray(V[: min(len(V), 5000)])
        dup = len(sample) - len(np.unique(np.round(sample, 5), axis=0))
        problems = [w for ok, w in [(V.shape == (m["entities"], m["space"]["dim"]), "shape differs from the manifest"),
                                    (bool(np.isfinite(sample).all()), "non-finite values"),
                                    (bool(np.allclose(norms, 1, atol=1e-3)), "rows are not unit length"),
                                    (meta["entity_id"].n_unique() == meta.height == len(V), "ids and rows do not match")] if not ok]
        out.append({"collection": c.path.name, "rows": len(V), "dim": int(V.shape[1]), "ok": not problems, "problems": problems,
                    "identical_vectors_in_first_5000": int(dup)})
    return out


if __name__ == "__main__":
    print(json.dumps(status(), indent=1))
