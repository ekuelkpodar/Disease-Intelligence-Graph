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

Added for the second half of milestone M2 (every block is additive; older JSON without them still renders and the
report prints "Not run"). All of them read the Split and the per-disease rows only, never the current graph:
  vs_popularity.permutation, vs_baseline.permutation
                        paired sign-flip permutation p-value for each paired difference, on the same pairs (stats.py);
                        `p_holm` is Holm-adjusted over every permutation test of the split
  ranking.strata        precision@10 and recall@10 by attention (tertiles of the disease's training labels), coverage
                        (the scorer covered every candidate, or not) and disease family (when the split carries one)
  ranking.related_diseases   the paired difference against popularity with a bootstrap over disease families
  ranking.shortlist_uncertainty   interval of precision@10 and the share of diseases with no hit in the top 10
  calibration           per scorer: "not reported" unless the scorer publishes probabilities for held-out diseases
  evaluation_kind, label_semantics, stratification, adverse_trial_sensitivity, permutation_tests   per split
  leakage_audit, evaluation_kinds_absent   per run (dig/eval/leakage.py)
Output directory: `run(out=...)` or the environment variable DIG_BENCH_OUT writes benchmark.json, benchmark.md,
the per-disease table and the figure there and leaves reports/v3 and the README untouched.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import numpy as np
import polars as pl

from ..config import FIGURES
from ..netsci import common as nc
from ..netsci.plotstyle import CATEGORICAL, TEXT, TEXT2, finish, new_fig
from ..v2 import common as v2
from . import leakage as LK
from . import metrics as M
from . import negatives as neg
from . import stats as ST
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


# ---- sensitivity analyses (fixed; not to be changed after seeing results)
STRATA_METRICS = ("precision_at_10", "recall_at_10")
ATTENTION_LABELS = ("low", "middle", "high")           # tertiles: value <= first cut, <= second cut, above it
SHORTLIST_K = 10
FAMILY_FROM_FOLDS = ("zero_shot_disease",)             # splits whose folds are MONDO top-level categories
OUT_ENV = "DIG_BENCH_OUT"
LABEL_SEMANTICS = {
    "negatives": "unobserved labels",
    "note": ("A negative is any ranked candidate that is not a held-out positive: it has no label, which is not the "
             "same as a known negative. Some of these candidates are true associations nobody has reported yet, so "
             "precision is a lower bound and a method is penalised for a correct prediction that is still unlabelled. "
             "Candidates known in training are removed from the ranking, not counted as negatives."),
    "known_negatives_in_main_metrics": False,
}
ADVERSE_NOT_RUN = {
    "gene": "no known-negative labels exist for gene tasks",
    "drug": ("local-only trial labels (ClinicalTrials.gov pairs stopped for efficacy) are evaluated in bench.phase5_extras "
             "under `phase5.hard_negatives` when data/processed/v3_trial_pairs.parquet is present; kept separate from "
             "the main metrics"),
}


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


def _pair_arrays(df: pl.DataFrame, other: pl.DataFrame | None, col: str, same: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(scorer value, comparator value, both defined) per row of `df`, on identical candidates: the comparator's own
    row when this scorer covered every candidate, else the comparator re-scored on this scorer's covered candidates
    (column `same`)."""
    a = df[col].to_numpy().astype(float)
    theirs = dict(zip(other["disease"], other[col])) if other is not None else {}
    b = np.array([theirs.get(d, np.nan) for d in df["disease"]], dtype=float)
    # a partially covered row is compared only on its own candidates (NaN, and so left out, if that is missing)
    b = np.where(df["coverage"].to_numpy() < 1, df[same].to_numpy().astype(float), b)
    return a, b, np.isfinite(a) & np.isfinite(b)


def _paired(df: pl.DataFrame, other: pl.DataFrame | None, col: str, same: str) -> dict:
    """Paired difference (scorer minus comparator) in one metric over the diseases both have, on identical
    candidates (see `_pair_arrays`)."""
    a, b, ok = _pair_arrays(df, other, col, same)
    if not ok.any():
        return {"n": 0, "mean_diff": None, "ci": None, "scorer_mean": None, "comparator_mean": None}
    return {"n": int(ok.sum()), "mean_diff": float(np.mean(a[ok] - b[ok])),
            "ci": list(M.paired_bootstrap_ci(a[ok], b[ok], seed=SEED)),
            "scorer_mean": float(a[ok].mean()), "comparator_mean": float(b[ok].mean())}


def _permutation(df: pl.DataFrame, other: pl.DataFrame | None, col: str, same: str) -> dict:
    """Sign-flip permutation test of the paired difference `_paired` reports, on exactly the same pairs."""
    a, b, ok = _pair_arrays(df, other, col, same)
    return ST.paired_permutation(a[ok], b[ok])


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
        out["vs_popularity"]["permutation"] = {c: _permutation(df, by["popularity"], c, f"pop_{c}_same_candidates") for c in PAIRED}
    base = next((b for b in order if b != s), None)
    out["vs_baseline"] = {"baseline": base, **({c: _paired(df, by[base], c, f"base_{c}_same_candidates") for c in PAIRED}
                                               if base is not None else {"reason": "no other eligible simple baseline"})}
    if base is not None:
        out["vs_baseline"]["permutation"] = {c: _permutation(df, by[base], c, f"base_{c}_same_candidates") for c in PAIRED}
    return out


# ---------------------------------------------------------------- sensitivity analyses (from the Split only)
def families(split: Split) -> dict:
    """disease -> family for the evaluated diseases, or the reason there is none. A family comes from the Split:
    `split.meta["families"]` (disease -> family) when a split provides it, or the folds of a split listed in
    FAMILY_FROM_FOLDS. The current node table is not read: on a time split the harness takes nothing from it."""
    fam = (split.meta or {}).get("families")
    if fam:
        return {"status": "available", "source": "split.meta[\"families\"]", "of": {d: fam.get(d) for d in split.diseases}}
    if split.name in FAMILY_FROM_FOLDS and len(set(split.folds.values())) > 1:
        return {"status": "available", "source": "the split's folds (MONDO top-level categories)",
                "of": {d: split.folds[d] for d in split.diseases}}
    return {"status": "not available",
            "reason": ("the split carries no disease family (one fold, no `families` in its meta). The MONDO top-level "
                       "category is in the current node table, which the harness does not read for a split")}


def development_levels() -> dict[str, str] | None:
    """Gene id -> Pharos/TCRD development level, or None when the table has not been ingested."""
    from ..config import PROCESSED
    p = PROCESSED / "gene_tdl.parquet"
    if not p.exists():
        return None
    return dict(pl.read_parquet(p, columns=["gene", "tdl"]).iter_rows())


def stratification(split: Split) -> dict:
    """The disease strata of one split, computed once and shared by every scorer.

    attention   tertiles of how many training labels the disease has in its own fold (a proxy for how well studied
                it was at training time). If that number is the same for every disease (zero-shot: all hidden), the
                number of training disease genes (`split.seeds`) is used instead and `measure` says so. Cut points
                are the 1/3 and 2/3 quantiles; ties go to the lower stratum.
    family      see `families`.
    Coverage (full or partial) depends on the scorer and is read from its rows."""
    counts = np.array([len(split.train_of(d).get(d, ())) for d in split.diseases], dtype=float)
    measure = "training labels of the disease in its own fold"
    if len(counts) and np.all(counts == counts[0]):
        counts = np.array([len(split.seeds[d]) for d in split.diseases], dtype=float)
        measure = ("training disease genes of the disease (split.seeds); its training labels are the same number for "
                   "every disease on this split")
    fam = families(split)
    out_f = {k: v for k, v in fam.items() if k != "of"}
    if fam["status"] == "available":
        vals = [str(v) for v in fam["of"].values() if v is not None]
        out_f |= {"families": len(set(vals)), "diseases_with_family": len(vals),
                  "sizes": {k: vals.count(k) for k in sorted(set(vals))}}
    if not len(counts) or np.all(counts == counts[0]):
        att = {"status": "not available", "measure": measure,
               "reason": "no evaluated disease" if not len(counts) else "every disease has the same value, so there are no tertiles"}
        labels = {}
    else:
        c1, c2 = (float(x) for x in np.quantile(counts, [1 / 3, 2 / 3]))
        lab = np.where(counts <= c1, ATTENTION_LABELS[0], np.where(counts <= c2, ATTENTION_LABELS[1], ATTENTION_LABELS[2]))
        labels = dict(zip(split.diseases, lab.tolist()))
        att = {"status": "available", "measure": measure, "cut_points": [c1, c2],
               "rule": f"{ATTENTION_LABELS[0]}: value <= {c1:g}; {ATTENTION_LABELS[1]}: <= {c2:g}; {ATTENTION_LABELS[2]}: above",
               "diseases": {k: int((lab == k).sum()) for k in ATTENTION_LABELS}}
    return {"attention": att, "family": out_f,
            "coverage": {"status": "available", "rule": "full: the scorer scored every ranked candidate of the disease; partial: it did not"},
            "min_stratum": ST.MIN_STRATUM, "metrics": list(STRATA_METRICS),
            "_attention_of": labels, "_family_of": fam.get("of", {})}


def strata_block(df: pl.DataFrame, strat: dict) -> dict:
    """precision@10 and recall@10 of one scorer by attention, coverage and family: strata[kind][metric][label]."""
    ds = df["disease"].to_list()
    out = {}
    for kind, of in (("attention", strat["_attention_of"]), ("family", strat["_family_of"])):
        if strat[kind]["status"] != "available":
            out[kind] = {"status": "not available", "reason": strat[kind]["reason"]}
            continue
        labels = [of.get(d) for d in ds]
        out[kind] = {c: ST.strata(df[c].to_numpy().astype(float), labels, seed=SEED) for c in STRATA_METRICS}
    cov = ["full" if c >= 1 else "partial" for c in df["coverage"].to_list()]
    out["coverage"] = {c: ST.strata(df[c].to_numpy().astype(float), cov, seed=SEED) for c in STRATA_METRICS}
    return out


def related_block(s: str, df: pl.DataFrame, by: dict, strat: dict) -> dict:
    """Sensitivity analysis for related diseases: the paired difference against popularity with a bootstrap over
    families instead of single diseases. Diseases of one family share genes and drugs, so the disease bootstrap
    can be too narrow; the family bootstrap is the more cautious interval."""
    if s == "popularity" or "popularity" not in by:
        return {"status": "not applicable", "reason": "the comparison is against popularity"}
    if strat["family"]["status"] != "available":
        return {"status": "not available", "reason": strat["family"]["reason"]}
    of = strat["_family_of"]
    out = {"status": "run", "groups_from": strat["family"]["source"], "comparator": "popularity"}
    for c in PAIRED:
        a, b, ok = _pair_arrays(df, by["popularity"], c, f"pop_{c}_same_candidates")
        r = ST.cluster_bootstrap((a - b)[ok], [of.get(d) for d, k in zip(df["disease"].to_list(), ok) if k], seed=SEED)
        out[c] = {"n": r["n"], "groups": r["groups"], "mean_diff": r["mean"], "ci": r["ci"], "degenerate": r["degenerate"],
                  "dropped_no_group": r["dropped_no_group"], **({"note": r["note"]} if "note" in r else {})}
    return out


def shortlist_block(df: pl.DataFrame) -> dict:
    """How much to trust a top-10 list: the interval of mean precision@10 over diseases, and how often the list
    holds no held-out positive at all (tie-aware expected precision of exactly 0)."""
    p = df[f"precision_at_{SHORTLIST_K}"].to_numpy().astype(float)
    p = p[np.isfinite(p)]
    if not len(p):
        return {"k": SHORTLIST_K, "n": 0, "status": "not available", "reason": "no disease with a defined precision"}
    zero = (p == 0).astype(float)
    return {"k": SHORTLIST_K, "n": len(p), "precision_mean": float(p.mean()),
            "precision_mean_ci": list(M.bootstrap_ci(p, np.mean, seed=SEED)),
            "zero_hit_diseases": int(zero.sum()), "zero_hit_share": float(zero.mean()),
            "zero_hit_share_ci": list(M.bootstrap_ci(zero, np.mean, seed=SEED)),
            "note": ("a hit is a held-out positive; the other candidates in the list are unlabelled, not known to be wrong. "
                     "With tied scores a disease counts as zero-hit only if no ordering of the ties puts a positive in the list")}


def calibration_block(scorer, split: Split) -> dict:
    """Calibration is reported only for a scorer that declares genuine probabilities for held-out diseases
    (`held_out_probabilities = True`). The stacked ensemble's probabilities are cross-fitted, which is weaker:
    its numbers stay under `phase5.stacker` with that caveat and are not repeated here."""
    if getattr(scorer, "held_out_probabilities", False):
        return {"status": "declared", "reason": "the scorer declares probabilities for held-out diseases; the harness computes no calibration number for it yet"}
    if "ece" in (getattr(scorer, "meta", None) or {}).get(split.name, {}):
        return {"status": "not reported", "where": "phase5.stacker",
                "reason": ("its probabilities are cross-fitted over disease groups (isotonic regression fitted on the held-out "
                           "labels of other diseases of the same period), not fitted before the held-out period; the "
                           "calibration error under phase5.stacker carries that caveat")}
    return {"status": "not reported", "reason": "the scorer returns ranking scores, not probability estimates fitted on held-out data"}


def _holm_all(board: list[dict]) -> dict:
    """Write `p_holm` beside every permutation p-value of the split (one family: scorers x metrics x comparators)."""
    cells = [r["ranking"][vs]["permutation"][c] for r in board if r.get("ranking")
             for vs in ("vs_popularity", "vs_baseline") if "permutation" in r["ranking"].get(vs, {}) for c in PAIRED]
    tests = [c for c in cells if c["n"] > 0]
    for c, adj in zip(tests, ST.holm([c["p"] for c in tests]), strict=True):
        c["p_holm"] = adj
    return {"tests": len(tests), "family": "every permutation test on this split (scorers x metrics x comparators)",
            "correction": "Holm (p_holm); p is uncorrected", "n_perm": ST.N_PERM, "exact_up_to_pairs": ST.EXACT_MAX,
            "seed": ST.SEED, "multiplicity": ST.MULTIPLICITY}


def summarise(split: Split, per: pl.DataFrame, timing: dict, scorers: list | None = None,
              excluded: list[dict] | None = None) -> dict:
    by = {s: per.filter(pl.col("scorer") == s).sort("disease") for s in per["scorer"].unique(maintain_order=True)}
    popd = dict(zip(by["popularity"]["disease"], by["popularity"]["auroc"]))
    from .registry import REGISTRY
    board = []
    metas = {s: REGISTRY.get(s) or next(x for x in (scorers or []) if x.name == s) for s in by}
    has_rank = "precision_at_10" in per.columns          # False only for per-disease tables written before these metrics
    order = baseline_order(_stats(per.to_dicts(), metas)) if has_rank else []
    strat = stratification(split) if has_rank else None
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
            row["ranking"]["strata"] = strata_block(df, strat)
            row["ranking"]["related_diseases"] = related_block(s, df, by, strat)
            row["ranking"]["shortlist_uncertainty"] = shortlist_block(df)
        row["calibration"] = calibration_block(meta, split)
        board.append(row)
    board.sort(key=lambda r: -r["median_auroc"])
    extra = {}
    if has_rank:
        extra = {"permutation_tests": _holm_all(board),
                 "stratification": {k: v for k, v in strat.items() if not k.startswith("_")}}
    return {"split": split.name, "task": split.task, "k": K[split.task], "diseases": len(split.diseases),
            "candidates": len(split.candidates), "positives": int(sum(len(split.test[d]) for d in split.diseases)),
            "folds": len(set(split.folds.values())), "notes": split.notes, "meta": split.meta, "leaderboard": board,
            "ranking_baseline": {"rule": BASELINE_RULE, "order": order} if has_rank else None,
            "evaluation_kind": LK.evaluation_kind(split), "label_semantics": dict(LABEL_SEMANTICS),
            "adverse_trial_sensitivity": {"status": "not run", "reason": ADVERSE_NOT_RUN[split.task]}, **extra}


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


def figure(res: dict, path: Path | None = None) -> None:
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
    finish(fig, path or FIGURES / "v3_benchmark.png", "Orange: popularity baseline. Grey: leaky reference. Source: reports/v3/benchmark.json")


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


def adverse_trial_block(split: Split, phase5: dict) -> dict:
    """Where the known-negative (adverse trial evidence) analysis of this split is, or why there is none. It is a
    sensitivity analysis of its own: efficacy failures never enter the main metrics, and only pooled numbers are
    written (the trial pairs are local-only)."""
    hn = {k: v for k, v in (phase5 or {}).get("hard_negatives", {}).items() if v.get("auroc") is not None}
    if not hn:
        return {"status": "not run", "reason": ADVERSE_NOT_RUN[split.task]}
    n = next(iter(hn.values()))
    return {"status": "run", "where": "phase5.hard_negatives", "scorers": len(hn), "positives": n.get("positives"),
            "known_negatives": n.get("negatives"),
            "definition": ("held-out positives against evaluated disease-drug pairs whose phase >= 2 trial stopped for "
                           "efficacy and that never reached phase >= 3 (ClinicalTrials.gov, local-only); pooled AUROC on "
                           "per-disease rank percentiles"),
            "kept_separate": "these known negatives are not part of any other metric of the benchmark; no pair-level row is written"}


def out_dir(out: str | Path | None = None) -> Path | None:
    """The isolated output directory of a run: the argument, else the environment variable DIG_BENCH_OUT, else None
    (the default: write to reports/v3 and reports/figures and refresh the README table)."""
    out = out or os.environ.get(OUT_ENV) or None
    if out is None:
        return None
    p = Path(out)
    p.mkdir(parents=True, exist_ok=True)
    return p


def run(split_names: list[str] | None = None, scorer_names: list[str] | None = None,
        out: str | Path | None = None) -> dict:
    t0 = time.time()
    dest = out_dir(out)
    res, pers, audited, used = {}, [], [], {}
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
        scs = applicable(sp, scorer_names)
        used |= {sc.name: sc for sc in scs}
        res[k], per = evaluate(sp, scorer_names, scorers=scs)
        res[k]["phase5"] = phase5_extras(sp)
        res[k]["adverse_trial_sensitivity"] = adverse_trial_block(sp, res[k]["phase5"])
        audited.append(sp)
        from .r1 import connected_share, novelty_strata
        from .r2 import R2_SCORERS
        from .registry import _SCORES
        ev = {x.name: x.meta[k] for x in R2_SCORERS if k in x.meta}
        if ev:
            res[k]["evidence_2021"] = ev
        res[k]["novelty"] = novelty_strata(sp, {name: S for (sn, name), S in _SCORES.items() if sn == k})
        from .registry import REGISTRY
        sa = getattr(REGISTRY.get("proximity_similarity_adjusted"), "meta", {}).get(k)
        if sa:
            res[k]["similarity_adjusted"] = sa
        from .r1 import level_strata, studied_strata
        res[k]["studied"] = studied_strata(sp, {name: S for (sn, name), S in _SCORES.items() if sn == k})
        lv = development_levels() if sp.task == "gene" else None
        res[k]["development_level"] = (level_strata(sp, {name: S for (sn, name), S in _SCORES.items() if sn == k}, lv)
                                       if lv else {"status": "not run", "reason": (
                                           "drug task: candidates are drugs" if sp.task != "gene"
                                           else "data/processed/gene_tdl.parquet is missing (make fetch-r2, make r2-ingest)")})
        from .pairs import pair_level
        res[k]["pair_level"] = pair_level(sp, {name: S for (sn, name), S in _SCORES.items() if sn == k})
        res[k]["connectivity"] = connected_share(nc.interactome().A, [sp.seeds[d] for d in sp.diseases])
        if k in LOCAL_ONLY_SPLITS:                   # labels from a local-only source: per-disease rows are not committed
            from ..config import PROCESSED
            per.write_parquet(PROCESSED / "finngen" / "benchmark_per_disease.parquet")
        else:
            pers.append(per)
    if pers:
        pl.concat(pers).write_parquet((dest or V3) / "benchmark_per_disease.parquet")
    _, missing = LK.registered()
    result = {"splits": res, "skipped_splits": skipped, "reproduction": reproduction(res),
              "evaluation_kinds_absent": LK.kinds_absent(audited),
              "leakage_audit": LK.audit(list(used.values()), audited, missing),
              "output_dir": str(dest) if dest else None, "seconds": round(time.time() - t0, 1)}
    from .report import benchmark_md
    if dest is None:
        write_json("benchmark", result)
        figure(res)
        benchmark_md()
    else:                                  # isolated run: nothing under reports/ and no README update
        import json

        from ..v2.common import _default
        (dest / "benchmark.json").write_text(json.dumps(result, indent=2, default=_default))
        if res:
            figure(res, dest / "v3_benchmark.png")
        benchmark_md(result, dest)
        print(f"isolated run: outputs are in {dest}; reports/v3/benchmark.* and the README were not touched", flush=True)
    return result


if __name__ == "__main__":
    a = sys.argv[1:]
    run([x for x in a if x in SPLITS or x in OPTIONAL_SPLITS] or None)
