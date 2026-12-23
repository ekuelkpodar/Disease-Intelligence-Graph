"""Run every registered scorer on every split and write reports/v3/benchmark.{json,md} + a figure.

Per disease (candidates = the split's candidates minus that disease's excluded training pairs):
  auroc                 uniform negatives (all non-positive candidates)
  auroc_pop_matched     negatives matched to the positives' popularity decile (10 per positive, fixed per disease
                        and shared by all scorers, so comparisons are paired)
  auroc_lit_matched     same, matched on PubTator paper count (gene tasks)
  auroc_resid_pop       AUROC after regressing the score on log(1 + popularity)
  auprc                 average precision (the field name is historical; it is not an interpolated PR area)
  hits_k                legacy Recall@K (k = 100 genes, 25 drugs) with ties broken by input order
  mrr                   filtered: each positive ranked against the negatives only
  precision_at_<k>, recall_at_<k> (k = 5, 10, 25), ndcg_at_<k> (k = 10, 25), mrr_first
                        tie-aware (expected value over a uniform ordering of tied candidates; dig/eval/metrics.py)
Summaries: median and mean over diseases with 95% bootstrap CIs (1,000 resamples of diseases), the share of
diseases where the scorer's AUROC beats popularity's, and the paired CI of the mean AUROC difference. Under
`ranking`, per scorer: the tie-aware metrics (mean, median, CIs), eligible and excluded diseases with the reason,
candidate counts, and paired differences against popularity and against the strongest simple baseline
(`baseline_order`) on the same diseases and the same candidates.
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
# tie-aware top-of-list metrics (fixed; not to be changed after seeing results)
RANK_KS = (5, 10, 25)
RANK_COLS = ("precision_at_5", "precision_at_10", "precision_at_25", "recall_at_5", "recall_at_10", "recall_at_25",
             "ndcg_at_10", "ndcg_at_25", "mrr_first")
PAIRED = ("precision_at_10", "recall_at_10", "ndcg_at_10")     # metrics with paired differences against comparators
BASELINE_RULE = ("highest mean tie-aware precision@10 among scorers of kind 'baseline' that are not leaky, cover every "
                 "candidate and were evaluated on every disease, excluding the scorer being compared; ties go to the "
                 "name that sorts first")


def baseline_order(stats: dict[str, dict]) -> list[str]:
    """Simple baselines, strongest first, by the prespecified rule in BASELINE_RULE. `stats` maps a scorer name to
    its kind, leaky flag, number of evaluated diseases, mean coverage and mean precision@10. A scorer is compared
    against the first name in this list that is not itself. Popularity is a simple baseline, so it can be the
    strongest; then the two comparisons coincide for every other scorer and the output says so by name. The choice
    uses the held-out labels of the same diseases, which can only favour the baseline (a harder comparator)."""
    full = max((v["diseases"] for v in stats.values()), default=0)
    ok = [(-v["mean_precision_at_10"], k) for k, v in stats.items()
          if v["kind"] == "baseline" and not v["leaky"] and v["mean_coverage"] >= 0.999 and v["diseases"] == full
          and np.isfinite(v["mean_precision_at_10"])]
    return [k for _, k in sorted(ok)]


def _stats(rows: list[dict], meta: dict) -> dict[str, dict]:
    out = {}
    for name in dict.fromkeys(r["scorer"] for r in rows):
        rs = [r for r in rows if r["scorer"] == name]
        p10 = np.array([r["precision_at_10"] for r in rs], dtype=float)
        out[name] = {"kind": meta[name].kind, "leaky": meta[name].leaky, "diseases": len(rs),
                     "mean_coverage": float(np.mean([r["coverage"] for r in rs])),
                     "mean_precision_at_10": float(np.nanmean(p10)) if np.isfinite(p10).any() else float("nan")}
    return out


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
    rows, timing, excluded, partial = [], {}, [], {}
    scs = list(scorers if scorers is not None else applicable(split, names))
    for sc in scs:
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
                    excluded.append({"scorer": sc.name, "disease": d, "reason": (
                        "fewer than 2 covered candidates" if cov.sum() < 2 else
                        "no held-out positive among covered candidates" if y[cov].sum() == 0 else
                        "every covered candidate is a positive")})
                    continue
                ycov = y[cov]
                pop_same = M.auroc(lp[cov], ycov)
                keep = np.flatnonzero(cov)
                remap = -np.ones(len(y), dtype=int)
                remap[keep] = np.arange(len(keep))
                nm_pop = remap[nm_pop][remap[nm_pop] >= 0]
                nm_lit = remap[nm_lit][remap[nm_lit] >= 0] if nm_lit is not None else None
                s, y, lp = s[cov], ycov, lp[cov]
                partial[len(rows)] = (i, cov)
            pos = np.flatnonzero(y)
            rk = M.ranking_summary(s, y, RANK_KS)
            r = {"split": split.name, "scorer": sc.name, "disease": d, "fold": split.folds[d],
                 "n_pos": int(y.sum()), "n_cand": len(y), "coverage": float(cov.mean()), "pop_auroc_same_candidates": np.nan if pop_same is None else pop_same,
                 "auroc": M.auroc(s, y), "auprc": M.auprc(s, y), "hits_k": M.hits_at_k(s, y, K[split.task]),
                 "mrr": M.mrr(s, y), "auroc_resid_pop": M.residual_auroc(s, lp, y),
                 "auroc_pop_matched": M.auroc(s[np.r_[pos, nm_pop]], y[np.r_[pos, nm_pop]]) if len(nm_pop) else np.nan,
                 "auroc_lit_matched": (M.auroc(s[np.r_[pos, nm_lit]], y[np.r_[pos, nm_lit]])
                                       if nm_lit is not None and len(nm_lit) else np.nan)}
            # tie-aware top-of-list metrics on the same candidates as the AUROC. Candidates the scorer does not
            # cover are left out of the ranking (as above) and counted here, never dropped without a trace.
            r.update({c: rk[c] for c in RANK_COLS})
            r["missing_predictions"] = int((~cov).sum())
            # comparators on exactly this row's candidates, filled only when coverage was partial (otherwise the
            # comparator's own row for the disease is already on the identical pool)
            pk = M.ranking_summary(lp, y, RANK_KS) if pop_same is not None else None
            for c in PAIRED:
                r[f"pop_{c}_same_candidates"] = np.nan if pk is None else pk[c]
                r[f"base_{c}_same_candidates"] = np.nan
            rows.append(r)
        print(f"  {split.name:24s} {sc.name:22s} {timing[sc.name]:6.1f}s  median AUROC "
              f"{np.median([r['auroc'] for r in rows if r['scorer'] == sc.name]):.3f}", flush=True)
    # strongest simple baseline on the covered candidates of each partially covered row
    order = baseline_order(_stats(rows, {sc.name: sc for sc in scs}))
    by_name = {sc.name: sc for sc in scs}
    for j, (i, cov) in partial.items():
        base = next((b for b in order if b != rows[j]["scorer"]), None)
        if base is None:
            continue
        mask, y = prep[i][0], prep[i][1]
        bk = M.ranking_summary(np.asarray(cached_score(by_name[base], split)[i], dtype=float)[mask][cov], y[cov], RANK_KS)
        for c in PAIRED:
            rows[j][f"base_{c}_same_candidates"] = bk[c]
    per = pl.DataFrame(rows, infer_schema_length=None)
    return summarise(split, per, timing, scorers, excluded), per


def _median(x: pl.Series) -> float | None:
    x = x.cast(pl.Float64).drop_nulls().drop_nans()
    return float(x.median()) if x.len() else None


def _dist(v: np.ndarray) -> dict:
    """Mean, median and bootstrap CIs over the diseases where the metric is defined (NaN rows are left out and
    counted through `n`, never read as 0)."""
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if not len(v):
        return {"n": 0, "mean": None, "median": None, "mean_ci": None, "median_ci": None}
    return {"n": len(v), "mean": float(v.mean()), "median": float(np.median(v)),
            "mean_ci": list(M.bootstrap_ci(v, np.mean, seed=SEED)), "median_ci": list(M.bootstrap_ci(v, np.median, seed=SEED))}


def _paired(df: pl.DataFrame, other: pl.DataFrame | None, col: str, same: str) -> dict:
    """Paired difference (scorer minus comparator) in one metric over the diseases both have, on identical
    candidates: the comparator's own row when this scorer covered every candidate, else the comparator re-scored
    on this scorer's covered candidates (column `same`)."""
    a = df[col].to_numpy().astype(float)
    theirs = dict(zip(other["disease"], other[col])) if other is not None else {}
    b = np.array([theirs.get(d, np.nan) for d in df["disease"]], dtype=float)
    # a partially covered row is compared only on its own candidates (NaN, and so left out, if that is missing)
    b = np.where(df["coverage"].to_numpy() < 1, df[same].to_numpy().astype(float), b)
    ok = np.isfinite(a) & np.isfinite(b)
    if not ok.any():
        return {"n": 0, "mean_diff": None, "ci": None, "scorer_mean": None, "comparator_mean": None}
    return {"n": int(ok.sum()), "mean_diff": float(np.mean(a[ok] - b[ok])),
            "ci": list(M.paired_bootstrap_ci(a[ok], b[ok], seed=SEED)),
            "scorer_mean": float(a[ok].mean()), "comparator_mean": float(b[ok].mean())}


def ranking_block(s: str, df: pl.DataFrame, by: dict, order: list[str], excluded: list[dict]) -> dict:
    """Tie-aware top-of-list summary for one scorer (see the module docstring)."""
    reasons: dict[str, int] = {}
    for e in excluded:
        if e["scorer"] == s:
            reasons[e["reason"]] = reasons.get(e["reason"], 0) + 1
    nc_ = df["n_cand"].to_numpy()
    defined = np.isfinite(df["precision_at_10"].to_numpy().astype(float)) & np.isfinite(df["recall_at_10"].to_numpy().astype(float))
    out = {"ks": list(RANK_KS), "eligible_diseases": int(defined.sum()),
           "undefined_diseases": int((~defined).sum()),          # evaluated, but no positive or no candidate
           "excluded_diseases": int(sum(reasons.values())), "excluded_reasons": reasons,
           "candidates": {"median": float(np.median(nc_)), "min": int(nc_.min()), "max": int(nc_.max())},
           "positives": {"median": float(df["n_pos"].median()), "total": int(df["n_pos"].sum())},
           "missing_predictions_mean": float(df["missing_predictions"].mean()),
           "k_above_pool_diseases": {str(k): int((nc_ < k).sum()) for k in RANK_KS},
           "metrics": {c: _dist(df[c].to_numpy()) for c in RANK_COLS}}
    if s != "popularity" and "popularity" in by:
        out["vs_popularity"] = {c: _paired(df, by["popularity"], c, f"pop_{c}_same_candidates") for c in PAIRED}
    base = next((b for b in order if b != s), None)
    out["vs_baseline"] = {"baseline": base, **({c: _paired(df, by[base], c, f"base_{c}_same_candidates") for c in PAIRED}
                                               if base is not None else {"reason": "no other eligible simple baseline"})}
    return out


def summarise(split: Split, per: pl.DataFrame, timing: dict, scorers: list | None = None,
              excluded: list[dict] | None = None) -> dict:
    by = {s: per.filter(pl.col("scorer") == s).sort("disease") for s in per["scorer"].unique(maintain_order=True)}
    popd = dict(zip(by["popularity"]["disease"], by["popularity"]["auroc"]))
    from .registry import REGISTRY
    board = []
    metas = {s: REGISTRY.get(s) or next(x for x in (scorers or []) if x.name == s) for s in by}
    has_rank = "precision_at_10" in per.columns          # False only for per-disease tables written before these metrics
    order = baseline_order(_stats(per.to_dicts(), metas)) if has_rank else []
    for s, df in by.items():
        a = df["auroc"].to_numpy()
        # comparator: popularity on the same diseases, and on the same candidates when coverage was partial
        same = df["pop_auroc_same_candidates"].to_numpy() if "pop_auroc_same_candidates" in df.columns else None
        pop = np.array([popd[d] for d in df["disease"]])
        if same is not None:
            pop = np.where(np.isnan(same.astype(float)), pop, same.astype(float))
        meta = metas[s]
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
        if has_rank:
            row["ranking"] = ranking_block(s, df, by, order, excluded or [])
        board.append(row)
    board.sort(key=lambda r: -r["median_auroc"])
    return {"split": split.name, "task": split.task, "k": K[split.task], "diseases": len(split.diseases),
            "candidates": len(split.candidates), "positives": int(sum(len(split.test[d]) for d in split.diseases)),
            "folds": len(set(split.folds.values())), "notes": split.notes, "meta": split.meta, "leaderboard": board,
            "ranking_baseline": {"rule": BASELINE_RULE, "order": order} if has_rank else None}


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
