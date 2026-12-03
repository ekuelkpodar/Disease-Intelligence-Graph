"""v3 Phase 5e: uncertainty, counter-evidence and robustness for every drug-repurposing hypothesis.

Input: the 7,315 hypotheses the app already shows (predictions/drug_repurposing_hypotheses_v3_signed.parquet).
For each (disease, drug):
  calibrated score   the zero-shot stacker (Phase 5d artifacts: weights refit on all zero-shot diseases, isotonic map
                     fitted on cross-fitted scores) applied to every component scored on a PRODUCTION split (current
                     graph, all current indications as training labels); conformal flags: in the 80% / 90% set
  supporting paths   top paths of the production path model (NBFNet re-implementation trained on the full graph)
  evidence against   contraindication (MeDIC, text-mined) for the disease or its MONDO lineage; harmful direction
                     (Phase 2 signed label); target safety liabilities (OT target_safety_event on the drug's targets);
                     failed trials (ClinicalTrials.gov: phase >= 2 stopped for efficacy or safety in the lineage)
  robustness         networks supporting (Phase 1), components ranking the drug in the disease's top 10%
Output: predictions/drug_repurposing_hypotheses_v3_ensemble.parquet (new file; nothing existing is renamed). Trial
counter-evidence stays in data/processed/v3_hypothesis_trials.parquet (ClinicalTrials.gov: local only); the
predictions/ file carries no trial-derived column, so nothing from ClinicalTrials.gov can reach the web bundle.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict

import numpy as np
import polars as pl

from ..config import FIGURES, PROCESSED, RAW, ROOT
from ..eval.baselines import popularity_vector
from ..eval.common import write_json
from ..eval.splits import LATE_PHASE, Split, drug_targets, indication_pairs
from ..netsci import common as nc
from . import ensemble as E

SRC = ROOT / "predictions" / "drug_repurposing_hypotheses_v3_signed.parquet"
OUT = ROOT / "predictions" / "drug_repurposing_hypotheses_v3_ensemble.parquet"
TRIALS_LOCAL = PROCESSED / "v3_hypothesis_trials.parquet"
TOP_SHARE = 0.10
PATHS_PER_DISEASE = 5


def production_split(diseases: list[str]) -> Split:
    """Current graph, every current indication (any phase) as a training label; nothing held out."""
    T = drug_targets()
    drugs = sorted(T)
    col = {x: j for j, x in enumerate(drugs)}
    G = nc.disease_genes(propagate=True)
    ind = indication_pairs("26.09")
    train: dict[str, set[int]] = defaultdict(set)
    for d, x, _ in ind.iter_rows():
        if x in col:
            train[d].add(col[x])
    ds = [d for d in diseases if G.get(d)]
    return Split(name="production", task="drug", candidates=drugs, diseases=ds,
                 seeds={d: np.array(sorted(G[d])) for d in ds}, test={d: set() for d in ds},
                 exclude={d: set() for d in ds}, folds={d: "all" for d in ds}, fold_train={"all": dict(train)},
                 targets=[T[x] for x in drugs], genes_all={d: set(v) for d, v in G.items()},
                 meta={"late_phase": LATE_PHASE})


def score_production(sp: Split) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray, dict]:
    from ..eval.registry import REGISTRY, cached_score
    a = json.loads(E._artifact("zero_shot_disease").read_text())
    R = {n: E.rank_rows(np.nan_to_num(cached_score(REGISTRY[n], sp), nan=0.0)) for n in a["components"]}
    pop = popularity_vector(sp, "all")[None, :].repeat(len(sp.diseases), 0)
    et = np.maximum(cached_score(REGISTRY["earlier_trial"], sp), 0)
    C = np.stack([np.log1p(pop), np.log1p(et)], -1)
    C = (C - C.mean((0, 1))) / np.maximum(C.std((0, 1)), 1e-9)
    z, p, thr = E.apply_artifact("zero_shot_disease", [R[n] for n in a["components"]], C)
    return R, z, p, thr


def counter_evidence(h: pl.DataFrame) -> pl.DataFrame:
    e = nc.edges()
    ci = defaultdict(set)
    for drug, dis in e.filter(pl.col("predicate") == "CONTRAINDICATED_FOR").select("subject", "object").iter_rows():
        ci[drug].add(dis)
    tg = defaultdict(set)
    for drug, g in e.filter(pl.col("predicate") == "DRUG_TARGETS").select("subject", "object").iter_rows():
        tg[drug].add(g)
    se = pl.read_parquet(RAW / "open_targets" / "target_safety_event" / "*.parquet", columns=["targetId", "event"])
    ev = defaultdict(set)
    for g, x in se.drop_nulls().iter_rows():
        ev[g].add(x)
    rows = []
    for dis, drug in h.select("disease", "drug").iter_rows():
        contra = sorted(x for x in ci.get(drug, ()) if nc.related(x, dis))
        events = sorted({x for g in tg.get(drug, ()) for x in ev.get(g, ())})
        rows.append((dis, drug, len(contra) > 0, contra[:3], len(events), events[:3]))
    return pl.DataFrame(rows, schema=["disease", "drug", "contraindicated_in_lineage", "contraindications",
                                      "target_safety_events", "target_safety_examples"], orient="row")


def trial_evidence(h: pl.DataFrame) -> pl.DataFrame:
    """Local only: trials of the drug in the disease lineage stopped for efficacy or safety at phase >= 2."""
    p = pl.read_parquet(PROCESSED / "v3_trial_pairs.parquet").filter(
        pl.col("status").is_in(["TERMINATED", "SUSPENDED", "WITHDRAWN"]) & pl.col("stop_category").is_in(["efficacy", "safety"])
        & (pl.col("phase") >= 2))
    by = defaultdict(list)
    for nct, d, x, _, _, cat, _ in p.iter_rows():
        by[x].append((d, nct, cat))
    rows = []
    for dis, drug in h.select("disease", "drug").iter_rows():
        hit = [(n, c) for d, n, c in by.get(drug, ()) if nc.related(d, dis)]
        rows.append((dis, drug, sum(c == "efficacy" for _, c in hit), sum(c == "safety" for _, c in hit), sorted({n for n, _ in hit})[:5]))
    return pl.DataFrame(rows, schema=["disease", "drug", "trials_failed_efficacy", "trials_stopped_safety", "trial_ids"], orient="row")


def paths(sp: Split, h: pl.DataFrame, p: dict[tuple[str, str], float]) -> dict[tuple[str, str], list[dict]]:
    """Top paths for each disease's PATHS_PER_DISEASE highest-probability hypotheses (production path model)."""
    from ..eval.registry import REGISTRY
    from . import pathnet as PN
    runs = REGISTRY["pathnet"].models.get(sp.name)
    if not runs:
        return {}
    _, kg, m = runs[0]
    out = {}
    best = (h.with_columns(pl.struct("disease", "drug").map_elements(lambda r: p.get((r["disease"], r["drug"]), 0.0),
                                                                     return_dtype=pl.Float64).alias("_p"))
              .sort("_p", descending=True).group_by("disease", maintain_order=True).head(PATHS_PER_DISEASE))
    for dis, drug in best.select("disease", "drug").iter_rows():
        if dis in kg.index and drug in kg.index:
            out[(dis, drug)] = PN.top_paths(m, kg, kg.index[dis], kg.index[drug], k=3)
    return out


def run() -> dict:
    t0 = time.time()
    h = pl.read_parquet(SRC)
    sp = production_split(sorted(h["disease"].unique()))
    R, _, prob, thr = score_production(sp)
    di = {d: i for i, d in enumerate(sp.diseases)}
    cj = {c: j for j, c in enumerate(sp.candidates)}
    names = list(R)
    rec = []
    for dis, drug in h.select("disease", "drug").iter_rows():
        i, j = di.get(dis), cj.get(drug)
        if i is None or j is None:
            rec.append((dis, drug, None, None, None, None, None))
            continue
        agree = [n for n in names if R[n][i, j] >= 1 - TOP_SHARE]
        rank = int((prob[i] > prob[i, j]).sum()) + 1
        rec.append((dis, drug, float(prob[i, j]), rank, bool(prob[i, j] >= thr["0.2"]), bool(prob[i, j] >= thr["0.1"]), agree))
    sc = pl.DataFrame(rec, schema=["disease", "drug", "ensemble_probability", "ensemble_rank", "in_conformal_80",
                                   "in_conformal_90", "components_top10"], orient="row")
    sc = sc.with_columns(pl.col("components_top10").list.len().alias("n_components_top10"))
    pmap = {(a, b): v for a, b, v in sc.select("disease", "drug", "ensemble_probability").iter_rows() if v is not None}
    pth = paths(sp, h, pmap)
    ce = counter_evidence(h)
    tr = trial_evidence(h)
    tr.write_parquet(TRIALS_LOCAL)
    out = (h.join(sc, on=["disease", "drug"], how="left").join(ce, on=["disease", "drug"], how="left")
             .with_columns(pl.struct("disease", "drug").map_elements(lambda r: json.dumps(pth.get((r["disease"], r["drug"]), [])),
                                                                     return_dtype=pl.String).alias("paths_json"),
                           pl.lit(len(names)).alias("n_components")))
    out.write_parquet(OUT)
    j = out.join(tr, on=["disease", "drug"], how="left")
    harm = j["direction_label"] == "likely_harmful"
    any_against = harm | j["contraindicated_in_lineage"].fill_null(False) | (j["trials_failed_efficacy"] > 0) | (j["trials_stopped_safety"] > 0)
    stats = {"hypotheses": out.height, "diseases": out["disease"].n_unique(),
             "scored_by_ensemble": int(out["ensemble_probability"].is_not_null().sum()),
             "ensemble_probability_median": float(out["ensemble_probability"].median()),
             "in_conformal_80": int(out["in_conformal_80"].fill_null(False).sum()),
             "in_conformal_90": int(out["in_conformal_90"].fill_null(False).sum()),
             "components": names, "components_top10_hist": {int(k): int(v) for k, v in
                                                            out["n_components_top10"].drop_nulls().value_counts().iter_rows()},
             "networks_supporting_hist": {int(k): int(v) for k, v in out["n_networks_supporting"].drop_nulls().value_counts().iter_rows()},
             "with_paths": len(pth),
             "against": {"likely_harmful": int(harm.sum()),
                         "contraindicated_in_lineage": int(out["contraindicated_in_lineage"].fill_null(False).sum()),
                         "target_safety_events_any": int((out["target_safety_events"] > 0).sum()),
                         "trials_failed_efficacy": int((j["trials_failed_efficacy"] > 0).sum()),
                         "trials_stopped_safety": int((j["trials_stopped_safety"] > 0).sum()),
                         "any_of_harmful_contraindicated_trials": int(any_against.sum())},
             "probability_by_counter_evidence": {
                 "with": float(j.filter(any_against)["ensemble_probability"].median() or 0),
                 "without": float(j.filter(~any_against)["ensemble_probability"].median() or 0)},
             "conformal_thresholds": thr, "seconds": round(time.time() - t0, 1)}
    write_json("hypotheses", stats)
    figure(stats)
    from .index import hypotheses_md
    hypotheses_md(stats)
    return stats


def figure(s: dict) -> None:
    from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
    a = s["against"]
    ks = ["likely_harmful", "contraindicated_in_lineage", "trials_failed_efficacy", "trials_stopped_safety", "target_safety_events_any"]
    lab = ["harmful direction", "contraindicated (lineage)", "trial failed: efficacy", "trial stopped: safety", "target safety liability"]
    fig, (a1, a2) = new_fig(1, 2, (10.5, 3.4))
    a1.barh(lab[::-1], [a[k] for k in ks[::-1]], color=CATEGORICAL[3])
    for i, k in enumerate(ks[::-1]):
        a1.text(a[k], i, f" {a[k]:,}", va="center", fontsize=8, color=TEXT)
    a1.set_title(f"Counter-evidence across {s['hypotheses']:,} hypotheses", fontsize=10, loc="left")
    hist = s["components_top10_hist"]
    xs = sorted(hist)
    a2.bar(xs, [hist[x] for x in xs], color=CATEGORICAL[0])
    a2.set_xlabel(f"components (of {len(s['components'])}) ranking the drug in the disease's top 10%", color=TEXT)
    a2.set_title("Robustness: how many methods agree", fontsize=10, loc="left")
    finish(fig, FIGURES / "v3_hypotheses.png", "DIG v3 Phase 5e; trial counts from ClinicalTrials.gov (local only).")


if __name__ == "__main__":
    print(json.dumps(run(), indent=1, default=str))
