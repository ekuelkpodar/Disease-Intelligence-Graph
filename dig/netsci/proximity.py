"""Network proximity of drugs to diseases, and repurposing hypotheses.

Guney E, Menche J, Vidal M, Barabasi AL. Network-based in silico drug efficacy screening.
Nat Commun 7:10331 (2016).

  closest distance  d_c(T, S) = mean over targets t of the distance from t to the nearest disease gene
  z = (d_c - mean(d_rand)) / sd(d_rand), d_rand from 1,000 pairs of degree-matched random target
      sets and random disease-gene sets (both binned by degree, as in the paper)

Drugs: approved for >= 1 disease (TREATED_BY, curated) with >= 1 target (DRUG_TARGETS) in the
interactome LCC. Diseases: 20-500 genes and >= 3 such approved drugs, counting indications for
descendant diseases. Known indication = approved for the disease or a descendant.

Evaluation: AUROC / AUPRC of -z (and of -d_c) for separating known indications from all other
pairs. Hypotheses: the most proximal pairs (z <= -2) with no approved indication anywhere in the
disease's lineage go to predictions/ with the label "hypothesis, not a recommendation".
"""
from __future__ import annotations

import json
import time
from collections import defaultdict

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score, roc_auc_score

from ..config import FIGURES, PREDICTIONS
from . import common as c
from .plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig

N_PERM = 1000
MIN_APPROVED = 3
HYPOTHESIS_Z = -2.0
LABEL = "hypothesis, not a recommendation"


def run(n_perm: int = N_PERM, null: str = "degree") -> dict:
    """null="degree+literature" (v3) writes *_lit outputs and leaves the v1 files and predictions untouched."""
    sfx = "" if null == "degree" else "_lit"
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 4)
    I = c.interactome()
    G = c.disease_genes()
    e = c.edges()
    anc = c.ancestors()

    tgt: dict[str, set[int]] = defaultdict(set)
    for d, g in e.filter(pl.col("predicate") == "DRUG_TARGETS").select("subject", "object").iter_rows():
        if g in I.index:
            tgt[d].add(I.index[g])
    approved: dict[str, set[str]] = defaultdict(set)  # disease -> drugs (incl. descendants' indications)
    direct_appr = e.filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated"))
    for dis, drug in direct_appr.select("subject", "object").iter_rows():
        approved[dis].add(drug)
        for a in anc.get(dis, ()):
            approved[a].add(drug)
    drugs = sorted(d for d in tgt if any(d in s for s in approved.values()))
    drug_set = set(drugs)
    diseases = [d for d in c.analysis_diseases() if len(approved.get(d, set()) & drug_set) >= MIN_APPROVED]
    # lineage indications (ancestors' + descendants') for hypothesis filtering
    lineage_appr = {d: set(approved.get(d, set())) | set().union(*(approved.get(a, set()) for a in anc.get(d, ())))
                    for d in diseases}
    trials = defaultdict(set)
    for drug, dis in e.filter(pl.col("predicate") == "INVESTIGATED_FOR").select("subject", "object").iter_rows():
        trials[dis].add(drug)

    T = [np.array(sorted(tgt[d])) for d in drugs]
    RT = [c.random_sets(t, n_perm, rng, null=null) for t in T]
    rows = []
    for dis in diseases:
        S = np.array(sorted(G[dis]))
        ds_obs = c.bfs_to_sets([S])[0].astype(float)
        RS = c.random_sets(S, n_perm, rng, null=null)
        ds_rand = c.bfs_to_sets(list(RS)).astype(float)  # n_perm x N
        known = approved.get(dis, set())
        for drug, t, rt in zip(drugs, T, RT):
            d_obs = ds_obs[t].mean()
            d_rand = np.take_along_axis(ds_rand, rt, axis=1).mean(axis=1)
            sd = d_rand.std(ddof=1)
            z = (d_obs - d_rand.mean()) / sd if sd > 0 else 0.0
            rows.append((dis, drug, len(t), float(d_obs), float(z), drug in known,
                         drug in lineage_appr[dis], drug in trials.get(dis, ())))
    df = pl.DataFrame(rows, schema=["disease", "drug", "n_targets", "d_c", "z", "approved",
                                    "approved_in_lineage", "in_trials"], orient="row")
    df.write_parquet(c.NETSCI / f"drug_proximity{sfx}.parquet")

    y = df["approved"].to_numpy()
    zs, dc = df["z"].to_numpy(), df["d_c"].to_numpy()
    per = []
    for (dis,), sub in df.group_by("disease"):
        yy = sub["approved"].to_numpy()
        if 0 < yy.sum() < len(yy):
            per.append(roc_auc_score(yy, -sub["z"].to_numpy()))
    # proximal (z <= -2) fraction among known vs other pairs
    prox_known = float((zs[y] <= HYPOTHESIS_Z).mean())
    prox_other = float((zs[~y] <= HYPOTHESIS_Z).mean())

    name = c.name_of()
    hyp = (df.filter((pl.col("z") <= HYPOTHESIS_Z) & ~pl.col("approved_in_lineage"))
           .sort("z").with_columns(pl.col("disease").replace_strict(name, default=None).alias("disease_name"),
                                   pl.col("drug").replace_strict(name, default=None).alias("drug_name"),
                                   pl.lit(LABEL).alias("label"),
                                   pl.lit("Guney 2016 network proximity (closest, z vs degree-matched null)")
                                   .alias("method")))
    PREDICTIONS.mkdir(exist_ok=True)
    hyp.write_parquet(PREDICTIONS / f"drug_repurposing_hypotheses{sfx}.parquet")
    stats = {
        "method": "Guney 2016 closest-distance proximity", "n_permutations": n_perm, "seed": c.SEED + 4,
        "drugs": len(drugs), "diseases": len(diseases), "pairs": df.height, "known_indication_pairs": int(y.sum()),
        "auroc_neg_z": float(roc_auc_score(y, -zs)), "auprc_neg_z": float(average_precision_score(y, -zs)),
        "auroc_neg_dc": float(roc_auc_score(y, -dc)), "auprc_neg_dc": float(average_precision_score(y, -dc)),
        "auprc_baseline_prevalence": float(y.mean()),
        "median_per_disease_auroc": float(np.median(per)), "diseases_with_per_disease_auroc": len(per),
        "fraction_proximal_known": prox_known, "fraction_proximal_other": prox_other,
        "hypotheses_z_le_-2": hyp.height, "hypotheses_already_in_trials": int(hyp["in_trials"].sum()),
        "top_hypotheses": hyp.head(20).select("disease_name", "drug_name", "z", "d_c", "n_targets", "in_trials")
        .to_dicts(),
        "label": LABEL, "seconds": round(time.time() - t0, 1),
    }
    stats["null"] = null
    c.write_json(f"drug_proximity{sfx}", stats)
    if not sfx:
        figure(df, stats)
        summary(stats)
    return stats


def figure(df: pl.DataFrame, s: dict) -> None:
    from sklearn.metrics import roc_curve
    y, z = df["approved"].to_numpy(), df["z"].to_numpy()
    fpr, tpr, _ = roc_curve(y, -z)
    fig, (ax1, ax2) = new_fig(1, 2, (10.5, 4))
    ax1.plot(fpr, tpr, color=BLUE, label=f"network proximity z  (AUROC {s['auroc_neg_z']:.2f})")
    ax1.plot([0, 1], [0, 1], color=GRAY, ls="--", lw=1, label="random")
    ax1.set_xlabel("false positive rate")
    ax1.set_ylabel("true positive rate")
    ax1.set_title("Proximity recovers approved indications", loc="left", fontsize=10, color=TEXT)
    ax1.legend(frameon=False, fontsize=8, loc="lower right")
    bins = np.linspace(-6, 4, 41)
    ax2.hist(z[~y], bins=bins, density=True, histtype="step", linewidth=2, color=GRAY,
             label="other drug-disease pairs")
    ax2.hist(z[y], bins=bins, density=True, histtype="step", linewidth=2, color=BLUE, label="approved indications")
    ax2.axvline(HYPOTHESIS_Z, color=TEXT2, lw=1, ls="--")
    ax2.set_xlabel("proximity z-score (lower = closer than chance)")
    ax2.set_ylabel("density")
    ax2.set_title("Approved drugs sit closer to their disease module", loc="left", fontsize=10, color=TEXT)
    ax2.legend(frameon=False, fontsize=8)
    finish(fig, FIGURES / "drug_proximity.png",
           f"{s['pairs']:,} pairs ({s['drugs']:,} drugs x {s['diseases']:,} diseases). "
           "Source: reports/netsci/drug_proximity.parquet")


def summary(s: dict) -> None:
    hyp = pl.read_parquet(PREDICTIONS / "drug_repurposing_hypotheses.parquet")
    per_drug = hyp.sort("z").unique("drug", keep="first").sort("z").head(15)
    top = "\n".join(f"| {r['drug_name']} | {r['disease_name']} | {r['z']:.2f} | {r['n_targets']} | "
                    f"{'yes' if r['in_trials'] else 'no'} |" for r in per_drug.to_dicts())
    few = hyp.filter(pl.col("n_targets") <= 5).sort("z").unique("drug", keep="first").sort("z").head(15)
    top_few = "\n".join(f"| {r['drug_name']} | {r['disease_name']} | {r['z']:.2f} | {r['n_targets']} | "
                         f"{'yes' if r['in_trials'] else 'no'} |" for r in few.to_dicts())
    share_multi = hyp.filter(pl.col("n_targets") >= 10).height / hyp.height if hyp.height else 0
    (c.NETSCI / "drug_proximity.md").write_text(f"""# Drug-disease network proximity

**Finding.** Drugs sit closer to the interactome modules of diseases they are approved for:
proximity z ranks known indications with AUROC {s['auroc_neg_z']:.2f} (AUPRC {s['auprc_neg_z']:.3f} vs a
{s['auprc_baseline_prevalence']:.3f} baseline) over {s['pairs']:,} drug-disease pairs. {100 * s['fraction_proximal_known']:.0f}%
of approved pairs are proximal (z <= {HYPOTHESIS_Z:g}) vs {100 * s['fraction_proximal_other']:.0f}% of other pairs.
Raw closest distance gives AUROC {s['auroc_neg_dc']:.2f}; median per-disease AUROC
{s['median_per_disease_auroc']:.2f} over {s['diseases_with_per_disease_auroc']} diseases.

## Proximal, unapproved pairs (**{LABEL}**)
{s['hypotheses_z_le_-2']:,} pairs have z <= {HYPOTHESIS_Z:g} and no approved indication anywhere in the
disease's MONDO lineage; {s['hypotheses_already_in_trials']:,} of them are already in clinical trials.
Full table: `predictions/drug_repurposing_hypotheses.parquet`.

Most proximal disease for each of the 15 most proximal drugs (one row per drug):

| Drug | Disease | z | targets | in trials |
|---|---|---|---|---|
{top}

{100 * share_multi:.0f}% of hypotheses involve drugs with >= 10 targets; for many of these (e.g. GABA-A or
calcium-channel subunit families) the targets are themselves a tight interactome cluster, which
drives z down. Treat very low z for such drugs with extra scepticism.

The same view restricted to drugs with <= 5 targets (easier to interpret):

| Drug | Disease | z | targets | in trials |
|---|---|---|---|---|
{top_few}

**Method.** Guney et al., *Nat Commun* 2016. {s['drugs']:,} approved drugs with interactome targets;
{s['diseases']:,} diseases with 20-500 genes and >= {MIN_APPROVED} such drugs. Null: {s['n_permutations']:,}
degree-matched random target and disease-gene sets.

**Caveats.** These are network hypotheses, not evidence of efficacy or safety, and not medical
advice. Proximity cannot tell an activating drug from an inhibiting one, so a proximal drug can
just as well worsen a disease. Drugs with many targets, and diseases with many genes, have more
chances to be close. Approved indications are biased toward diseases whose biology is
well studied, which also makes their interactome neighbourhoods denser.
""")


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: v for k, v in out.items() if k != "top_hypotheses"}, indent=2))
