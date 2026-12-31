"""Roadmap R1 (docs/roadmap_after_v3.md): stronger baselines and a harder benchmark. No new data.

Scorers (registered in registry.py):
  l3            Kovacs et al. 2019: degree-normalised count of length-3 walks between a candidate and the disease
                genes, sum over seeds s of sum over u, v of a_gu a_uv a_vs / sqrt(k_u k_v). Proteins interact with
                the partners of proteins similar to them, so length 3 fits PPI data better than common neighbours.
  heat          heat-kernel diffusion from the disease genes, exp(-t L) with L = I - A D^-1 (HotNet-style). Unlike
                RWR it has no restart, so t alone sets how far the signal spreads. t is fixed, not tuned.
  multiplex_rwr random walk with restart on the stack of interactomes (STRING, HuRI, BioPlex), after Valdeolivas et
                al. 2019 and MultiXrank: at each step the walker moves inside its layer with probability 1 - delta or
                jumps to the same gene in another layer with probability delta; a gene with no edge in a layer always
                jumps. The score is the mean visiting probability over layers. delta and the restart are fixed.
  dwpc_direct   degree-weighted path count (Himmelstein et al. 2017, damping 0.4) for the metapath
                drug - target gene - disease. Drug task only.
  dwpc_ppi      the same for drug - target - interacting gene - disease, or gene - interacting gene - disease on
                gene tasks. Damping divides each step by degree^0.4, so paths through hubs count less.
  gene_classifier   GenePlexus-style (Liu et al. 2020): for each disease an L2 logistic regression on the genes'
                interactome adjacency rows; positives are the disease's training genes, negatives are sampled from
                the training genes of other diseases, so "is a known disease gene at all" cannot separate them.
                Diseases with fewer than MIN_POS training genes are not scored (NaN).
Benchmark additions:
  novelty_strata      each scorer's AUROC among candidates with no training label in the disease's fold ("new") and
                      among those with at least one ("known"). Popularity is constant among the new candidates, so
                      it scores exactly 0.5 there: a method that is above 0.5 on "new" ranks candidates that
                      popularity cannot tell apart. This is the test of whether a method does more than rediscover.
  connected_share     share of gene sets whose largest connected component covers at least half of the set.

  similarity_adjusted proximity re-weighted by clusters of the predicted drug-disease network (SAveRUNNER, Fiscon
                      et al., PLoS Comput Biol 2021, doi:10.1371/journal.pcbi.1008686; Methods read on 2026-12-31).
                      The paper leaves several details unstated; each choice made here is listed in the function's
                      docstring and none was tried against a split. The scorer (`proximity_similarity_adjusted` in
                      dig/eval/methods.py) reuses the harness's proximity z, which randomises the drug's targets
                      only, 100 times; the paper randomises both sets 1,000 times.

Not done here, and why:
  diffusion state distance   needs a dense N x N matrix (about 2.6 GB at 18,000 genes): too large for the 8 GB laptop.
  edge-prior permutation     within one disease the degree-preserving edge prior is a monotone function of the
                             candidate's degree, so as a scorer it ranks exactly like popularity. It belongs in a
                             pair-level (not per-disease) evaluation: that is `dig/eval/pairs.py`, written and
                             tested on synthetic splits, first run with the next `make bench`.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import expm_multiply
from sklearn.linear_model import LogisticRegression

from ..netsci import common as nc
from . import metrics as M
from .baselines import RESTART, RWR_ITERS, Scorer, popularity_vector, seed_matrix, target_matrix, to_task
from .common import SEED
from .splits import Split

HEAT_T = 1.0          # diffusion time, fixed in advance; not tuned against any split
DELTA = 0.5           # multiplex walk: probability of changing layer at a step (Valdeolivas et al. default)
LAYERS = ("string", "huri", "bioplex")
DAMPING = 0.4         # Hetionet's degree damping exponent
MIN_POS, NEG_PER_POS, CHUNK = 5, 10, 400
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


def multiplex_rwr(layers: list[sp.csr_matrix], X: np.ndarray, restart: float = RESTART, delta: float = DELTA,
                  iters: int = RWR_ITERS) -> np.ndarray:
    """D x N mean visiting probability over layers. All layers share the node order; a node without edges in a
    layer is allowed (it only passes probability on to the other layers)."""
    n_l = len(layers)
    if n_l == 1:
        delta = 0.0
    W, stay = [], []
    for A in layers:
        deg = np.asarray(A.sum(0)).ravel()
        W.append(sp.csr_matrix(A @ sp.diags(1 / np.maximum(deg, 1))))
        stay.append(np.where(deg > 0, 1 - delta, 0.0)[:, None])        # isolated in this layer: always jump
    P0 = (X / np.maximum(X.sum(0, keepdims=True), 1e-12)) / n_l         # restart spread equally over layers
    P = [P0.copy() for _ in layers]
    for _ in range(iters):
        jump = [(1 - stay[k]) * P[k] for k in range(n_l)]
        tot = sum(jump)
        P = [(1 - restart) * (W[k] @ (stay[k] * P[k]) + ((tot - jump[k]) / (n_l - 1) if n_l > 1 else 0.0))
             + restart * P0 for k in range(n_l)]
    return (sum(P) / n_l).T


def damped(Mx: sp.spmatrix, w: float = DAMPING) -> sp.csr_matrix:
    """Divide every entry by (row degree x column degree)^w, the degree-weighting of a path step."""
    Mx = sp.csr_matrix(Mx, dtype=np.float64)
    B = Mx.copy()
    B.data[:] = 1.0
    r, c = np.asarray(B.sum(1)).ravel(), np.asarray(B.sum(0)).ravel()
    return sp.diags(np.where(r > 0, r, 1.0) ** -w) @ Mx @ sp.diags(np.where(c > 0, c, 1.0) ** -w)


def dwpc(steps: list[sp.spmatrix], w: float = DAMPING) -> np.ndarray:
    """Degree-weighted path count along a chain of incidence matrices (start x ... x end), dense result."""
    out = damped(steps[0], w)
    for m in steps[1:]:
        out = out @ damped(m, w)
    return np.asarray(out.todense())


def classifier_scores(A: sp.csr_matrix, seeds: list[np.ndarray], seed: int = SEED) -> np.ndarray:
    """D x N decision values; rows of diseases with fewer than MIN_POS seeds are NaN."""
    A = sp.csr_matrix(A, dtype=np.float64)
    rng = np.random.default_rng(seed)
    pool = np.unique(np.concatenate([s for s in seeds if len(s)])) if any(len(s) for s in seeds) else np.array([], int)
    out = np.full((len(seeds), A.shape[0]), np.nan, dtype=np.float32)
    for i, s in enumerate(seeds):
        neg = np.setdiff1d(pool, s)
        if len(s) < MIN_POS or len(neg) < MIN_POS:
            continue
        neg = rng.choice(neg, size=min(len(neg), NEG_PER_POS * len(s)), replace=False)
        rows = np.r_[s, neg]
        clf = LogisticRegression(C=1.0, solver="liblinear", class_weight="balanced")
        clf.fit(A[rows], np.r_[np.ones(len(s)), np.zeros(len(neg))])
        out[i] = A @ clf.coef_.ravel() + clf.intercept_[0]
    return out


def stacked_layers() -> list[sp.csr_matrix]:
    """Each interactome re-indexed to the default interactome's genes (genes it lacks get no edges)."""
    base = nc.interactome()
    n, out = len(base.names), []
    for net in LAYERS:
        with nc.use_network(net) as I:
            pos = np.array([base.index.get(g, -1) for g in I.names])
            C = sp.coo_matrix(I.A)
            keep = (pos[C.row] >= 0) & (pos[C.col] >= 0)
            out.append(sp.csr_matrix((np.ones(keep.sum()), (pos[C.row[keep]], pos[C.col[keep]])), shape=(n, n)))
    return out


class MultiplexRWR(Scorer):
    name = "multiplex_rwr"
    kind = "network"
    description = (f"random walk with restart {RESTART} over the stacked {', '.join(LAYERS)} interactomes, "
                   f"layer-jump probability {DELTA} (both fixed)")

    def score(self, split):
        layers, X = stacked_layers(), seed_matrix(split).tocsc()
        parts = [multiplex_rwr(layers, X[:, j:j + CHUNK].toarray()).astype(np.float32)      # chunks bound the memory
                 for j in range(0, X.shape[1], CHUNK)]
        return to_task(split, np.vstack(parts))


class DWPC(Scorer):
    kind = "network"

    def __init__(self, via_ppi: bool):
        self.via_ppi = via_ppi
        self.name = "dwpc_ppi" if via_ppi else "dwpc_direct"
        self.tasks = ("gene", "drug") if via_ppi else ("drug",)
        self.description = ("degree-weighted path count, damping 0.4: "
                            + ("candidate (or drug target) - interacting gene - disease gene" if via_ppi
                               else "drug - target gene that is a disease gene"))

    def score(self, split):
        G = seed_matrix(split)                                         # N x D
        steps = [nc.interactome().A.astype(np.float64), G] if self.via_ppi else [G]
        if split.task == "drug":
            T = target_matrix(split)
            T.data[:] = 1.0                                            # incidence, not the row-normalised mean
            steps = [T, *steps]
        return dwpc(steps).T


class GeneClassifier(Scorer):
    name = "gene_classifier"
    kind = "learned"
    description = (f"per-disease L2 logistic regression on interactome adjacency rows; negatives sampled from other "
                   f"diseases' training genes; diseases with fewer than {MIN_POS} training genes are not scored")

    def score(self, split):
        A = nc.interactome().A.astype(np.float64)
        return to_task(split, classifier_scores(A, [split.seeds[d] for d in split.diseases]))


R1_SCORERS = [L3(), Heat(), MultiplexRWR(), DWPC(False), DWPC(True), GeneClassifier()]


def novelty_strata(split: Split, scores: dict[str, np.ndarray]) -> dict:
    """scores: scorer name -> D x C matrix. Per scorer and stratum: diseases evaluated, median AUROC with a
    bootstrap CI, and whether the CI excludes 0.5 on the "new" stratum. "Above chance" is declared only on at least
    MIN_AHEAD diseases (the same minimum as the studied strata); below that the stratum is marked too small."""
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
        n_new = new.get("diseases", 0)
        out[name]["too_few_diseases_on_new"] = bool(0 < n_new < MIN_AHEAD)
        out[name]["above_chance_on_new"] = bool(n_new >= MIN_AHEAD and new["ci"][0] > 0.5)
    return out


MIN_AHEAD = 10        # "ahead of the reference" is only declared on at least this many diseases
SA_Z = -1.65          # a drug-disease pair is "proximal" at z <= this (the paper's threshold)
SA_C = 10.0           # steepness of the final sigmoid (the paper's value); its midpoint is max(x) / 2


def similarity_adjusted(p: np.ndarray, z: np.ndarray, z_max: float = SA_Z, c: float = SA_C) -> tuple[np.ndarray, dict]:
    """SAveRUNNER's adjusted and normalised similarity for a diseases x drugs matrix.

    p   closest proximity (smaller is closer); z   its z-score (smaller is more significant).
    As the paper states it:
      similarity = (max(p) - p) / max(p)
      network    = bipartite drug-disease graph of the pairs with z <= z_max
      clusters   = greedy optimisation of modularity on that network
      QC         = W_in / (W_in + W_out + P) per cluster
      adjusted   = (1 + QC) * similarity for a pair in one cluster, similarity otherwise
      score      = 1 / (1 + exp(-c * (adjusted - d))), c = 10, d = max(adjusted) / 2
    Not stated in the paper, chosen here once and not tuned:
      max(p) and max(adjusted) are taken over every pair with a finite p;
      the clustering is networkx's greedy modularity, weighted by similarity;
      W_in and W_out are sums of similarity over the network's edges; P = nodes in the cluster / nodes in the network;
      "a pair in one cluster" is any drug and disease that fall in the same cluster, whether or not the pair itself
      is an edge (so a non-proximal pair inside a cluster is raised too: that is the method's way of proposing it);
      the paper outputs proximal pairs only; a benchmark needs every candidate ranked, so every pair gets a score;
      a pair with no finite p (no path, or a drug with no target in the network) scores 0.
    Returns the score matrix and a summary (pairs in the network, clusters, their sizes and QC range)."""
    import networkx as nx
    p = np.asarray(p, dtype=float)
    z = np.asarray(z, dtype=float)
    ok = np.isfinite(p)
    out = np.zeros_like(p)
    info: dict = {"pairs": int(ok.sum()), "network_pairs": 0, "clusters": 0, "pairs_adjusted": 0, "z_max": z_max, "c": c}
    if not ok.any() or p[ok].max() <= 0:
        return out, info | {"note": "no finite, positive proximity: nothing to score"}
    m = p[ok].max()
    sim = np.where(ok, (m - np.where(ok, p, m)) / m, 0.0)
    edge = ok & np.isfinite(z) & (z <= z_max + 1e-6)      # tolerance: cached scores are float32
    adj = sim.copy()
    if edge.any() and sim[edge].sum() <= 0:
        # every proximal pair sits at the largest distance, so the network has no weight and modularity is undefined
        info |= {"network_pairs": int(edge.sum()), "note": "the proximal-pair network has zero total weight: nothing adjusted"}
    elif edge.any():
        G = nx.Graph()
        ii, jj = np.nonzero(edge)
        G.add_weighted_edges_from((("d", int(i)), ("c", int(j)), float(sim[i, j])) for i, j in zip(ii, jj))
        comms = nx.community.greedy_modularity_communities(G, weight="weight")
        of = {n: k for k, cset in enumerate(comms) for n in cset}
        w_in = np.zeros(len(comms))
        w_out = np.zeros(len(comms))
        for a, b, w in G.edges(data="weight"):
            if of[a] == of[b]:
                w_in[of[a]] += w
            else:
                w_out[of[a]] += w
                w_out[of[b]] += w
        size = np.array([len(cset) for cset in comms], dtype=float)
        den = w_in + w_out + size / G.number_of_nodes()
        qc = np.divide(w_in, den, out=np.zeros_like(w_in), where=den > 0)
        cd = np.array([of.get(("d", i), -1) for i in range(p.shape[0])])
        cc = np.array([of.get(("c", j), -2) for j in range(p.shape[1])])
        same = ok & (cd[:, None] == cc[None, :])
        adj = np.where(same, (1 + qc[np.clip(cd, 0, None)])[:, None] * sim, sim)
        info |= {"network_pairs": int(edge.sum()), "clusters": len(comms), "pairs_adjusted": int(same.sum()),
                 "largest_cluster": int(size.max()), "qc_min": float(qc.min()), "qc_max": float(qc.max())}
    d = adj[ok].max() / 2
    out[ok] = 1.0 / (1.0 + np.exp(-c * (adj[ok] - d)))
    return out, info


STUDIED = ("few", "many")
TDL_ORDER = ("Tdark", "Tbio", "Tchem", "Tclin")


def studied_groups(pop: np.ndarray) -> tuple[np.ndarray, float | None]:
    """Candidates with at least one training label, cut at the median of their training-label counts: "few" is at or
    below the median, "many" above it. Returns a label array ("" for candidates with no training label) and the cut
    (None when no candidate has a label). The rule is fixed here; ties go to "few", so "many" can be the smaller
    group and is empty when every known candidate has the same count."""
    lab = np.full(len(pop), "", dtype=object)
    known = pop > 0
    if not known.any():
        return lab, None
    cut = float(np.median(pop[known]))
    lab[known & (pop <= cut)] = STUDIED[0]
    lab[known & (pop > cut)] = STUDIED[1]
    return lab, cut


def _by_group(split: Split, scores: dict[str, np.ndarray], group_of, names: tuple[str, ...], reference: str) -> dict:
    """Shared by `studied_strata` and `level_strata`. `group_of(fold)` gives one label per candidate. Per scorer
    and group: diseases evaluated, median AUROC with a bootstrap CI and, when the reference scorer is present, the
    median paired difference against it over the diseases both were evaluated on, with a CI and whether that
    interval is above 0. "Ahead" needs at least MIN_AHEAD diseases: on one disease a bootstrap interval is a point."""
    labs = {f: group_of(f) for f in split.by_fold()}
    per: dict[str, dict[str, dict[str, float]]] = {n: {g: {} for g in names} for n in scores}
    for i, d in enumerate(split.diseases):
        mask = np.ones(len(split.candidates), dtype=bool)
        if split.exclude[d]:
            mask[list(split.exclude[d])] = False
        y = np.zeros(len(split.candidates), dtype=bool)
        y[list(split.test[d])] = True
        lab = labs[split.folds[d]]
        for g in names:
            sel = mask & (lab == g)
            for name, S in scores.items():
                s = np.asarray(S[i], dtype=float)
                ok = sel & np.isfinite(s)
                if ok.sum() < MIN_STRATUM or not y[ok].any() or y[ok].all():
                    continue
                per[name][g][d] = M.auroc(s[ok], y[ok])
    out: dict = {}
    for name, st in per.items():
        out[name] = {}
        for g, v in st.items():
            if not v:
                out[name][g] = {"diseases": 0}
                continue
            a = np.array(list(v.values()))
            lo, hi = M.bootstrap_ci(a)
            cell = {"diseases": len(a), "median_auroc": float(np.median(a)), "ci": [lo, hi]}
            ref = per.get(reference, {}).get(g, {})
            both = [d for d in v if d in ref]
            if name != reference and both:
                diff = np.array([v[d] - ref[d] for d in both])
                dlo, dhi = M.bootstrap_ci(diff)
                cell["vs_reference"] = {"diseases": len(both), "median_diff": float(np.median(diff)), "ci": [dlo, dhi],
                                        "ahead": bool(dlo > 0 and len(both) >= MIN_AHEAD),
                                        "too_few_diseases": len(both) < MIN_AHEAD}
            out[name][g] = cell
    return out


def studied_strata(split: Split, scores: dict[str, np.ndarray], reference: str = "popularity") -> dict:
    """Roadmap R1 item 3: each scorer among little-studied and among well-studied candidates, where "studied" is
    the number of training labels a candidate has in the disease's fold. That count is frozen at the split date, so
    this stratifier is not leaky. Inside a group popularity still varies, so it is not at chance there: the
    comparison that matters is the paired difference against it in the "few" group. Candidates with no training
    label are the "new" stratum of `novelty_strata` and are not repeated here."""
    cuts: dict[str, float | None] = {}
    sizes: dict[str, dict[str, int]] = {}

    def group_of(fold: str) -> np.ndarray:
        lab, cut = studied_groups(popularity_vector(split, fold))
        cuts[fold] = cut
        sizes[fold] = {g: int((lab == g).sum()) for g in STUDIED}
        return lab
    res = _by_group(split, scores, group_of, STUDIED, reference)
    return {"measure": "training labels of the candidate in the disease's fold", "frozen_at_split": True,
            "rule": "candidates with at least one training label, cut at their median count; ties go to \"few\"",
            "reference": reference, "reference_run": reference in scores, "min_diseases_ahead": MIN_AHEAD, "cut_by_fold": cuts, "candidates_by_fold": sizes, "min_stratum": MIN_STRATUM,
            "scorers": res}


def level_strata(split: Split, scores: dict[str, np.ndarray], levels: dict[str, str], reference: str = "popularity",
                 current_data: bool = True) -> dict:
    """The same table by target development level (Pharos/TCRD: Tdark < Tbio < Tchem < Tclin), for gene tasks.
    `levels` maps a candidate id to its level; candidates without one are counted and left out. The table is today's,
    so on a time split it is leaky as a stratifier (a gene can have moved up a level because of the discovery being
    predicted): `leaky_on_time_split` says so and the report must repeat it."""
    lab = np.array([levels.get(c, "") if levels.get(c) in TDL_ORDER else "" for c in split.candidates], dtype=object)
    res = _by_group(split, scores, lambda fold: lab, TDL_ORDER, reference)
    return {"measure": "target development level", "reference": reference, "reference_run": reference in scores,
            "min_diseases_ahead": MIN_AHEAD, "min_stratum": MIN_STRATUM,
            "candidates": {g: int((lab == g).sum()) for g in TDL_ORDER}, "candidates_without_level": int((lab == "").sum()),
            "leaky_on_time_split": bool(current_data), "scorers": res}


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
