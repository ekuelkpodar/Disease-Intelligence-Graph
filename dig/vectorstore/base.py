"""What every vector index offers. Scores are cosine similarities of L2-normalised rows."""
from __future__ import annotations

from typing import Protocol

import numpy as np


class VectorIndex(Protocol):
    ids: list[str]
    space: dict                               # the embedding space of the rows (see dig.embeddings.base)

    def search(self, Q: np.ndarray, k: int = 10, where: dict | None = None, exclude: set[str] | None = None) -> list[list[tuple[str, float]]]:
        """Top-k (id, cosine) per query row. `where` filters on metadata columns: {column: value or list of values}."""

    def stats(self) -> dict: ...
