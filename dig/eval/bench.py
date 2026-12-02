"""Run every registered scorer on every split and write reports/v3/benchmark.{json,md} + a figure.

Per disease (candidates = the split's candidates minus that disease's excluded training pairs):
  auroc                 uniform negatives (all non-positive candidates)
  auroc_pop_matched     negatives matched to the positives' popularity decile (10 per positive, fixed per disease
                        and shared by all scorers, so comparisons are paired)
  auroc_lit_matched     same, matched on PubTator paper count (gene tasks)
  auroc_resid_pop       AUROC after regressing the score on log(1 + popularity)
  auprc, hits@k (k = 100 genes, 25 drugs), mrr (filtered)
Summaries: median and mean over diseases with 95% bootstrap CIs (1,000 resamples of diseases), the share of
diseases where the scorer's AUROC beats popularity's, and the paired CI of the mean AUROC difference.
"""
from __future__ import annotations

import sys
import time

import numpy as np
import polars as pl

from ..config import FIGURES
from ..netsci.plotstyle import CATEGORICAL, TEXT, TEXT2, finish, new_fig
from ..v2 import common as v2
from . import metrics as M
from . import negatives as neg
from .baselines import gene_papers, popularity_vector
from .common import SEED, V3, write_json
from .registry import applicable
from .splits import SPLITS, Split

K = {"gene": 100, "drug": 25}
# v2 time-split scorer names -> v3 registry names, for the reproduction check
V2_NAMES = {"popularity": "popularity", "RWR": "rwr", "PPI": "ppi_embedding", "expression": "expression",
            "pathways": "pathways", "multimodal": "multimodal", "multimodal+popularity": "multimodal+popularity"}
TOL = 0.005


def evaluate(split: Split, names: list[str] | None = None) -> tuple[dict, pl.DataFrame]:
    rng = np.random.default_rng(SEED)
    pops = {f: popularity_vector(split, f) for f in split.by_fold()}
    lit = None
    if split.task == "gene":
        P = gene_papers()
        lit = np.array([P.get(g, 0) for g in split.candidates], dtype=float)
    # per-disease masks, labels and matched negatives (fixed across scorers)
    prep = []
    for d in split.diseases:
        mask = np.ones(len(split.candidates), dtype=bool)
        if split.exclude[d]:
            mask[list(split.exclude[d])] = False
        y = np.zeros(len(split.candidates), dtype=bool)
        y[list(split.test[d])] = True
        y = y[mask]
        pop = pops[split.folds[d]][mask]
        nm_pop = neg.matched(y, pop, rng)
        nm_lit = neg.matched(y, lit[mask], rng) if lit is not None else None
        prep.append((mask, y, np.log1p(pop), nm_pop, nm_lit))
    rows, timing = [], {}
    for sc in applicable(split, names):
        t0 = time.time()
        S = sc.score(split)
        timing[sc.name] = round(time.time() - t0, 1)
        for i, d in enumerate(split.diseases):
            mask, y, lp, nm_pop, nm_lit = prep[i]
            s = np.asarray(S[i], dtype=float)[mask]
            pos = np.flatnonzero(y)
            r = {"split": split.name, "scorer": sc.name, "disease": d, "fold": split.folds[d],
                 "n_pos": int(y.sum()), "n_cand": len(y),
                 "auroc": M.auroc(s, y), "auprc": M.auprc(s, y), "hits_k": M.hits_at_k(s, y, K[split.task]),
                 "mrr": M.mrr(s, y), "auroc_resid_pop": M.residual_auroc(s, lp, y),
                 "auroc_pop_matched": M.auroc(s[np.r_[pos, nm_pop]], y[np.r_[pos, nm_pop]]) if len(nm_pop) else np.nan,
                 "auroc_lit_matched": (M.auroc(s[np.r_[pos, nm_lit]], y[np.r_[pos, nm_lit]])
                                       if nm_lit is not None and len(nm_lit) else np.nan)}
            rows.append(r)
        print(f"  {split.name:24s} {sc.name:22s} {timing[sc.name]:6.1f}s  median AUROC "
              f"{np.median([r['auroc'] for r in rows if r['scorer'] == sc.name]):.3f}", flush=True)
    per = pl.DataFrame(rows)
    return summarise(split, per, timing), per


def summarise(split: Split, per: pl.DataFrame, timing: dict) -> dict:
    by = {s: per.filter(pl.col("scorer") == s).sort("disease") for s in per["scorer"].unique(maintain_order=True)}
    pop = by["popularity"]["auroc"].to_numpy()
    from .registry import REGISTRY
    board = []
    for s, df in by.items():
        a = df["auroc"].to_numpy()
        row = {"scorer": s, "kind": REGISTRY[s].kind, "leaky": REGISTRY[s].leaky,
               "median_auroc": float(np.median(a)), "median_auroc_ci": M.bootstrap_ci(a, np.median, seed=SEED),
               "mean_auroc": float(np.mean(a)), "mean_auroc_ci": M.bootstrap_ci(a, np.mean, seed=SEED),
               "mean_auprc": float(df["auprc"].mean()), "mean_hits_k": float(df["hits_k"].mean()),
               "mean_mrr": float(df["mrr"].mean()),
               "median_auroc_resid_pop": float(df["auroc_resid_pop"].median()),
               "median_auroc_pop_matched": float(df["auroc_pop_matched"].drop_nans().median()),
               "median_auroc_lit_matched": (float(df["auroc_lit_matched"].drop_nans().median())
                                            if df["auroc_lit_matched"].drop_nans().len() else None),
               "seconds": timing.get(s)}
        if s != "popularity":
            row["beats_popularity_share"] = float(np.mean(a > pop))
            row["delta_vs_popularity_mean"] = float(np.mean(a - pop))
            row["delta_vs_popularity_ci"] = M.paired_bootstrap_ci(a, pop, seed=SEED)
        board.append(row)
    board.sort(key=lambda r: -r["median_auroc"])
    return {"split": split.name, "task": split.task, "k": K[split.task], "diseases": len(split.diseases),
            "candidates": len(split.candidates), "positives": int(sum(len(split.test[d]) for d in split.diseases)),
            "folds": len(set(split.folds.values())), "notes": split.notes, "meta": split.meta, "leaderboard": board}


def reproduction(res: dict) -> dict:
    """Compare time_split_genes against reports/v2/timesplit.json (acceptance: within TOL)."""
    old = v2.load_json("timesplit")
    if not old or "time_split_genes" not in res:
        return {"checked": False}
    lb = {r["scorer"]: r for r in res["time_split_genes"]["leaderboard"]}
    diffs = {}
    for o, n in V2_NAMES.items():
        if o in old["results"] and n in lb:
            diffs[o] = {"median_auroc": abs(old["results"][o]["median_auroc"] - lb[n]["median_auroc"]),
                        "mean_auroc": abs(old["results"][o]["mean_auroc"] - lb[n]["mean_auroc"]),
                        "mean_hits100": abs(old["results"][o]["mean_hits100"] - lb[n]["mean_hits_k"])}
    mx = max(v for d in diffs.values() for v in d.values())
    return {"checked": True, "tolerance": TOL, "max_abs_diff": mx, "passed": mx <= TOL, "diffs": diffs,
            "diseases_v2": old["diseases"], "diseases_v3": res["time_split_genes"]["diseases"]}


def figure(res: dict) -> None:
    sp = list(res)
    fig, axes = new_fig(1, len(sp), (4.2 * len(sp), 5.2))
    axes = np.atleast_1d(axes)
    for ax, k in zip(axes, sp):
        lb = [r for r in res[k]["leaderboard"]][::-1]
        y = np.arange(len(lb))
        med = [r["median_auroc"] for r in lb]
        lo = [r["median_auroc"] - r["median_auroc_ci"][0] for r in lb]
        hi = [r["median_auroc_ci"][1] - r["median_auroc"] for r in lb]
        col = [CATEGORICAL[1] if r["scorer"] == "popularity" else (TEXT2 if r["leaky"] else CATEGORICAL[0]) for r in lb]
        ax.errorbar(med, y, xerr=[lo, hi], fmt="none", ecolor=TEXT2, lw=1)
        ax.scatter(med, y, c=col, s=22, zorder=3)
        ax.set_yticks(y, [r["scorer"] + (" (leaky)" if r["leaky"] else "") for r in lb], fontsize=8)
        pop = next(r["median_auroc"] for r in lb if r["scorer"] == "popularity")
        ax.axvline(pop, color=CATEGORICAL[1], ls="--", lw=1)
        ax.axvline(0.5, color=TEXT2, ls=":", lw=1)
        ax.set_title(f"{k}\n{res[k]['diseases']} diseases", loc="left", fontsize=9, color=TEXT)
        ax.set_xlabel("median per-disease AUROC (95% CI)", fontsize=8)
    finish(fig, FIGURES / "v3_benchmark.png", "Orange: popularity baseline. Grey: leaky reference. Source: reports/v3/benchmark.json")


def run(split_names: list[str] | None = None, scorer_names: list[str] | None = None) -> dict:
    t0 = time.time()
    res, pers = {}, []
    for k, f in SPLITS.items():
        if split_names and k not in split_names:
            continue
        sp = f()
        print(f"{k}: {len(sp.diseases)} diseases x {len(sp.candidates)} candidates", flush=True)
        res[k], per = evaluate(sp, scorer_names)
        pers.append(per)
    pl.concat(pers).write_parquet(V3 / "benchmark_per_disease.parquet")
    out = {"splits": res, "reproduction": reproduction(res), "seconds": round(time.time() - t0, 1)}
    write_json("benchmark", out)
    figure(res)
    from .report import benchmark_md
    benchmark_md()
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    run([x for x in a if x in SPLITS] or None)
