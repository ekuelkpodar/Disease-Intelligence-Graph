"""Full drug target sets (mechanism + measured off-targets) and the proximity re-run (2B).

v1 proximity (dig/netsci/proximity.py) used mechanism-of-action targets only (median 1 per drug), so a drug's
off-target binding never counted. Here each drug's target set is extended with measured human bioactivities:
  * DrugCentral drug-target interactions (2021-09-01; CC BY-SA 4.0), act_value (-log10 M) >= ACT_MIN
  * ChEMBL 37 activities (IC50/Ki/Kd/EC50; CC BY-SA 3.0), median pchembl per drug-target >= ACT_MIN
Activity edges are kept as their own predicate (DRUG_BINDS, evidence_type curated = measured in an assay) and are
never merged into the mechanism edges (DRUG_TARGETS).

Proximity is recomputed for the same drugs and diseases as v1, in one pass, with both target sets, so the AUROC
and hypothesis counts are directly comparable. Method as in v1 (Guney 2016, closest distance, 1,000 degree-matched
random target and disease-gene sets).
"""
from __future__ import annotations

import gzip
import time
from collections import defaultdict

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score, roc_auc_score

from ..config import FIGURES, PREDICTIONS, PROCESSED, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig
from ..netsci.proximity import HYPOTHESIS_Z, LABEL, MIN_APPROVED
from . import common as c
from .chembl_activity import gene_activities

ACT_MIN = 6.0  # 1 uM
N_PERM = 1000


def drugcentral(drug_names: dict[str, str]) -> pl.DataFrame:
    sym2id = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).select("name", "id").iter_rows())
    by_name = {v.lower(): k for k, v in drug_names.items() if v}
    rows = []
    with gzip.open(RAW / "drugcentral_dti" / "drug.target.interaction.tsv.gz", "rt") as fh:
        head = [h.strip('"') for h in fh.readline().rstrip("\n").split("\t")]
        ix = {h: i for i, h in enumerate(head)}
        for line in fh:
            f = [x.strip('"') for x in line.rstrip("\n").split("\t")]
            if f[ix["ORGANISM"]] != "Homo sapiens" or not f[ix["ACT_VALUE"]]:
                continue
            drug = by_name.get(f[ix["DRUG_NAME"]].lower())
            if not drug:
                continue
            v = float(f[ix["ACT_VALUE"]])
            for sym in f[ix["GENE"]].split("|"):
                if sym in sym2id:
                    rows.append((drug, sym2id[sym], sym, v, f[ix["ACT_TYPE"]]))
    df = pl.DataFrame(rows, schema=["drug", "gene", "symbol", "act", "type"], orient="row")
    return df.group_by("drug", "gene", "symbol").agg(pl.col("act").median(), pl.len().alias("n"))


def full_targets(drugs: list[str]) -> pl.DataFrame:
    e = nc.edges()
    moa = (e.filter(pl.col("predicate") == "DRUG_TARGETS").select(pl.col("subject").alias("drug"), pl.col("object").alias("gene"))
           .unique().with_columns(pl.lit("mechanism").alias("source"),
                                                                       pl.lit(None, pl.Float64).alias("act")))
    names = dict(pl.read_parquet(PROCESSED / "nodes_drug.parquet", columns=["id", "name"]).iter_rows())
    # always query the same superset (every drug with a mechanism target) so the cached API pages are reused,
    # and so drug pages can show measured targets for drugs outside the proximity analysis
    universe = sorted(set(e.filter(pl.col("predicate") == "DRUG_TARGETS")["subject"]))
    dc = drugcentral({d: names.get(d) for d in universe}).filter(pl.col("act") >= ACT_MIN)
    ch = gene_activities(universe, ACT_MIN).rename({"molecule": "drug", "pchembl": "act"})
    out = pl.concat([moa.select("drug", "gene", "source", "act"),
                     dc.select("drug", "gene", pl.lit("DrugCentral 2021-09-01").alias("source"), "act"),
                     ch.select("drug", "gene", pl.lit("ChEMBL 37 activity").alias("source"), "act")])
    return out


def run(n_perm: int = N_PERM) -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 4)
    I = nc.interactome()
    G = nc.disease_genes()
    e = nc.edges()
    anc = nc.ancestors()
    tgt_moa: dict[str, set[int]] = defaultdict(set)
    for d, g in e.filter(pl.col("predicate") == "DRUG_TARGETS").select("subject", "object").iter_rows():
        if g in I.index:
            tgt_moa[d].add(I.index[g])
    approved: dict[str, set[str]] = defaultdict(set)
    for dis, drug in e.filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated")) \
            .select("subject", "object").iter_rows():
        approved[dis].add(drug)
        for a in anc.get(dis, ()):
            approved[a].add(drug)
    drugs = sorted(d for d in tgt_moa if any(d in s for s in approved.values()))
    ft = full_targets(drugs)
    ft.write_parquet(c.V2 / "drug_targets_full.parquet")
    tgt_full: dict[str, set[int]] = {d: set(tgt_moa[d]) for d in drugs}
    for d, g in ft.filter(pl.col("source") != "mechanism").select("drug", "gene").iter_rows():
        if g in I.index and d in tgt_full:
            tgt_full[d].add(I.index[g])
    drug_set = set(drugs)
    diseases = [d for d in nc.analysis_diseases() if len(approved.get(d, set()) & drug_set) >= MIN_APPROVED]
    lineage = {d: set(approved.get(d, set())) | set().union(*(approved.get(a, set()) for a in anc.get(d, ()))) for d in diseases}
    trials = defaultdict(set)
    for drug, dis in e.filter(pl.col("predicate") == "INVESTIGATED_FOR").select("subject", "object").iter_rows():
        trials[dis].add(drug)

    TM = [np.array(sorted(tgt_moa[d])) for d in drugs]
    TF = [np.array(sorted(tgt_full[d])) for d in drugs]
    RM = [nc.random_sets(t, n_perm, rng) for t in TM]
    RF = [nc.random_sets(t, n_perm, rng) for t in TF]
    rows = []
    for k, dis in enumerate(diseases):
        S = np.array(sorted(G[dis]))
        ds_obs = nc.bfs_to_sets([S])[0].astype(np.float32)
        ds_rand = nc.bfs_to_sets(list(nc.random_sets(S, n_perm, rng))).astype(np.float32)
        known = approved.get(dis, set())
        for drug, tm, tf, rm, rf in zip(drugs, TM, TF, RM, RF):
            out = []
            for t, rt in ((tm, rm), (tf, rf)):
                d_obs = float(ds_obs[t].mean())
                d_rand = np.take_along_axis(ds_rand, rt, axis=1).mean(axis=1)
                sd = d_rand.std(ddof=1)
                out += [d_obs, float((d_obs - d_rand.mean()) / sd) if sd > 0 else 0.0]
            rows.append((dis, drug, len(tm), len(tf), *out, drug in known, drug in lineage[dis], drug in trials.get(dis, ())))
        if k % 50 == 0:
            print(f"  {k}/{len(diseases)} diseases, {time.time() - t0:.0f}s", flush=True)
    df = pl.DataFrame(rows, schema=["disease", "drug", "n_targets_moa", "n_targets_full", "d_c_moa", "z_moa", "d_c_full",
                                    "z_full", "approved", "approved_in_lineage", "in_trials"], orient="row")
    df.write_parquet(c.V2 / "drug_proximity_full.parquet")

    y = df["approved"].to_numpy()
    zm, zf = df["z_moa"].to_numpy(), df["z_full"].to_numpy()
    gained = df.filter(pl.col("n_targets_full") > pl.col("n_targets_moa"))
    yg = gained["approved"].to_numpy()
    name = nc.name_of()
    hyp = (df.filter((pl.col("z_full") <= HYPOTHESIS_Z) & ~pl.col("approved_in_lineage")).sort("z_full")
           .with_columns(pl.col("disease").replace_strict(name, default=None).alias("disease_name"),
                         pl.col("drug").replace_strict(name, default=None).alias("drug_name"), pl.lit(LABEL).alias("label"),
                         pl.lit("Guney 2016 proximity, mechanism + measured off-targets (pChEMBL >= 6)").alias("method"),
                         pl.lit("predicted").alias("evidence_type")))
    hyp.write_parquet(PREDICTIONS / "drug_repurposing_hypotheses_fulltargets.parquet")
    hm = df.filter((pl.col("z_moa") <= HYPOTHESIS_Z) & ~pl.col("approved_in_lineage"))
    both = hm.join(hyp.select("disease", "drug"), on=["disease", "drug"]).height
    per_drug = ft.filter(pl.col("drug").is_in(drugs)).group_by("drug").agg(
        (pl.col("source") == "mechanism").sum().alias("moa"), pl.col("gene").n_unique().alias("full"))
    src_counts = ft.group_by("source").agg(pl.len().alias("edges"), pl.col("drug").n_unique().alias("drugs")).to_dicts()
    stats = {
        "method": "Guney 2016 closest-distance proximity, mechanism vs mechanism + measured off-targets",
        "activity_threshold_neg_log10_M": ACT_MIN, "n_permutations": n_perm, "seed": c.SEED + 4,
        "drugs": len(drugs), "diseases": len(diseases), "pairs": df.height, "known_indication_pairs": int(y.sum()),
        "target_edges_by_source": src_counts,
        "median_targets_moa": float(np.median([len(t) for t in TM])), "median_targets_full": float(np.median([len(t) for t in TF])),
        "drugs_with_off_targets": int(sum(len(f) > len(m) for f, m in zip(TF, TM))),
        "auroc_moa": float(roc_auc_score(y, -zm)), "auroc_full": float(roc_auc_score(y, -zf)),
        "auprc_moa": float(average_precision_score(y, -zm)), "auprc_full": float(average_precision_score(y, -zf)),
        "auprc_baseline": float(y.mean()),
        "auroc_moa_drugs_with_off_targets": float(roc_auc_score(yg, -gained["z_moa"].to_numpy())),
        "auroc_full_drugs_with_off_targets": float(roc_auc_score(yg, -gained["z_full"].to_numpy())),
        "hypotheses_moa": hm.height, "hypotheses_full": hyp.height, "hypotheses_in_both": both,
        "hypotheses_full_in_trials": int(hyp["in_trials"].sum()),
        "moa_hypotheses_lost_with_off_targets": hm.height - both,
        "largest_target_gain": per_drug.with_columns((pl.col("full") - pl.col("moa")).alias("gain")).sort("gain", descending=True)
        .head(10).with_columns(pl.col("drug").replace_strict(name, default=None).alias("name")).to_dicts(),
        "label": LABEL, "seconds": round(time.time() - t0, 1),
    }
    c.write_json("targets", stats)
    figure(df, stats)
    report(stats)
    return stats


def figure(df: pl.DataFrame, s: dict) -> None:
    from sklearn.metrics import roc_curve
    y = df["approved"].to_numpy()
    fig, (a1, a2) = new_fig(1, 2, (10.5, 4))
    for col, colr, lab in (("z_moa", GRAY, f"mechanism targets (AUROC {s['auroc_moa']:.2f})"),
                           ("z_full", BLUE, f"+ measured off-targets (AUROC {s['auroc_full']:.2f})")):
        fpr, tpr, _ = roc_curve(y, -df[col].to_numpy())
        a1.plot(fpr, tpr, color=colr, label=lab)
    a1.plot([0, 1], [0, 1], color=TEXT2, ls="--", lw=1)
    a1.set_xlabel("false positive rate")
    a1.set_ylabel("true positive rate")
    a1.set_title("Recovering approved indications", loc="left", fontsize=10, color=TEXT)
    a1.legend(frameon=False, fontsize=8, loc="lower right")
    m = df.group_by("drug").agg(pl.col("n_targets_moa").first(), pl.col("n_targets_full").first())
    a2.scatter(m["n_targets_moa"].to_numpy() + np.random.default_rng(0).uniform(-0.2, 0.2, m.height),
               m["n_targets_full"].to_numpy(), s=6, alpha=0.4, color=BLUE, edgecolors="none")
    a2.set_xscale("symlog")
    a2.set_yscale("symlog")
    a2.set_xlabel("mechanism targets per drug")
    a2.set_ylabel("mechanism + off-targets")
    a2.set_title("Off-targets multiply the target sets", loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "drug_proximity_full.png",
           f"{s['pairs']:,} pairs ({s['drugs']:,} drugs x {s['diseases']:,} diseases). Source: reports/v2/targets.json")


def report(s: dict) -> None:
    src = "\n".join(f"| {r['source']} | {r['edges']:,} | {r['drugs']:,} |" for r in s["target_edges_by_source"])
    c.write_md("targets", f"""
# Off-targets and the proximity re-run

**Finding.** Adding measured off-targets (activity >= {s['activity_threshold_neg_log10_M']:g}, i.e. <= 1 uM) raises the
median target count per drug from {s['median_targets_moa']:g} to {s['median_targets_full']:g}
({s['drugs_with_off_targets']:,} of {s['drugs']:,} drugs gain targets). Proximity then ranks approved indications with
AUROC {s['auroc_full']:.3f} vs {s['auroc_moa']:.3f} with mechanism targets only (AUPRC {s['auprc_full']:.4f} vs
{s['auprc_moa']:.4f}; baseline {s['auprc_baseline']:.4f}). On drugs that gained targets:
{s['auroc_full_drugs_with_off_targets']:.3f} vs {s['auroc_moa_drugs_with_off_targets']:.3f}.

**Hypotheses** (z <= {HYPOTHESIS_Z:g}, no approval in the disease's lineage; **{s['label']}**):
{s['hypotheses_moa']:,} with mechanism targets, {s['hypotheses_full']:,} with full targets, {s['hypotheses_in_both']:,} in
both. {s['moa_hypotheses_lost_with_off_targets']:,} mechanism-only hypotheses are no longer proximal once off-targets
count. Full table: `predictions/drug_repurposing_hypotheses_fulltargets.parquet`.

| Target source | drug-gene edges | drugs |
|---|---|---|
{src}

**Method.** Same drugs ({s['drugs']:,}), diseases ({s['diseases']:,}) and null model as v1; both target sets scored in one
pass with {s['n_permutations']:,} permutations each.

**Caveats.** Activity data is biased to targets people screened, mostly kinases and GPCRs. A pChEMBL of 6 in an assay does
not mean the drug reaches that concentration in patients. Off-target binding can be the cause of side effects rather
than benefit; proximity cannot tell which.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str)[:3000])
