"""v4 embedding layer: providers, comparability rules, templates, and the incremental, resumable store.
Everything here runs on the hashing fixture (no model weights). Fixture vectors are never scientific evidence."""
import numpy as np
import pytest

from dig.embeddings import (
    SPECS,
    ModelUnavailable,
    Unsupported,
    assert_comparable,
    get_provider,
    truncate_and_renormalise,
)
from dig.embeddings import store as S
from dig.embeddings import templates as T
from dig.embeddings.base import IncompatibleSpaces


def test_truncation_renormalises_in_float32():
    V = np.array([[3.0, 4.0, 12.0]])
    out = truncate_and_renormalise(V, 2)
    assert out.dtype == np.float32 and np.allclose(out, [[0.6, 0.8]])       # 3-4-5 triangle
    with pytest.raises(ValueError):
        truncate_and_renormalise(V, 5)


def test_hashing_fixture_is_deterministic_unit_norm_and_flagged_synthetic():
    p = get_provider("hashing-fixture")
    a, b = p.embed_documents(["cystic fibrosis", "cystic fibrosis of the lung", "asthma"]), p.embed_documents(["cystic fibrosis"])
    assert np.allclose(a[0], b[0]) and np.allclose(np.linalg.norm(a, axis=1), 1)
    assert a[0] @ a[1] > a[0] @ a[2]                                         # shared spelling, nothing more
    assert p.get_metadata()["synthetic"] and SPECS["hashing-fixture"].outputs_shippable == "no"
    with pytest.raises(Unsupported):
        p.embed_images(["x.png"])


def test_spaces_must_match_exactly():
    a = get_provider("hashing-fixture").get_metadata()
    assert_comparable(a, dict(a))
    for change in ({"dim": 32}, {"revision": "2"}, {"task": "Clustering"}, {"model_id": "other"}):
        with pytest.raises(IncompatibleSpaces):
            assert_comparable(a, {**a, **change})


def test_embeddinggemma_configuration_follows_the_model_card():
    from dig.embeddings.hf import EmbeddingGemmaBiomedProvider as P
    spec = SPECS["embeddinggemma-biomed"]
    assert (spec.native_dim, spec.truncate_dims, spec.max_tokens, spec.gated) == (768, (512, 256), 8192, True)
    assert spec.outputs_shippable == "pending" and spec.knowledge_cutoff is None
    assert P.format_document("Agents include thiazides.", "Guideline") == "title: Guideline | text: Agents include thiazides."
    assert P.format_document("x") == "title: none | text: x"
    assert get_provider("embeddinggemma-biomed", dim=256).dim == 256
    with pytest.raises(ValueError, match="dimensions"):
        get_provider("embeddinggemma-biomed", dim=128)                       # supported by the model, untrained: not offered
    with pytest.raises(ValueError, match="float16"):
        get_provider("embeddinggemma-biomed", precision="float16")
    p = get_provider("embeddinggemma-biomed")
    with pytest.raises(Unsupported):
        p.embed_images(["x.png"])                                            # text mode has no vision encoder
    h = p.health_check()
    assert h["gated"] and set(h) >= {"ok", "reason", "weights_cached", "token_present"}
    if not h["ok"]:
        with pytest.raises(ModelUnavailable):
            p.embed_documents(["x"])                                         # never a silent download


def test_tfidf_space_is_tied_to_its_corpus():
    p = get_provider("tfidf", dim=4)
    with pytest.raises(ModelUnavailable):
        p.embed_queries(["x"])
    docs = ["lung cancer of the lung", "breast cancer", "lung fibrosis", "bone fracture", "skin rash", "bone cancer"]
    V = p.embed_documents(docs)
    assert V.shape == (6, 4) and p.get_metadata()["corpus"]
    assert p.embed_queries(["lung"]).shape == (1, 4)


def test_templates_never_describe_an_entity_from_its_id_alone():
    d = {"id": "MONDO:1", "name": "Example disease", "definition": "A disease", "synonyms": ["ED"], "genes": ["ABC1"]}
    assert T.get("disease", "definition").render(d) == "Example disease. A disease."
    assert T.get("disease").render(d) == "Example disease. Also called: ED. A disease."
    assert T.get("disease", "definition").render({"id": "MONDO:2", "name": "No definition"}) is None
    assert T.get("disease", "phenotype").render(d) is None                   # no phenotypes on the record
    g = T.get("disease", "graph_context")
    assert "Genes: ABC1" in g.render(d) and "shared_genes" in g.circular_for
    assert "drug_indication" in T.get("drug", "with_indications").circular_for
    assert "Used for" not in (T.get("drug", "mechanism").render({"name": "D", "mechanism": "blocks X", "indications": ["Y"]}) or "")
    texts, missing = T.render_all(T.get("disease", "definition"), [d, {"id": "MONDO:2", "name": "x"}])
    assert list(texts) == ["MONDO:1"] and missing == 1
    with pytest.raises(KeyError):
        T.get("disease", "nope")


SRC = {"source": "synthetic", "source_version": "0", "license_status": "fixture"}


class Counting:
    """Wraps a provider and counts the texts it is asked to encode."""
    def __init__(self, inner, fail_after=None):
        self.inner, self.spec, self.dim, self.n, self.fail_after = inner, inner.spec, inner.dim, 0, fail_after

    def get_metadata(self, task="Document"):
        return self.inner.get_metadata(task)

    def embed_documents(self, docs, task="Document"):
        if self.fail_after is not None and self.n >= self.fail_after:
            raise RuntimeError("interrupted")
        self.n += len(docs)
        return self.inner.embed_documents(docs, task)


def test_store_is_incremental_and_resumable(tmp_path):
    tpl = T.get("disease", "name")
    texts = {f"D:{i}": f"disease number {i}" for i in range(10)}
    p = Counting(get_provider("hashing-fixture"))
    plan = S.build("disease", tpl, texts, p, SRC, root=tmp_path, dry_run=True)
    assert plan["to_encode"] == 10 and plan["storage"]["bytes"] == 10 * 64 * 4 and p.n == 0
    m = S.build("disease", tpl, texts, p, SRC, root=tmp_path, chunk=4, log=lambda *_: None)
    assert (m["encoded"], p.n, m["synthetic"]) == (10, 10, True)
    col = S.find("disease", "hashing-fixture", root=tmp_path)
    V = np.array(col.vectors())
    assert V.shape == (10, 64) and col.ids() == sorted(texts)
    assert np.allclose(V[col.ids().index("D:3")], p.inner.embed_documents(["disease number 3"])[0])
    # one text changes, one entity is added, one removed: only two rows are encoded again
    texts2 = {**{k: v for k, v in texts.items() if k != "D:9"}, "D:3": "changed", "D:x": "new"}
    assert col.stale(texts2, tpl, p.get_metadata()) == {"unchanged": 8, "changed": 1, "new": 1, "removed": 1}
    p.n = 0
    m2 = S.build("disease", tpl, texts2, p, SRC, root=tmp_path, log=lambda *_: None)
    assert (m2["reused"], m2["encoded"], p.n) == (8, 2, 2)
    V2, ids2 = np.array(col.vectors()), col.ids()
    assert "D:9" not in ids2 and np.allclose(V2[ids2.index("D:0")], V[0])
    assert np.allclose(V2[ids2.index("D:3")], p.inner.embed_documents(["changed"])[0])
    assert set(col.meta().columns) >= {"entity_id", "entity_type", "source_id", "template", "source_version", "model_id",
                                       "model_revision", "dim", "normalisation", "input_hash", "generated", "license_status",
                                       "evidence_status", "vector_ref"}


def test_interrupted_build_resumes_from_checkpoints(tmp_path):
    tpl, texts = T.get("disease", "name"), {f"D:{i:02d}": f"disease {i}" for i in range(12)}
    with pytest.raises(RuntimeError):
        S.build("disease", tpl, texts, Counting(get_provider("hashing-fixture"), fail_after=8), SRC, root=tmp_path, chunk=4,
                log=lambda *_: None)
    p = Counting(get_provider("hashing-fixture"))
    m = S.build("disease", tpl, texts, p, SRC, root=tmp_path, chunk=4, log=lambda *_: None)
    assert (m["resumed_from_checkpoint"], m["encoded"], p.n) == (8, 4, 4)
    V = np.array(S.find("disease", "hashing-fixture", root=tmp_path).vectors())
    assert np.allclose(V, p.inner.embed_documents([texts[i] for i in sorted(texts)]), atol=1e-6)


def test_a_different_dimension_is_a_different_collection(tmp_path):
    tpl, texts = T.get("disease", "name"), {"D:1": "a b", "D:2": "c d"}
    for dim in (64, 32):
        S.build("disease", tpl, texts, get_provider("hashing-fixture", dim=dim), SRC, root=tmp_path, log=lambda *_: None)
    a, b = S.find("disease", "hashing-fixture", dim=64, root=tmp_path), S.find("disease", "hashing-fixture", dim=32, root=tmp_path)
    with pytest.raises(IncompatibleSpaces):
        assert_comparable(a.manifest["space"], b.manifest["space"])
    with pytest.raises(ValueError, match="more than one"):
        S.find("disease", "hashing-fixture", root=tmp_path)
