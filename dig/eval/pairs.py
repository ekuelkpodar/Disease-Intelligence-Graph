"""Roadmap R1: a pair-level evaluation with a degree-aware null (the edge prior).

The benchmark ranks candidates within one disease. Within one disease the degree-preserving edge prior is a monotone
function of the candidate's training degree, so there it is the popularity baseline again. Across diseases it is
not: a pair of a well-studied disease and a well-studied gene is likely to be a link whatever the biology. This
module pools every ranked (disease, candidate) pair of a split and asks two things.

  1. How far does degree alone go? The pooled AUROC of the edge prior, which knows only how many training labels
     the disease and the candidate have.
  2. Does a scorer add anything at equal prior? Pairs are cut into N_BINS bins of equal size by their prior; the
     scorer's AUROC is computed inside each bin that holds both classes and averaged with the number of positives
     as weight. A scorer that only re-states degree is near 0.5 here.

The edge prior
  `edge_prior_xswap` is the definition: the share of degree-preserving random rewirings (XSwap; Hanhijarvi et al.
  2009, used for Hetionet by Himmelstein et al. 2017) in which the pair is a link. It is exact in the limit but
  slow, and is used in the tests.
  `edge_prior_approx` is a closed form, u*v / sqrt((u*v)^2 + (m - u - v + 1)^2) for degrees u, v and m links. It was
  compared on 2026-12-31 with the Methods of Zietz et al., GigaScience 2024 (doi:10.1093/gigascience/giae001,
  "Analytical approximation of the edge prior"), as returned by PubMed Central: it is the printed formula. The
  supplement with the derivation was not read. The paper says the approximation assumes independent edges, is best
  on sparse networks, and ranks pairs like the permutation prior while being less well calibrated. So only its
  ordering is used here (bins and AUROC), never its value as a probability; the tests check the ordering against
  the permutation prior on a toy graph.

Scores of different diseases are not on one scale, so each disease's scores are turned into rank percentiles among
its ranked candidates before pooling (centred, so a fully tied list is 0.5 whatever its length). The stratified AUROC therefore measures ranking within a disease at equal
prior; it cannot reward a scorer for knowing which diseases have more links.

Constants are fixed here. Do not tune them against a split.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.stats import rankdata

from . import metrics as M
from .baselines import popularity_vector
from .splits import Split

N_BINS = 10
MIN_BIN_POS = 5              # a prior bin needs this many positives and negatives to count
XSWAP_MULTIPLIER = 10        # swap attempts per link and permutation, as in Hetionet
SEED = 0


def edge_prior_approx(u: np.ndarray, v: np.ndarray, m: float) -> np.ndarray:
    """Closed-form approximation for source degrees u (rows), target degrees v (columns) and m links: a
    len(u) x len(v) matrix. 0 when either degree is 0."""
    uv = np.outer(np.asarray(u, dtype=float), np.asarray(v, dtype=float))
    rest = m - np.asarray(u, dtype=float)[:, None] - np.asarray(v, dtype=float)[None, :] + 1
    with np.errstate(invalid="ignore", divide="ignore"):
        p = uv / np.sqrt(uv ** 2 + rest ** 2)
    return np.where(uv > 0, p, 0.0)


def xswap(edges: list[tuple[int, int]], rng: np.random.Generator, multiplier: int = XSWAP_MULTIPLIER) -> list[tuple[int, int]]:
    """One degree-preserving rewiring of a bipartite edge list: pick two links (a, b), (c, d) and swap their targets
    to (a, d), (c, b) unless that would duplicate a link."""
    E = list(edges)
    have = set(E)
    n = len(E)
    if n < 2:
        return E
    for _ in range(multiplier * n):
        i, j = rng.integers(0, n, 2)
        (a, b), (c, d) = E[i], E[j]
        if a == c or b == d or (a, d) in have or (c, b) in have:
            continue
        have.discard((a, b)), have.discard((c, d))
        have.add((a, d)), have.add((c, b))
        E[i], E[j] = (a, d), (c, b)
    return E


def edge_prior_xswap(A: sp.spmatrix | np.ndarray, n_perm: int = 200, seed: int = SEED) -> np.ndarray:
    """Share of `n_perm` rewirings in which each (row, column) pair is a link. Rewirings are chained."""
    A = sp.coo_matrix(A)
    edges = [(int(a), int(b)) for a, b, w in zip(A.row, A.col, A.data) if w]
    rng = np.random.default_rng(seed)
    out = np.zeros(A.shape)
    for _ in range(n_perm):
        edges = xswap(edges, rng)
        r, c = zip(*edges) if edges else ((), ())
        out[list(r), list(c)] += 1
    return out / n_perm


def split_prior(split: Split) -> np.ndarray:
    """D x C edge prior from each disease's own training fold: u = the disease's training labels, v = the
    candidate's training degree in that fold, m = the fold's training links."""
    P = np.zeros((len(split.diseases), len(split.candidates)))
    for fold, rows in split.by_fold().items():
        v = popularity_vector(split, fold)
        train = split.fold_train[fold]
        u = np.array([len(train.get(split.diseases[i], ())) for i in rows], dtype=float)
        P[rows] = edge_prior_approx(u, v, float(v.sum()))
    return P


def _labels(split: Split) -> tuple[np.ndarray, np.ndarray]:
    """(ranked, positive): D x C boolean matrices."""
    D, C = len(split.diseases), len(split.candidates)
    ranked, y = np.ones((D, C), dtype=bool), np.zeros((D, C), dtype=bool)
    for i, d in enumerate(split.diseases):
        if split.exclude[d]:
            ranked[i, list(split.exclude[d])] = False
        if split.test[d]:
            y[i, list(split.test[d])] = True
    return ranked, y & ranked


def centred_percentile(v: np.ndarray) -> np.ndarray:
    """(average rank - 0.5) / n, in (0, 1). Unlike rank / n it gives 0.5 to a fully tied list of any length, so a
    scorer with no opinion does not look informative when diseases with different numbers of candidates are pooled."""
    return (rankdata(v) - 0.5) / len(v)


def stratified_auroc(s: np.ndarray, y: np.ndarray, prior: np.ndarray, n_bins: int = N_BINS, min_pos: int = MIN_BIN_POS) -> dict:
    """AUROC inside bins of equal size by prior (ties in the prior stay in one bin), weighted by positives."""
    order = rankdata(prior, method="min")
    bins = np.minimum((order - 1) * n_bins // len(prior), n_bins - 1)
    used, num, den = 0, 0.0, 0
    for b in np.unique(bins):
        k = bins == b
        pos = int(y[k].sum())
        if pos < min_pos or int(k.sum()) - pos < min_pos:
            continue
        used += 1
        num += pos * M.auroc(s[k], y[k])
        den += pos
    return {"bins_used": used, "bins": len(np.unique(bins)), "positives_in_used_bins": den,
            "auroc": (num / den) if den else None}


def pair_level(split: Split, scores: dict[str, np.ndarray], prior: np.ndarray | None = None) -> dict:
    """Pooled pair-level block for one split. scores: scorer name -> D x C matrix (NaN = not covered)."""
    prior = split_prior(split) if prior is None else prior
    ranked, y = _labels(split)
    if not y.any() or y[ranked].all():
        return {"status": "not available: the pooled pairs hold one class only"}
    pr, yy = prior[ranked], y[ranked]
    out = {"status": "ok", "pairs": int(ranked.sum()), "positives": int(yy.sum()), "n_bins": N_BINS,
           "prior": "closed-form approximation of the degree-preserving edge prior; only its ordering is used",
           "prior_auroc": M.auroc(pr, yy), "prior_auprc": M.auprc(pr, yy),
           "share_of_positives_with_zero_prior": float((pr[yy] == 0).mean()), "scorers": {}}
    for name, S in scores.items():
        S = np.asarray(S, dtype=float)
        pct = np.full(S.shape, np.nan)
        for i in range(S.shape[0]):
            ok = ranked[i] & np.isfinite(S[i])
            if ok.sum() >= 2:
                pct[i, ok] = centred_percentile(S[i, ok])
        ok = ranked & np.isfinite(pct)
        s, yk, pk = pct[ok], y[ok], prior[ok]
        if not yk.any() or yk.all():
            out["scorers"][name] = {"pairs": int(ok.sum()), "status": "not available: one class only among covered pairs"}
            continue
        st = stratified_auroc(s, yk, pk)
        out["scorers"][name] = {"pairs": int(ok.sum()), "positives": int(yk.sum()), "coverage": float(ok.sum() / ranked.sum()),
                                "pooled_auroc": M.auroc(s, yk), "prior_auroc_same_pairs": M.auroc(pk, yk),
                                "auroc_at_equal_prior": st["auroc"], "prior_bins_used": st["bins_used"],
                                "positives_in_used_bins": st["positives_in_used_bins"]}
    return out
