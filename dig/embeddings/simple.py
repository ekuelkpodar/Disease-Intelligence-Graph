"""Providers that need no model weights: a deterministic hashing fixture for tests, and the TF-IDF baseline."""
from __future__ import annotations

import hashlib
import re

import numpy as np

from .base import BiomedicalEmbeddingProvider, ModelSpec, ModelUnavailable, l2_normalise

_TOKEN = re.compile(r"[a-z0-9]+")


class HashingProvider(BiomedicalEmbeddingProvider):
    """Signed feature hashing of words and character trigrams. Deterministic, dependency-free and NOT a biomedical
    model: it exists so pipelines, stores and tests run without weights. Its vectors only reflect shared spelling."""

    def __init__(self, spec: ModelSpec, dim: int | None = None, **_):
        self.spec, self.dim = spec, dim or spec.native_dim

    def _features(self, text: str):
        words = _TOKEN.findall(text.lower())
        yield from words
        for w in words:
            p = f"#{w}#"
            yield from (p[i:i + 3] for i in range(len(p) - 2))

    def embed_documents(self, documents: list[str], task: str = "Document") -> np.ndarray:
        V = np.zeros((len(documents), self.dim), dtype=np.float32)
        for i, d in enumerate(documents):
            for f in self._features(d):
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
                V[i, h % self.dim] += 1.0 if (h >> 63) else -1.0
        return l2_normalise(V)


class TfidfProvider(BiomedicalEmbeddingProvider):
    """The Map's TF-IDF baseline (dig/v2/map.tfidf_block): 1-2 grams, sublinear tf, truncated SVD, L2.

    It is fitted on the corpus it embeds, so its space is tied to that corpus: `get_metadata()["corpus"]` carries a
    hash of the fitted texts, and queries can only be embedded after `embed_documents` has fitted it."""

    def __init__(self, spec: ModelSpec, dim: int | None = None, seed: int = 0, **_):
        self.spec, self.dim, self.seed = spec, dim or spec.native_dim, seed
        self._tf = self._svd = self._corpus = None

    def embed_documents(self, documents: list[str], task: str = "Document") -> np.ndarray:
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer
        self._tf = TfidfVectorizer(ngram_range=(1, 2), min_df=2 if len(documents) > 50 else 1, sublinear_tf=True,
                                   stop_words="english")
        X = self._tf.fit_transform(documents)
        n = min(self.dim, X.shape[1] - 1, max(X.shape[0] - 1, 1))
        self._svd = TruncatedSVD(n, random_state=self.seed)
        V = self._svd.fit_transform(X)
        if n < self.dim:
            V = np.hstack([V, np.zeros((V.shape[0], self.dim - n))])
        self._corpus = hashlib.sha256("\x1e".join(documents).encode()).hexdigest()[:16]
        return l2_normalise(V)

    def embed_queries(self, queries: list[str], task: str = "SearchQuery") -> np.ndarray:
        if self._tf is None:
            raise ModelUnavailable("the TF-IDF baseline has to embed its corpus before it can embed a query")
        V = self._svd.transform(self._tf.transform(queries))
        if V.shape[1] < self.dim:
            V = np.hstack([V, np.zeros((V.shape[0], self.dim - V.shape[1]))])
        return l2_normalise(V)

    def get_metadata(self, task: str = "Document") -> dict:
        return {**super().get_metadata(task), "corpus": self._corpus}
