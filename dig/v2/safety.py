"""Safety lens (2B): what is known about a drug's harms, and does network proximity to adverse-event disease modules
anticipate label adverse events?

Per-drug safety record (kept by evidence type, never merged):
  curated      Open Targets drug warnings (withdrawals, boxed warnings; ChEMBL-curated)
  curated      Open Targets target safety events for the drug's targets and measured off-targets (e.g. hERG/KCNH2)
  text_mined   OnSIDES v3.1.1 adverse events extracted from drug labels (US/EU/UK/JP) by a language model
  statistical  FDA adverse event reports (FAERS) with significant disproportionality, via Open Targets
  predicted    proximity of the drug's targets to adverse-event disease modules (below)
Adverse-event proximity (Guney 2016, as for indications): z of the drug's full target set (mechanism + measured
off-targets) to the interactome module of each AE disease in PANEL. Tested claim: drugs whose label lists the AE sit
closer to that AE's disease module. Labels: OnSIDES (any label section) and, separately, FAERS.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict

import numpy as np
import polars as pl
from sklearn.metrics import roc_auc_score

from ..config import FIGURES, PROCESSED, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig
from . import common as c

N_PERM = 1000
PROXIMAL_Z = -2.0
ONS = RAW / "onsides" / "x" / "csv"
PANEL = {  # MONDO disease module -> MedDRA preferred terms that count as that adverse event
    "MONDO:0002442": ("QT prolongation", ["Electrocardiogram QT prolonged", "Long QT syndrome", "Torsade de pointes"]),
    "MONDO:0001751": ("Cholestasis", ["Cholestasis", "Hepatitis cholestatic", "Jaundice cholestatic"]),
    "MONDO:0002251": ("Hepatitis / liver injury", ["Hepatitis", "Drug-induced liver injury", "Hepatotoxicity", "Hepatic failure", "Hepatitis acute"]),
    "MONDO:0015925": ("Interstitial lung disease", ["Interstitial lung disease", "Pneumonitis", "Pulmonary fibrosis"]),
    "MONDO:0005244": ("Peripheral neuropathy", ["Neuropathy peripheral", "Peripheral sensory neuropathy", "Polyneuropathy"]),
    "MONDO:0005420": ("Hypothyroidism", ["Hypothyroidism"]),
    "MONDO:0004982": ("Pancreatitis", ["Pancreatitis", "Pancreatitis acute"]),
    "MONDO:0005252": ("Heart failure", ["Cardiac failure", "Cardiac failure congestive"]),
    "MONDO:0005027": ("Seizures", ["Seizure", "Convulsion", "Epilepsy"]),
    "MONDO:0005336": ("Myopathy", ["Myopathy", "Rhabdomyolysis"]),
    "MONDO:0001475": ("Neutropenia", ["Neutropenia", "Agranulocytosis", "Febrile neutropenia"]),
    "MONDO:0002049": ("Thrombocytopenia", ["Thrombocytopenia"]),
    "MONDO:0005149": ("Pulmonary hypertension", ["Pulmonary hypertension", "Pulmonary arterial hypertension"]),
    "MONDO:0005298": ("Osteoporosis", ["Osteoporosis"]),
}


def onsides(drug_names: dict[str, str]) -> pl.DataFrame:
    """drug -> MedDRA PT with the number of labels listing it (text-mined)."""
    pae = pl.scan_csv(ONS / "product_adverse_effect.csv").select("product_label_id", "effect_meddra_id", "label_section")
    p2r = pl.read_csv(ONS / "product_to_rxnorm.csv", infer_schema=False)
    i2p = pl.read_csv(ONS / "vocab_rxnorm_ingredient_to_product.csv", infer_schema=False)
    ing = pl.read_csv(ONS / "vocab_rxnorm_ingredient.csv", infer_schema=False)
    med = pl.read_csv(ONS / "vocab_meddra_adverse_effect.csv", infer_schema=False).with_columns(pl.col("meddra_id").cast(pl.Int64))
    by_name = {v.lower(): k for k, v in drug_names.items() if v}
    ing = ing.with_columns(pl.col("rxnorm_name").str.to_lowercase().replace_strict(by_name, default=None).alias("drug")).drop_nulls("drug")
    lab2drug = (p2r.join(i2p, left_on="rxnorm_product_id", right_on="product_id").join(ing, left_on="ingredient_id", right_on="rxnorm_id")
                .select(pl.col("label_id").cast(pl.Int64), "drug").unique())
    labels_per_drug = lab2drug.group_by("drug").agg(pl.col("label_id").n_unique().alias("labels"))
    out = (pae.join(lab2drug.lazy(), left_on="product_label_id", right_on="label_id")
           .group_by("drug", "effect_meddra_id").agg(pl.col("product_label_id").n_unique().alias("n_labels"),
                                                      (pl.col("label_section") == "BW").any().alias("boxed")).collect())
    return (out.join(med.select("meddra_id", "meddra_name", "meddra_term_type"), left_on="effect_meddra_id", right_on="meddra_id")
            .join(labels_per_drug, on="drug"))


def run(n_perm: int = N_PERM) -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 7)
    I = nc.interactome()
    G = nc.disease_genes()
    ft = pl.read_parquet(c.V2 / "drug_targets_full.parquet")
    prox = pl.read_parquet(c.V2 / "drug_proximity_full.parquet", columns=["drug"]).unique()
    drugs = sorted(prox["drug"])
    names = dict(pl.read_parquet(PROCESSED / "nodes_drug.parquet", columns=["id", "name"]).iter_rows())
    tfull: dict[str, set[int]] = defaultdict(set)
    tmoa: dict[str, set[int]] = defaultdict(set)
    for d, g, src in ft.select("drug", "gene", "source").iter_rows():
        if g in I.index:
            tfull[d].add(I.index[g])
            if src == "mechanism":
                tmoa[d].add(I.index[g])
    drugs = [d for d in drugs if tmoa.get(d)]
    ons = onsides({d: names.get(d) for d in set(ft["drug"])})
    ons.write_parquet(c.V2 / "onsides_drug_effects.parquet")
    faers = pl.read_parquet(RAW / "open_targets" / "openfda_significant_adverse_drug_reactions" / "*.parquet")
    panel = {m: v for m, v in PANEL.items() if len(G.get(m, ())) >= 10}
    # proximity of every drug to every AE module, both target sets
    TM = [np.array(sorted(tmoa[d])) for d in drugs]
    TF = [np.array(sorted(tfull[d])) for d in drugs]
    RM = [nc.random_sets(t, n_perm, rng) for t in TM]
    RF = [nc.random_sets(t, n_perm, rng) for t in TF]
    rows = []
    for m in panel:
        S = np.array(sorted(G[m]))
        obs = nc.bfs_to_sets([S])[0].astype(np.float32)
        rnd = nc.bfs_to_sets(list(nc.random_sets(S, n_perm, rng))).astype(np.float32)
        for d, tm, tf, rm, rf in zip(drugs, TM, TF, RM, RF):
            zs = []
            for t, rt in ((tm, rm), (tf, rf)):
                r = np.take_along_axis(rnd, rt, axis=1).mean(axis=1)
                sd = r.std(ddof=1)
                zs.append(float((obs[t].mean() - r.mean()) / sd) if sd > 0 else 0.0)
            rows.append((d, m, *zs))
    pz = pl.DataFrame(rows, schema=["drug", "ae_disease", "z_moa", "z_full"], orient="row").with_columns(
        pl.lit("predicted").alias("evidence_type"))
    pz.write_parquet(c.V2 / "ae_proximity.parquet")
    # labels and evaluation
    res = {}
    for m, (label, pts) in panel.items():
        pts_l = {p.lower() for p in pts}
        on_pos = set(ons.filter(pl.col("meddra_name").str.to_lowercase().is_in(pts_l))["drug"])
        fa_pos = set(faers.filter(pl.col("event").str.to_lowercase().is_in(pts_l))["chembl_id"])
        sub = pz.filter(pl.col("ae_disease") == m)
        dset = set(ons["drug"])  # only drugs that have any OnSIDES label can be negatives
        s_on = sub.filter(pl.col("drug").is_in(dset))
        y_on = s_on["drug"].is_in(on_pos).to_numpy()
        y_fa = sub["drug"].is_in(fa_pos).to_numpy()
        auc = lambda y, z: float(roc_auc_score(y, -z)) if 0 < y.sum() < len(y) else None
        res[m] = {"label": label, "meddra_terms": pts, "module_genes": len(G[m]),
                  "onsides_drugs": len(s_on), "onsides_positive": int(y_on.sum()),
                  "auroc_onsides_full": auc(y_on, s_on["z_full"].to_numpy()), "auroc_onsides_moa": auc(y_on, s_on["z_moa"].to_numpy()),
                  "faers_positive": int(y_fa.sum()), "auroc_faers_full": auc(y_fa, sub["z_full"].to_numpy()),
                  "auroc_faers_moa": auc(y_fa, sub["z_moa"].to_numpy()),
                  "proximal_drugs_full": int((sub["z_full"] <= PROXIMAL_Z).sum())}
    # per-drug safety records for the web
    tse = pl.read_parquet(RAW / "open_targets" / "target_safety_event" / "*.parquet").select("targetId", "event", "datasource").unique()
    sym = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).iter_rows())
    warn = pl.read_parquet(RAW / "open_targets" / "drug_warning" / "*.parquet").explode("chemblIds")
    rec: dict[str, dict] = {}
    gene_by_drug = ft.group_by("drug").agg(pl.col("gene").unique(), pl.col("source"))
    tse_by_gene = defaultdict(list)
    for g, ev, ds in tse.iter_rows():
        tse_by_gene[g].append((ev, ds))
    moa_genes = defaultdict(set)
    for d, g in ft.filter(pl.col("source") == "mechanism").select("drug", "gene").iter_rows():
        moa_genes[d].add(g)
    for d, genes, _ in gene_by_drug.iter_rows():
        liab = []
        for g in genes:
            for ev, ds in tse_by_gene.get(g, ()):
                liab.append({"gene": g, "symbol": sym.get(g, g), "event": ev, "source": ds, "offTarget": g not in moa_genes[d]})
        rec[d] = {"targetLiabilities": liab[:40], "targetLiabilitiesTotal": len(liab)}
    for d, cls, wtype, country, year in warn.select("chemblIds", "toxicityClass", "warningType", "country", "year").unique().sort(
            ["chemblIds", "year", "toxicityClass"], nulls_last=True).iter_rows():
        rec.setdefault(d, {}).setdefault("warnings", []).append({"type": wtype, "class": cls, "country": country, "year": year})
    for d, sub in ons.filter(pl.col("meddra_term_type") == "PT").group_by("drug"):
        top = sub.sort("n_labels", descending=True).head(25)
        rec.setdefault(d[0], {})["labelEffects"] = {"labels": int(top["labels"][0]), "total": sub.height,
                                                   "top": [[r["meddra_name"], r["n_labels"], r["boxed"]] for r in top.iter_rows(named=True)]}
    for d, sub in faers.group_by("chembl_id"):
        top = sub.sort("llr", descending=True).head(15)
        rec.setdefault(d[0], {})["faers"] = {"total": sub.height, "top": [[r["event"], r["count"], round(r["llr"], 1)] for r in top.iter_rows(named=True)]}
    for d, sub in pz.filter(pl.col("z_full") <= PROXIMAL_Z).group_by("drug"):
        rec.setdefault(d[0], {})["aeProximity"] = [[panel[m][0], m, round(z, 2)] for m, z in sub.select("ae_disease", "z_full").iter_rows()]
    (c.CACHE / "safety_by_drug.json").write_text(json.dumps(rec, default=str))
    aucs = [r["auroc_onsides_full"] for r in res.values() if r["auroc_onsides_full"] is not None]
    stats = {"method": "Guney 2016 proximity of drug targets to adverse-event disease modules", "n_permutations": n_perm,
             "seed": c.SEED + 7, "drugs": len(drugs), "panel": res,
             "median_auroc_onsides_full": float(np.median(aucs)) if aucs else None,
             "panel_above_0_6": sum(a > 0.6 for a in aucs), "panel_size": len(aucs),
             "onsides_drugs_mapped": int(ons["drug"].n_unique()), "onsides_drug_effect_pairs": ons.height,
             "faers_drugs": int(faers["chembl_id"].n_unique()), "faers_pairs": faers.height,
             "drugs_with_target_liability": sum(1 for v in rec.values() if v.get("targetLiabilitiesTotal")),
             "drugs_with_warning": sum(1 for v in rec.values() if v.get("warnings")),
             "seconds": round(time.time() - t0, 1)}
    c.write_json("safety", stats)
    figure(stats)
    report(stats)
    return stats


def figure(s: dict) -> None:
    rows = [r for r in s["panel"].values() if r["auroc_onsides_full"] is not None]
    rows.sort(key=lambda r: r["auroc_onsides_full"])
    fig, ax = new_fig(1, 1, (7, 0.34 * len(rows) + 1.3))
    y = np.arange(len(rows))
    ax.scatter([r["auroc_onsides_moa"] for r in rows], y, color=GRAY, s=18, label="mechanism targets", zorder=3)
    ax.scatter([r["auroc_onsides_full"] for r in rows], y, color=BLUE, s=18, label="+ measured off-targets", zorder=3)
    ax.axvline(0.5, color=TEXT2, lw=1, ls="--")
    ax.set_yticks(y, [f"{r['label']} ({r['onsides_positive']} drugs)" for r in rows], fontsize=7.5)
    ax.set_xlabel("AUROC: proximity to the AE disease module vs the AE on the drug label (OnSIDES)")
    ax.set_title("Does network proximity anticipate label adverse events?", loc="left", fontsize=10, color=TEXT)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    finish(fig, FIGURES / "safety_proximity.png", f"{s['drugs']:,} drugs. Source: reports/v2/safety.json")


def report(s: dict) -> None:
    f2 = lambda x: "n/a" if x is None else f"{x:.2f}"
    rows = "\n".join(f"| {r['label']} | {r['module_genes']} | {r['onsides_positive']} / {r['onsides_drugs']} | "
                     f"{f2(r['auroc_onsides_moa'])} | {f2(r['auroc_onsides_full'])} | {r['faers_positive']} | {f2(r['auroc_faers_full'])} |"
                     for r in s["panel"].values())
    c.write_md("safety", f"""
# Safety lens: adverse-event proximity and per-drug safety records

**Finding.** Proximity of a drug's targets to an adverse-event disease module is a weak predictor of that event on its
label: median AUROC {f2(s['median_auroc_onsides_full'])} across {s['panel_size']} adverse events, above 0.6 for
{s['panel_above_0_6']}. Treat the "close to an adverse-event module" flag as a prompt to check, not as a prediction.

| Adverse event | module genes | label-positive drugs | AUROC (mechanism) | AUROC (+ off-targets) | FAERS-positive drugs | AUROC FAERS |
|---|---|---|---|---|---|---|
{rows}

**Per-drug safety records** (shown on drug pages and repurposing cards, by evidence type): drug warnings for
{s['drugs_with_warning']:,} drugs; target safety liabilities for {s['drugs_with_target_liability']:,} drugs; label adverse
events (OnSIDES, text-mined) for {s['onsides_drugs_mapped']:,} drugs ({s['onsides_drug_effect_pairs']:,} drug-event pairs);
FAERS disproportionality signals for {s['faers_drugs']:,} drugs ({s['faers_pairs']:,} pairs).

**Method.** Guney closest distance, {s['n_permutations']:,} degree-matched random sets. Label positives: OnSIDES any
section; negatives: other drugs with an OnSIDES label. FAERS positives: Open Targets' significant reports (LLR above
the critical value).

**Caveats.** Label adverse events are extracted by a model and include very common, non-specific terms. FAERS reports
are voluntary and confounded by indication. Many adverse events (e.g. QT prolongation via hERG) depend on one target,
which proximity to a multi-gene disease module captures poorly. Nothing here is clinical advice.
""")


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str)[:3000])
