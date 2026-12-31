"""DIG's existing prediction methods as registered scorers (v1 netsci + v2 time-split embeddings).

  distance          -(shortest interactome distance from the gene to the nearest disease gene)
  diamond           DIAMOnD (Ghiassian 2015) addition order, 200 iterations, then connectivity -log10 p
  ppi / expression / pathways / multimodal
                    cosine of the gene's embedding to the centroid of the disease genes (v2 time split, moved here)
  multimodal+popularity   v2's exploratory sum of rank percentiles (kept for reproducibility)
  proximity_closest -(Guney 2016 closest distance d_c from the drug's targets to the disease genes)
  proximity_z       -(z of d_c against 100 degree-matched random target sets; disease genes fixed, a cheaper null
                    than the paper's two-sided randomisation, documented as a deviation)
  similar_diseases  drugs of the 25 training diseases most similar to the disease by gene Jaccard, weighted by it
  node2vec          cosine of v1 node2vec vectors (trained on the current graph: LEAKY on every split here)
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.sparse.linalg import svds

from ..config import PROCESSED
from ..netsci import common as nc
from .baselines import Scorer, popularity_vector, target_matrix, to_task
from .common import SEED
from .splits import Split

DIM = 64
DIAMOND_ITER = 200
PROX_RAND = 100
SIM_K = 25


# ---------------------------------------------------------------- gene embeddings (from dig/v2/timesplit.py)
def unit(M: np.ndarray) -> np.ndarray:
    return M / np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-12)


@lru_cache(maxsize=1)
def gene_embeddings() -> dict[str, np.ndarray]:
    """PPI (SVD of the normalised adjacency), expression (GTEx v10 tissue profile, PCA 32), pathways (Reactome
    TF-IDF + SVD) and multimodal (the three unit blocks concatenated); rows = interactome indices."""
    I = nc.interactome()
    n = len(I.names)
    out = {}
    deg = np.asarray(I.A.sum(1)).ravel()
    Dm = sp.diags(1 / np.sqrt(np.maximum(deg, 1)))
    u, s, _ = svds((Dm @ I.A @ Dm).astype(np.float64), k=DIM)
    out["PPI"] = u * s
    tpm = pl.read_parquet(PROCESSED / "gtex_tpm.parquet").pivot(on="tissue", index="gene", values="tpm")
    tissues = [t for t in tpm.columns if t != "gene"]
    X = np.zeros((n, len(tissues)))
    for g, *v in tpm.select("gene", *tissues).iter_rows():
        if g in I.index:
            X[I.index[g]] = np.log2(np.array(v, dtype=float) + 1)
    X = (X - X.mean(1, keepdims=True)) / np.maximum(X.std(1, keepdims=True), 1e-9)
    Xc = X - X.mean(0)
    U, S, _ = np.linalg.svd(Xc, full_matrices=False)
    out["expression"] = U[:, :32] * S[:32]
    pw = nc.edges().filter(pl.col("predicate") == "PARTICIPATES_IN").select("subject", "object")
    paths = {p: j for j, p in enumerate(sorted(set(pw["object"])))}
    r, cidx = [], []
    for g, p in pw.iter_rows():
        if g in I.index:
            r.append(I.index[g])
            cidx.append(paths[p])
    P = sp.csr_matrix((np.ones(len(r)), (r, cidx)), shape=(n, len(paths)))
    idf = np.log(n / np.maximum(np.asarray((P > 0).sum(0)).ravel(), 1))
    u, s, _ = svds((P @ sp.diags(idf)).astype(np.float64), k=DIM)
    out["pathways"] = u * s
    out["multimodal"] = np.hstack([unit(out["PPI"]), unit(out["expression"]), unit(out["pathways"])])
    return {k: unit(v) for k, v in out.items()}


def centroid_scores(E: np.ndarray, split: Split) -> np.ndarray:
    C = np.stack([E[split.seeds[d]].mean(0) for d in split.diseases])
    return E @ unit(C).T  # N x D


def ordinal_pct(v: np.ndarray) -> np.ndarray:
    return np.argsort(np.argsort(v)) / len(v)


class Embedding(Scorer):
    kind = "embedding"

    def __init__(self, block: str):
        self.block = block
        self.name = block.lower() if block != "PPI" else "ppi_embedding"
        self.description = f"cosine to the disease-gene centroid, {block} gene embedding"

    def score(self, split):
        return to_task(split, centroid_scores(gene_embeddings()[self.block], split).T)


class MultimodalPopularity(Scorer):
    name = "multimodal+popularity"
    tasks = ("gene",)
    kind = "combination"
    description = "sum of ordinal rank percentiles of multimodal and popularity (v2, exploratory)"

    def score(self, split):
        mm = centroid_scores(gene_embeddings()["multimodal"], split).T
        out = np.empty_like(mm)
        for f, rows in split.by_fold().items():
            rp = ordinal_pct(popularity_vector(split, f))
            for i in rows:
                out[i] = ordinal_pct(mm[i]) + rp
        return out


# ---------------------------------------------------------------- distance-based
def seed_distances(split: Split) -> np.ndarray:
    return nc.bfs_to_sets([split.seeds[d] for d in split.diseases]).astype(np.float64)  # D x N


class Distance(Scorer):
    name = "distance"
    tasks = ("gene",)
    kind = "network"
    description = "minus the shortest interactome distance to the nearest disease gene"

    def score(self, split):
        return -seed_distances(split)


class ProximityClosest(Scorer):
    name = "proximity_closest"
    tasks = ("drug",)
    kind = "network"
    description = "minus Guney 2016 closest distance d_c from the drug targets to the disease genes"

    def score(self, split):
        return -np.asarray((target_matrix(split) @ seed_distances(split).T).T)


class ProximityZ(Scorer):
    tasks = ("drug",)
    kind = "network"

    def __init__(self, null: str = "degree"):
        self.null = null
        self.name = "proximity_z" if null == "degree" else "proximity_z_lit"
        self.description = (f"minus z of d_c vs {PROX_RAND} random target sets matched on {null} "
                            "(disease genes fixed)")

    def score(self, split):
        N = nc.interactome().A.shape[0]
        rng = np.random.default_rng(SEED + 1)
        rows, cols, vals = [], [], []
        for j, t in enumerate(split.targets):
            R = nc.random_sets(t, PROX_RAND, rng, null=self.null)  # PROX_RAND x |t|
            for r in range(PROX_RAND):
                rows += [j * PROX_RAND + r] * len(t)
                cols += R[r].tolist()
                vals += [1 / len(t)] * len(t)
        Mr = sp.csr_matrix((vals, (rows, cols)), shape=(len(split.targets) * PROX_RAND, N))
        M = target_matrix(split)
        D = seed_distances(split)
        out = np.empty((len(split.diseases), len(split.candidates)))
        for a in range(0, len(split.diseases), 32):
            Dd = D[a:a + 32]
            dc = np.asarray((M @ Dd.T).T)
            rnd = np.asarray((Mr @ Dd.T).T).reshape(len(Dd), len(split.targets), PROX_RAND)
            out[a:a + 32] = -(dc - rnd.mean(2)) / np.maximum(rnd.std(2), 1e-9)
        return out


class SimilarityAdjustedProximity(Scorer):
    name = "proximity_similarity_adjusted"
    tasks = ("drug",)
    kind = "network"
    description = ("SAveRUNNER: closest proximity turned into a similarity and raised for drug-disease pairs in one "
                   "cluster of the proximal-pair network (z <= -1.65); uses this harness's proximity z (targets "
                   "randomised, 100 sets), not the paper's (both sets, 1,000)")

    def __init__(self):
        self.meta: dict[str, dict] = {}

    def score(self, split):
        from .r1 import similarity_adjusted
        from .registry import REGISTRY, cached_score
        p = -np.asarray(cached_score(REGISTRY["proximity_closest"], split), dtype=float)
        z = -np.asarray(cached_score(REGISTRY["proximity_z"], split), dtype=float)
        p = np.where(np.asarray(target_matrix(split).sum(1)).ravel()[None, :] > 0, p, np.inf)   # no target in the network
        S, self.meta[split.name] = similarity_adjusted(p, z)
        return S


def _diamond_one(seeds: np.ndarray) -> list[int]:
    from ..netsci.diamond import diamond
    return diamond(seeds, DIAMOND_ITER)[0]


def diamond_orders(split: Split) -> list[list[int]]:
    """DIAMOnD addition orders per evaluated disease, cached by split name + seed content."""
    import hashlib
    import json

    from .common import CACHE
    key = hashlib.sha1(json.dumps([[d, split.seeds[d].tolist()] for d in split.diseases]).encode()).hexdigest()[:12]
    path = CACHE / f"diamond_{split.name}_{DIAMOND_ITER}_{key}.json"
    if path.exists():
        return json.loads(path.read_text())
    nc.interactome()  # build before forking so workers inherit it
    with ProcessPoolExecutor(max_workers=6) as ex:
        orders = list(ex.map(_diamond_one, [split.seeds[d] for d in split.diseases], chunksize=4))
    path.write_text(json.dumps(orders))
    return orders


class Diamond(Scorer):
    name = "diamond"
    tasks = ("gene", "drug")
    kind = "network"
    description = (f"DIAMOnD: the {DIAMOND_ITER} added genes in addition order, then every other gene by its "
                   "connectivity significance -log10 p to the final module")

    def score(self, split):
        from scipy.stats import hypergeom
        I = nc.interactome()
        A, deg, N = I.A, I.degree, I.A.shape[0]
        G = np.zeros((len(split.diseases), N))
        for i, (d, added) in enumerate(zip(split.diseases, diamond_orders(split))):
            mod = np.r_[split.seeds[d], np.array(added, dtype=int)]
            ks = np.asarray(A[:, mod].sum(1)).ravel()
            # continuous tail: hypergeometric connectivity p of each gene to the final module (DIAMOnD's own
            # statistic), capped below the added genes so the addition order always ranks first
            lp = -np.log10(np.maximum(hypergeom.sf(ks - 1, N, len(mod), deg), 1e-300))
            lp[ks == 0] = 0.0
            G[i] = np.minimum(lp, 299.0)
            G[i, added] = 1000 + DIAMOND_ITER - np.arange(len(added))   # first added = highest
            if split.task == "drug":
                G[i, split.seeds[d]] = 2000                               # targets that are disease genes count most
        return to_task(split, G)


# ---------------------------------------------------------------- label-based (drug tasks)
class SimilarDiseases(Scorer):
    name = "similar_diseases"
    tasks = ("drug",)
    kind = "network"
    description = f"drugs of the {SIM_K} training diseases with the highest disease-gene Jaccard, weighted by it"

    def score(self, split):
        out = np.zeros((len(split.diseases), len(split.candidates)))
        N = nc.interactome().A.shape[0]
        for f, rows in split.by_fold().items():
            tr = {d: s for d, s in split.fold_train[f].items() if s and split.genes_all.get(d)}
            names = sorted(tr)
            if not names:
                continue
            gi, gj = [], []
            for k, d in enumerate(names):
                g = list(split.genes_all[d])
                gi += [k] * len(g)
                gj += g
            Gm = sp.csr_matrix((np.ones(len(gi)), (gi, gj)), shape=(len(names), N))
            di, dj = [], []
            for k, d in enumerate(names):
                di += [k] * len(tr[d])
                dj += list(tr[d])
            L = sp.csr_matrix((np.ones(len(di)), (di, dj)), shape=(len(names), len(split.candidates)))
            size = np.asarray(Gm.sum(1)).ravel()
            for i in rows:
                d = split.diseases[i]
                s = split.seeds[d]
                inter = np.asarray(Gm[:, s].sum(1)).ravel()
                jac = inter / (size + len(s) - inter)
                jac[[k for k, x in enumerate(names) if x == d]] = 0  # never use the disease's own labels
                top = np.argsort(-jac)[:SIM_K]
                top = top[jac[top] > 0]
                if len(top):
                    out[i] = np.asarray(L[top].T @ jac[top]).ravel()
        return out


# ---------------------------------------------------------------- the same scorers on another interactome (v3 Phase 1)
class OnNetwork(Scorer):
    """rwr / distance / proximity_closest computed on another interactome (HuRI, BioPlex, consensus), mapped back
    onto the split's candidates by gene id. Candidates the network does not cover (gene absent; drug with no target
    in it) and diseases with no disease gene in it score NaN: the harness then evaluates the scorer, and popularity
    as its comparator, on the covered candidates only (coverage would otherwise masquerade as signal)."""
    kind = "network"

    def __init__(self, base: str, net: str):
        self.base, self.net = base, net
        self.name = f"{base}@{net}"
        self.tasks = {"rwr": ("gene", "drug"), "distance": ("gene",), "proximity_closest": ("drug",)}[base]
        self.description = f"{base} on the {net} interactome"

    def score(self, split):
        from .baselines import rwr_matrix
        names = nc.interactome().names
        seeds = {d: [names[i] for i in split.seeds[d]] for d in split.diseases}
        tnames = [[names[i] for i in t] for t in split.targets] if split.task == "drug" else None
        cand = split.candidates
        with nc.use_network(self.net) as I:
            Nn = I.A.shape[0]
            S = [np.array(sorted(I.index[g] for g in seeds[d] if g in I.index), dtype=int) for d in split.diseases]
            ok = np.array([len(x) > 0 for x in S])
            if self.base == "rwr":
                X = np.zeros((Nn, len(S)))
                for j, x in enumerate(S):
                    X[x, j] = 1.0
                G = rwr_matrix(I.A.astype(np.float64), X)            # D x Nn
                floor = np.nan
            else:
                G = np.full((len(S), Nn), np.nan)
                if ok.any():
                    G[ok] = -nc.bfs_to_sets([x for x in S if len(x)]).astype(np.float64)
                floor = np.nan
            if split.task == "gene":
                pos = np.array([I.index.get(g, -1) for g in cand])
                out = np.full((len(S), len(cand)), floor)
                have = pos >= 0
                out[:, have] = G[:, pos[have]]
            else:
                out = np.full((len(S), len(cand)), floor)
                for j, tn in enumerate(tnames):
                    ti = [I.index[g] for g in tn if g in I.index]
                    if ti:
                        out[:, j] = G[:, ti].mean(1)
        out[~ok] = floor
        return out


NETWORK_SCORERS = [OnNetwork(b, n) for n in ("huri", "bioplex", "consensus")
                   for b in ("rwr", "distance", "proximity_closest")]


# ---------------------------------------------------------------- leaky reference
@lru_cache(maxsize=1)
def node2vec_vectors() -> dict[str, np.ndarray]:
    df = pl.read_parquet(nc.NETSCI / "embeddings.parquet")
    return {i: np.asarray(v, dtype=np.float32) for i, v in zip(df["id"], df["vector"])}


class Node2Vec(Scorer):
    name = "node2vec"
    kind = "embedding"
    leaky = True
    description = "cosine of v1 node2vec vectors; trained on the current graph, so it has seen the held-out labels"

    def score(self, split):
        V = node2vec_vectors()
        dim = len(next(iter(V.values())))
        z = np.zeros(dim, dtype=np.float32)
        C = unit(np.stack([V.get(x, z) for x in split.candidates]))
        Dv = unit(np.stack([V.get(d, z) for d in split.diseases]))
        return Dv @ C.T


METHODS = [Distance(), Diamond(), Embedding("PPI"), Embedding("expression"), Embedding("pathways"),
           Embedding("multimodal"), MultimodalPopularity(), ProximityClosest(), ProximityZ(), ProximityZ("degree+literature"), SimilarityAdjustedProximity(), SimilarDiseases(),
           Node2Vec(), *NETWORK_SCORERS]
