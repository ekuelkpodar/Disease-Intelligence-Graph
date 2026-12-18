"""v4 end to end on a synthetic ontology: reference labels, benchmark, report text, export rules, CLI and API.
No downloaded data and no model weights: the only encoder used is TF-IDF, fitted on the synthetic corpus."""
import json

import numpy as np
import polars as pl
import pytest

from dig import cli_v4, web_v4
from dig.multiplex.layers import from_edges, from_vectors
from dig.v4 import bench, index, service, truth

OBO = """format-version: 1.2
data-version: releases/2026-01-01

[Term]
id: MONDO:1
name: root disease

{terms}
"""
FAMILIES = {"alpha": ("HGNC:1", ["alpha syndrome one", "alpha syndrome two", "alpha syndrome three"]),
            "beta": ("HGNC:2", ["beta fever acute", "beta fever chronic", "beta fever late"]),
            "gamma": (None, ["gamma rash mild", "gamma rash severe", "gamma rash rare"])}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Three families of three diseases under three parents. alpha and beta diseases share a gene within the family;
    one extra disease ("delta odd condition") shares HGNC:1 with the alpha family without being a relative."""
    proc, raw, rep = tmp_path / "processed", tmp_path / "raw", tmp_path / "reports"
    (raw / "mondo").mkdir(parents=True)
    (raw / "ncbi_gene").mkdir()
    proc.mkdir()
    (rep / "netsci").mkdir(parents=True)
    rows, isa, terms, n = [], [], [], 10
    for fam, (gene, names) in FAMILIES.items():
        parent = f"MONDO:{n}"
        n += 1
        rows.append((parent, f"{fam} disease group", fam))
        isa.append((parent, "MONDO:1"))
        terms.append(f"[Term]\nid: {parent}\nname: {fam} disease group\nis_a: MONDO:1\n")
        for name in names:
            d = f"MONDO:{n}"
            n += 1
            rows.append((d, name, fam))
            isa.append((d, parent))
            rel = f"relationship: has_material_basis_in_germline_mutation_in http://identifiers.org/hgnc/{gene[5:]} ! G\n" if gene else ""
            terms.append(f"[Term]\nid: {d}\nname: {name}\nis_a: {parent}\n{rel}")
    rows.append(("MONDO:99", "delta odd condition", "delta"))
    isa.append(("MONDO:99", "MONDO:1"))
    terms.append("[Term]\nid: MONDO:99\nname: delta odd condition\nis_a: MONDO:1\n"
                 "relationship: has_material_basis_in_germline_mutation_in http://identifiers.org/hgnc/1 ! G\n")
    (raw / "mondo" / "mondo.obo").write_text(OBO.format(terms="\n".join(terms)))
    pl.DataFrame({"id": [r[0] for r in rows], "name": [r[1] for r in rows], "definition": [f"A {r[1]} of the {r[2]} kind." for r in rows],
                  "synonyms": [[] for _ in rows], "top_category": [r[2] for r in rows], "rare": [i % 2 == 0 for i in range(len(rows))],
                  "source_version": ["2026-01-01"] * len(rows)}).write_parquet(proc / "nodes_disease.parquet")
    pl.DataFrame({"subject": [a for a, _ in isa], "object": [b for _, b in isa]}).write_parquet(proc / "edges_isa.parquet")
    for mod in ("dig.v4.truth", "dig.embeddings.records"):
        monkeypatch.setattr(f"{mod}.PROCESSED", proc)
        monkeypatch.setattr(f"{mod}.RAW", raw)
    monkeypatch.setattr("dig.v4.bench.REPORTS", rep)
    return {"root": tmp_path / "embeddings", "reports": rep, "ids": [r[0] for r in rows]}


def test_reference_labels_from_a_known_ontology(world):
    ids = world["ids"]
    par = truth.parents()
    sib = truth.siblings(par)
    assert sib["MONDO:11"] == {"MONDO:12", "MONDO:13"}
    assert "MONDO:99" in sib["MONDO:10"]                       # the three group classes and the odd one share the root
    assert truth.ancestors(par)["MONDO:11"] == {"MONDO:10", "MONDO:1"}
    genes = truth.germline_genes(set(ids))
    assert genes["MONDO:11"] == {"HGNC:1"} and "MONDO:19" not in genes and genes["MONDO:99"] == {"HGNC:1"}
    ref = bench.Reference(ids, {})
    c = ref.counts()
    assert c["causal_gene_pairs"] == 3 + 3 + 3                 # alpha: 3 within + 3 with the odd one; beta: 3
    assert c["pairs_between_ontology_relatives"] == 6 and c["hard_pairs"] == 3
    assert ref.gene_hard[ref.pos["MONDO:99"]] == {ref.pos[x] for x in ("MONDO:11", "MONDO:12", "MONDO:13")}


def test_mentions_is_token_based():
    assert truth.mentions("BRCA1-related cancer", "brca1") and not truth.mentions("XBRCA12 disease", "BRCA1")
    assert not truth.mentions("anything", "")


def test_sparse_knn_finds_the_documents_sharing_words():
    X = bench.lexical_matrix(["alpha beta", "alpha beta gamma", "delta epsilon", "delta epsilon zeta", "alpha delta"])
    nbr = bench.sparse_knn(X, 1)
    assert nbr[:4, 0].tolist() == [1, 0, 3, 2]
    c = bench.sparse_pair_cosine(X, np.array([[0, 1], [0, 2]]))
    assert c[0] > 0.5 and c[1] == 0


def test_drop_and_hubness():
    nbr = np.array([[1, 2, 3], [0, 2, -1], [0, 1, 3], [0, 1, 2]], dtype=np.int32)
    out = bench.drop(nbr, [{2}, set(), {0, 1}, set()])
    assert out.tolist() == [[1, 3, -1], [0, 2, -1], [3, -1, -1], [0, 1, 2]]
    h = bench.hubness(np.array([[1], [0], [0], [0]]))
    assert h["max_in_degree"] == 3 and h["never_a_neighbour"] == 0.5


def test_benchmark_runs_and_reports_only_what_exists(world, tmp_path, monkeypatch):
    from dig.embeddings import pipeline
    monkeypatch.setattr(bench, "ABLATION", (("tfidf", "name"), ("tfidf", "definition_synonyms")))
    for t in ("definition_synonyms", "name"):
        pipeline.build("disease", "tfidf", t, root=world["root"], log=lambda *_: None)
    r = bench.run(root=world["root"], out=world["reports"] / "v4" / "benchmark.json", log=lambda *_: None)
    assert r["models"]["tfidf"]["status"] == "Completed on real data"       # "real" = not a fixture collection; data is this test's
    assert r["models"]["embeddinggemma-biomed"]["status"] == "Pending model access"
    assert r["models"]["pubmedbert"]["status"] == "Pending data"
    assert "embeddinggemma-biomed" not in r["tasks"]["category"]["metrics"]["purity"]
    # diseases of a family share most words, so text neighbours recover the category far better than chance
    pur = r["tasks"]["category"]["metrics"]["purity"]
    assert pur["tfidf"]["mean"] > pur["random"]["mean"] and pur["tfidf_sparse"]["mean"] > pur["random"]["mean"]
    assert {(p["a"], p["b"]) for p in r["paired"]} == {("tfidf", "tfidf_sparse")}       # every model is paired with the baseline
    assert r["dataset"]["hard_pairs"] == 3 and r["leakage"]["share_of_pairs_between_ontology_relatives"] == pytest.approx(6 / 9)
    assert {e["status"] for e in r["experiments"]} <= set(bench.STATUS)
    assert r["reproduction"]["status"] == "Pending data"
    written = index.run(world["reports"] / "v4")
    text = (world["reports"] / "v4" / "benchmark.md").read_text()
    assert "Pending model access" in text and "embeddinggemma" in text and "benchmark.md" in written
    assert "not measured" not in text.split("## Headline")[1].split("##")[0]      # every built model has a number
    assert "no claim about it is made" in (world["reports"] / "v4" / "embedding_comparison.md").read_text()


def test_no_collection_means_pending_not_numbers(world):
    r = bench.run(root=world["root"], out=None, log=lambda *_: None)
    assert r["tasks"] == {} and r["experiments"][0]["status"] == "Pending data"


def _layer(key, ids, model_id="x"):
    V = np.eye(len(ids), dtype=np.float32)
    return from_vectors(key, key, ids, ids, V, 2, {"model_id": model_id})


def test_export_refuses_unapproved_and_local_only_layers():
    ids = ["a", "b", "c"]
    web_v4.check_layer(_layer("semantic_pubmedbert", ids))
    with pytest.raises(web_v4.NotShippable, match="not approved"):
        web_v4.check_layer(_layer("semantic_embeddinggemma-biomed", ids))
    with pytest.raises(web_v4.NotShippable, match="not a registered real model"):
        web_v4.check_layer(_layer("semantic_hashing-fixture", ids))
    with pytest.raises(web_v4.NotShippable, match="local-only"):
        web_v4.check_layer(from_edges("genes", "g", ids, [("a", "b", 1.0)], 2, "curated", {"source": "CTD chemical-disease"}))
    web_v4.check_layer(from_edges("genes", "g", ids, [("a", "b", 1.0)], 2, "curated", {"source": "reports/netsci/projection_genes.parquet"}))


def test_fixture_bundle_is_marked_synthetic(tmp_path):
    out = web_v4.fixture(tmp_path)
    reg = json.loads((tmp_path / "v4__registry.json").read_text())
    assert reg["synthetic"] is True and out["diseases"] == 12
    assert json.loads((tmp_path / "v4__benchmark.json").read_text())["synthetic"] is True
    la = json.loads((tmp_path / "v4__layers__genes.json").read_text())
    assert la["synthetic"] is True and len(la["has"]) == 12 and len(la["nbr"]) == 12 * la["k"] == len(la["norm"])
    gem = next(m for m in reg["models"] if m["key"] == "embeddinggemma-biomed")
    assert gem["status"] == "pending model access" and gem["outputsShippable"] == "pending"


def test_only_one_semantic_layer_is_ever_fused():
    ids = ["a", "b", "c"]
    las = [_layer("semantic_tfidf", ids), _layer("semantic_sapbert", ids), from_edges("genes", "g", ids, [("a", "b", 1.0)], 2)]
    assert [la.key for la in service._one_semantic(las, None)] == ["semantic_tfidf", "genes"]
    assert [la.key for la in service._one_semantic(las, "semantic_sapbert")] == ["semantic_sapbert", "genes"]
    with pytest.raises(KeyError):
        service._one_semantic(las, "semantic_nope")


def test_cli_parses_and_indexes_a_local_document_file(tmp_path):
    import argparse
    ap = argparse.ArgumentParser()
    cli_v4.register(ap.add_subparsers(dest="cmd", required=True))
    a = ap.parse_args(["embeddings", "build", "--entity-type", "disease", "--model", "tfidf", "--dry-run", "--max-records", "5"])
    assert a.dry_run and a.max_records == 5 and a.batch_size == 16
    assert cli_v4._weights("genes=2, ontology=0.5") == {"genes": 2.0, "ontology": 0.5} and cli_v4._weights(None) is None
    f = tmp_path / "docs.jsonl"
    f.write_text("\n".join(json.dumps(d) for d in [{"id": "doc:1", "title": "First", "text": "alpha beta"},
                                                    {"id": "doc:2", "title": "Second", "text": "gamma delta", "license": "CC0"}]))
    r = cli_v4.literature_index(f, "hashing-fixture", root=tmp_path / "emb")
    assert r["documents"] == 2 and r["encoded"] == 2 and r["exported"] is False and r["synthetic"] is True
    f.write_text(json.dumps({"id": "doc:3"}))
    with pytest.raises(ValueError, match="lack an id or any text"):
        cli_v4.literature_index(f, "hashing-fixture", root=tmp_path / "emb")


def test_api_is_read_only_bounded_and_honest(world, monkeypatch):
    fastapi = pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from dig.api import app as api
    assert fastapi
    api._searcher.cache_clear()
    monkeypatch.delenv("DIG_API_MODEL", raising=False)
    monkeypatch.setattr(service, "ENTITY_TYPES", ("disease",))
    c = TestClient(api.app)
    s = c.get("/api/v4/status").json()
    assert s["writes"] is False and s["external_calls"] is False and s["search"]["semantic"] is False
    r = c.get("/api/v4/search", params={"q": "alpha syndrome one", "limit": 3}).json()
    assert r["results"][0]["id"] == "MONDO:11" and r["results"][0]["basis"] == "identity"
    assert "semantic" not in r["methods_used"]
    assert c.get("/api/v4/search", params={"q": "x" * 501}).status_code == 422
    assert c.get("/api/v4/search", params={"q": "a", "limit": 1000}).status_code == 422
    assert c.post("/api/v4/search", json={"q": "a"}).status_code == 405
    assert not {m for r in api.app.routes for m in (getattr(r, "methods", None) or ())} & {"POST", "PUT", "PATCH", "DELETE"}
    api._searcher.cache_clear()
