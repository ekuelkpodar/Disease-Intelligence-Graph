"""v3 Phase 4d: multi-omics integration with MOFA+ (mofapy2, LGPL-3.0) over disease x feature matrices per layer.

Samples are diseases (direct annotations, no MONDO propagation, so parents are not near-copies of children). Views:
  genes        curated causal + GWAS (L2G >= 0.5) disease genes            binary
  phenotypes   HPO annotations                                             binary
  cpgs         EWAS Catalog CpG associations                               binary
  proteins     cis-pQTL colocalisation (Phase 4a)                           binary
  metabolites  metabolite/lipid GWAS colocalisation, CLPP >= 0.5 (Phase 4b) binary
  tissues      mean GTEx v10 expression z of the disease genes              continuous
  cell_types   genetics-weighted Tabula Sapiens cell-type z (Phase 3b)       continuous
All views use a Gaussian likelihood (bernoulli diverged); views with < MIN_VIEW_SAMPLES diseases or constant
features are dropped.
Binary views keep features present in >= MIN_DISEASES diseases (top MAX_FEATURES by frequency).
Deviation from the plan's ">= 3 layers": tissues and cell types are computed from the disease genes, so they are fitted
as views but NOT counted; a disease needs >= 3 of the five independent layers.
Outputs: data/processed/v3_mofa.parquet (disease x factor), reports/v3/omics_integration.json/.md + figure.
"""
from __future__ import annotations

import json
import time

import numpy as np
import polars as pl

from ..config import FIGURES, PROCESSED
from ..eval.common import CACHE, SEED, write_json
from ..netsci import common as nc
from ..netsci.plotstyle import TEXT, finish, new_fig

K = 15
MIN_DISEASES, MAX_FEATURES, MIN_LAYERS, MIN_VIEW_SAMPLES = 5, 500, 3, 20
INDEPENDENT = ("genes", "phenotypes", "cpgs", "proteins", "metabolites")
OUT = PROCESSED / "v3_mofa.parquet"
MODEL = CACHE / "mofa_model.hdf5"


def _binary(pairs: pl.DataFrame) -> pl.DataFrame:
    """(disease, feature) -> pairs restricted to frequent features."""
    pairs = pairs.unique()
    f = pairs.group_by("feature").len().filter(pl.col("len") >= MIN_DISEASES).sort(["len", "feature"], descending=[True, False]).head(MAX_FEATURES)
    return pairs.filter(pl.col("feature").is_in(f["feature"].implode()))


def layers() -> tuple[dict[str, pl.DataFrame], dict[str, pl.DataFrame]]:
    """binary views as long (disease, feature); continuous views as wide (disease, features...)."""
    e = nc.edges()
    I = nc.interactome()
    G = nc.disease_genes(propagate=False)
    genes = pl.DataFrame([(d, I.names[g]) for d, gs in G.items() for g in gs], schema=["disease", "feature"], orient="row")
    ph = e.filter(pl.col("predicate") == "HAS_PHENOTYPE").select(pl.col("subject").alias("disease"), pl.col("object").alias("feature"))
    cpg = e.filter(pl.col("predicate") == "CPG_ASSOCIATED").select(pl.col("subject").alias("disease"), pl.col("object").alias("feature"))
    pq = pl.read_parquet(PROCESSED / "edges_protein_biomarker_of.parquet").select(pl.col("object").alias("disease"), pl.col("subject").alias("feature"))
    mb_p = CACHE / "coloc_metabolite_gwas.parquet"
    mb = (pl.read_parquet(mb_p).filter(pl.col("clpp") >= 0.5).select("disease", pl.col("trait").alias("feature"))
          if mb_p.exists() else pl.DataFrame(schema={"disease": pl.String, "feature": pl.String}))
    binary = {"genes": _binary(genes), "phenotypes": _binary(ph), "cpgs": _binary(cpg), "proteins": _binary(pq), "metabolites": _binary(mb)}
    from ..web_entities import gtex_z
    tissues, Z = gtex_z()
    rows = []
    for d, gs in G.items():
        z = [Z[I.names[g]] for g in gs if I.names[g] in Z]
        if len(z) >= 3:
            rows.append([d, *np.mean(z, 0).tolist()])
    tis = pl.DataFrame(rows, schema=["disease", *tissues], orient="row")
    ct = pl.read_parquet(PROCESSED / "v3_celltype_genetic.parquet").pivot(on="cell_type", index="disease", values="z")
    return binary, {"tissues": tis, "cell_types": ct}


def assemble(binary: dict[str, pl.DataFrame], cont: dict[str, pl.DataFrame]) -> tuple[list[str], dict[str, tuple[np.ndarray, list[str]]], dict]:
    """Diseases with >= MIN_LAYERS independent layers; per view a samples x features array (NaN rows = missing)."""
    has = {v: set(df["disease"]) for v, df in binary.items()}
    count: dict[str, int] = {}
    for v in INDEPENDENT:
        for d in has[v]:
            count[d] = count.get(d, 0) + 1
    diseases = sorted(d for d, n in count.items() if n >= MIN_LAYERS and d.startswith("MONDO:"))
    pos = {d: i for i, d in enumerate(diseases)}
    views, dropped = {}, {}
    for v, df in binary.items():
        feats = sorted(df["feature"].unique())
        if not feats:
            dropped[v] = "no features"
            continue
        fj = {f: j for j, f in enumerate(feats)}
        X = np.full((len(diseases), len(feats)), np.nan)
        present = [pos[d] for d in has[v] if d in pos]
        X[present] = 0.0
        for d, f in df.iter_rows():
            if d in pos:
                X[pos[d], fj[f]] = 1.0
        views[v] = (X, feats)
    for v, df in cont.items():
        feats = [c for c in df.columns if c != "disease"]
        X = np.full((len(diseases), len(feats)), np.nan)
        for row in df.iter_rows():
            if row[0] in pos:
                X[pos[row[0]]] = row[1:]
        views[v] = (X, feats)
    for v in list(views):
        X, feats = views[v]
        obs = ~np.isnan(X[:, 0])
        keep = np.nanstd(X[obs], axis=0) > 0 if obs.any() else np.zeros(X.shape[1], bool)
        if obs.sum() < MIN_VIEW_SAMPLES or keep.sum() < 2:
            dropped[v] = f"{int(obs.sum())} diseases, {int(keep.sum())} varying features"
            del views[v]
            continue
        views[v] = (X[:, keep], [f for f, k in zip(feats, keep, strict=True) if k])
    cov = {v: int((~np.isnan(X[:, 0])).sum()) for v, (X, _) in views.items()}
    return diseases, views, {"diseases": len(diseases), "samples_per_view": cov, "views_dropped": dropped,
                             "features_per_view": {v: len(f) for v, (_, f) in views.items()},
                             "layer_count_histogram": {str(n): sum(1 for d in diseases if count[d] == n) for n in range(MIN_LAYERS, 6)}}


def fit(diseases: list[str], views: dict[str, tuple[np.ndarray, list[str]]], k: int = K, seed: int = SEED):
    from mofapy2.run.entry_point import entry_point
    names = list(views)
    # Gaussian for every view: the bernoulli likelihood diverged (all-NaN expectations) on these sparse binary views;
    # MOFA's documentation allows Gaussian on binary data. scale_views balances the 0/1 and z-scored views.
    lik = ["gaussian"] * len(names)
    ent = entry_point()
    ent.set_data_options(scale_views=True, center_groups=True)
    ent.set_data_matrix([[views[v][0]] for v in names], likelihoods=lik, views_names=names, groups_names=["diseases"],
                        samples_names=[diseases], features_names=[[f"{v}|{x}" for x in views[v][1]] for v in names])
    ent.set_model_options(factors=k, spikeslab_weights=True, ard_weights=True)
    ent.set_train_options(iter=1000, convergence_mode="medium", seed=seed, verbose=False, quiet=True)
    ent.build()
    ent.run()
    MODEL.unlink(missing_ok=True)
    ent.save(str(MODEL), save_data=False)


def read_model() -> tuple[np.ndarray, dict[str, np.ndarray], np.ndarray, list[str]]:
    import h5py  # comes with the `mofa` extra; imported here so the module loads without it
    with h5py.File(MODEL, "r") as f:
        Z = f["expectations/Z/diseases"][:].T                                   # samples x K
        W = {v: f[f"expectations/W/{v}"][:].T for v in f["expectations/W"]}       # features x K
        r2 = f["variance_explained/r2_per_factor/diseases"][:]                    # views x K
        vnames = [v.decode() if isinstance(v, bytes) else v for v in f["views/views"][:]]
    return Z, W, r2, vnames


def eta2(z: np.ndarray, groups: np.ndarray) -> float:
    """Share of the factor's variance explained by MONDO top-level category (one-way ANOVA eta squared)."""
    m = z.mean()
    tot = ((z - m) ** 2).sum()
    btw = sum(len(z[groups == g]) * (z[groups == g].mean() - m) ** 2 for g in np.unique(groups))
    return float(btw / tot) if tot > 0 else 0.0


def label_map() -> dict[str, str]:
    m = {}
    for t in ("gene", "phenotype", "disease"):
        p = PROCESSED / f"nodes_{t}.parquet"
        if p.exists():
            m.update(dict(pl.read_parquet(p, columns=["id", "name"]).drop_nulls().iter_rows()))
    from ..config import RAW
    d = pl.read_parquet(RAW / "open_targets" / "disease" / "*.parquet", columns=["id", "name"])
    m.update(dict(d.iter_rows()))
    return m


def run(refit: bool = True) -> dict:
    t0 = time.time()
    binary, cont = layers()
    diseases, views, info = assemble(binary, cont)
    if refit or not MODEL.exists():
        fit(diseases, views)
    Z, W, r2, vnames = read_model()
    meta = nc.disease_meta()
    cat = dict(zip(meta["id"], meta["top_category"], strict=True))
    groups = np.array([cat.get(d) or "none" for d in diseases])
    lab = label_map()
    feats = {v: views[v][1] for v in vnames}
    factors = []
    for k in range(Z.shape[1]):
        top = {}
        for vi, v in enumerate(vnames):
            if r2[vi, k] < 0.5:                      # percent variance; skip views the factor barely touches
                continue
            w = W[v][:, k]
            o = np.argsort(-np.abs(w))[:8]
            top[v] = [[lab.get(feats[v][j], feats[v][j]), round(float(w[j]), 3)] for j in o if abs(w[j]) > 1e-3]
        z = Z[:, k]
        byc = {g: float(z[groups == g].mean()) for g in np.unique(groups) if (groups == g).sum() >= 10}
        hi = sorted(byc, key=lambda g: -abs(byc[g]))[:3]
        order = np.argsort(-z)
        factors.append({"factor": k + 1, "r2_total": float(r2[:, k].sum()), "r2_per_view": {v: float(r2[i, k]) for i, v in enumerate(vnames)},
                        "eta2_category": eta2(z, groups), "categories_most_shifted": [[g, round(byc[g], 3)] for g in hi],
                        "top_features": top, "top_diseases": [lab.get(diseases[i], diseases[i]) for i in order[:6]],
                        "bottom_diseases": [lab.get(diseases[i], diseases[i]) for i in order[-6:][::-1]]})
    factors.sort(key=lambda f: -f["r2_total"])
    pl.DataFrame({"disease": np.repeat(diseases, Z.shape[1]), "factor": np.tile(np.arange(1, Z.shape[1] + 1), len(diseases)),
                  "z": Z.ravel()}).write_parquet(OUT)
    cross = [f for f in factors if f["eta2_category"] < 0.1 and f["r2_total"] >= 1.0]
    stats = {**info, "factors_fitted": int(Z.shape[1]), "views": vnames,
             "r2_per_view_total": {v: float(r2[i].sum()) for i, v in enumerate(vnames)},
             "factors": factors, "cross_category_factors": [f["factor"] for f in cross],
             "eta2_threshold": 0.1, "seconds": round(time.time() - t0, 1)}
    write_json("omics_integration", stats)
    figure(stats)
    from .index import omics_integration_md
    omics_integration_md(stats)
    return stats


def figure(s: dict) -> None:
    f = s["factors"]
    V = s["views"]
    M = np.array([[x["r2_per_view"][v] for x in f] for v in V])
    fig, (a, b) = new_fig(1, 2, size=(11, 3.8))
    im = a.imshow(M, aspect="auto", cmap="Blues")
    a.set_yticks(range(len(V)), [v.replace("_", " ") for v in V], fontsize=8)
    a.set_xticks(range(len(f)), [str(x["factor"]) for x in f], fontsize=7)
    a.set_xlabel("factor (ordered by total variance explained)", color=TEXT)
    a.set_title("Variance explained per layer (%)", fontsize=10)
    fig.colorbar(im, ax=a, fraction=0.03)
    b.bar(range(len(f)), [x["eta2_category"] for x in f], color=["#c4c4c4" if x["eta2_category"] >= s["eta2_threshold"] else "#1b64be" for x in f])
    b.axhline(s["eta2_threshold"], color="#999", lw=0.8, ls="--")
    b.set_xticks(range(len(f)), [str(x["factor"]) for x in f], fontsize=7)
    b.set_ylabel("η² by MONDO top-level category", color=TEXT)
    b.set_title("Does the factor follow disease categories? (blue: cuts across)", fontsize=10)
    finish(fig, FIGURES / "v3_omics_integration.png", f"MOFA+ (mofapy2) on {s['diseases']:,} diseases with >= 3 independent layers.")


if __name__ == "__main__":
    print(json.dumps({k: v for k, v in run().items() if k != "factors"}, indent=1, default=str))
