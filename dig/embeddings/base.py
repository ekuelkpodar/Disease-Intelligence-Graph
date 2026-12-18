"""Provider interface for embedding models, and the rules for comparing vectors.

A provider turns inputs into L2-normalised float32 rows. `get_metadata()` describes the SPACE the rows live in
(model, revision, output dimension, task configuration, normalisation). Two sets of vectors may be compared only
when their spaces are identical; `assert_comparable` enforces that and every store and index calls it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field

import numpy as np


class Unsupported(RuntimeError):
    """The model does not take this kind of input."""


class ModelUnavailable(RuntimeError):
    """The model cannot be loaded here (weights missing, access not granted, optional package not installed)."""


class IncompatibleSpaces(ValueError):
    """Two sets of vectors come from different models, revisions, dimensions or task configurations."""


@dataclass(frozen=True)
class ModelSpec:
    key: str
    model_id: str
    revision: str | None
    native_dim: int
    truncate_dims: tuple[int, ...] = ()           # dimensions the model was trained to be cut to (Matryoshka)
    max_tokens: int = 512
    modalities: tuple[str, ...] = ("text",)
    license: str = ""
    gated: bool = False                           # weights need a login and accepted terms
    outputs_shippable: str = "no"                 # "yes" | "pending" (needs Ekue's decision) | "no"
    knowledge_cutoff: str | None = None           # None = not stated by the publisher
    synthetic: bool = False                       # a test fixture, never a biomedical model
    source_key: str | None = None                 # entry in sources.yaml
    notes: str = ""
    tasks: tuple[str, ...] = field(default=("Document",))

    def as_dict(self) -> dict:
        return asdict(self)


def l2_normalise(V: np.ndarray) -> np.ndarray:
    V = np.asarray(V, dtype=np.float32)
    return V / np.maximum(np.linalg.norm(V, axis=-1, keepdims=True), 1e-12)


def truncate_and_renormalise(V: np.ndarray, dim: int) -> np.ndarray:
    """Keep the first `dim` coordinates and L2-normalise again in float32 (the documented Matryoshka procedure;
    skipping the second step silently degrades ranking)."""
    V = np.asarray(V, dtype=np.float32)
    if dim > V.shape[-1]:
        raise ValueError(f"cannot truncate {V.shape[-1]} dimensions to {dim}")
    return l2_normalise(V[..., :dim])


SPACE_KEYS = ("model_id", "revision", "dim", "task", "normalisation", "corpus")


def space_of(meta: dict) -> tuple:
    return tuple(meta.get(k) for k in SPACE_KEYS)


def assert_comparable(a: dict, b: dict) -> None:
    """Raise unless two metadata records describe the same embedding space."""
    diff = {k: (a.get(k), b.get(k)) for k in SPACE_KEYS if a.get(k) != b.get(k)}
    if diff:
        raise IncompatibleSpaces("vectors are not comparable: " + ", ".join(f"{k} {x!r} vs {y!r}" for k, (x, y) in diff.items()))


class BiomedicalEmbeddingProvider(ABC):
    """One embedding model in one configuration (output dimension, device, precision)."""

    spec: ModelSpec
    dim: int

    # -- text -----------------------------------------------------------------------------------------------
    @abstractmethod
    def embed_documents(self, documents: list[str], task: str = "Document") -> np.ndarray:
        """Rows for texts that will be searched or compared. `task` picks the model's task instruction: "Document"
        for retrieval targets, or a symmetric task (the same instruction on both sides) for entity-to-entity
        similarity. Vectors made with different tasks are different spaces."""

    def embed_queries(self, queries: list[str], task: str = "SearchQuery") -> np.ndarray:
        """Rows for search queries. Default: the same encoding as documents (symmetric models)."""
        return self.embed_documents(queries, task="Document")

    # -- other modalities: off unless a model says otherwise ------------------------------------------------------
    def embed_images(self, images: list) -> np.ndarray:
        raise Unsupported(f"{self.spec.key} does not embed images")

    def embed_single_cell(self, profiles: list[str]) -> np.ndarray:
        raise Unsupported(f"{self.spec.key} does not embed single-cell profiles")

    def embed_multimodal(self, inputs: list[dict]) -> np.ndarray:
        raise Unsupported(f"{self.spec.key} does not embed mixed text and image inputs")

    # -- description ----------------------------------------------------------------------------------------
    def get_metadata(self, task: str = "Document") -> dict:
        s = self.spec
        return {"model_key": s.key, "model_id": s.model_id, "revision": s.revision, "dim": self.dim,
                "native_dim": s.native_dim, "task": task, "normalisation": "l2", "corpus": None,
                "license": s.license, "outputs_shippable": s.outputs_shippable, "synthetic": s.synthetic,
                "knowledge_cutoff": s.knowledge_cutoff, "modalities": list(s.modalities)}

    def health_check(self) -> dict:
        """Can the model run here? Never downloads anything."""
        return {"model": self.spec.key, "ok": True, "reason": None}
