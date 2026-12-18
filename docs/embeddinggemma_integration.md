# EmbeddingGemma for Biomedicine in DIG

**State on 2026-12-18: written, not run.** The provider in `dig/embeddings/hf.py` follows the model card. The weights
are gated and were not available where the code was written, so no embedding, benchmark number or speed figure for
this model exists in the repository.

## Facts read from the publisher (2026-12-18)

| Item | Value | Where it was read |
|---|---|---|
| Repository | `google/embeddinggemma-biomed`, revision `a25d1dc4e8aa30d1c18f0dec5562e8fdeb08ef56`, released 2026-12-17 | Hugging Face model page |
| Access | Gated: sign in and accept the terms on the model page | model page |
| Terms | Health AI Developer Foundations Terms of Use (the notebooks repository is Apache-2.0) | terms page |
| Size | 744,371,512 parameters; `model.safetensors` 1.49 GB. About 270M are active for text only, 440M with vision | model card |
| Output | 768 dimensions; trained truncations 512 and 256 (128 works but is discouraged) | model card |
| Context | 8,192 tokens | model card |
| Pooling | mean pooling, then L2 normalisation; compare with cosine | model card |
| Library | `sentence-transformers[image]` 6.1.0 or later | model card |
| Precision | bfloat16 on capable GPUs, otherwise float32. **Never float16** | model card |
| Training cutoff | **not published**; training data include 2025 sources | model card |
| Entity-level benchmarks (genes, diseases, graphs) | none published | model card |

Not verified: the GGUF, LiteRT and Ollama variants; any claim about speed on a laptop.

## How DIG calls it

```python
from dig.embeddings.registry import get_provider
p = get_provider("embeddinggemma-biomed", mode="text", dim=768)      # mode: text | text+vision | full
p.health_check()          # {"ok": False, "reason": "..."} until the weights are installed
p.embed_documents([{"title": "cystic fibrosis", "text": "..."}])     # "title: ... | text: ..." documents
p.embed_queries(["lung disease with thick mucus"], task="SearchQuery")
```

- **Loading**: `SentenceTransformer(model_id, revision=..., model_kwargs={"dtype": ...}, config_kwargs={"audio_config": None})`;
  text-only mode also drops the vision tower (`"vision_config": None`).
- **Documents** are formatted as `title: {title} | text: {content}` (`title: none` when there is no title).
- **Queries** use the model's named prompts: SearchQuery, QuestionAnswering, FactChecking, Classification, Clustering,
  SentenceSimilarity. Symmetric tasks put the same prefix on both sides.
- **Truncation** slices the vector and renormalises in float32. Vectors of different dimensions, tasks or models are
  different *spaces*; `assert_comparable` raises if two are mixed.
- **Images**: `encode({"image": ...})`, and `{"text": "<|image|> ...", "image": [...]}` for interleaved input. Written
  from the card, never run.
- **Single cell**: `dig/multimodal/single_cell.py` writes the text profile (18,080 canonical genes, 10,000-count
  normalisation, log1p, histogram header, up to 2,048 genes in tiers). It reproduces the card's worked example. The
  input must be raw counts of one cell; bulk profiles are out of distribution and are refused by default.

## Setting it up (for Ekue)

1. Read the Health AI Developer Foundations terms and the prohibited-use policy. Accepting them is a personal act on
   the Hugging Face account; nobody else can do it for you.
2. Decide the two open questions in `sources.yaml` (`embeddinggemma_biomed`): may DIG download and use the model
   (`status: ok`), and may outputs made with it (neighbour lists, map coordinates) be published. The second is not
   answered by an explicit sentence in the terms. Until it is decided, `outputs_shippable` stays `pending` and
   `dig/web_v4.py` refuses those layers.
3. `pip install -e ".[embed]"`, put the token in `.env` as `HF_TOKEN` (never in a committed file), then:

   ```bash
   dig embeddings download --model embeddinggemma-biomed
   dig embeddings build --entity-type disease --model embeddinggemma-biomed --dry-run
   dig embeddings build --entity-type disease --model embeddinggemma-biomed
   dig similarity build && dig benchmark v4
   ```
4. The benchmark then fills the model's rows in `reports/v4/`. Until that run, every such row says
   "Pending model access".

## What to expect, honestly

- The first load will exercise code that has only been read against documentation. Expect small fixes.
- An 8 GB laptop can probably hold the text-only model in float32, but that is an inference from the weight size, not
  a measurement.
- A language model may already know facts that DIG's time splits hide. With no published cutoff, any prospective
  evaluation that uses this model must be labelled contaminated (`reports/v4/leakage_audit.md`).
- The card describes a research model whose outputs need independent verification. It is not a medical device, and
  DIG does not use it for diagnosis or treatment advice.
