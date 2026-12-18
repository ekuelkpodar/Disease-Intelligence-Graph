"""configs/v4.yaml is documentation that must not drift from the constants in the code."""
import yaml

from dig.config import ROOT
from dig.embeddings.registry import SPECS
from dig.eval import embedding_benchmarks as eb
from dig.v4 import bench, similarity
from dig.vectorstore import faiss_store


def test_config_file_matches_the_code():
    c = yaml.safe_load((ROOT / "configs" / "v4.yaml").read_text())
    e, s, b = c["embedding"], c["similarity"], c["benchmark"]
    assert e["default_model"] == similarity.PRIMARY_SEMANTIC and e["disease_template"] == similarity.TEMPLATE == bench.TEMPLATE
    assert tuple(e["models"]) == bench.MODELS and set(e["models"]) == set(similarity.SEMANTIC_MODELS)
    g = SPECS["embeddinggemma-biomed"]
    assert (e["embeddinggemma"]["model_id"], e["embeddinggemma"]["revision"]) == (g.model_id, g.revision)
    assert e["embeddinggemma"]["native_dim"] == g.native_dim and tuple(e["embeddinggemma"]["truncate_dims"]) == g.truncate_dims
    assert "float16" not in e["embeddinggemma"]["precision"]
    assert s["k"] == similarity.K and s["ontology_max_descendants"] == similarity.MAX_DESC
    assert (b["k_neighbours"], b["k_eval"], b["baseline"], b["bootstrap"], b["seed"]) == (bench.K_NN, bench.K_EVAL, bench.BASELINE, eb.N_BOOT, eb.SEED)
    h = c["vector_index"]["faiss_hnsw"]
    assert (h["M"], h["efConstruction"], h["efSearch"]) == (faiss_store.M, faiss_store.EF_CONSTRUCTION, faiss_store.EF_SEARCH)
