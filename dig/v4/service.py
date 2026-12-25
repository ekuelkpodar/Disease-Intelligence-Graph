"""v4: what the CLI and the optional API share. Everything reads local files; nothing here downloads or calls out.

`searcher()` builds a hybrid search over the entities this machine has tables for. A model embeds the query only when
its weights are already in the local cache; otherwise the search is lexical and the result says so.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from ..embeddings import records, store
from ..embeddings.base import ModelUnavailable
from ..embeddings.registry import SPECS, get_provider
from ..multiplex import fusion
from ..semantic.search import HybridSearch
from ..vectorstore.local import open_index

ENTITY_TYPES = ("disease", "gene")


def entities() -> tuple[list[dict], list[str]]:
    """(entity records for the lexical index, entity types that could not be loaded)."""
    out, missing = [], []
    for t in ENTITY_TYPES:
        try:
            recs, src = records.load(t, ())
        except FileNotFoundError:
            missing.append(t)
            continue
        for r in recs:
            out.append({"id": r["id"], "type": t, "name": r.get("name") or r.get("symbol"), "symbol": r.get("symbol"),
                        "synonyms": r.get("synonyms") or [], "definition": r.get("definition") or r.get("summary"),
                        "source": src["source"]})
    return out, missing


def searcher(model: str | None = None, root: Path | None = None, kind: str = "exact") -> tuple[HybridSearch, dict]:
    """A HybridSearch and a note on what it can do. `model=None`: lexical only."""
    ents, missing = entities()
    info: dict = {"entities": len(ents), "missing_entity_types": missing, "model": model, "semantic": False}
    if model is None:
        return HybridSearch(ents), {**info, "reason": "no model requested: identifier, name and keyword search only"}
    if model not in SPECS:
        raise KeyError(f"unknown model {model!r}; known: {', '.join(SPECS)}")
    indexes = {}
    for t in ENTITY_TYPES:
        try:
            indexes[t] = open_index(_default_collection(t, model, root), kind=kind)
        except FileNotFoundError:
            continue
    if not indexes:
        return HybridSearch(ents), {**info, "reason": f"no embedding collection exists for {model}"}
    provider = get_provider(model)             # never downloads: weights must already be in the local cache
    h = provider.health_check()
    if not h["ok"]:
        return HybridSearch(ents, indexes), {**info, "indexes": sorted(indexes), "reason": f"the query cannot be embedded: {h['reason']}"}
    return HybridSearch(ents, indexes, provider), {**info, "indexes": sorted(indexes), "semantic": True}


def _default_collection(entity_type: str, model: str, root: Path | None):
    from ..embeddings import templates
    return store.find(entity_type, model, templates.get(entity_type, None).name, root=root)


@lru_cache(maxsize=2)
def layers(exact: bool = False):
    """`exact=True` also restores what can recompute a pair outside the top-k lists (dig/v4/similarity.py, `reattach`)."""
    from . import similarity
    return similarity.load_all(exact=exact)


def compare(a: str, b: str, weights: dict[str, float] | None = None, semantic: str | None = None) -> dict:
    """Per-layer and fused similarity of two diseases. Only one semantic layer takes part (never two models at once).
    The top-level keys are the first published rule (dig-fusion/1) and are kept as they were; `comparison` holds the
    same pair under dig-comparison/2 (dig/multiplex/comparison.py), with every exclusion and its reason."""
    from ..multiplex import comparison
    ids, las = layers(True)
    row = {x: i for i, x in enumerate(ids)}
    for x in (a, b):
        if x not in row:
            raise KeyError(f"{x} is not a disease in this build")
    las = _one_semantic(las, semantic)
    out = fusion.compare(las, row[a], row[b], weights)
    out["method"] = comparison.LEGACY_METHOD
    out["comparison"] = comparison.compare_pair(las, row[a], row[b], weights)
    out["evidence"] = {la.key: la.evidence for la in las}
    out["note"] = "Text similarity is not evidence of a biological relationship; a missing layer is not a zero."
    return out


def neighbours(a: str, k: int = 20, weights: dict[str, float] | None = None, semantic: str | None = None, method: str = "fused") -> dict:
    ids, las = layers()
    row = {x: i for i, x in enumerate(ids)}
    if a not in row:
        raise KeyError(f"{a} is not a disease in this build")
    las = _one_semantic(las, semantic)
    rows = fusion.rank_fusion(las, row[a], k) if method == "rrf" else fusion.fused_neighbours(las, row[a], weights, k)
    for r in rows:
        r.pop("row", None)
    return {"id": a, "method": method, "layers": [la.key for la in las], "neighbours": rows,
            "weights_are": "exploratory (chosen by hand, not validated)" if weights else "equal"}


def _one_semantic(las, semantic: str | None):
    sem = [la for la in las if la.key.startswith("semantic_")]
    if not sem:
        return las
    from .similarity import PRIMARY_SEMANTIC
    want = semantic or (f"semantic_{PRIMARY_SEMANTIC}" if any(la.key == f"semantic_{PRIMARY_SEMANTIC}" for la in sem) else sem[0].key)
    if all(la.key != want for la in sem):
        raise KeyError(f"no layer {want}; semantic layers here: {', '.join(la.key for la in sem)}")
    return [la for la in las if not la.key.startswith("semantic_") or la.key == want]


def embed_health() -> dict:
    out = {}
    for key in SPECS:
        try:
            out[key] = get_provider(key).health_check()
        except ModelUnavailable as e:
            out[key] = {"ok": False, "reason": str(e)}
    return out
