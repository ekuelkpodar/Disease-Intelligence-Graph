"""Baseline scorers every method must beat: popularity, literature, random, Adamic-Adar, RWR, earlier trials.

Each scorer returns a (len(split.diseases) x len(split.candidates)) float array; higher = more likely.
Gene tasks score interactome genes; drug tasks score a drug by aggregating gene scores over its targets.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import polars as pl
import scipy.sparse as sp

from ..netsci import common as nc
from ..v2 import common as v2
from .common import SEED
from .splits import Split

RESTART = 0.5
RWR_ITERS = 40


# ---------------------------------------------------------------- helpers shared by scorers
def popularity_vector(split: Split, fold: str) -> np.ndarray:
    """Training degree of each candidate in a fold: diseases per gene, or training indications per drug."""
    pop = np.zeros(len(split.candidates))
    for s in split.fold_train[fold].values():
        if s:
            pop[list(s)] += 1
    return pop


def seed_matrix(split: Split) -> sp.csr_matrix:
    """N x D indicator of each evaluated disease's seed genes."""
    N = nc.interactome().A.shape[0]
    rows, cols = [], []
    for j, d in enumerate(split.diseases):
        rows += split.seeds[d].tolist()
        cols += [j] * len(split.seeds[d])
    return sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(N, len(split.diseases)))


def target_matrix(split: Split) -> sp.csr_matrix:
    """C x N row-normalised drug-target incidence (drug score = mean of gene scores over its targets)."""
    N = nc.interactome().A.shape[0]
    rows, cols, vals = [], [], []
    for j, t in enumerate(split.targets):
        rows += [j] * len(t)
        cols += t.tolist()
        vals += [1 / len(t)] * len(t)
    return sp.csr_matrix((vals, (rows, cols)), shape=(len(split.targets), N))


def to_task(split: Split, gene_scores: np.ndarray) -> np.ndarray:
    """D x N gene scores -> D x C scores for the split's task."""
    if split.task == "gene":
        return gene_scores
    return np.asarray((target_matrix(split) @ gene_scores.T).T)


def rwr_matrix(A: sp.csr_matrix, X: np.ndarray, restart: float = RESTART, iters: int = RWR_ITERS) -> np.ndarray:
    """Random walk with restart from each column of X (seed indicators, columns normalised to sum 1).
    Column-stochastic W = A D^-1; returns D x N visiting probabilities."""
    deg = np.asarray(A.sum(0)).ravel()
    W = A @ sp.diags(1 / np.maximum(deg, 1))
    P0 = X / np.maximum(X.sum(0, keepdims=True), 1e-12)
    P = P0.copy()
    for _ in range(iters):
        P = (1 - restart) * (W @ P) + restart * P0
    return P.T


def adamic_adar_matrix(A: sp.csr_matrix, X: np.ndarray) -> np.ndarray:
    """AA(g, S) = sum over s in S of sum over common neighbours z of g and s of 1 / log(deg z). Returns D x N."""
    deg = np.asarray(A.sum(1)).ravel()
    w = np.where(deg > 1, 1 / np.log(np.maximum(deg, 2)), 0.0)
    return np.asarray(A @ (sp.diags(w) @ (A @ X))).T


@lru_cache(maxsize=1)
def gene_papers() -> dict[str, int]:
    """PubTator3 papers per Ensembl gene (v2 attention table); 0 = no NCBI link (unknown, not unstudied)."""
    p = v2.V2 / "gene_attention.parquet"
    df = pl.read_parquet(p, columns=["id", "papers"])
    return dict(zip(df["id"], df["papers"]))


# ---------------------------------------------------------------- scorers
class Scorer:
    name = ""
    tasks: tuple[str, ...] = ("gene", "drug")
    kind = "baseline"
    leaky = False         # True: trained on data that includes the held-out labels; reported separately
    description = ""

    def score(self, split: Split) -> np.ndarray:
        raise NotImplementedError


class Popularity(Scorer):
    name = "popularity"
    description = "training degree: diseases per gene, or training indications per drug"

    def score(self, split):
        out = np.zeros((len(split.diseases), len(split.candidates)))
        for f, rows in split.by_fold().items():
            out[rows] = popularity_vector(split, f)
        return out


class Literature(Scorer):
    name = "literature"
    tasks = ("gene",)
    description = "PubTator3 papers mentioning the gene (2026 counts: shares the future-knowledge leak)"

    def score(self, split):
        P = gene_papers()
        v = np.log1p(np.array([P.get(g, 0) for g in split.candidates], dtype=float))
        return np.tile(v, (len(split.diseases), 1))


class Random(Scorer):
    name = "random"
    description = "uniform random scores (seeded)"

    def score(self, split):
        return np.random.default_rng(SEED).random((len(split.diseases), len(split.candidates)))


class AdamicAdar(Scorer):
    name = "adamic_adar"
    description = "Adamic-Adar on the interactome between candidate (or its targets) and the disease genes"

    def score(self, split):
        A = nc.interactome().A.astype(np.float64)
        return to_task(split, adamic_adar_matrix(A, seed_matrix(split).toarray()))


class RWR(Scorer):
    name = "rwr"
    description = f"random walk with restart {RESTART} from the disease genes on the interactome"

    def score(self, split):
        A = nc.interactome().A.astype(np.float64)
        return to_task(split, rwr_matrix(A, seed_matrix(split).toarray()))


class EarlierTrial(Scorer):
    name = "earlier_trial"
    tasks = ("drug",)
    description = "1 if the drug-disease pair was already in the training labels at any phase (trial history), else 0"

    def score(self, split):
        out = np.zeros((len(split.diseases), len(split.candidates)))
        for i, d in enumerate(split.diseases):
            s = split.train_of(d).get(d, ())
            if s:
                out[i, list(s)] = 1.0
        return out


class SharedTarget(Scorer):
    name = "shared_target"
    tasks = ("drug",)
    description = ("number of the disease's own training drugs that share a target with the candidate (a 'same class as "
                   "a drug the disease already has' rule), ties broken by popularity; equals popularity when the "
                   "disease has no training drugs (always, on the zero-shot split)")

    def score(self, split):
        n = len(split.candidates)
        rows = [j for j, t in enumerate(split.targets) for _ in t]
        cols = [int(g) for t in split.targets for g in t]
        M = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, max(cols, default=0) + 1))
        share = ((M @ M.T) > 0).astype(np.float64)       # drug x drug, 1 if they share a target (diagonal included)
        out = np.zeros((len(split.diseases), n))
        for i, d in enumerate(split.diseases):
            pop = popularity_vector(split, split.folds[d])
            own = sorted(split.train_of(d).get(d, ()))
            cnt = np.asarray(share[own].sum(0)).ravel() if own else np.zeros(n)
            out[i] = cnt + pop / (pop.max() + 1)
        return out


BASELINES = [Popularity(), Literature(), Random(), AdamicAdar(), RWR(), EarlierTrial(), SharedTarget()]
