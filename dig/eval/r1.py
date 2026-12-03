"""Roadmap R1 (docs/roadmap_after_v3.md): stronger baselines and a harder benchmark. No new data.

Scorers (registered in registry.py):
  l3            Kovacs et al. 2019: degree-normalised count of length-3 walks between a candidate and the disease
                genes, sum over seeds s of sum over u, v of a_gu a_uv a_vs / sqrt(k_u k_v). Proteins interact with
                the partners of proteins similar to them, so length 3 fits PPI data better than common neighbours.
  heat          heat-kernel diffusion from the disease genes, exp(-t L) with L = I - A D^-1 (HotNet-style). Unlike
                RWR it has no restart, so t alone sets how far the signal spreads. t is fixed, not tuned.
Benchmark additions:
  novelty_strata      each scorer's AUROC among candidates with no training label in the disease's fold ("new") and
                      among those with at least one ("known"). Popularity is constant among the new candidates, so
                      it scores exactly 0.5 there: a method that is above 0.5 on "new" ranks candidates that
                      popularity cannot tell apart. This is the test of whether a method does more than rediscover.
  connected_share     share of gene sets whose largest connected component covers at least half of the set.

Not done here, and why:
  diffusion state distance   needs a dense N x N matrix (about 2.6 GB at 18,000 genes): too large for the 8 GB laptop.
  edge-prior permutation     within one disease the degree-preserving edge prior is a monotone function of the
                             candidate's degree, so as a scorer it ranks exactly like popularity. It belongs in a
                             pair-level (not per-disease) evaluation, which the harness does not have yet.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import expm_multiply

from ..netsci import common as nc
from . import metrics as M
from .baselines import Scorer, popularity_vector, seed_matrix, to_task
from .splits import Split

HEAT_T = 1.0          # diffusion time, fixed in advance; not tuned against any split
MIN_STRATUM = 5       # a stratum needs this many candidates and at least one positive and one negative


def l3_matrix(A: sp.csr_matrix, X: np.ndarray) -> np.ndarray:
    """D x N L3 scores for seed indicator columns X (N x D)."""
    deg = np.asarray(A.sum(1)).ravel()
    Dh = sp.diags(1 / np.sqrt(np.maximum(deg, 1)))
    return np.asarray(A @ (Dh @ (A @ (Dh @ (A @ X))))).T


def heat_matrix(A: sp.csr_matrix, X: np.ndarray, t: float = HEAT_T) -> np.ndarray:
    """D x N heat after time t from each column of X (normalised to sum 1). expm_multiply never forms exp(-tL)."""
    deg = np.asarray(A.sum(0)).ravel()
    L = sp.identity(A.shape[0], format="csr") - A @ sp.diags(1 / np.maximum(deg, 1))
    P0 = X / np.maximum(X.sum(0, keepdims=True), 1e-12)
    return np.asarray(expm_multiply(-t * L.tocsc(), P0)).T


class L3(Scorer):
    name = "l3"
    kind = "network"
    description = "degree-normalised length-3 walks between the candidate (or its targets) and the disease genes"

    def score(self, split):
        A = nc.interactome().A.astype(np.float64)
        return to_task(split, l3_matrix(A, seed_matrix(split).toarray()))


class Heat(Scorer):
    name = "heat"
    kind = "network"
    description = f"heat-kernel diffusion (t = {HEAT_T}, fixed) from the disease genes on the interactome"

    def score(self, split):
        A = nc.interactome().A.astype(np.float64)
        return to_task(split, heat_matrix(A, seed_matrix(split).toarray()))


R1_SCORERS = [L3(), Heat()]


def novelty_strata(split: Split, scores: dict[str, np.ndarray]) -> dict:
    """scores: scorer name -> D x C matrix. Per scorer and stratum: diseases evaluated, median AUROC with a
    bootstrap CI, and whether the CI excludes 0.5 on the "new" stratum."""
    pops = {f: popularity_vector(split, f) for f in split.by_fold()}
    per: dict[str, dict[str, list[float]]] = {n: {"new": [], "known": []} for n in scores}
    for i, d in enumerate(split.diseases):
        mask = np.ones(len(split.candidates), dtype=bool)
        if split.exclude[d]:
            mask[list(split.exclude[d])] = False
        y = np.zeros(len(split.candidates), dtype=bool)
        y[list(split.test[d])] = True
        pop = pops[split.folds[d]]
        for stratum, sel in (("new", mask & (pop == 0)), ("known", mask & (pop > 0))):
            for name, S in scores.items():
                s = np.asarray(S[i], dtype=float)
                ok = sel & np.isfinite(s)
                if ok.sum() < MIN_STRATUM or not y[ok].any() or y[ok].all():
                    continue
                per[name][stratum].append(M.auroc(s[ok], y[ok]))
    out = {}
    for name, st in per.items():
        out[name] = {}
        for stratum, v in st.items():
            if not v:
                out[name][stratum] = {"diseases": 0}
                continue
            lo, hi = M.bootstrap_ci(np.array(v))
            out[name][stratum] = {"diseases": len(v), "median_auroc": float(np.median(v)), "ci": [lo, hi]}
        new = out[name]["new"]
        out[name]["above_chance_on_new"] = bool(new.get("diseases") and new["ci"][0] > 0.5)
    return out


def connected_share(A: sp.csr_matrix, sets: list[np.ndarray], min_genes: int = 2, min_fraction: float = 0.5) -> dict:
    """Of the gene sets with at least `min_genes` genes: the share whose largest connected component (in the
    subgraph the set induces) holds at least `min_fraction` of the set, and the share that is fully connected."""
    A = sp.csr_matrix(A)
    n = half = full = 0
    for s in sets:
        if len(s) < min_genes:
            continue
        _, lab = connected_components(A[s][:, s], directed=False)
        lcc = np.bincount(lab).max()
        n += 1
        half += lcc >= min_fraction * len(s)
        full += lcc == len(s)
    return {"sets": n, "mostly_connected": int(half), "fully_connected": int(full),
            "share_mostly_connected": half / n if n else None, "share_fully_connected": full / n if n else None}
