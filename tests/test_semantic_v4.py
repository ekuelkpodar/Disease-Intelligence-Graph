"""v4 hybrid search on a tiny synthetic set of entities (hashing fixture for the vector side)."""
import polars as pl
import pytest

from dig.embeddings import get_provider
from dig.semantic import HybridSearch, rrf, weighted_ranks
from dig.semantic.lexical import LexicalIndex
from dig.semantic.ranking import minmax_fusion
from dig.semantic.search import Edge
from dig.vectorstore import ExactIndex

ENT = [{"id": "MONDO:1", "type": "disease", "name": "cystic fibrosis", "synonyms": ["CF", "mucoviscidosis"], "definition": "A lung disease"},
       {"id": "MONDO:2", "type": "disease", "name": "pulmonary fibrosis", "synonyms": [], "definition": "Scarring of the lung"},
       {"id": "MONDO:3", "type": "disease", "name": "asthma", "synonyms": [], "definition": "Airway inflammation"},
       {"id": "ENSG:1", "type": "gene", "name": "CF transmembrane conductance regulator", "symbol": "CFTR", "synonyms": ["CF"]}]


def test_rank_fusion_known_values():
    out = rrf({"a": ["x", "y"], "b": ["y", "z"]}, k=60)
    assert [i for i, _, _ in out] == ["y", "x", "z"]
    assert out[0][1] == pytest.approx(1 / 62 + 1 / 61) and out[0][2] == {"a": 2, "b": 1}
    assert [i for i, _, _ in weighted_ranks({"a": ["x"], "b": ["z"]}, {"a": 1, "b": 5})] == ["z", "x"]
    assert minmax_fusion({"a": [("x", 10), ("y", 0)], "b": [("y", 1.0), ("z", 0.5)]}) == [("x", 1.0), ("y", 1.0), ("z", 0.0)]
    with pytest.raises(ValueError):
        weighted_ranks({"a": ["x"]}, {"a": -1})


def test_lexical_index():
    lx = LexicalIndex(ENT)
    assert lx.identifier("mondo:1") == "MONDO:1" and lx.identifier("cystic fibrosis") is None
    assert lx.exact("CF") == [("ENSG:1", "synonym"), ("MONDO:1", "synonym")] and lx.exact("Asthma") == [("MONDO:3", "name")]
    assert [i for i, _ in lx.bm25("fibrosis of the lung")][:2] == ["MONDO:1", "MONDO:2"] or \
           [i for i, _ in lx.bm25("fibrosis of the lung")][:2] == ["MONDO:2", "MONDO:1"]
    assert all(lx.by_id[i]["type"] == "gene" for i, _ in lx.bm25("cf", types={"gene"}))


def _search(provider=True):
    p = get_provider("hashing-fixture")
    d = [e for e in ENT if e["type"] == "disease"]
    V = p.embed_documents([f"{e['name']}. {e['definition']}" for e in d])
    ix = ExactIndex(V, [e["id"] for e in d], p.get_metadata(), pl.DataFrame({"id": [e["id"] for e in d], "cat": ["lung", "lung", "airway"]}))
    edges = {"MONDO:1": [Edge("ENSG:1", "CAUSED_BY_GENE", "curated", ["ClinGen"]), Edge("MONDO:3", "TEXT_LINK", "text_mined", ["x"])]}
    return HybridSearch(ENT, {"disease": ix}, p if provider else None, edges)


def test_identifier_and_exact_matches_are_pinned_first():
    r = _search().search("MONDO:3")
    assert r["results"][0]["id"] == "MONDO:3" and r["results"][0]["basis"] == "identity"
    r = _search().search("cystic fibrosis")
    top = r["results"][0]
    assert top["id"] == "MONDO:1" and "name match (rank 1)" in top["why"] and top["exact_field"] == "name"
    assert {"exact", "keyword", "semantic", "graph"} <= set(r["methods_used"]) and r["fusion"] == "reciprocal rank fusion"
    gene = next(x for x in r["results"] if x["id"] == "ENSG:1")
    assert gene["basis"] == "evidence-backed relation"
    assert gene["relations"] == [{"with": "MONDO:1", "predicate": "CAUSED_BY_GENE", "evidence_type": "curated", "sources": ["ClinGen"]}]


def test_filters_and_explanations():
    s = _search()
    r = s.search("cystic fibrosis", evidence={"curated"})
    assert not any(rel["evidence_type"] == "text_mined" for x in r["results"] for rel in x["relations"])
    assert all(x["type"] == "gene" for x in s.search("cf", types={"gene"})["results"])
    sem_only = s.search("scarring lungs", where={"cat": "lung"})
    assert all(x["id"] != "MONDO:3" or "semantic" not in x["methods"] for x in sem_only["results"])
    r = s.search("lung scarring")
    hit = next(x for x in r["results"] if "semantic" in x["methods"])
    assert hit["cosine"] is not None and r["model"]["synthetic"] is True
    assert s.search("lung", min_similarity=2.0)["methods_used"] == ["keyword"]


def test_without_a_model_search_falls_back_to_keywords_and_says_so():
    r = _search(provider=False).search("lung disease")
    assert "semantic" not in r["methods_used"] and "cannot be embedded" in r["notes"]["semantic"] and r["model"] is None
    assert r["results"] and all(x["basis"] in ("word match", "identity") for x in r["results"])
