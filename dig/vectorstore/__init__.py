"""v4 vector indexes over embedding collections: exact search (always available) and FAISS (optional).

Qdrant and pgvector adapters are not written: the public site is static and the local workstation is served by the
two indexes here. `VectorIndex` is the interface a future adapter has to meet.
"""
from .base import VectorIndex
from .local import ExactIndex, open_index

__all__ = ["ExactIndex", "VectorIndex", "open_index"]
