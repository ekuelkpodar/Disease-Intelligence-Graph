"""Hybrid search over entities, with a reason attached to every result.

Methods, each producing its own ranked list:
  identifier   the query is an entity id (MONDO:0005148): that entity, always first;
  exact        the query equals a name, symbol or synonym;
  keyword      BM25 over names, synonyms and definitions;
  semantic     cosine between the query's embedding and entity embeddings (only when a model that can embed the query
               is loaded; the static site has none, and says so);
  graph        entities linked in the graph to an exact match (optional adjacency).
Lists are merged by reciprocal rank fusion (or weighted ranks). Exact identifier and exact name matches are pinned
to the top whatever the fusion says.

What a result is: a search hit. "semantic" means the text is similar; "graph" means a stored relation exists, with its
evidence type. Neither is a new biological claim.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..embeddings.base import BiomedicalEmbeddingProvider, ModelUnavailable
from .lexical import LexicalIndex
from .ranking import graph_rerank, weighted_ranks

BASIS = {"identifier": "identifier match", "exact": "name match", "keyword": "shared words", "semantic": "semantic similarity (text)",
         "graph": "stored graph relation"}


@dataclass
class Edge:
    other: str
    predicate: str
    evidence_type: str
    sources: list[str] = field(default_factory=list)


class HybridSearch:
    def __init__(self, entities: list[dict], indexes: dict[str, object] | None = None,
                 provider: BiomedicalEmbeddingProvider | None = None, edges: dict[str, list[Edge]] | None = None):
        """`indexes`: entity type -> vector index (dig.vectorstore) built with `provider`'s model for retrieval documents."""
        self.lex = LexicalIndex(entities)
        self.indexes, self.provider, self.edges = indexes or {}, provider, edges or {}

    def _semantic(self, q: str, types: set[str] | None, limit: int, where: dict | None):
        if not self.indexes:
            return [], "no vector index is loaded"
        if self.provider is None:
            return [], "no embedding model is loaded, so the query cannot be embedded (keyword search only)"
        try:
            Q = self.provider.embed_queries([q])
        except ModelUnavailable as e:
            return [], str(e)
        hits = []
        for t, ix in self.indexes.items():
            if types is None or t in types:
                hits += ix.search(Q, limit, where=where if where and ix.attrs is not None else None,
                                  query_space=self.provider.get_metadata("Document"))[0]
        return sorted(hits, key=lambda h: -h[1])[:limit], None

    def search(self, query: str, limit: int = 20, types: set[str] | None = None, where: dict | None = None,
               weights: dict[str, float] | None = None, min_similarity: float | None = None,
               evidence: set[str] | None = None) -> dict:
        """`types` filters entity types, `where` filters vector-index metadata, `evidence` keeps graph links of those
        evidence types, `min_similarity` drops semantic hits below a cosine."""
        q = query.strip()
        lists: dict[str, list[str]] = {}
        notes: dict[str, str] = {}
        detail: dict[str, dict] = {}

        def keep(i):
            return types is None or self.lex.by_id.get(i, {}).get("type") in types
        ident = self.lex.identifier(q)
        if ident:
            lists["identifier"] = [ident]
        ex = [(i, f) for i, f in self.lex.exact(q) if keep(i)]
        if ex:
            lists["exact"] = [i for i, _ in ex]
            for i, f in ex:
                detail.setdefault(i, {})["exact_field"] = f
        kw = self.lex.bm25(q, 3 * limit, types)
        if kw:
            lists["keyword"] = [i for i, _ in kw]
        sem, why = self._semantic(q, types, 3 * limit, where)
        if why:
            notes["semantic"] = why
        sem = [(i, s) for i, s in sem if min_similarity is None or s >= min_similarity]
        if sem:
            lists["semantic"] = [i for i, _ in sem]
            for i, s in sem:
                detail.setdefault(i, {})["cosine"] = round(s, 4)
        anchors = ([ident] if ident else []) + [i for i, _ in ex[:3]]
        adjacency: dict[str, set[str]] = {}
        for a in anchors:
            for e in self.edges.get(a, []):
                if (evidence is None or e.evidence_type in evidence) and keep(e.other):
                    adjacency.setdefault(a, set()).add(e.other)
                    detail.setdefault(e.other, {}).setdefault("relations", []).append(
                        {"with": a, "predicate": e.predicate, "evidence_type": e.evidence_type, "sources": e.sources})
        if adjacency:
            lists["graph"] = sorted({o for nb in adjacency.values() for o in nb})
        ranked = graph_rerank(weighted_ranks(lists, weights or {}), adjacency, anchors)
        pinned = [i for i in dict.fromkeys(lists.get("identifier", []) + lists.get("exact", []))]
        order = pinned + [r for r in ranked if r[0] not in set(pinned)]
        by_id = {r[0]: r for r in ranked}
        results = []
        for item in order[:limit]:
            i = item if isinstance(item, str) else item[0]
            _, score, ranks, _via = by_id[i]
            e, d = self.lex.by_id.get(i, {"id": i}), detail.get(i, {})
            methods = sorted(ranks, key=lambda m: ranks[m])
            results.append({"id": i, "name": e.get("name"), "type": e.get("type"), "score": round(score, 6),
                            "methods": {m: ranks[m] for m in methods},
                            "why": "; ".join(f"{BASIS[m]} (rank {ranks[m]})" for m in methods),
                            "basis": "evidence-backed relation" if "graph" in ranks else
                                     "identity" if {"identifier", "exact"} & set(ranks) else
                                     "semantic similarity only" if "semantic" in ranks else "word match",
                            "cosine": d.get("cosine"), "relations": d.get("relations", []), "exact_field": d.get("exact_field"),
                            "source": e.get("source")})
        return {"query": q, "results": results, "methods_used": sorted(lists), "notes": notes,
                "model": self.provider.get_metadata("Document") if self.provider and "semantic" in lists else None,
                "fusion": "weighted reciprocal ranks (exploratory weights)" if weights else "reciprocal rank fusion"}
