"""Roadmap R6: fuse the disease-disease layers into one network and compare with the Phase 6 reducibility result.

    python -m dig.v3.fusion_r6        (make r6-fusion)

It needs no downloaded data: the inputs are the committed diseasome projections `reports/netsci/projection_*.parquet`
and the Phase 6 result in `reports/v3/trajectories.json`. It writes `reports/v3/fusion_r6.json`, a figure, and the
markdown through `fusion_r6_md` in `dig/v3/index.py`.

Method
  Similarity network fusion (Wang et al., Nat Methods 11:333, 2014). Per layer v, with weighted adjacency W:
    P_v(i,j) = W(i,j) / (2 * sum_{k != i} W(i,k)) for j != i, and P_v(i,i) = 1/2          (full kernel)
    S_v(i,j) = W(i,j) / sum_{k in N_i} W(i,k) for j among the K strongest neighbours of i  (local kernel)
    repeat T times:  P_v <- S_v * mean_{u != v}(P_u) * S_v^T, then normalise as above and symmetrise
    fused = mean_v P_v
  The published method assumes every sample is measured in every layer. Here a disease can have no link in a layer.
  This module's choice, which is not part of the published method: such a disease gets an identity row in that
  layer's P and S, so the layer says nothing about its neighbours and it takes the other layers' average.

What is tested, and against what
  Leave one layer out: fuse the other layers, then ask how well the result ranks the held-out layer's links above
  non-links, among diseases that have a link in the held-out layer (AUROC on sampled pairs). Compared with:
    average   the plain mean of the other layers' P, no diffusion
    degree    the product of the two diseases' numbers of links over the other layers (the popularity baseline)
    single    each other layer alone (reported for all; the best one is an upper reference chosen after the fact,
              not a method)
  Comparison with Phase 6: the rank correlation between the Jensen-Shannon distance of two layers (Phase 6) and how
  well one predicts the other's links here, and the mean cross-prediction inside and outside the group Phase 6
  called redundant.

Rules fixed before any result was read (do not change them afterwards)
  UNIVERSE   diseases present in at least MIN_LAYERS = 3 layers. Phase 6's sensitivity universe; chosen over the
             main one (2 layers, 10,176 diseases) so that dense matrices fit an 8 GB laptop.
  K = 20, T = 20   the defaults of the published method. No other setting is tried.
  Layers     the projections with at least MIN_LAYER_DISEASES diseases, as in Phase 6. Weights are the projection's
             `weight` column, symmetrised by the maximum.
  Pairs      up to N_PAIRS positives and the same number of non-links, drawn with SEED.
  Intervals  paired bootstrap over the sampled pairs (N_BOOT). Pairs that share a disease are not independent, so
             these intervals are too narrow; they are reported for what they are.
  Verdict    fusion "adds something" only if, on at least PASS_LAYERS of the held-out layers, the lower bound of
             AUROC(fused) - AUROC(average) and of AUROC(fused) - AUROC(degree) are both above 0.

Follow-up added on 2026-12-31, after the first results were read (so it is a second analysis, and is counted as one)
  The first run left one question open: the plain average scores a pair with no direct link as zero, so fusion could
  win simply because it diffuses. `diffusion_check` adds the matched comparison: the same diffusion (same K and T,
  same normalisation) applied to the plain average as a single view, `diffused_average`. Rule, fixed before this
  check was run: fusion across layers is "more than diffusion" only if the lower bound of
  AUROC(fused) - AUROC(diffused_average) is above 0 on at least PASS_LAYERS held-out layers. Same pairs, seed and
  bootstrap as the first run. The first run's numbers and verdict are not changed by it.

This is interpretation, not prediction: every layer is current data, nothing is held out in time, and nothing here
enters the graph, the store or `predictions/`.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from functools import partial

import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.stats import rankdata, spearmanr

from ..config import FIGURES, REPORTS

V3 = REPORTS / "v3"
LAYERS = ["genes", "gwas", "symptoms", "drugs", "pathways", "diagnostics", "epigenome"]
MIN_LAYER_DISEASES = 50
MIN_LAYERS = 3
K = 20
T = 20
N_PAIRS = 20_000
N_BOOT = 200
SEED = 0
PASS_LAYERS = 4
SCHEMA = "dig-fusion-r6/1"


# ---------------------------------------------------------------- kernels and fusion
def full_kernel(W: np.ndarray) -> np.ndarray:
    """P(i,j) = W(i,j) / (2 * off-diagonal row sum), P(i,i) = 1/2. A row with no off-diagonal weight is e_i."""
    P = np.array(W, dtype=np.float32)
    np.fill_diagonal(P, 0)
    s = P.sum(1)
    ok = s > 0
    P[ok] /= (2 * s[ok])[:, None]
    d = np.where(ok, 0.5, 1.0).astype(np.float32)
    P[np.arange(len(P)), np.arange(len(P))] = d
    return P


def local_kernel(W: sp.spmatrix | np.ndarray, k: int = K) -> sp.csr_matrix:
    """Row-normalised weights of each row's k strongest neighbours (ties broken by column). An empty row is e_i."""
    W = sp.csr_matrix(W, dtype=np.float64)
    W.setdiag(0)
    W.eliminate_zeros()
    n = W.shape[0]
    rows, cols, vals = [], [], []
    for i in range(n):
        a, b = W.indptr[i], W.indptr[i + 1]
        c, v = W.indices[a:b], W.data[a:b]
        if len(c) == 0:
            rows.append(i), cols.append(i), vals.append(1.0)
            continue
        if len(c) > k:
            keep = np.lexsort((c, -v))[:k]
            c, v = c[keep], v[keep]
        rows.extend([i] * len(c)), cols.extend(c.tolist()), vals.extend((v / v.sum()).tolist())
    return sp.csr_matrix((np.array(vals, dtype=np.float32), (rows, cols)), shape=(n, n))


def snf(layers: list[sp.spmatrix | np.ndarray], k: int = K, t: int = T) -> np.ndarray:
    """Fused matrix (mean of the diffused kernels). With one layer it is that layer's full kernel."""
    Ws = [np.asarray(w.todense() if sp.issparse(w) else w, dtype=np.float32) for w in layers]
    P = [full_kernel(w) for w in Ws]
    if len(P) == 1:
        return P[0]
    S = [local_kernel(w, k) for w in Ws]
    del Ws
    m = len(P)
    for _ in range(t):
        total = np.sum(P, axis=0, dtype=np.float32)
        new = []
        for v in range(m):
            other = (total - P[v]) / (m - 1)
            q = S[v] @ other                       # sparse x dense
            q = (S[v] @ q.T).T                     # q @ S^T, through the sparse side
            q = full_kernel(q)
            new.append((q + q.T) / 2)
        P = new
    return np.mean(P, axis=0, dtype=np.float32)


def average(layers: list[sp.spmatrix | np.ndarray]) -> np.ndarray:
    """The plain mean of the layers' full kernels: the no-diffusion comparison."""
    out = None
    for w in layers:
        p = full_kernel(np.asarray(w.todense() if sp.issparse(w) else w, dtype=np.float32))
        out = p if out is None else out + p
    return out / len(layers)


# ---------------------------------------------------------------- evaluation
def auroc(pos: np.ndarray, neg: np.ndarray) -> float:
    """Probability that a positive scores above a negative, ties counted as half (Mann-Whitney)."""
    r = rankdata(np.concatenate([pos, neg]))
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def sample_pairs(A: sp.spmatrix, n_pairs: int = N_PAIRS, seed: int = SEED) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(positives, negatives, nodes): links of A and the same number of non-links, both among nodes with a link."""
    A = sp.csr_matrix(A)
    U = sp.triu(A, k=1).tocoo()
    pos = np.stack([U.row, U.col], 1)
    nodes = np.unique(pos)
    rng = np.random.default_rng(seed)
    if len(pos) > n_pairs:
        pos = pos[np.sort(rng.choice(len(pos), n_pairs, replace=False))]
    possible = len(nodes) * (len(nodes) - 1) // 2 - U.nnz
    want = min(len(pos), possible)
    have: set[tuple[int, int]] = set()
    while len(have) < want:
        a = nodes[rng.integers(0, len(nodes), 2 * (want - len(have)) + 16)]
        b = nodes[rng.integers(0, len(nodes), len(a))]
        for x, y in zip(a.tolist(), b.tolist()):
            if x != y and A[x, y] == 0:
                have.add((min(x, y), max(x, y)))
                if len(have) == want:
                    break
    neg = np.array(sorted(have), dtype=np.int64).reshape(-1, 2)
    return pos, neg, nodes


def compare(scores: dict[str, tuple[np.ndarray, np.ndarray]], ref: str, others: list[str], n_boot: int = N_BOOT,
            seed: int = SEED) -> dict:
    """AUROC of every scorer and paired-bootstrap intervals of AUROC(ref) - AUROC(other)."""
    out = {"auroc": {k: auroc(p, n) for k, (p, n) in scores.items()},
           "share_of_links_with_a_score": {k: float((p > 0).mean()) for k, (p, n) in scores.items()}}
    rng = np.random.default_rng(seed)
    n_pos, n_neg = len(scores[ref][0]), len(scores[ref][1])
    diffs = {o: [] for o in others}
    for _ in range(n_boot):
        i, j = rng.integers(0, n_pos, n_pos), rng.integers(0, n_neg, n_neg)
        a = auroc(scores[ref][0][i], scores[ref][1][j])
        for o in others:
            diffs[o].append(a - auroc(scores[o][0][i], scores[o][1][j]))
    out["difference"] = {o: {"mean": out["auroc"][ref] - out["auroc"][o], "low": float(np.percentile(d, 2.5)),
                             "high": float(np.percentile(d, 97.5))} for o, d in diffs.items()}
    return out


def _take(M, pos: np.ndarray, neg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Scores of the sampled links and non-links in a dense or sparse matrix."""
    return (np.asarray(M[pos[:, 0], pos[:, 1]]).ravel().astype(np.float64),
            np.asarray(M[neg[:, 0], neg[:, 1]]).ravel().astype(np.float64))


def leave_one_out(layers: dict[str, sp.csr_matrix], k: int = K, t: int = T, n_pairs: int = N_PAIRS, n_boot: int = N_BOOT,
                  seed: int = SEED, log=lambda *_: None) -> dict:
    names = list(layers)
    rows, cross = {}, {}
    for h in names:
        rest = [n for n in names if n != h]
        pos, neg, nodes = sample_pairs(layers[h], n_pairs, seed)
        take = partial(_take, pos=pos, neg=neg)
        deg = np.zeros(layers[h].shape[0])
        for n in rest:
            deg += np.asarray((layers[n] > 0).sum(1)).ravel()
        scores = {"fused": take(snf([layers[n] for n in rest], k, t)), "average": take(average([layers[n] for n in rest])),
                  "degree": (deg[pos[:, 0]] * deg[pos[:, 1]], deg[neg[:, 0]] * deg[neg[:, 1]])}
        for n in rest:
            scores[f"single:{n}"] = take(layers[n].tocsr())
        c = compare(scores, "fused", ["average", "degree"], n_boot, seed)
        singles = {n: c["auroc"][f"single:{n}"] for n in rest}
        for n in rest:
            cross[f"{n}->{h}"] = singles[n]
        d = c["difference"]
        rows[h] = {"diseases": len(nodes), "links_sampled": len(pos), "non_links_sampled": len(neg),
                   "auroc": {x: c["auroc"][x] for x in ("fused", "average", "degree")}, "auroc_single": singles,
                   "best_single": max(singles, key=singles.get), "share_of_links_with_a_score": {
                       x: c["share_of_links_with_a_score"][x] for x in ("fused", "average", "degree")},
                   "fused_minus_average": d["average"], "fused_minus_degree": d["degree"],
                   "fused_beats_both": bool(d["average"]["low"] > 0 and d["degree"]["low"] > 0)}
        log(f"  held out {h}: fused {c['auroc']['fused']:.3f}, average {c['auroc']['average']:.3f}, degree {c['auroc']['degree']:.3f}")
    return {"layers": rows, "cross_prediction": cross}


def against_phase6(cross: dict[str, float], js: dict[str, float], groups: list[list[str]]) -> dict:
    """Layer-to-layer prediction (mean of both directions) against the Phase 6 Jensen-Shannon distance."""
    pairs = []
    for key, d in js.items():
        a, b = key.split("|")
        if f"{a}->{b}" in cross and f"{b}->{a}" in cross:
            same = any(a in g and b in g for g in groups)
            pairs.append({"a": a, "b": b, "js_distance": d, "cross_auroc": (cross[f"{a}->{b}"] + cross[f"{b}->{a}"]) / 2,
                          "same_phase6_group": same})
    out = {"pairs": pairs, "n_pairs": len(pairs), "spearman": None, "p_value": None, "inside_group_mean": None,
           "outside_group_mean": None}
    if len(pairs) >= 3:
        rho, p = spearmanr([x["js_distance"] for x in pairs], [x["cross_auroc"] for x in pairs])
        out["spearman"], out["p_value"] = (None, None) if np.isnan(rho) else (float(rho), float(p))
    for label, flag in (("inside_group_mean", True), ("outside_group_mean", False)):
        v = [x["cross_auroc"] for x in pairs if x["same_phase6_group"] is flag]
        out[label] = float(np.mean(v)) if v else None
    return out


def layer_share(fused: np.ndarray, layers: dict[str, sp.csr_matrix], k: int = K) -> dict:
    """For each layer: among diseases with a link in it, the mean share of a disease's k strongest fused neighbours
    that are also its neighbours in that layer. A disease with d neighbours in the layer cannot score above
    min(d, k) / k, so the mean of that ceiling is reported beside the share, and their ratio: the raw share mostly
    reflects how dense a layer is, the ratio how much of what was possible the fused network took."""
    F = np.array(fused, dtype=np.float32)
    np.fill_diagonal(F, -1)
    top = np.argpartition(-F, min(k, F.shape[0] - 1) - 1, axis=1)[:, :k]
    out = {}
    for name, A in layers.items():
        A = sp.csr_matrix(A)
        has = np.flatnonzero(np.asarray((A > 0).sum(1)).ravel() > 0)
        hit = [np.isin(top[i], A.indices[A.indptr[i]:A.indptr[i + 1]]).mean() for i in has]
        kk = top.shape[1]
        cap = [min(A.indptr[i + 1] - A.indptr[i], kk) / kk for i in has]
        share, ceiling = (float(np.mean(hit)), float(np.mean(cap))) if hit else (None, None)
        out[name] = {"diseases": len(has), "mean_share_of_fused_top_k": share, "mean_ceiling": ceiling,
                     "share_of_ceiling": (share / ceiling) if ceiling else None}
    return out


# ---------------------------------------------------------------- inputs and run
def projection_layers(min_layers: int = MIN_LAYERS) -> tuple[list[str], dict[str, sp.csr_matrix], dict]:
    """Weighted, symmetric projection layers on the diseases present in at least `min_layers` layers."""
    proj, small = {}, []
    for k in LAYERS:
        f = REPORTS / "netsci" / f"projection_{k}.parquet"
        if not f.exists():
            continue
        df = pl.read_parquet(f, columns=["a", "b", "weight"])
        if df.height == 0 or len(set(df["a"]) | set(df["b"])) < MIN_LAYER_DISEASES:
            small.append(k)
            continue
        proj[k] = df
    count: dict[str, int] = defaultdict(int)
    for df in proj.values():
        for d in set(df["a"]) | set(df["b"]):
            count[d] += 1
    universe = sorted(d for d, n in count.items() if n >= min_layers)
    idx = {d: i for i, d in enumerate(universe)}
    out, info = {}, {}
    for k, df in proj.items():
        e = [(idx[a], idx[b], w) for a, b, w in df.iter_rows() if a in idx and b in idx and a != b and w and w > 0]
        if not e:
            continue
        i, j, w = np.array(e).T
        A = sp.coo_matrix((w, (i.astype(int), j.astype(int))), shape=(len(universe),) * 2).tocsr()
        A = A.maximum(A.T).tocsr()
        out[k] = A
        info[k] = {"edges": int(A.nnz // 2), "diseases_with_a_link": int((np.asarray((A > 0).sum(1)).ravel() > 0).sum())}
    return universe, out, {"layers": info, "too_small": small, "diseases": len(universe), "min_layers": min_layers}


def diffuse(A: np.ndarray, k: int = K, t: int = T) -> np.ndarray:
    """The fusion's diffusion step on one view: P <- S P S^T, normalised and symmetrised, t times. S is the local
    kernel of A. With every row's neighbours inside one clique of equal weights it leaves the kernel unchanged."""
    S = local_kernel(A, k)
    P = full_kernel(A)
    for _ in range(t):
        q = S @ P
        q = (S @ q.T).T
        q = full_kernel(q)
        P = (q + q.T) / 2
    return P


def same_fused(first: dict, check: dict) -> bool:
    """True when the follow-up check reproduced the first run's fused AUROC on every held-out layer."""
    return all(h in first and abs(first[h]["auroc"]["fused"] - r["auroc"]["fused"]) < 1e-9 for h, r in check["layers"].items())


def diffusion_check(layers: dict[str, sp.csr_matrix], k: int = K, t: int = T, n_pairs: int = N_PAIRS, n_boot: int = N_BOOT,
                    seed: int = SEED, log=lambda *_: None) -> dict:
    """Leave one layer out again, comparing the fused network with the diffused plain average (see the docstring)."""
    rows = {}
    for h, held in layers.items():
        rest = [w for n, w in layers.items() if n != h]
        pos, neg, _ = sample_pairs(held, n_pairs, seed)
        take = partial(_take, pos=pos, neg=neg)
        scores = {"fused": take(snf(rest, k, t)), "diffused_average": take(diffuse(average(rest), k, t))}
        c = compare(scores, "fused", ["diffused_average"], n_boot, seed)
        d = c["difference"]["diffused_average"]
        rows[h] = {"links_sampled": len(pos), "auroc": c["auroc"], "fused_minus_diffused_average": d,
                   "fused_beats_diffused_average": bool(d["low"] > 0)}
        log(f"  held out {h}: fused {c['auroc']['fused']:.3f}, diffused average {c['auroc']['diffused_average']:.3f}")
    wins = [h for h, r in rows.items() if r["fused_beats_diffused_average"]]
    need = min(PASS_LAYERS, len(layers))
    return {"added": "2026-12-31, after the first results were read", "analyses_run": 2, "layers": rows,
            "verdict": {"layers_where_fused_beats_diffused_average": wins, "needed": need, "of": len(layers),
                        "fusion_is_more_than_diffusion": len(wins) >= need}}


def summarise(layers: dict[str, sp.csr_matrix], info: dict, phase6: dict | None, log=lambda *_: None, **kw) -> dict:
    t0 = time.time()
    loo = leave_one_out(layers, log=log, **kw)
    wins = [h for h, r in loo["layers"].items() if r["fused_beats_both"]]
    need = min(PASS_LAYERS, len(layers))
    fused = snf(list(layers.values()), kw.get("k", K), kw.get("t", T))
    s = {"schema": SCHEMA, "method": "similarity network fusion (Wang et al. 2014), leave one layer out",
         "parameters": {"k": kw.get("k", K), "t": kw.get("t", T), "pairs": kw.get("n_pairs", N_PAIRS),
                        "bootstrap": kw.get("n_boot", N_BOOT), "seed": kw.get("seed", SEED), "min_layers": info.get("min_layers"),
                        "pass_layers": need, "settings_tried": 1},
         "universe": info, "leave_one_out": loo["layers"], "cross_prediction": loo["cross_prediction"],
         "verdict": {"layers_where_fused_beats_average_and_degree": wins, "needed": need, "of": len(layers),
                     "fusion_adds_something": len(wins) >= need},
         "fused_follows": layer_share(fused, layers, kw.get("k", K)),
         "phase6": None, "seconds": None}
    if phase6:
        s["phase6"] = {"universe_diseases": phase6.get("diseases"), "redundant_groups": phase6.get("redundant_groups"),
                       **against_phase6(loo["cross_prediction"], phase6.get("js_distance", {}), phase6.get("redundant_groups", []))}
    s["diffusion_check"] = diffusion_check(layers, log=log, **kw)
    s["diffusion_check"]["fused_auroc_matches_first_run"] = same_fused(s["leave_one_out"], s["diffusion_check"])
    s["seconds"] = round(time.time() - t0, 1)
    return s


def figure(s: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    from ..netsci.plotstyle import BLUE, GRAY, finish, new_fig
    fig, axes = new_fig(1, 2, size=(10, 4))
    names = list(s["leave_one_out"])
    x = np.arange(len(names))
    ax = axes[0]
    for off, key, color, hatch in ((-0.27, "fused", BLUE, None), (0, "average", GRAY, None), (0.27, "degree", "white", "//")):
        ax.bar(x + off, [s["leave_one_out"][n]["auroc"][key] for n in names], 0.26, label=key, color=color, edgecolor=GRAY, hatch=hatch)
    ax.axhline(0.5, color=GRAY, lw=0.8, ls="--")
    ax.set_xticks(x, names, rotation=30, ha="right")
    ax.set_ylabel("AUROC for the held-out layer's links")
    ax.set_title("Fusing the other layers, layer by layer", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    ax = axes[1]
    p = (s.get("phase6") or {}).get("pairs") or []
    if p:
        ax.scatter([q["js_distance"] for q in p], [q["cross_auroc"] for q in p], s=28,
                   c=[BLUE if q["same_phase6_group"] else GRAY for q in p])
        ax.set_xlabel("Phase 6: Jensen-Shannon distance between two layers")
        ax.set_ylabel("how well one layer ranks the other's links (AUROC)")
        ax.set_title("Blue: pairs Phase 6 put in one group", fontsize=10)
    finish(fig, FIGURES / "v3_fusion_r6.png", "Committed diseasome projections; current data, nothing held out in time.")


def run(log=print) -> dict:
    universe, layers, info = projection_layers()
    log(f"fusion R6: {len(layers)} layers on {len(universe):,} diseases")
    f = V3 / "trajectories.json"
    phase6 = json.loads(f.read_text()).get("reducibility") if f.exists() else None
    s = summarise(layers, info, phase6, log=log)
    (V3 / "fusion_r6.json").write_text(json.dumps(s, indent=1))
    figure(s)
    from .index import fusion_r6_md
    fusion_r6_md(s)
    log(f"fusion R6: verdict {s['verdict']}, {s['seconds']} s")
    return s


if __name__ == "__main__":
    run()
