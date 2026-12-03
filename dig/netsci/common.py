"""Shared data loading and network primitives for Phase 4.

Interactome: STRING 12.5 physical, combined score >= 700, largest connected component (LCC).
Disease genes: CAUSED_BY_GENE (curated) + GWAS_LOCUS with L2G >= 0.5, restricted to the
interactome LCC, propagated up MONDO IS_A (a class inherits its descendants' genes).

Primitives
* degree-binned sampling of random gene sets (Menche et al. 2015; Guney et al. 2016): nodes are
  binned by degree, merging bins until each holds >= MIN_BIN nodes; a random set draws each
  member from the bin of the gene it replaces. null="degree+literature" (v3) further splits each degree bin
  into LIT_SPLITS equal-size groups by PubTator paper count, so random sets also match study attention.
* batched multi-source BFS on a sparse adjacency: column j of the frontier matrix is gene set j,
  so 1,000 random sets are expanded together with one sparse x dense product per BFS layer.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import igraph as ig
import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from ..config import DATA, REPORTS

GRAPH = DATA / "graph"
NETSCI = REPORTS / "netsci"
NETSCI.mkdir(parents=True, exist_ok=True)
SEED = 20261201
L2G_MIN = 0.5
MIN_GENES, MAX_GENES = 20, 500
MIN_BIN = 100
LIT_SPLITS = 3  # degree+literature null: literature tertiles within each degree bin
NULLS = ("degree", "degree+literature")
UNREACHABLE = 127  # int8 sentinel


@lru_cache(maxsize=1)
def edges() -> pl.DataFrame:
    return pl.read_parquet(GRAPH / "edges.parquet",
                           columns=["subject", "predicate", "object", "evidence_type", "score"])


@lru_cache(maxsize=1)
def nodes() -> pl.DataFrame:
    return pl.read_parquet(GRAPH / "nodes.parquet", columns=["id", "name", "node_type"])


@lru_cache(maxsize=1)
def disease_meta() -> pl.DataFrame:
    return pl.read_parquet(DATA / "processed" / "nodes_disease.parquet",
                           columns=["id", "name", "top_category", "rare", "depth", "tier"])


@dataclass
class Interactome:
    g: ig.Graph
    names: list[str]
    index: dict[str, int]
    A: sp.csr_matrix
    degree: np.ndarray


NETWORK = "string"   # v3: which interactome the primitives below use; switch with use_network()
NETWORKS = ("string", "huri", "bioplex", "consensus")


@lru_cache(maxsize=1)
def interactome() -> Interactome:
    """LCC of the selected network. "string" = the core graph's INTERACTS_WITH edges (v1/v2 default);
    others = data/processed/networks/<name>.parquet (v3 Phase 1, not merged into the core graph)."""
    if NETWORK == "string":
        ppi = edges().filter(pl.col("predicate") == "INTERACTS_WITH").select("subject", "object")
    else:
        from ..config import PROCESSED
        ppi = pl.read_parquet(PROCESSED / "networks" / f"{NETWORK}.parquet", columns=["subject", "object"])
    g = ig.Graph.TupleList(ppi.iter_rows(), directed=False).connected_components().giant()
    g.simplify()
    names = g.vs["name"]
    el = np.array(g.get_edgelist())
    n = g.vcount()
    A = sp.coo_matrix((np.ones(len(el) * 2, dtype=np.float32),
                       (np.r_[el[:, 0], el[:, 1]], np.r_[el[:, 1], el[:, 0]])), shape=(n, n)).tocsr()
    return Interactome(g, names, {x: i for i, x in enumerate(names)}, A, np.asarray(A.sum(1)).ravel().astype(int))


@lru_cache(maxsize=1)
def ancestors() -> dict[str, set[str]]:
    isa = edges().filter(pl.col("predicate") == "IS_A").select("subject", "object")
    par: dict[str, list[str]] = defaultdict(list)
    for c, p in isa.iter_rows():
        par[c].append(p)
    memo: dict[str, set[str]] = {}
    sys.setrecursionlimit(20000)

    def anc(x: str) -> set[str]:
        if x not in memo:
            s: set[str] = set()
            for p in par.get(x, ()):
                s.add(p)
                s |= anc(p)
            memo[x] = s
        return memo[x]
    for x in list(par):
        anc(x)
    return memo


def related(a: str, b: str) -> bool:
    """True if a and b are the same class or one is an ancestor of the other."""
    A = ancestors()
    return a == b or b in A.get(a, ()) or a in A.get(b, ())


@lru_cache(maxsize=4)
def disease_genes(propagate: bool = True, curated_only: bool = False) -> dict[str, frozenset[int]]:
    """MONDO id -> interactome node indices of its disease genes."""
    I = interactome()
    e = edges()
    parts = [e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object")]
    if not curated_only:
        parts.append(e.filter((pl.col("predicate") == "GWAS_LOCUS") & (pl.col("score") >= L2G_MIN))
                     .select("subject", "object"))
    dg = pl.concat(parts).unique()
    genes: dict[str, set[int]] = defaultdict(set)
    for d, gname in dg.iter_rows():
        i = I.index.get(gname)
        if i is not None:
            genes[d].add(i)
    if propagate:
        anc = ancestors()
        prop: dict[str, set[int]] = defaultdict(set)
        for d, gs in genes.items():
            prop[d] |= gs
            for a in anc.get(d, ()):
                prop[a] |= gs
        genes = prop
    return {d: frozenset(v) for d, v in genes.items()}


def analysis_diseases(lo: int = MIN_GENES, hi: int = MAX_GENES, **kw) -> list[str]:
    return sorted(d for d, g in disease_genes(**kw).items() if lo <= len(g) <= hi)


# ------------------------------------------------------------------ sampling
@lru_cache(maxsize=1)
def degree_bins() -> tuple[np.ndarray, list[np.ndarray]]:
    """bin_of[node] and members[bin]; consecutive degrees merged until a bin has >= MIN_BIN nodes."""
    deg = interactome().degree
    order = np.argsort(deg, kind="stable")
    bins, cur, bin_of = [], [], np.empty(len(deg), dtype=int)
    i = 0
    while i < len(order):
        d = deg[order[i]]
        j = i
        while j < len(order) and deg[order[j]] == d:
            j += 1
        cur.extend(order[i:j])
        i = j
        if len(cur) >= MIN_BIN:
            bins.append(np.array(cur))
            cur = []
    if cur:  # fold the high-degree tail into the last bin
        bins[-1] = np.concatenate([bins[-1], np.array(cur)]) if bins else np.array(cur)
    for b, m in enumerate(bins):
        bin_of[m] = b
    return bin_of, bins


def split_bins_by_covariate(bins: list[np.ndarray], cov: np.ndarray, k: int) -> tuple[np.ndarray, list[np.ndarray], np.ndarray]:
    """Split each bin into k near-equal groups by cov (stable sort, so ties keep node order).
    Returns bin_of[node], members[sub-bin], parent[sub-bin] (the original bin)."""
    sub, parent = [], []
    for b, m in enumerate(bins):
        m = m[np.argsort(cov[m], kind="stable")]
        for part in np.array_split(m, k):
            if len(part):
                sub.append(part)
                parent.append(b)
    bin_of = np.empty(len(cov), dtype=int)
    for j, m in enumerate(sub):
        bin_of[m] = j
    return bin_of, sub, np.array(parent)


@lru_cache(maxsize=1)
def gene_literature() -> np.ndarray:
    """PubTator3 papers per interactome node (reports/v2/gene_attention.parquet; 0 when no NCBI link)."""
    p = REPORTS / "v2" / "gene_attention.parquet"
    I = interactome()
    papers = dict(pl.read_parquet(p, columns=["id", "papers"]).iter_rows()) if p.exists() else {}
    return np.array([papers.get(g, 0) for g in I.names], dtype=float)


@lru_cache(maxsize=1)
def degree_lit_bins() -> tuple[np.ndarray, list[np.ndarray], np.ndarray]:
    return split_bins_by_covariate(degree_bins()[1], gene_literature(), LIT_SPLITS)


def random_sets(genes: np.ndarray, n: int, rng: np.random.Generator, null: str = "degree") -> np.ndarray:
    """n random versions of `genes` (n x len(genes)), sampled without replacement per set, each member drawn
    from the bin of the gene it replaces: degree bins (null="degree") or degree x literature bins
    (null="degree+literature"). If a set has more members in a literature sub-bin than the sub-bin holds, those
    members fall back to the parent degree bin."""
    if null not in NULLS:
        raise ValueError(f"null must be one of {NULLS}")
    d_of, d_bins = degree_bins()
    if null == "degree":
        bin_of, bins, parent = d_of, d_bins, np.arange(len(d_bins))
    else:
        bin_of, bins, parent = degree_lit_bins()
    by_bin: dict[int, list[int]] = defaultdict(list)
    for k, gidx in enumerate(genes):
        by_bin[bin_of[gidx]].append(k)
    if null != "degree":  # overflow -> parent degree bin
        merged: dict[tuple[str, int], list[int]] = defaultdict(list)
        for b, cols in by_bin.items():
            merged[("lit", b) if len(cols) <= len(bins[b]) else ("deg", int(parent[b]))] += cols
        pools = {k: (bins[k[1]] if k[0] == "lit" else d_bins[k[1]]) for k in merged}
        groups = [(pools[k], cols) for k, cols in merged.items()]
    else:
        groups = [(bins[b], cols) for b, cols in by_bin.items()]
    out = np.empty((n, len(genes)), dtype=np.int64)
    for pool, cols in groups:
        for r in range(n):
            out[r, cols] = rng.choice(pool, size=len(cols), replace=False)
    return out


@contextmanager
def use_network(name: str):
    """Temporarily run every network primitive (interactome, disease genes, degree/literature bins, BFS) on
    another interactome. Caches are cleared on entry and on exit."""
    global NETWORK
    if name not in NETWORKS:
        raise ValueError(f"network must be one of {NETWORKS}")
    old = NETWORK

    def clear():
        for f in (interactome, disease_genes, degree_bins, degree_lit_bins, gene_literature):
            f.cache_clear()
    NETWORK = name
    clear()
    try:
        yield interactome()
    finally:
        NETWORK = old
        clear()


# ------------------------------------------------------------------ distances
def bfs_to_sets(sets: list[np.ndarray] | np.ndarray, max_d: int = 30) -> np.ndarray:
    """Distance from every node to the nearest member of each set: returns (len(sets) x N) int8."""
    A = interactome().A
    n = A.shape[0]
    k = len(sets)
    F = np.zeros((n, k), dtype=np.float32)
    for j, s in enumerate(sets):
        F[np.asarray(s), j] = 1.0
    D = np.full((n, k), UNREACHABLE, dtype=np.int8)
    visited = F > 0
    D[visited] = 0
    frontier = F
    for d in range(1, max_d + 1):
        nxt = (A @ frontier) > 0
        nxt &= ~visited
        if not nxt.any():
            break
        D[nxt] = d
        visited |= nxt
        frontier = nxt.astype(np.float32)
    return D.T.copy()


def lcc_size(idx: np.ndarray) -> int:
    if len(idx) == 0:
        return 0
    sub = interactome().A[idx][:, idx]
    _, lab = connected_components(sub, directed=False)
    return int(np.bincount(lab).max())


def bh_fdr(p: np.ndarray) -> np.ndarray:
    p = np.asarray(p, dtype=float)
    n = len(p)
    o = np.argsort(p)
    q = p[o] * n / (np.arange(n) + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n)
    out[o] = np.minimum(q, 1)
    return out


def name_of() -> dict[str, str]:
    n = nodes()
    return dict(zip(n["id"], n["name"]))


def write_json(name: str, data: dict) -> Path:
    p = NETSCI / f"{name}.json"
    p.write_text(json.dumps(data, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return p
