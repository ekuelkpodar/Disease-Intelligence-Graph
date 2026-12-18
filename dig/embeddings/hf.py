"""Providers that load weights through Sentence Transformers: PubMedBERT, SapBERT and EmbeddingGemma for Biomedicine.

Models load lazily, on the first call that needs them. Nothing here downloads unless `allow_download=True` (set by
`dig embeddings download`); otherwise only the local Hugging Face cache is read, so the app works offline once the
files are installed.

EmbeddingGemma for Biomedicine (google/embeddinggemma-biomed, model card read 2026-12-18):
  * 768-d, trained to be cut to 512 or 256 (128 is supported but untrained and discouraged), then L2-normalised again;
  * retrieval queries take a task instruction (`prompt_name="SearchQuery"`); retrieval documents are written
    "title: {title} | text: {content}" ("title: none" when untitled); symmetric tasks (Clustering,
    SentenceSimilarity, Classification) put the same instruction on every text compared;
  * the text-only configuration drops the vision and audio encoders (270M active parameters);
  * bfloat16 on GPUs that support it, float32 elsewhere, NEVER float16 (activations overflow);
  * single-cell profiles are serialised to text (dig/multimodal/single_cell.py) and encoded with NO instruction,
    max_seq_length 6400;
  * images are passed as {"image": ...}; mixed inputs as {"text": "<|image|>...", "image": [...]}.
The weights are gated (Health AI Developer Foundations terms). This code was written from the model card and has
NOT been run against the weights: `health_check()` says whether it can run here.
"""
from __future__ import annotations

import os

import numpy as np

from .base import (
    BiomedicalEmbeddingProvider,
    ModelSpec,
    ModelUnavailable,
    Unsupported,
    l2_normalise,
    truncate_and_renormalise,
)

MIN_ST = (6, 1, 0)            # sentence-transformers release that orders multimodal dict inputs correctly
SYMMETRIC = ("Clustering", "SentenceSimilarity", "Classification")
QUERY_TASKS = ("SearchQuery", "QuestionAnswering", "FactChecking")
IMAGE_KWARGS = {"image": {"max_soft_tokens": 280}}
SINGLE_CELL_TOKENS = 6400


def pick_device(device: str | None = None) -> str:
    if device and device != "auto":
        return device
    import torch
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def cached_snapshot(model_id: str, revision: str | None) -> str | None:
    """Path of the model in the local Hugging Face cache, or None. Never touches the network."""
    try:
        from huggingface_hub import snapshot_download
        return snapshot_download(model_id, revision=revision, local_files_only=True)
    except Exception:  # noqa: BLE001  any failure means "not installed here"
        return None


def _version(pkg: str) -> tuple[int, ...] | None:
    try:
        from importlib.metadata import version
        return tuple(int(x) for x in version(pkg).split(".")[:3] if x.isdigit())
    except Exception:  # noqa: BLE001
        return None


class _Lazy(BiomedicalEmbeddingProvider):
    def __init__(self, spec: ModelSpec, dim: int | None = None, device: str | None = None, batch_size: int = 16,
                 precision: str = "auto", allow_download: bool = False, max_tokens: int | None = None, **_):
        if dim not in (None, spec.native_dim, *spec.truncate_dims):
            raise ValueError(f"{spec.key} supports dimensions {(spec.native_dim, *spec.truncate_dims)}, not {dim}")
        if precision == "float16":
            raise ValueError("float16 is not supported (activations overflow); use bfloat16 or float32")
        self.spec, self.dim = spec, dim or spec.native_dim
        self.device, self.batch_size, self.precision = device, batch_size, precision
        self.allow_download, self.max_tokens = allow_download, max_tokens or spec.max_tokens
        self._m = None

    # -- loading --------------------------------------------------------------------------------------------
    def _requirements(self) -> str | None:
        if _version("sentence-transformers") is None or _version("torch") is None:
            return 'the "learn" extra is not installed (pip install -e ".[learn]")'
        return None

    def health_check(self) -> dict:
        s = self.spec
        out = {"model": s.key, "model_id": s.model_id, "revision": s.revision, "gated": s.gated,
               "packages": {p: ".".join(map(str, v)) if (v := _version(p)) else None
                            for p in ("torch", "sentence-transformers", "transformers")},
               "weights_cached": False, "token_present": bool(os.environ.get("HF_TOKEN")), "device": None}
        why = self._requirements()
        if why is None:
            out["weights_cached"] = cached_snapshot(s.model_id, s.revision) is not None
            out["device"] = pick_device(self.device)
            if not out["weights_cached"]:
                why = ("weights are not installed; accept the terms on the model page, set HF_TOKEN and run "
                       f"`dig embeddings download --model {s.key}`" if s.gated else
                       f"weights are not installed; run `dig embeddings download --model {s.key}`")
        return {**out, "ok": why is None, "reason": why}

    def _load(self):
        if self._m is None:
            why = self._requirements()
            if why:
                raise ModelUnavailable(f"{self.spec.key}: {why}")
            if not self.allow_download and cached_snapshot(self.spec.model_id, self.spec.revision) is None:
                raise ModelUnavailable(f"{self.spec.key}: {self.health_check()['reason']}")
            self._m = self._build()
        return self._m

    def _encode(self, items: list, **kw) -> np.ndarray:
        m = self._load()
        V = m.encode(items, batch_size=self.batch_size, normalize_embeddings=True, show_progress_bar=False,
                     convert_to_numpy=True, **kw)
        V = np.asarray(V, dtype=np.float32)
        return truncate_and_renormalise(V, self.dim) if V.shape[1] != self.dim else l2_normalise(V)

    def get_metadata(self, task: str = "Document") -> dict:
        return {**super().get_metadata(task), "precision": self.precision, "max_tokens": self.max_tokens}


class SentenceTransformerProvider(_Lazy):
    """BERT-style encoders with a pinned revision and explicit pooling (the Phase 5a encoders). No task instructions."""

    def __init__(self, spec: ModelSpec, pooling: str = "mean", **kw):
        super().__init__(spec, **kw)
        self.pooling = pooling

    def _build(self):
        from sentence_transformers import SentenceTransformer, models
        rev = {"revision": self.spec.revision, "local_files_only": not self.allow_download}
        new_api = (_version("sentence-transformers") or (0,)) >= (6,)          # 6.x renamed two arguments and a method
        names = {"processor_kwargs": rev, "config_kwargs": rev} if new_api else {"tokenizer_args": rev, "config_args": rev}
        tr = models.Transformer(self.spec.model_id, max_seq_length=self.max_tokens, model_args=rev, **names)
        dim = tr.get_embedding_dimension() if new_api else tr.get_word_embedding_dimension()
        return SentenceTransformer(modules=[tr, models.Pooling(dim, pooling_mode=self.pooling)], device=pick_device(self.device))

    def embed_documents(self, documents: list[str], task: str = "Document") -> np.ndarray:
        return self._encode(list(documents))

    def get_metadata(self, task: str = "Document") -> dict:
        return {**super().get_metadata("none"), "pooling": self.pooling}      # one space whatever the task


class EmbeddingGemmaBiomedProvider(_Lazy):
    """google/embeddinggemma-biomed. `mode`: "text" (270M active), "text+vision" (440M) or "full" (740M)."""

    def __init__(self, spec: ModelSpec, mode: str = "text", **kw):
        super().__init__(spec, **kw)
        if mode not in ("text", "text+vision", "full"):
            raise ValueError("mode must be text, text+vision or full")
        self.mode = mode

    def _requirements(self) -> str | None:
        why = super()._requirements()
        if why:
            return why
        v = _version("sentence-transformers")
        if v < MIN_ST:
            return f"sentence-transformers {'.'.join(map(str, v))} is older than {'.'.join(map(str, MIN_ST))}"
        if self.mode != "text" and _version("pillow") is None:
            return 'image inputs need Pillow (pip install "sentence-transformers[image]")'
        return None

    def _dtype(self):
        import torch
        if self.precision == "float32":
            return torch.float32
        bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported() and pick_device(self.device) == "cuda"
        if self.precision == "bfloat16" and not bf16:
            raise ModelUnavailable("bfloat16 was asked for but this device does not support it; use float32")
        return torch.bfloat16 if bf16 else torch.float32

    def _build(self):
        from sentence_transformers import SentenceTransformer
        drop = {"text": {"vision_config": None, "audio_config": None}, "text+vision": {"audio_config": None}, "full": {}}
        return SentenceTransformer(self.spec.model_id, revision=self.spec.revision, device=pick_device(self.device),
                                   model_kwargs={"dtype": self._dtype()}, config_kwargs=drop[self.mode],
                                   local_files_only=not self.allow_download)

    # -- text -----------------------------------------------------------------------------------------------
    @staticmethod
    def format_document(text: str, title: str | None = None) -> str:
        return f"title: {title or 'none'} | text: {text}"

    def embed_documents(self, documents: list[str], task: str = "Document") -> np.ndarray:
        if task == "Document":
            docs = [d if d.startswith("title: ") else self.format_document(d) for d in documents]
            return self._encode(docs)
        if task in SYMMETRIC:
            return self._encode(list(documents), prompt_name=task)
        raise ValueError(f"document task must be Document or one of {SYMMETRIC}, not {task!r}")

    def embed_queries(self, queries: list[str], task: str = "SearchQuery") -> np.ndarray:
        if task not in QUERY_TASKS + SYMMETRIC:
            raise ValueError(f"query task must be one of {QUERY_TASKS + SYMMETRIC}, not {task!r}")
        return self._encode(list(queries), prompt_name=task)

    # -- other modalities -----------------------------------------------------------------------------------
    def embed_single_cell(self, profiles: list[str]) -> np.ndarray:
        """Profiles already serialised by dig.multimodal.single_cell.serialise_cell; no task instruction."""
        if self.mode != "text":
            raise Unsupported("single-cell profiles use the text-only configuration (mode='text')")
        m = self._load()
        old, m.max_seq_length = m.max_seq_length, SINGLE_CELL_TOKENS
        try:
            return self._encode(list(profiles))
        finally:
            m.max_seq_length = old

    def embed_images(self, images: list) -> np.ndarray:
        if self.mode == "text":
            raise Unsupported("images need mode='text+vision'")
        return self._encode([{"image": i} for i in images], processing_kwargs=IMAGE_KWARGS)

    def embed_multimodal(self, inputs: list[dict]) -> np.ndarray:
        """Each input: {"text": "... <|image|> ...", "image": [..]}, one <|image|> per image, filled in order."""
        if self.mode == "text":
            raise Unsupported("mixed inputs need mode='text+vision'")
        for x in inputs:
            n = len(x["image"]) if isinstance(x.get("image"), list | tuple) else int("image" in x)
            if x.get("text", "").count("<|image|>") != n and "text" in x:
                raise ValueError("the text must hold one <|image|> placeholder per image")
        return self._encode(list(inputs), processing_kwargs=IMAGE_KWARGS)

    def get_metadata(self, task: str = "Document") -> dict:
        return {**super().get_metadata(task), "mode": self.mode}
