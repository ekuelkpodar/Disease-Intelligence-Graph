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
from ..netsci import common as nc
from ..netsci.plotstyle import CATEGORICAL, TEXT, TEXT2, finish, new_fig
from ..v2 import common as v2
from . import metrics as M
from . import negatives as neg
from .baselines import gene_papers, popularity_vector
from .common import SEED, V3, write_json
from .registry import applicable, cached_score
from .splits import LOCAL_ONLY_SPLITS, OPTIONAL_SPLITS, SPLITS, Split

K = {"gene": 100, "drug": 25}
# v2 time-split scorer names -> v3 registry names, for the reproduction check
V2_NAMES = {"popularity": "popularity", "RWR": "rwr", "PPI": "ppi_embedding", "expression": "expression",
            "pathways": "pathways", "multimodal": "multimodal", "multimodal+popularity": "multimodal+popularity"}
TOL = 0.005


def evaluate(split: Split, names: list[str] | None = None, scorers: list | None = None) -> tuple[dict, pl.DataFrame]:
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
    for sc in scorers if scorers is not None else applicable(split, names):
        t0 = time.time()
        S = cached_score(sc, split)
        timing[sc.name] = round(time.time() - t0, 1)
        for i, d in enumerate(split.diseases):
            mask, y, lp, nm_pop, nm_lit = prep[i]
            s = np.asarray(S[i], dtype=float)[mask]
            cov = np.isfinite(s)
            pop_same = None
            if not cov.all():
                # partial coverage (e.g. a scorer on HuRI): evaluate on covered candidates only, and record
                # popularity's AUROC on exactly those candidates as this row's comparator
                if cov.sum() < 2 or y[cov].sum() == 0 or y[cov].all():
                    continue
                ycov = y[cov]
                pop_same = M.auroc(lp[cov], ycov)
                keep = np.flatnonzero(cov)
                remap = -np.ones(len(y), dtype=int)
                remap[keep] = np.arange(len(keep))
                nm_pop = remap[nm_pop][remap[nm_pop] >= 0]
                nm_lit = remap[nm_lit][remap[nm_lit] >= 0] if nm_lit is not None else None
                s, y, lp = s[cov], ycov, lp[cov]
            pos = np.flatnonzero(y)
            r = {"split": split.name, "scorer": sc.name, "disease": d, "fold": split.folds[d],
                 "n_pos": int(y.sum()), "n_cand": len(y), "coverage": float(cov.mean()), "pop_auroc_same_candidates": np.nan if pop_same is None else pop_same,
                 "auroc": M.auroc(s, y), "auprc": M.auprc(s, y), "hits_k": M.hits_at_k(s, y, K[split.task]),
                 "mrr": M.mrr(s, y), "auroc_resid_pop": M.residual_auroc(s, lp, y),
                 "auroc_pop_matched": M.auroc(s[np.r_[pos, nm_pop]], y[np.r_[pos, nm_pop]]) if len(nm_pop) else np.nan,
                 "auroc_lit_matched": (M.auroc(s[np.r_[pos, nm_lit]], y[np.r_[pos, nm_lit]])
                                       if nm_lit is not None and len(nm_lit) else np.nan)}
            rows.append(r)
        print(f"  {split.name:24s} {sc.name:22s} {timing[sc.name]:6.1f}s  median AUROC "
              f"{np.median([r['auroc'] for r in rows if r['scorer'] == sc.name]):.3f}", flush=True)
    per = pl.DataFrame(rows)
    return summarise(split, per, timing, scorers), per


def _median(x: pl.Series) -> float | None:
    x = x.cast(pl.Float64).drop_nulls().drop_nans()
    return float(x.median()) if x.len() else None


def summarise(split: Split, per: pl.DataFrame, timing: dict, scorers: list | None = None) -> dict:
    by = {s: per.filter(pl.col("scorer") == s).sort("disease") for s in per["scorer"].unique(maintain_order=True)}
    popd = dict(zip(by["popularity"]["disease"], by["popularity"]["auroc"]))
    from .registry import REGISTRY
    board = []
    for s, df in by.items():
        a = df["auroc"].to_numpy()
        # comparator: popularity on the same diseases, and on the same candidates when coverage was partial
        same = df["pop_auroc_same_candidates"].to_numpy() if "pop_auroc_same_candidates" in df.columns else None
        pop = np.array([popd[d] for d in df["disease"]])
        if same is not None:
            pop = np.where(np.isnan(same.astype(float)), pop, same.astype(float))
        meta = REGISTRY.get(s) or next(x for x in (scorers or []) if x.name == s)
        row = {"scorer": s, "kind": meta.kind, "leaky": meta.leaky,
               "diseases": df.height, "mean_coverage": float(df["coverage"].mean()),
               "popularity_median_auroc_same": float(np.median(pop)),
               "median_auroc": float(np.median(a)), "median_auroc_ci": M.bootstrap_ci(a, np.median, seed=SEED),
               "mean_auroc": float(np.mean(a)), "mean_auroc_ci": M.bootstrap_ci(a, np.mean, seed=SEED),
               "mean_auprc": float(df["auprc"].mean()), "mean_hits_k": float(df["hits_k"].mean()),
               "mean_mrr": float(df["mrr"].mean()),
               "median_auroc_resid_pop": float(df["auroc_resid_pop"].median()),
               "median_auroc_pop_matched": _median(df["auroc_pop_matched"]),
               "median_auroc_lit_matched": _median(df["auroc_lit_matched"]),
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


def phase5_extras(split: Split) -> dict:
    """Ensemble calibration / conformal coverage, path-model settings, and (drug tasks) AUROC of held-out positives
    against trial pairs stopped for efficacy (ClinicalTrials.gov), for every scorer scored on this split."""
    from ..config import PROCESSED
    from .registry import _SCORES, REGISTRY
    out: dict = {}
    st = REGISTRY.get("ensemble_stacker")
    if st is not None and split.name in st.meta:
        out["stacker"] = st.meta[split.name]
    pn = REGISTRY.get("pathnet")
    if pn is not None and split.name in getattr(pn, "meta", {}):
        out["pathnet"] = pn.meta[split.name]
    if split.task == "drug" and (PROCESSED / "v3_trial_pairs.parquet").exists():
        from ..v3 import trials as TR
        negs = TR.hard_negatives()
        out["hard_negatives"] = {name: TR.hard_negative_auroc(split, S, negs)
                                 for (sn, name), S in _SCORES.items() if sn == split.name and np.isfinite(S).all()}
    return out


def run(split_names: list[str] | None = None, scorer_names: list[str] | None = None) -> dict:
    t0 = time.time()
    res, pers = {}, []
    from .finngen_split import available as finngen_available
    skipped = {}
    for k, f in {**SPLITS, **OPTIONAL_SPLITS}.items():
        if split_names and k not in split_names:
            continue
        if k in OPTIONAL_SPLITS and not finngen_available():
            skipped[k] = "tables missing: run `make fetch-r2` and `make r2-ingest`"
            print(f"{k}: skipped ({skipped[k]})", flush=True)
            continue
        sp = f()
        print(f"{k}: {len(sp.diseases)} diseases x {len(sp.candidates)} candidates", flush=True)
        res[k], per = evaluate(sp, scorer_names)
        res[k]["phase5"] = phase5_extras(sp)
        from .r1 import connected_share, novelty_strata
        from .r2 import R2_SCORERS
        from .registry import _SCORES
        ev = {x.name: x.meta[k] for x in R2_SCORERS if k in x.meta}
        if ev:
            res[k]["evidence_2021"] = ev
        res[k]["novelty"] = novelty_strata(sp, {name: S for (sn, name), S in _SCORES.items() if sn == k})
        res[k]["connectivity"] = connected_share(nc.interactome().A, [sp.seeds[d] for d in sp.diseases])
        if k in LOCAL_ONLY_SPLITS:                   # labels from a local-only source: per-disease rows are not committed
            from ..config import PROCESSED
            per.write_parquet(PROCESSED / "finngen" / "benchmark_per_disease.parquet")
        else:
            pers.append(per)
    if pers:
        pl.concat(pers).write_parquet(V3 / "benchmark_per_disease.parquet")
    out = {"splits": res, "skipped_splits": skipped, "reproduction": reproduction(res),
           "seconds": round(time.time() - t0, 1)}
    write_json("benchmark", out)
    figure(res)
    from .report import benchmark_md
    benchmark_md()
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    run([x for x in a if x in SPLITS or x in OPTIONAL_SPLITS] or None)
