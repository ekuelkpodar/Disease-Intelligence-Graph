"""v4: the disease similarity layers that can be built on this machine, kept one by one, and how they relate.

Layers (each a top-K neighbour graph over all MONDO diseases; dig/multiplex/layers.py):

  semantic_<model>   cosine between text embeddings of the disease's name, definition and synonyms. Evidence type
                     `semantic_similarity`: it says the descriptions read alike, nothing more.
  ontology           Jaccard of MONDO ancestor sets (self included; ancestors with more than MAX_DESC descendants are
                     left out, because a class that holds thousands of diseases says nothing about a pair).
  genes, gwas, phenotypes, drugs, pathways
                     the v1 diseasome projections committed in reports/netsci/projection_*.parquet (built from the
                     full graph by dig/netsci/diseasome.py, each already cut at its own threshold). A disease that
                     does not appear in a projection table is treated as having NO DATA in that layer, never as zero:
                     the tables do not say which diseases had data and no pair above the threshold.

Nothing here is tuned: K, MAX_DESC and the quadrant thresholds are fixed constants. The fused score uses equal weights
unless a caller passes others, and hand-chosen weights are labelled exploratory wherever they are shown.

Outputs: data/v4/layers/<key>.npz (+ .json), data/v4/concordance_<layer>.parquet, reports/v4/similarity.json.
`python -m dig.v4.similarity`
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl

from ..config import DATA, REPORTS
from ..digest import ordering_digest
from ..embeddings import store
from ..embeddings.registry import SPECS
from ..multiplex import concordance as cc
from ..multiplex import metrics
from ..multiplex.layers import Layer, from_edges, from_sets, from_vectors, vector_exact
from . import truth

K = 20
MAX_DESC = 200
TEMPLATE = "definition_synonyms"
SEMANTIC_MODELS = ("pubmedbert", "sapbert", "tfidf", "embeddinggemma-biomed")
PRIMARY_SEMANTIC = "pubmedbert"          # the model the concordance view uses until another one has been evaluated
PROJECTIONS = {
    # key: (file stem, label, evidence, what the weight is)
    "genes": ("genes", "Shared causal genes", "curated", "number of shared CAUSED_BY_GENE genes"),
    "gwas": ("gwas", "Shared GWAS genes", "statistical", "cosine of GWAS gene sets (locus-to-gene score above the v1 cut)"),
    "phenotypes": ("symptoms", "Shared phenotypes", "mixed",
                   "cosine of HPO phenotype profiles propagated up the ontology; curated and text-mined links were not separated in v1"),
    "drugs": ("drugs", "Shared approved drugs", "curated", "number of shared curated TREATED_BY drugs"),
    "pathways": ("pathways", "Shared pathways", "curated", "cosine of Reactome pathway profiles of the diseases' genes"),
}
# What a pair of two covered diseases outside a v1 projection table means (dig/netsci/diseasome.py, `project`):
# genes and drugs are count layers and the table holds every pair with a count >= 1, so such a pair shares nothing
# (a measured zero); the other tables kept pairs with an IDF-cosine >= COS_MIN = 0.3, so such a pair is below 0.3.
SHARE_LAYERS = ("genes", "drugs")
PROJECTION_CUTOFF = 0.3
OUT = DATA / "v4"
NETSCI = REPORTS / "netsci"


def semantic_layer(ids: list[str], model: str, root: Path | None = None) -> Layer:
    col = store.find("disease", model, TEMPLATE, root=root)
    m = col.manifest
    if m.get("synthetic"):
        raise ValueError(f"{col.path.name} is a synthetic fixture collection and cannot be a layer")
    return from_vectors(f"semantic_{model}", f"Text similarity ({model})", ids, col.ids(), col.vectors(), K,
                        {"model_id": m["space"]["model_id"], "revision": m["space"]["revision"], "dim": m["space"]["dim"],
                         "template": m["template"], "collection": col.path.name, "source": "MONDO text"})


def ontology_layer(ids: list[str]) -> Layer:
    """Jaccard of filtered ancestor sets. The layer keeps its feature matrix (`features`), so the exporter can ship
    the sets and the browser can compute the exact value of a pair outside both top-k lists."""
    anc = truth.ancestors(truth.parents())
    n_desc: dict[str, int] = {}
    for a in anc.values():
        for x in a:
            n_desc[x] = n_desc.get(x, 0) + 1
    sets = {d: {d} | {a for a in anc.get(d, ()) if n_desc[a] <= MAX_DESC} for d in ids}
    return from_sets("ontology", "MONDO ancestry", ids, sets, K, "ontology",
                     {"source": "MONDO IS_A", "max_descendants_of_a_shared_class": MAX_DESC, "min_shared": 2}, min_shared=2)


def projection_layer(ids: list[str], key: str, src: Path | None = None) -> Layer:
    stem, label, evidence, what = PROJECTIONS[key]
    p = (src or NETSCI) / f"projection_{stem}.parquet"
    if not p.exists():
        raise FileNotFoundError(f"{p.name} is missing (make analyze)")
    e = pl.read_parquet(p)
    share = key in SHARE_LAYERS
    return from_edges(key, label, ids, list(e.select("a", "b", "weight").iter_rows()), K, evidence,
                      {"source": f"reports/netsci/{p.name}", "weight": what, "pairs_in_table": e.height,
                       "availability": "diseases that appear in the table"},
                      outside_table="zero" if share else "below_cutoff", cutoff=1.0 if share else PROJECTION_CUTOFF)


def build_layers(root: Path | None = None, log=print) -> tuple[list[str], list[Layer], list[dict]]:
    ids = truth.diseases()["id"].to_list()
    layers, pending = [], []
    for model in SEMANTIC_MODELS:
        try:
            layers.append(semantic_layer(ids, model, root))
        except FileNotFoundError:
            spec = SPECS[model]
            pending.append({"key": f"semantic_{model}", "status": "Pending model access" if spec.gated else "Pending data",
                            "reason": "no embedding collection has been built for this model"})
    layers.append(ontology_layer(ids))
    for key in PROJECTIONS:
        try:
            layers.append(projection_layer(ids, key))
        except FileNotFoundError as e:
            pending.append({"key": key, "status": "Pending data", "reason": str(e)})
    for la in layers:
        log(f"  {la.key}: {int(la.has.sum()):,} diseases with data, {len(la.edges()):,} pairs")
    return ids, layers, pending


_SUMMARY_KEYS = ("key", "label", "evidence", "k", "diseases_with_data", "diseases", "pairs", "absent_means", "outside_table",
                 "cutoff", "table_pairs", "ids_digest")


def save(la: Layer, out: Path) -> None:
    """The layer's arrays, its full pair table when it has one, and the digest of the disease order it was built on."""
    out.mkdir(parents=True, exist_ok=True)
    arrays = {"nbr": la.nbr, "raw": la.raw, "has": la.has}
    if la.table is not None:
        keys = sorted(la.table)
        arrays |= {"ti": np.array([a for a, _ in keys], dtype=np.int32), "tj": np.array([b for _, b in keys], dtype=np.int32),
                   "tw": np.array([la.table[x] for x in keys], dtype=np.float32)}
    np.savez_compressed(out / f"{la.key}.npz", **arrays)
    (out / f"{la.key}.json").write_text(json.dumps({**la.summary(), "ids_digest": ordering_digest(la.ids)}, indent=1))


def load(ids: list[str], key: str, out: Path | None = None) -> Layer:
    """A saved layer. A file written before the pair contract has no digest, table or coverage meaning: it loads with
    the legacy reading (absent = unknown for a projection, nothing recomputable). A file whose digest does not match
    `ids` is refused: its rows would name other diseases."""
    out = out or OUT / "layers"
    z = np.load(out / f"{key}.npz")
    s = json.loads((out / f"{key}.json").read_text())
    if s.get("ids_digest") not in (None, ordering_digest(ids)):
        raise ValueError(f"{key}: built on a different disease order (digest {s['ids_digest'][:12]}); rebuild with `make v4-similarity`")
    prov = {k: v for k, v in s.items() if k not in _SUMMARY_KEYS}
    table = {(int(a), int(b)): float(w) for a, b, w in zip(z["ti"], z["tj"], z["tw"], strict=True)} if "ti" in z.files else None
    legacy_projection = "absent_means" not in s and key in PROJECTIONS
    return Layer(key, s["label"], s["evidence"], ids, z["nbr"], z["raw"], z["has"], prov,
                 absent_means=s.get("absent_means", "unknown" if legacy_projection else "absent"), table=table,
                 outside_table=s.get("outside_table", "unknown"), cutoff=s.get("cutoff"))


def reattach(la: Layer, root: Path | None = None) -> Layer:
    """Give a loaded layer back what `save` does not store: the exact callback of a vector layer (from its embedding
    collection) and the feature matrix and exact Jaccard of the ontology layer (rebuilt from MONDO). A layer whose
    source is not on this machine is returned unchanged, so its pairs outside the top-k lists stay `not_computed`."""
    if la.key.startswith("semantic_"):
        try:
            col = store.find("disease", la.key.removeprefix("semantic_"), TEMPLATE, root=root)
        except FileNotFoundError:
            return la
        la.exact = vector_exact(la.ids, col.ids(), col.vectors())
    elif la.key == "ontology":
        fresh = ontology_layer(la.ids)
        la.exact, la.features = fresh.exact, fresh.features
    return la


def load_all(out: Path | None = None, exact: bool = False) -> tuple[list[str], list[Layer]]:
    out = out or OUT / "layers"
    ids = truth.diseases()["id"].to_list()
    layers = [load(ids, p.stem, out) for p in sorted(out.glob("*.json"))]
    return ids, [reattach(la) for la in layers] if exact else layers


def run(log=print) -> dict:
    ids, layers, pending = build_layers(log=log)
    for la in layers:
        save(la, OUT / "layers")
    by = {la.key: la for la in layers}
    network = [la for la in layers if not la.key.startswith("semantic_")]
    sem_keys = [la.key for la in layers if la.key.startswith("semantic_")]
    res: dict = {"generated": datetime.now(UTC).isoformat(timespec="seconds"), "k": K, "diseases": len(ids),
                 "layers": [la.summary() for la in layers], "pending_layers": pending,
                 "overlap": [metrics.layer_overlap(a, b) for i, a in enumerate(layers) for b in layers[i + 1:]],
                 "thresholds": {"semantic": 0.5, "network": 0.5, "scale": "percentile among each layer's stored pairs"},
                 "concordance": {}}
    part = metrics.participation(network)
    ok = np.isfinite(part)
    res["participation"] = {"layers": [la.key for la in network], "diseases_with_a_neighbour": int(ok.sum()),
                            "mean": float(part[ok].mean()) if ok.any() else None,
                            "share_in_one_layer_only": float((part[ok] == 0).mean()) if ok.any() else None}
    n_layers = np.sum([la.has for la in network], axis=0)
    res["coverage"] = {"network_layers": len(network),
                       "diseases_by_number_of_network_layers_with_data": {str(i): int((n_layers == i).sum()) for i in range(len(network) + 1)}}
    for sk in sem_keys:
        res["concordance"][sk] = {}
        for net in network:
            pairs = cc.concordance_pairs(by[sk], net)
            res["concordance"][sk][net.key] = cc.summary(pairs, by[sk], net)
            if sk == f"semantic_{PRIMARY_SEMANTIC}":
                pairs.write_parquet(OUT / f"concordance_{net.key}.parquet")
    res["primary_semantic"] = f"semantic_{PRIMARY_SEMANTIC}" if f"semantic_{PRIMARY_SEMANTIC}" in by else None
    (REPORTS / "v4").mkdir(parents=True, exist_ok=True)
    (REPORTS / "v4" / "similarity.json").write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    r = run()
    print(json.dumps({"layers": [x["key"] for x in r["layers"]], "pending": [x["key"] for x in r["pending_layers"]]}, indent=1))
