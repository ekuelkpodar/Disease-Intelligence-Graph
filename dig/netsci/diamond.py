"""DIAMOnD disease-module expansion with leave-10%-out validation.

Ghiassian SD, Menche J, Barabasi AL. A DIseAse MOdule Detection (DIAMOnD) algorithm derived from
a systematic analysis of connectivity patterns of disease proteins in the human interactome.
PLoS Comput Biol 11:e1004120 (2015).

At each iteration every candidate v (a neighbour of the current module) gets the connectivity
p-value  p(v) = P[X >= k_s],  X ~ Hypergeometric(N, s, k)  with k = degree of v, k_s = links from v
into the module, s = module size, N = interactome size. The lowest-p candidate joins the module
(ties: lowest node index). Seeds count with weight alpha = 1, as in the paper's default.

Validation: 10 folds; each hides a random 10% of the seed genes, expands the remaining 90% for
N_ITER steps, and records how many hidden genes were added. Random expectation for N_ITER
uniformly chosen genes = N_ITER * |hidden| / (N - |kept seeds|).
"""
from __future__ import annotations

import time

import numpy as np
import polars as pl
from scipy.stats import hypergeom

from ..config import FIGURES
from . import common as c
from .plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig

N_ITER = 200
N_FOLDS = 10
SHOWCASE = [  # 10 diseases across categories; ids verified against MONDO 2026-11-03
    ("MONDO:0004979", "asthma"), ("MONDO:0005148", "type 2 diabetes mellitus"),
    ("MONDO:0004975", "Alzheimer disease"), ("MONDO:0008383", "rheumatoid arthritis"),
    ("MONDO:0005011", "Crohn disease"), ("MONDO:0005090", "schizophrenia"),
    ("MONDO:0005010", "coronary artery disorder"), ("MONDO:0005301", "multiple sclerosis"),
    ("MONDO:0005180", "Parkinson disease"), ("MONDO:0007254", "breast cancer"),
]


def diamond(seeds: np.ndarray, n_iter: int) -> tuple[list[int], list[float]]:
    I = c.interactome()
    A, deg = I.A, I.degree
    N = A.shape[0]
    in_mod = np.zeros(N, dtype=bool)
    in_mod[seeds] = True
    ks = np.asarray(A[:, seeds].sum(axis=1)).ravel()
    added, pvals = [], []
    for _ in range(n_iter):
        s = int(in_mod.sum())
        cand = np.flatnonzero((ks > 0) & ~in_mod)
        if len(cand) == 0:
            break
        p = hypergeom.sf(ks[cand] - 1, N, s, deg[cand])
        best = cand[np.argmin(p)]
        added.append(int(best))
        pvals.append(float(p.min()))
        in_mod[best] = True
        ks[A.indices[A.indptr[best]:A.indptr[best + 1]]] += 1  # symmetric CSR row = neighbours
    return added, pvals


def _one(args: tuple[int, str]) -> tuple[list[dict], dict, np.ndarray]:
    """Expansion + leave-10%-out validation for one disease (own seed: reproducible in any order)."""
    k, mid = args
    rng = np.random.default_rng(c.SEED + 100 + k)
    G = c.disease_genes()
    I = c.interactome()
    N = I.A.shape[0]
    seeds = np.array(sorted(G[mid]))
    added, pv = diamond(seeds, N_ITER)
    rows = [{"disease": mid, "gene": I.names[g], "rank": 0, "p": None, "is_seed": True} for g in seeds]
    rows += [{"disease": mid, "gene": I.names[g], "rank": r + 1, "p": p, "is_seed": False}
             for r, (g, p) in enumerate(zip(added, pv))]
    n_hide = max(1, round(0.1 * len(seeds)))
    curves, recovered, expected = [], [], []
    for _ in range(N_FOLDS):
        perm = rng.permutation(seeds)
        hidden, kept = set(perm[:n_hide].tolist()), perm[n_hide:]
        a, _ = diamond(kept, N_ITER)
        hits = np.cumsum([g in hidden for g in a])
        curves.append(np.pad(hits, (0, N_ITER - len(hits)), mode="edge") / n_hide)
        recovered.append(int(hits[-1]) if len(hits) else 0)
        expected.append(N_ITER * n_hide / (N - len(kept)))
    rec, exp = float(np.mean(recovered)), float(np.mean(expected))
    val = {"disease": mid, "name": c.name_of()[mid], "seeds": len(seeds), "hidden_per_fold": n_hide,
           "mean_recovered": rec, "recall_at_200": rec / n_hide, "random_expected": exp,
           "fold_enrichment": rec / exp if exp else None,
           "folds_with_any_hit": int(sum(r > 0 for r in recovered))}
    return rows, val, np.mean(curves, axis=0)


def run(workers: int = 4) -> dict:
    from multiprocessing import get_context
    t0 = time.time()
    G = c.disease_genes()
    for mid, label in SHOWCASE:
        if mid not in G:
            raise KeyError(f"showcase disease {mid} ({label}) missing")
    with get_context("spawn").Pool(workers) as pool:
        out = pool.map(_one, list(enumerate(m for m, _ in SHOWCASE)))
    module_rows = [r for rows, _, _ in out for r in rows]
    val = [v for _, v, _ in out]
    curves = {label: cv for (_, label), (_, _, cv) in zip(SHOWCASE, out)}
    N = c.interactome().A.shape[0]
    pl.DataFrame(module_rows, infer_schema_length=None).write_parquet(c.NETSCI / "diamond_modules.parquet")
    v = pl.DataFrame(val).sort("fold_enrichment", descending=True)
    stats = {"method": "DIAMOnD (Ghiassian 2015), alpha=1", "iterations": N_ITER, "folds": N_FOLDS,
             "hide_fraction": 0.1, "validation": v.to_dicts(),
             "median_fold_enrichment": float(v["fold_enrichment"].median()),
             "median_recall_at_200": float(v["recall_at_200"].median()),
             "seconds": round(time.time() - t0, 1)}
    c.write_json("diamond", stats)
    figure(v, curves, N)
    summary(stats)
    return stats


def figure(v: pl.DataFrame, curves: dict, N: int) -> None:
    fig, (ax1, ax2) = new_fig(1, 2, (11, 4))
    M = np.stack(list(curves.values()))
    x = np.arange(1, M.shape[1] + 1)
    ax1.fill_between(x, M.min(0), M.max(0), color=BLUE, alpha=0.15, linewidth=0, label="range over 10 diseases")
    ax1.plot(x, np.median(M, 0), color=BLUE, label="median over 10 diseases")
    exp = np.median([r["random_expected"] / r["hidden_per_fold"] for r in v.to_dicts()]) * x / N_ITER
    ax1.plot(x, exp, color=GRAY, ls="--", label="random genes")
    ax1.set_xlabel("DIAMOnD iteration (genes added)")
    ax1.set_ylabel("share of hidden disease genes recovered")
    ax1.set_title("Leave-10%-out recovery", loc="left", fontsize=10, color=TEXT)
    ax1.legend(frameon=False, fontsize=8)
    names = v["name"].to_list()[::-1]
    fe = v["fold_enrichment"].to_list()[::-1]
    ax2.barh(names, fe, color=BLUE, height=0.6)
    ax2.axvline(1, color=TEXT2, lw=1, ls="--")
    for y, f in enumerate(fe):
        ax2.text(f, y, f"  {f:.0f}x", va="center", fontsize=7.5, color=TEXT)
    ax2.set_xlabel("recovered hidden genes / random expectation (200 iterations)")
    ax2.set_title("Enrichment over random, per disease", loc="left", fontsize=10, color=TEXT)
    ax2.grid(axis="y", visible=False)
    finish(fig, FIGURES / "diamond_validation.png", "10 folds per disease. Source: reports/netsci/diamond.json")


def summary(s: dict) -> None:
    rows = "\n".join(f"| {r['name']} | {r['seeds']} | {r['hidden_per_fold']} | {r['mean_recovered']:.1f} | "
                     f"{r['random_expected']:.2f} | {r['fold_enrichment']:.0f}x |" for r in s["validation"])
    (c.NETSCI / "diamond.md").write_text(f"""# DIAMOnD module expansion

**Finding.** Expanding each disease module by {s['iterations']} genes recovers hidden known disease
genes at a median {s['median_fold_enrichment']:.0f}x the rate of random genes
(median recall {100 * s['median_recall_at_200']:.0f}% of the hidden 10% after {s['iterations']} additions).

| Disease | seed genes | hidden / fold | recovered (mean) | random expectation | enrichment |
|---|---|---|---|---|---|
{rows}

**Method.** Ghiassian et al., *PLoS Comput Biol* 2015; hypergeometric connectivity p-value, alpha = 1.
{s['folds']} folds per disease hiding 10% of seeds. Expanded modules (seeds + ranked additions) are in
`reports/netsci/diamond_modules.parquet`; added genes are candidates, not disease genes.

**Caveats.** Hidden genes are often GWAS L2G genes or genes inherited from subtypes; some sit in
the same well-studied neighbourhoods as the kept seeds, which favours recovery. The interactome's
study bias inflates connectivity around famous genes.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2))
