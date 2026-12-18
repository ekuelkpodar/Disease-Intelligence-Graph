"""v4 additions to the web bundle, written under web/public/data/v4/. The static site reads only these files: it never
loads a model and never embeds a query in the browser.

  v4/registry.json.gz        models (with access status and licence), embedding collections, similarity layers, what is
                             pending and why, and the `synthetic` flag the app turns into a banner
  v4/diseases.json.gz        the shared disease list every other file indexes by row: ids, names, category, rare flag
  v4/atlas_<model>.json.gz   a 2-D UMAP of one embedding space (a picture of neighbourhoods, not a measurement)
  v4/layers/<key>.json.gz    one similarity layer: top-k neighbour rows, raw and percentile scores, which diseases have
                             data. The app fuses layers itself with S = sum(w m s) / sum(w m)
  v4/concordance.json.gz     semantic against each network layer: counts by quadrant and a sample of pairs
  v4/benchmark.json.gz       reports/v4/benchmark.json

What may ship (checked here, not left to the caller):
  - a collection or layer from a model whose `outputs_shippable` is not "yes" is refused (EmbeddingGemma for Biomedicine
    is "pending": Ekue has not decided whether its embeddings or neighbour lists may be published);
  - anything marked synthetic is refused by `run()`. Synthetic bundles are written only by `fixture()`, for tests, and
    carry `synthetic: true` in every file;
  - layers come from MONDO (CC BY 4.0) and the committed v1 projections, never from a local-only source; a layer whose
    provenance names one is refused.

`python -m dig.web_v4` (needs `python -m dig.v4.similarity` and, for the atlas, `python -m dig.v4.atlas`).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl

from .config import DATA, REPORTS
from .embeddings import store as estore
from .embeddings.registry import SPECS
from .multiplex.layers import Layer
from .web_entities import OUT, _w

V4OUT = OUT / "v4"
V4DATA = DATA / "v4"
PAIR_SAMPLE = 600        # pairs kept per quadrant and network layer in the concordance file


class NotShippable(ValueError):
    pass


def check_layer(la: Layer) -> None:
    from .store import is_local_only
    prov = json.dumps(la.provenance)
    model = la.key.removeprefix("semantic_") if la.key.startswith("semantic_") else None
    if model is not None:
        spec = SPECS.get(model)
        if spec is None or spec.synthetic:
            raise NotShippable(f"{la.key}: not a registered real model")
        if spec.outputs_shippable != "yes":
            raise NotShippable(f"{la.key}: publishing outputs of {spec.model_id} is not approved (status: {spec.outputs_shippable})")
    for word in prov.replace('"', " ").replace("/", " ").replace("_", " ").split():
        if is_local_only(word.strip(",.:;()")):
            raise NotShippable(f"{la.key}: provenance names a local-only source ({word})")


def models_payload() -> list[dict]:
    built = {}
    for c in estore.collections():
        m = c.manifest
        if not m.get("synthetic"):
            built.setdefault(m["space"]["model_key"], []).append(c.path.name)
    out = []
    for key, s in SPECS.items():
        if s.synthetic:
            continue
        status = "built" if key in built else ("pending model access" if s.gated else "not built")
        out.append({"key": key, "modelId": s.model_id, "revision": s.revision, "license": s.license, "gated": s.gated,
                    "modalities": list(s.modalities), "dim": s.native_dim, "truncateDims": list(s.truncate_dims),
                    "maxTokens": s.max_tokens if s.max_tokens < 10**8 else None, "cutoff": s.knowledge_cutoff,
                    "outputsShippable": s.outputs_shippable, "status": status, "collections": built.get(key, []), "notes": s.notes})
    return out


def collections_payload() -> list[dict]:
    out = []
    for c in estore.collections():
        m = c.manifest
        if m.get("synthetic"):
            continue
        e, _t, model, dim, task = c.path.name.split("__")
        out.append({"name": c.path.name, "entityType": e, "template": m["template"], "model": model, "dim": int(dim), "task": task,
                    "rows": m["entities"], "generated": m["generated"], "source": m["source"]["source"],
                    "sourceVersion": m["source"]["source_version"], "license": m["source"]["license_status"],
                    "circularFor": m.get("circular_for", []), "shippable": m["space"].get("outputs_shippable") == "yes"})
    return out


def diseases_payload(d: pl.DataFrame) -> dict:
    cats = sorted(x for x in d["top_category"].unique().to_list() if x is not None)
    ci = {c: i for i, c in enumerate(cats)}
    return {"ids": d["id"].to_list(), "names": d["name"].to_list(), "cats": cats,
            "cat": [ci.get(c, -1) for c in d["top_category"].to_list()],
            "rare": "".join("1" if r else "0" for r in d["rare"].to_list())}


def layer_payload(la: Layer, synthetic: bool = False) -> dict:
    return {"key": la.key, "label": la.label, "evidence": la.evidence, "k": la.k, "synthetic": synthetic,
            "has": "".join("1" if h else "0" for h in la.has),
            "nbr": la.nbr.ravel().tolist(), "raw": [round(float(x), 4) for x in la.raw.ravel()],
            "norm": [round(float(x), 4) for x in la.norm.ravel()], "provenance": la.provenance}


def layer_entry(la: Layer) -> dict:
    s = la.summary()
    return {"key": la.key, "label": la.label, "evidence": la.evidence, "k": la.k, "withData": s["diseases_with_data"],
            "pairs": s["pairs"], "measure": s.get("measure"), "source": s.get("source"), "weight": s.get("weight"),
            "model": s.get("model_id"), "revision": s.get("revision"), "template": s.get("template"),
            "availability": s.get("availability"), "file": f"v4/layers/{la.key}.json.gz"}


def concordance_payload(pairs: dict[str, pl.DataFrame], summaries: dict, row: dict[str, int], semantic: str, thresholds: dict,
                        seed: int = 0) -> dict:
    out = {"semantic": semantic, "thresholds": thresholds, "layers": {},
           "reading": {"A": "high in both", "B": "high semantic, low network", "C": "low semantic, high network", "D": "low in both"}}
    for key, df in pairs.items():
        keep = []
        for q in "ABCD":
            part = df.filter(pl.col("quadrant") == q)
            if part.height > PAIR_SAMPLE:
                part = part.sample(PAIR_SAMPLE, seed=seed)
            keep.append(part)
        s = pl.concat(keep)
        out["layers"][key] = {"summary": summaries.get(key), "sampled": s.height, "total": df.height,
                              "cols": ["a", "b", "semantic", "network", "origin", "quadrant", "approx"],
                              "pairs": [[row[a], row[b], round(x, 4), round(y, 4), o, q, int(ap)]
                                        for a, b, x, y, o, q, ap in s.iter_rows()]}
    return out


def atlas_payload(df: pl.DataFrame, row: dict[str, int], meta: dict) -> dict:
    df = df.filter(pl.col("id").is_in(list(row)))
    return {**meta, "rows": [row[i] for i in df["id"]], "x": [round(float(v), 3) for v in df["x"]],
            "y": [round(float(v), 3) for v in df["y"]]}


def run(log=print) -> dict:
    from .v4 import similarity as sim
    from .v4 import truth
    sp = REPORTS / "v4" / "similarity.json"
    if not sp.exists():
        raise FileNotFoundError("reports/v4/similarity.json is missing: run `python -m dig.v4.similarity` first")
    summary = json.loads(sp.read_text())
    d = truth.diseases()
    ids, layers = sim.load_all()
    row = {x: i for i, x in enumerate(ids)}
    report: dict = {"generated": datetime.now(UTC).isoformat(timespec="seconds"), "files": {}, "refused": []}
    report["files"]["v4/diseases.json.gz"] = _w(V4OUT / "diseases.json.gz", diseases_payload(d))
    shipped = []
    for la in layers:
        try:
            check_layer(la)
        except NotShippable as e:
            report["refused"].append(str(e))
            continue
        report["files"][f"v4/layers/{la.key}.json.gz"] = _w(V4OUT / "layers" / f"{la.key}.json.gz", layer_payload(la))
        shipped.append(la)
    keys = {la.key for la in shipped}
    atlases = []
    for p in sorted(V4DATA.glob("atlas_*.parquet")):
        model = p.stem.removeprefix("atlas_")
        if f"semantic_{model}" not in keys:
            continue
        meta = json.loads(p.with_suffix(".json").read_text())
        f = f"v4/atlas_{model}.json.gz"
        report["files"][f] = _w(V4OUT / f"atlas_{model}.json.gz", atlas_payload(pl.read_parquet(p), row, meta))
        atlases.append({"model": model, "file": f, "points": meta["points"]})
    sem = summary.get("primary_semantic")
    if sem in keys:
        pairs = {p.stem.removeprefix("concordance_"): pl.read_parquet(p) for p in sorted(V4DATA.glob("concordance_*.parquet"))
                 if p.stem.removeprefix("concordance_") in keys}
        report["files"]["v4/concordance.json.gz"] = _w(V4OUT / "concordance.json.gz", concordance_payload(
            pairs, summary["concordance"].get(sem, {}), row, sem, summary["thresholds"]))
    bp = REPORTS / "v4" / "benchmark.json"
    if bp.exists():
        report["files"]["v4/benchmark.json.gz"] = _w(V4OUT / "benchmark.json.gz", json.loads(bp.read_text()))
    registry = {"generated": report["generated"], "synthetic": False, "diseases": len(ids), "source": "MONDO " + str(d["source_version"][0]),
                "models": models_payload(), "collections": collections_payload(), "layers": [layer_entry(la) for la in shipped],
                "pendingLayers": summary.get("pending_layers", []) + [{"key": r.split(":")[0], "status": "Not approved for publication",
                                                                        "reason": r} for r in report["refused"]],
                "atlases": atlases, "concordance": "v4/concordance.json.gz" in report["files"],
                "benchmark": "v4/benchmark.json.gz" in report["files"], "coverage": summary.get("coverage"),
                "participation": summary.get("participation"), "fusion": "S = sum(w m s) / sum(w m); coverage = sum(w m) / sum(w)"}
    report["files"]["v4/registry.json.gz"] = _w(V4OUT / "registry.json.gz", registry)
    report["bytes"] = sum(report["files"].values())
    (REPORTS / "v4").mkdir(parents=True, exist_ok=True)
    (REPORTS / "v4" / "web_export.json").write_text(json.dumps(report, indent=1))
    log(f"v4 bundle: {len(report['files'])} files, {report['bytes'] / 1e6:.1f} MB; refused: {len(report['refused'])}")
    return report


# ------------------------------------------------------------------ synthetic fixture for the app's tests
FIXTURE_GROUPS = {"alpha": ["alpha syndrome type 1", "alpha syndrome type 2", "alpha syndrome type 3", "alpha dystrophy"],
                  "beta": ["beta fever", "beta fever, chronic", "beta rash", "beta arthritis"],
                  "gamma": ["gamma myopathy", "gamma myopathy, late onset", "gamma neuropathy", "gamma anaemia"]}


def fixture(out: Path) -> dict:
    """A small bundle of invented diseases for the Playwright specs: files named as the e2e fixture server expects
    (`v4__registry.json` ...). Every file says `synthetic: true`; the vectors come from the hashing test provider."""
    from .embeddings.registry import get_provider
    from .multiplex import concordance as cc
    from .multiplex.layers import from_edges, from_vectors
    names = [n for g in FIXTURE_GROUPS.values() for n in g]
    ids = [f"MONDO:999{i:04d}" for i in range(1, len(names) + 1)]
    cat = [g for g, v in FIXTURE_GROUPS.items() for _ in v]
    d = pl.DataFrame({"id": ids, "name": names, "top_category": cat, "rare": [i % 2 == 0 for i in range(len(ids))]})
    prov = get_provider("hashing-fixture")
    V = prov.embed_documents(names)
    sem = from_vectors("semantic_fixture", "Text similarity (synthetic fixture)", ids, ids, V, 5, {"model_id": "dig/hashing-fixture"})
    genes = from_edges("genes", "Shared causal genes", ids, [(ids[0], ids[1], 2.0), (ids[1], ids[2], 1.0), (ids[4], ids[9], 1.0),
                                                              (ids[8], ids[9], 3.0)], 5, "curated", {"source": "synthetic"})
    phen = from_edges("phenotypes", "Shared phenotypes", ids, [(ids[0], ids[3], 0.9), (ids[4], ids[5], 0.8), (ids[5], ids[6], 0.5),
                                                               (ids[0], ids[8], 0.4)], 5, "mixed", {"source": "synthetic"})
    layers = [sem, genes, phen]
    row = {x: i for i, x in enumerate(ids)}
    pairs = {la.key: cc.concordance_pairs(sem, la, background=20) for la in (genes, phen)}
    summ = {k: cc.summary(p, sem, by) for (k, p), by in zip(pairs.items(), (genes, phen), strict=True)}
    rng = np.random.default_rng(0)
    xy = pl.DataFrame({"id": ids, "x": rng.normal(size=len(ids)) + np.repeat([0, 5, 10], 4), "y": rng.normal(size=len(ids))})
    files = {
        "v4__diseases.json": diseases_payload(d),
        "v4__atlas_fixture.json": atlas_payload(xy, row, {"model": "fixture", "points": len(ids), "synthetic": True,
                                                          "method": "random points, for tests"}),
        "v4__concordance.json": {**concordance_payload(pairs, summ, row, sem.key, {"semantic": 0.5, "network": 0.5}), "synthetic": True},
        "v4__benchmark.json": fixture_benchmark(),
        "v4__registry.json": {
            "generated": "2026-01-01T00:00:00+00:00", "synthetic": True, "diseases": len(ids), "source": "synthetic fixture",
            "models": [{"key": "fixture", "modelId": "dig/hashing-fixture", "revision": "1", "license": "n/a", "gated": False,
                        "modalities": ["text"], "dim": 64, "truncateDims": [], "maxTokens": None, "cutoff": None,
                        "outputsShippable": "no", "status": "built", "collections": ["disease__name__fixture__64__document"],
                        "notes": "Test fixture. Not a biomedical model."},
                       {"key": "embeddinggemma-biomed", "modelId": "google/embeddinggemma-biomed", "revision": "0000000", "gated": True,
                        "license": "Health AI Developer Foundations Terms of Use", "modalities": ["text", "image", "single_cell"],
                        "dim": 768, "truncateDims": [512, 256], "maxTokens": 8192, "cutoff": None, "outputsShippable": "pending",
                        "status": "pending model access", "collections": [], "notes": "Gated: terms must be accepted."}],
            "collections": [{"name": "disease__name__fixture__64__document", "entityType": "disease", "template": "disease/name@1",
                             "model": "fixture", "dim": 64, "task": "document", "rows": len(ids),
                             "generated": "2026-01-01T00:00:00+00:00", "source": "synthetic", "sourceVersion": "0",
                             "license": "n/a", "circularFor": [], "shippable": False}],
            "layers": [layer_entry(la) for la in layers],
            "pendingLayers": [{"key": "semantic_embeddinggemma-biomed", "status": "Pending model access",
                               "reason": "no embedding collection has been built for this model"}],
            "atlases": [{"model": "fixture", "file": "v4/atlas_fixture.json.gz", "points": len(ids)}],
            "concordance": True, "benchmark": True,
            "coverage": {"network_layers": 2, "diseases_by_number_of_network_layers_with_data": {"0": 3, "1": 5, "2": 4}},
            "participation": None, "fusion": "S = sum(w m s) / sum(w m); coverage = sum(w m) / sum(w)"},
    }
    for la in layers:
        files[f"v4__layers__{la.key}.json"] = layer_payload(la, synthetic=True)
    out.mkdir(parents=True, exist_ok=True)
    for name, obj in files.items():
        (out / name).write_text(json.dumps(obj, separators=(",", ":"), default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return {"files": sorted(files), "diseases": len(ids)}


def fixture_benchmark() -> dict:
    """Shaped like reports/v4/benchmark.json, with invented numbers, marked as fixture-only."""
    def ci(m):
        return {"mean": m, "lo": round(m - 0.05, 3), "hi": round(m + 0.05, 3), "n": 12}
    return {"synthetic": True, "generated": "2026-01-01T00:00:00+00:00",
            "status_labels": ["Completed on real data", "Completed on synthetic fixtures", "Partially completed", "Pending data",
                              "Pending model access", "Failed", "Inconclusive"],
            "parameters": {"k_neighbours": 5, "k_eval": 3, "template": "disease/name@1", "bootstrap": 10, "seed": 0, "baseline": "tfidf"},
            "dataset": {"source": "synthetic fixture", "diseases": 12},
            "models": {"tfidf": {"model_id": "dig/tfidf-svd", "status": "Completed on synthetic fixtures", "license": "n/a",
                                 "knowledge_cutoff": None, "gated": False},
                       "fixture": {"model_id": "dig/hashing-fixture", "status": "Completed on synthetic fixtures", "license": "n/a",
                                   "knowledge_cutoff": None, "gated": False},
                       "embeddinggemma-biomed": {"model_id": "google/embeddinggemma-biomed", "status": "Pending model access",
                                                 "reason": "gated model; no weights were available", "gated": True,
                                                 "license": "Health AI Developer Foundations Terms of Use", "knowledge_cutoff": None}},
            "tasks": {"category": {"description": "Share of nearest neighbours in the same category.", "caveat": "Fixture numbers.",
                                   "status": "Completed on synthetic fixtures", "queries": 12,
                                   "metrics": {"purity": {"random": ci(0.3), "tfidf": ci(0.6), "fixture": ci(0.7)}}},
                      "sibling": {"description": "Retrieval of siblings.", "caveat": "Fixture numbers.",
                                  "status": "Completed on synthetic fixtures", "queries": 10,
                                  "metrics": {"precision": {"random": ci(0.1), "tfidf": ci(0.5), "fixture": ci(0.45)},
                                              "mrr": {"random": ci(0.2), "tfidf": ci(0.7), "fixture": ci(0.65)}}}},
            "paired": [{"metric": "category/purity", "a": "fixture", "b": "tfidf", "mean": 0.1, "lo": 0.02, "hi": 0.18, "n": 12, "verdict": "better"},
                       {"metric": "sibling/precision", "a": "fixture", "b": "tfidf", "mean": -0.05, "lo": -0.12, "hi": 0.03, "n": 10,
                        "verdict": "no difference shown"}],
            "experiments": [{"name": "disease neighbour benchmark", "status": "Completed on synthetic fixtures"},
                            {"name": "EmbeddingGemma for Biomedicine against the baselines", "status": "Pending model access"},
                            {"name": "literature retrieval", "status": "Pending data", "reason": "no corpus"}],
            "leakage": {"time_split": "No prospective task was run.", "tasks": {"category": "Fixture."},
                        "models": {"fixture": {"knowledge_cutoff": "not published", "treated_as": "fixture"}}},
            "index": {"status": "Completed on synthetic fixtures", "rows": 12, "dim": 64,
                      "exact": {"kind": "exact", "ms_per_query": 0.1, "recall_vs_exact": 1.0}},
            "resources": {"builds": [], "note": "Fixture."}}


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
