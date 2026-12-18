"""The models DIG knows about. Revisions are pinned; licence and shipping status mirror sources.yaml."""
from __future__ import annotations

from .base import BiomedicalEmbeddingProvider, ModelSpec

SPECS: dict[str, ModelSpec] = {s.key: s for s in [
    ModelSpec(key="embeddinggemma-biomed", model_id="google/embeddinggemma-biomed",
              revision="a25d1dc4e8aa30d1c18f0dec5562e8fdeb08ef56", native_dim=768, truncate_dims=(512, 256),
              max_tokens=8192, modalities=("text", "image", "single_cell", "text+image"),
              license="Health AI Developer Foundations Terms of Use", gated=True, outputs_shippable="pending",
              knowledge_cutoff=None, source_key="embeddinggemma_biomed",
              tasks=("Document", "SearchQuery", "QuestionAnswering", "FactChecking", "Clustering", "SentenceSimilarity",
                     "Classification"),
              notes="Released 2026-12-17. No training cutoff is published; training data includes 2025 sources, so it "
                    "is treated as having seen everything published before its release."),
    ModelSpec(key="pubmedbert", model_id="NeuML/pubmedbert-base-embeddings",
              revision="b79526d6ef3645e0df4530322e266f24c829f5ef", native_dim=768, max_tokens=256,
              license="Apache-2.0", outputs_shippable="yes", source_key="pubmedbert_base_embeddings",
              notes="The Phase 5a encoder. Its training cutoff is not stated either."),
    ModelSpec(key="sapbert", model_id="cambridgeltl/SapBERT-from-PubMedBERT-fulltext",
              revision="090663c3ae57bf35ffe4d0d468a2a88d03051a4d", native_dim=768, max_tokens=256,
              license="Apache-2.0", outputs_shippable="yes", source_key="sapbert_pubmedbert",
              notes="Trained on UMLS synonym pairs, so it is built to place names of one concept together."),
    ModelSpec(key="tfidf", model_id="dig/tfidf-svd", revision="v2-map", native_dim=64, max_tokens=10**9,
              license="n/a (computed from the corpus)", outputs_shippable="yes", knowledge_cutoff="the corpus itself",
              notes="1-2 gram TF-IDF, truncated SVD to 64 dimensions: the Map's v2 baseline."),
    ModelSpec(key="hashing-fixture", model_id="dig/hashing-fixture", revision="1", native_dim=64, max_tokens=10**9,
              license="n/a", outputs_shippable="no", synthetic=True,
              notes="Test fixture. Not a biomedical model; never reported as evidence and never exported."),
]}
_POOLING = {"pubmedbert": "mean", "sapbert": "cls"}


def get_provider(key: str, **options) -> BiomedicalEmbeddingProvider:
    """Build a provider. Options: dim, device, batch_size, precision, allow_download, mode (EmbeddingGemma)."""
    if key not in SPECS:
        raise KeyError(f"unknown model {key!r}; known: {', '.join(SPECS)}")
    spec = SPECS[key]
    if key == "hashing-fixture":
        from .simple import HashingProvider
        return HashingProvider(spec, **options)
    if key == "tfidf":
        from .simple import TfidfProvider
        return TfidfProvider(spec, **options)
    if key == "embeddinggemma-biomed":
        from .hf import EmbeddingGemmaBiomedProvider
        return EmbeddingGemmaBiomedProvider(spec, **options)
    from .hf import SentenceTransformerProvider
    return SentenceTransformerProvider(spec, pooling=_POOLING[key], **{k: v for k, v in options.items() if k != "mode"})
