"""v3 Phase 5a: biomedical sentence embeddings for diseases and genes (replacing TF-IDF in the Map).

Encoders (local, CPU/MPS, pinned revisions; sources.yaml):
  pubmedbert  NeuML/pubmedbert-base-embeddings (Apache-2.0), mean pooling, the primary encoder
  sapbert     cambridgeltl/SapBERT-from-PubMedBERT-fulltext (Apache-2.0), [CLS] pooling, ablation
Disease text: MONDO label + synonyms + definition (the same text the Map's TF-IDF block reads).
Gene text (GenePT idea): "SYMBOL (approved name). NCBI Gene summary. UniProt function." NCBI summaries come from
E-utilities (scripts/fetch_v3.py ncbi_gene); UniProt function text is the OT 26.09 target table.

Outputs: data/processed/v3_text_{disease,gene}_{model}.parquet (id, vector float32, L2-normalised).

Scorers (benchmarked by dig/eval/bench.py):
  text_gene_centroid       cosine of each gene's text vector to the centroid of the disease's training genes
  text_disease_gene        cosine of the disease's text vector to each gene's text vector (no training labels)
  text_similar_diseases    drugs of the 25 training diseases nearest in disease-text space (drug tasks)
Gene text is a 2026 snapshot, so it may describe associations found after the 21.09 time-split cut. That is
measured (leakage audit: how often a held-out positive's gene text names the disease, vs random pairs).
"""
from __future__ import annotations

import gzip
import json
import re
import time
from functools import lru_cache

import numpy as np
import polars as pl

from ..config import FIGURES, PROCESSED, RAW
from ..eval.baselines import Scorer, to_task
from ..eval.common import SEED, write_json
from ..netsci import common as nc

MODELS = {"pubmedbert": ("NeuML/pubmedbert-base-embeddings", "b79526d6ef3645e0df4530322e266f24c829f5ef", "mean"),
          "sapbert": ("cambridgeltl/SapBERT-from-PubMedBERT-fulltext", "090663c3ae57bf35ffe4d0d468a2a88d03051a4d", "cls")}
PRIMARY = "pubmedbert"
MAX_TOKENS = 256
SIM_K = 25
NCBI = RAW / "ncbi_gene"


def path(entity: str, model: str = PRIMARY):
    return PROCESSED / f"v3_text_{entity}_{model}.parquet"


def unit(M: np.ndarray) -> np.ndarray:
    return M / np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-12)


# ---------------------------------------------------------------- text
def disease_texts() -> dict[str, str]:
    nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name", "synonyms", "definition"])
    return {r["id"]: ". ".join(x for x in [r["name"] or "", "; ".join(r["synonyms"] or []), r["definition"] or ""] if x)
            for r in nd.iter_rows(named=True) if r["name"]}


def ncbi_summaries() -> dict[str, str]:
    """Ensembl gene id -> NCBI Gene summary (via the Ensembl cross-reference in gene_info)."""
    if not (NCBI / "gene_summaries.jsonl").exists():
        return {}
    with gzip.open(NCBI / "Homo_sapiens.gene_info.gz", "rt") as fh:
        info = pl.read_csv(fh.read().encode(), separator="\t", columns=["GeneID", "dbXrefs"], infer_schema=False)
    ens = {}
    for gid, xr in info.iter_rows():
        m = re.search(r"Ensembl:(ENSG\d+)", xr or "")
        if m:
            ens[gid] = m.group(1)
    out = {}
    for line in (NCBI / "gene_summaries.jsonl").read_text().splitlines():
        x = json.loads(line)
        if x["summary"] and x["GeneID"] in ens:
            out[ens[x["GeneID"]]] = x["summary"]
    return out


def gene_texts() -> dict[str, str]:
    t = pl.read_parquet(RAW / "open_targets" / "target" / "*.parquet",
                        columns=["id", "approvedSymbol", "approvedName", "functionDescriptions"])
    ncbi = ncbi_summaries()
    out = {}
    for gid, sym, name, fn in t.iter_rows():
        body = " ".join(x for x in [ncbi.get(gid, ""), " ".join(fn or [])] if x)
        if body:
            out[gid] = f"{sym} ({name}). {body}"
    return out


# ---------------------------------------------------------------- encoding
def _model(key: str):
    from sentence_transformers import SentenceTransformer, models
    name, rev, pool = MODELS[key]
    tr = models.Transformer(name, max_seq_length=MAX_TOKENS, model_args={"revision": rev},
                            tokenizer_args={"revision": rev}, config_args={"revision": rev})
    return SentenceTransformer(modules=[tr, models.Pooling(tr.get_word_embedding_dimension(), pooling_mode=pool)],
                               device=_device())


def _device() -> str:
    import torch
    return "mps" if torch.backends.mps.is_available() else "cpu"


def encode(texts: dict[str, str], key: str, batch: int = 16, chunk: int = 1024) -> pl.DataFrame:
    """Chunked so an 8 GB machine does not swap: the MPS allocator cache is emptied after every chunk."""
    import torch
    ids = sorted(texts)
    m = _model(key)
    parts = []
    for k in range(0, len(ids), chunk):
        parts.append(m.encode([texts[i] for i in ids[k:k + chunk]], batch_size=batch, normalize_embeddings=True,
                              show_progress_bar=False, convert_to_numpy=True).astype(np.float32))
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
        print(f"  {key}: {min(k + chunk, len(ids))}/{len(ids)}", flush=True)
    V = np.vstack(parts)
    del m
    return pl.DataFrame({"id": ids}).with_columns(pl.Series("vector", V, dtype=pl.Array(pl.Float32, V.shape[1])))


def build() -> dict:
    """Primary encoder for diseases and genes; the SapBERT ablation only for diseases (the Map evaluation)."""
    stats = {}
    for ent, fn, models_ in (("disease", disease_texts, tuple(MODELS)), ("gene", gene_texts, (PRIMARY,))):
        texts = fn()
        for k in models_:
            f = path(ent, k)
            t0 = time.time()
            if not f.exists():
                encode(texts, k).write_parquet(f)
            stats[f"{ent}_{k}"] = {"rows": len(texts), "seconds": round(time.time() - t0, 1)}
    return stats


@lru_cache(maxsize=8)
def vectors(entity: str, model: str = PRIMARY) -> dict[str, np.ndarray]:
    df = pl.read_parquet(path(entity, model))
    return dict(zip(df["id"].to_list(), df["vector"].to_numpy()))


def matrix(entity: str, ids: list[str], model: str = PRIMARY) -> tuple[np.ndarray, np.ndarray]:
    """Rows for ids (zero rows where missing) and a has-text mask."""
    V = vectors(entity, model)
    dim = len(next(iter(V.values())))
    z = np.zeros(dim, dtype=np.float32)
    return np.stack([V.get(i, z) for i in ids]), np.array([i in V for i in ids])


# ---------------------------------------------------------------- scorers
class TextGeneCentroid(Scorer):
    name = "text_gene_centroid"
    kind = "text"
    description = "GenePT-style: cosine of each gene's text embedding to the centroid of the disease's training genes"

    def score(self, split):
        E, _ = matrix("gene", nc.interactome().names)
        C = unit(np.stack([E[split.seeds[d]].mean(0) if len(split.seeds[d]) else np.zeros(E.shape[1]) for d in split.diseases]))
        return to_task(split, C @ E.T)


class TextDiseaseGene(Scorer):
    name = "text_disease_gene"
    kind = "text"
    description = "cosine of the disease's text embedding (MONDO label, synonyms, definition) to each gene's text embedding"

    def score(self, split):
        E, _ = matrix("gene", nc.interactome().names)
        D, _ = matrix("disease", split.diseases)
        return to_task(split, D @ E.T)


class TextSimilarDiseases(Scorer):
    name = "text_similar_diseases"
    tasks = ("drug",)
    kind = "text"
    description = f"drugs of the {SIM_K} training diseases nearest in disease-text space, weighted by cosine"

    def score(self, split):
        out = np.zeros((len(split.diseases), len(split.candidates)))
        Dq, _ = matrix("disease", split.diseases)
        for f, rows in split.by_fold().items():
            tr = {d: s for d, s in split.fold_train[f].items() if s}
            names = sorted(tr)
            T, has = matrix("disease", names)
            L = np.zeros((len(names), len(split.candidates)))
            for k, d in enumerate(names):
                L[k, list(tr[d])] = 1
            S = Dq[rows] @ T.T
            S[:, ~has] = -1
            for r, i in enumerate(rows):
                s = S[r].copy()
                s[[k for k, x in enumerate(names) if nc.related(x, split.diseases[i])]] = -1  # never the lineage's own labels
                top = np.argsort(-s)[:SIM_K]
                top = top[s[top] > 0]
                out[i] = s[top] @ L[top]
        return out


TEXT_SCORERS = [TextGeneCentroid(), TextDiseaseGene(), TextSimilarDiseases()]


# ---------------------------------------------------------------- evaluation
def map_ablation() -> dict:
    """The Map's held-out-structure evaluation (dig/v2/map.evaluate) for each text block alone."""
    from collections import defaultdict

    from ..v2 import map as M
    ids = pl.read_parquet(nc.NETSCI / "umap_diseases.parquet")["id"].to_list()
    meta = nc.disease_meta()
    cat = dict(zip(meta["id"], meta["top_category"]))
    curated = defaultdict(set)
    for d, g in nc.edges().filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object").iter_rows():
        curated[d].add(g)
    B = {"tfidf": M.tfidf_block(ids)}
    for k in MODELS:
        B[k], _ = matrix("disease", ids, k)
    return {"diseases": len(ids), "blocks": M.evaluate(ids, B, curated, cat)}


def leakage_audit() -> dict:
    """How often does a time-split positive's gene text name the disease (label or synonym, >= 6 characters), vs
    random disease-gene pairs? A large ratio means the text already 'knows' post-2021 associations."""
    from ..eval.splits import time_split_genes
    sp_ = time_split_genes()
    names = nc.interactome().names
    gt = {k: v.lower() for k, v in gene_texts().items()}
    nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name", "synonyms"])
    lab = {r["id"]: [x.lower() for x in [r["name"], *(r["synonyms"] or [])] if x and len(x) >= 6] for r in nd.iter_rows(named=True)}

    def hit(d, g):
        t = gt.get(names[g], "")
        return any(x in t for x in lab.get(d, ()))
    pos = [(d, g) for d in sp_.diseases for g in sp_.test[d]]
    rng = np.random.default_rng(SEED)
    neg = [(sp_.diseases[rng.integers(len(sp_.diseases))], int(rng.integers(len(names)))) for _ in range(len(pos))]
    train = [(d, int(g)) for d in sp_.diseases for g in sp_.seeds[d]]
    p, n, t = (float(np.mean([hit(*x) for x in s])) for s in (pos, neg, train))
    return {"positives": len(pos), "share_positive_text_names_disease": p, "share_random_pair": n,
            "share_training_pair": t, "ratio_positive_vs_random": p / n if n else None}


def run() -> dict:
    t0 = time.time()
    enc = build()
    stats = {"encoders": {k: {"model": v[0], "revision": v[1], "pooling": v[2]} for k, v in MODELS.items()},
             "encoding": enc, "gene_text": {"genes": len(gene_texts()), "with_ncbi_summary": len(ncbi_summaries())},
             "map_ablation": map_ablation(), "leakage": leakage_audit(), "seconds": round(time.time() - t0, 1)}
    write_json("text", stats)
    figure(stats)
    from .index import text_md
    text_md(stats)
    return stats


def figure(s: dict) -> None:
    from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
    ev = s["map_ablation"]["blocks"]
    ks = list(ev)
    keys = [("knn10_share_gene", "10-NN share a curated gene"), ("knn10_same_category", "10-NN same MONDO category"),
            ("auroc_shared_gene_pairs", "AUROC, gene-sharing pairs")]
    fig, axes = new_fig(1, 3, (10.5, 3.4))
    for ax, (k, title) in zip(axes, keys):
        ax.bar(ks, [ev[b][k] for b in ks], color=[CATEGORICAL[i] for i in range(len(ks))])
        for i, b in enumerate(ks):
            ax.text(i, ev[b][k], f"{ev[b][k]:.2f}", ha="center", va="bottom", fontsize=8, color=TEXT)
        ax.set_title(title, fontsize=9, loc="left", color=TEXT)
        ax.set_ylim(0, 1)
    finish(fig, FIGURES / "v3_text_map_ablation.png",
           f"{s['map_ablation']['diseases']:,} Map diseases; MONDO text; encoders: " + ", ".join(v['model'] for v in s['encoders'].values()))


if __name__ == "__main__":
    print(json.dumps(run(), indent=1, default=str))
