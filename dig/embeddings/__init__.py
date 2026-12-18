"""v4: embedding providers, entity text templates and the versioned embedding store.

    from dig.embeddings import get_provider
    p = get_provider("pubmedbert")            # or "embeddinggemma-biomed", "tfidf", "hashing-fixture"
    V = p.embed_documents(["title: none | text: ..."])

Vectors from different models, revisions, dimensions or task configurations live in different spaces and are
never compared (`base.assert_comparable`).
"""
from .base import (
    BiomedicalEmbeddingProvider,
    ModelSpec,
    ModelUnavailable,
    Unsupported,
    assert_comparable,
    l2_normalise,
    truncate_and_renormalise,
)
from .registry import SPECS, get_provider

__all__ = ["SPECS", "BiomedicalEmbeddingProvider", "ModelSpec", "ModelUnavailable", "Unsupported", "assert_comparable",
           "get_provider", "l2_normalise", "truncate_and_renormalise"]
