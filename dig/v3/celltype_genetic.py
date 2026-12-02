"""v3 Phase 3b: genetics-weighted cell types, an scDRS-style score (Zhang et al., Nat Genet 2022) on Tabula Sapiens.

Data: Tabula Sapiens in CZ CELLxGENE Discover Census (LTS 2025-11-08, CC BY 4.0), primary 10x cells only (Smart-seq2
counts are on another scale), at most N_PER_TYPE cells sampled per cell type (seeded), protein-coding genes.
Expression: log1p(counts per 10k), with the cell's total over ALL genes (Census `raw_sum`). Only the sampled matrix
is cached locally (data/v3_cache/ts/); derived per-cell-type statistics are what DIG keeps.

Disease gene weights (the approximation of scDRS's MAGMA z-scores; documented): max over curated causal genes
(weight 1) and GWAS L2G scores (max over credible sets, OT 26.09), propagated up MONDO; genes with weight >= W_MIN,
top MAX_GENES by weight. Diseases with >= MIN_GENES expressed genes.

Score (per cell c, as in scDRS but with gene-wise standardisation in place of the technical-variance model):
    raw_c = sum_g w_g (x_gc - mu_g) / sd_g / sum_g w_g
K control gene sets: each disease gene replaced by a random gene from the same (mean, variance) bin
(20 x 20 quantile bins), same weights. Cell-type statistic = mean raw score of its cells; z and Monte-Carlo
p = (1 + #controls >= observed) / (K + 1) compare it with the same statistic for each control set. FDR (BH over all
tests) uses a per-disease pooled null (every control set's z in every cell type), because the per-type Monte-Carlo p
floors at 1/(K+1), too coarse for ~300k tests; calibration() checks it on random gene sets.
Deviation from scDRS: no per-cell normalisation by the cell's control scores. Without it the cell-type mean is linear
in expression, so it is computed from a cell types x genes pseudobulk of standardised expression (seconds per disease
instead of minutes). cell_level_check runs the full per-cell normalisation on the textbook diseases and reports the
rank agreement, so the cost of the shortcut is measured, not assumed.
"""
from __future__ import annotations

import json
import re
import time

import numpy as np
import polars as pl
import scipy.sparse as sp

from ..config import FIGURES, PROCESSED
from ..eval.common import CACHE, SEED, write_json
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, TEXT, finish, new_fig

CENSUS_VERSION = "2025-11-08"
TS_COLLECTION = "Tabula Sapiens"
N_PER_TYPE = 200
MIN_CELLS_TYPE = 20
W_MIN, MAX_GENES, MIN_GENES = 0.1, 1000, 10
K_CTRL = 200
N_BINS = 20
Q_MAX = 0.05
TS = CACHE / "ts"
OUT = PROCESSED / "v3_celltype_genetic.parquet"
CHECKS = [  # same textbook pairs as the v2 HPA lens (dig/v2/celltype.py), patterns on Tabula Sapiens (CL) names
    (r"^retinitis pigmentosa$", r"rod|photoreceptor|retina"),
    (r"^Alzheimer disease$", r"microglia|macrophage"),
    (r"^type 1 diabetes mellitus$", r"T cell|pancreatic (A|B|D|PP)|beta|islet"),
    (r"^atrial fibrillation$", r"cardiac muscle|cardiomyocyte"),
    (r"^celiac disease$", r"T cell"),
    (r"^familial hypercholesterolemia$", r"hepatocyte"),
    (r"^nephronophthisis$", r"kidney|tubule|collecting duct|nephron"),
    (r"^epidermolysis bullosa$", r"keratinocyte|basal cell of epidermis"),
    (r"^congenital myasthenic syndrome$", r"skeletal muscle|muscle fiber|satellite"),
    (r"^Hirschsprung disease$", r"enteric|neuron|glial"),
]


# ------------------------------------------------------------------------------------------------ data
def sample() -> tuple[sp.csr_matrix, pl.DataFrame, list[str]]:
    """Sampled Tabula Sapiens cells (log1p CP10k, protein-coding genes), cached."""
    TS.mkdir(parents=True, exist_ok=True)
    if (TS / "X.npz").exists():
        return sp.load_npz(TS / "X.npz").tocsr(), pl.read_parquet(TS / "obs.parquet"), json.loads((TS / "genes.json").read_text())
    import cellxgene_census
    pc = set(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "biotype"])
             .filter(pl.col("biotype") == "protein_coding")["id"])
    with cellxgene_census.open_soma(census_version=CENSUS_VERSION) as c:
        ds = c["census_info"]["datasets"].read().concat().to_pandas()
        ids = ds[ds.collection_name == TS_COLLECTION].dataset_id.tolist()
        h = c["census_data"]["homo_sapiens"]
        obs = pl.from_pandas(h.obs.read(value_filter=f"dataset_id in {ids} and is_primary_data == True",
                                        column_names=["soma_joinid", "cell_type", "cell_type_ontology_term_id",
                                                      "tissue_general", "assay", "raw_sum"]).concat().to_pandas())
        obs = obs.with_columns(pl.col(pl.Categorical).cast(pl.String))
        obs = obs.filter(pl.col("assay").str.contains("10x"))
        keep = obs.group_by("cell_type").len().filter(pl.col("len") >= MIN_CELLS_TYPE)["cell_type"]
        obs = (obs.filter(pl.col("cell_type").is_in(keep.implode())).sort("soma_joinid")
               .with_columns(pl.int_range(pl.len()).shuffle(seed=SEED).over("cell_type").alias("_r"))
               .filter(pl.col("_r") < N_PER_TYPE).drop("_r").sort("soma_joinid"))
        var = pl.from_pandas(h.ms["RNA"].var.read(column_names=["soma_joinid", "feature_id"]).concat().to_pandas())
        var = var.filter(pl.col("feature_id").is_in(list(pc))).sort("soma_joinid")
        import tiledbsoma as soma
        q = h.axis_query("RNA", obs_query=soma.AxisQuery(coords=(obs["soma_joinid"].to_numpy(),)),
                         var_query=soma.AxisQuery(coords=(var["soma_joinid"].to_numpy(),)))
        ad = q.to_anndata(X_name="raw", column_names={"obs": ["soma_joinid"], "var": ["soma_joinid"]})
        q.close()
    # align to our (sorted) obs/var order by joinid rather than trusting the query's output order
    ro = np.argsort(ad.obs["soma_joinid"].to_numpy())
    co = np.argsort(ad.var["soma_joinid"].to_numpy())
    assert (ad.obs["soma_joinid"].to_numpy()[ro] == obs["soma_joinid"].to_numpy()).all()
    assert (ad.var["soma_joinid"].to_numpy()[co] == var["soma_joinid"].to_numpy()).all()
    X = sp.csr_matrix(ad.X)[ro][:, co].astype(np.float32)
    tot = obs["raw_sum"].to_numpy().astype(np.float32)
    X = sp.diags(1e4 / np.maximum(tot, 1)) @ X
    X.data = np.log1p(X.data)
    X = X.tocsr()
    genes = var["feature_id"].to_list()
    sp.save_npz(TS / "X.npz", X)
    obs.write_parquet(TS / "obs.parquet")
    (TS / "genes.json").write_text(json.dumps(genes))
    return X, obs, genes


def disease_weights(genes: list[str]) -> dict[str, dict[int, float]]:
    """disease -> {gene column: weight}, curated causal (1.0) and GWAS L2G, propagated up MONDO."""
    from .regulatory import l2g_frames
    gi = {g: j for j, g in enumerate(genes)}
    anc = nc.ancestors()
    cur = nc.edges().filter(pl.col("predicate") == "CAUSED_BY_GENE")   # disease -> causal gene (curated), as nc.disease_genes
    w: dict[str, dict[int, float]] = {}

    def put(d: str, g: str, v: float) -> None:
        j = gi.get(g)
        if j is None or v < W_MIN:
            return
        for a in (d, *anc.get(d, ())):
            x = w.setdefault(a, {})
            if v > x.get(j, 0.0):
                x[j] = v
    for subj, obj in cur.select("subject", "object").iter_rows():
        d, g = (subj, obj) if subj.startswith("MONDO") else (obj, subj)
        put(d, g, 1.0)
    _, dg = l2g_frames()   # already propagated
    for d, g, v in dg.iter_rows():
        put(d, g, float(v))
    out = {}
    for d, x in w.items():
        top = sorted(x.items(), key=lambda kv: -kv[1])[:MAX_GENES]
        if len(top) >= MIN_GENES:
            out[d] = dict(top)
    return out


# ------------------------------------------------------------------------------------------------ score
def gene_bins(mu: np.ndarray, var: np.ndarray, n_bins: int = N_BINS) -> np.ndarray:
    qm = np.unique(np.quantile(mu, np.linspace(0, 1, n_bins + 1)[1:-1]))
    qv = np.unique(np.quantile(var, np.linspace(0, 1, n_bins + 1)[1:-1]))
    return np.searchsorted(qm, mu, side="right") * (n_bins + 1) + np.searchsorted(qv, var, side="right")


def control_sets(idx: np.ndarray, bins: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    """k x len(idx) control genes, each drawn from its disease gene's bin (without the disease genes when possible)."""
    members: dict[int, np.ndarray] = {}
    dis = set(idx.tolist())
    out = np.empty((k, len(idx)), dtype=np.int64)
    for i, g in enumerate(idx):
        b = int(bins[g])
        if b not in members:
            m = np.flatnonzero(bins == b)
            mm = np.array([x for x in m if x not in dis])
            members[b] = mm if len(mm) else m
        out[:, i] = rng.choice(members[b], k)
    return out


def score_cells(X: sp.csr_matrix, mu: np.ndarray, sd: np.ndarray, idx: np.ndarray, w: np.ndarray, ctrl: np.ndarray) -> np.ndarray:
    """cells x (1 + K) raw scores: column 0 = disease set, then control sets (sparse algebra, no dense X)."""
    n_genes = X.shape[1]
    K = ctrl.shape[0]
    W = np.zeros((n_genes, 1 + K))
    np.add.at(W[:, 0], idx, w)
    for k in range(K):
        np.add.at(W[:, 1 + k], ctrl[k], w)
    W /= w.sum()
    Ws = W / sd[:, None]
    return np.asarray(X @ Ws) - (mu @ Ws)[None, :]


def celltype_stats(S: np.ndarray, labels: np.ndarray) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Normalise per cell by its control scores; cell-type mean per set; z and MC p of the disease set per type."""
    c = S[:, 1:]
    m, s = c.mean(1, keepdims=True), c.std(1, keepdims=True) + 1e-12
    N = (S - m) / s
    types, inv = np.unique(labels, return_inverse=True)
    cnt = np.bincount(inv)
    T = np.zeros((len(types), N.shape[1]))
    np.add.at(T, inv, N)
    T /= cnt[:, None]
    z, p = _zp(T)
    return list(types), z, p


def _zp(T: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Column 0 = disease set, columns 1.. = control sets: z and Monte-Carlo p per row (cell type)."""
    obs, ctl = T[:, 0], T[:, 1:]
    z = (obs - ctl.mean(1)) / (ctl.std(1) + 1e-12)
    p = (1 + (ctl >= obs[:, None]).sum(1)) / (ctl.shape[1] + 1)
    return z, p


def type_means(X: sp.csr_matrix, mu: np.ndarray, sd: np.ndarray, labels: np.ndarray) -> tuple[list[str], np.ndarray]:
    """types x genes: mean standardised expression per cell type (the 'pseudobulk' used for every disease)."""
    types, inv = np.unique(labels, return_inverse=True)
    A = sp.csr_matrix((np.ones(len(inv)), (inv, np.arange(len(inv)))), shape=(len(types), len(inv)))
    A = sp.diags(1 / np.bincount(inv)) @ A
    return list(types), (np.asarray((A @ X).todense()) - mu[None, :]) / sd[None, :]


def type_scores(Mz: np.ndarray, idx: np.ndarray, w: np.ndarray, ctrl: np.ndarray) -> np.ndarray:
    """types x (1 + K): cell-type mean of the raw scDRS score for the disease set and each control set
    (no per-cell normalisation; linear, so it equals Mz @ weights)."""
    K = ctrl.shape[0]
    W = np.zeros((Mz.shape[1], 1 + K))
    np.add.at(W[:, 0], idx, w)
    for k in range(K):
        np.add.at(W[:, 1 + k], ctrl[k], w)
    return Mz @ (W / w.sum())


def pseudobulk_stats(Mz: np.ndarray, idx: np.ndarray, w: np.ndarray, ctrl: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return _zp(type_scores(Mz, idx, w, ctrl))


def pooled_p(T: np.ndarray) -> np.ndarray:
    """p per cell type against a pooled null: every control set's z (vs all controls) in every cell type, as scDRS
    pools control scores. Resolution 1 / (types x K + 1) instead of 1 / (K + 1)."""
    m, s = T[:, 1:].mean(1, keepdims=True), T[:, 1:].std(1, keepdims=True) + 1e-12
    Z = (T - m) / s
    null = np.sort(Z[:, 1:].ravel())
    return (1 + len(null) - np.searchsorted(null, Z[:, 0], side="left")) / (len(null) + 1)


def calibration(Mz: np.ndarray, mu: np.ndarray, bins: np.ndarray, n_sets: int = 100) -> dict:
    """Random gene sets (with random weights) as pseudo-diseases: share of cell types with p < 0.05 (expect ~0.05)."""
    rng = np.random.default_rng(SEED + 1)
    expressed = np.flatnonzero(mu > 0)
    from scipy.stats import norm
    fn, fp = [], []
    for _ in range(n_sets):
        n = int(rng.choice([20, 50, 200, 1000]))
        idx = rng.choice(expressed, n, replace=False)
        T = type_scores(Mz, idx, rng.uniform(0.1, 1, n), control_sets(idx, bins, K_CTRL, rng))
        z, _ = _zp(T)
        fn.append(float((norm.sf(z) < 0.05).mean()))
        fp.append(float((pooled_p(T) < 0.05).mean()))
    return {"random_sets": n_sets, "share_p_below_005_pooled": float(np.mean(fp)), "share_p_below_005_normal_tail": float(np.mean(fn))}


def bh(p: np.ndarray) -> np.ndarray:
    n = len(p)
    o = np.argsort(p)
    q = np.empty(n)
    q[o] = np.minimum.accumulate((p[o] * n / np.arange(1, n + 1))[::-1])[::-1]
    return np.minimum(q, 1)


# ------------------------------------------------------------------------------------------------ run
def run() -> dict:
    t0 = time.time()
    X, obs, genes = sample()
    mu = np.asarray(X.mean(0)).ravel()
    var = np.asarray(X.multiply(X).mean(0)).ravel() - mu ** 2
    expressed = mu > 0
    sd = np.sqrt(np.maximum(var, 1e-8))
    bins = gene_bins(mu, var)
    W = disease_weights(genes)
    labels = obs["cell_type"].to_numpy()
    types, Mz = type_means(X, mu, sd, labels)
    rng = np.random.default_rng(SEED)
    rows, sets = [], {}
    for d in sorted(W):
        items = [(j, v) for j, v in W[d].items() if expressed[j]]
        if len(items) < MIN_GENES:
            continue
        idx = np.array([j for j, _ in items])
        w = np.array([v for _, v in items])
        ctrl = control_sets(idx, bins, K_CTRL, rng)
        sets[d] = (idx, w, ctrl)
        T = type_scores(Mz, idx, w, ctrl)
        z, p = _zp(T)
        pp_ = pooled_p(T)
        rows += [(d, t, float(a), float(b), float(c), len(idx)) for t, a, b, c in zip(types, z, p, pp_, strict=True)]
    res = pl.DataFrame(rows, schema={"disease": pl.String, "cell_type": pl.String, "z": pl.Float64, "p": pl.Float64,
                                     "p_pooled": pl.Float64, "n_genes": pl.Int32}, orient="row")
    # FDR on the pooled-null p: the per-type Monte-Carlo p (`p`) floors at 1/(K+1) = 0.005, above any BH cutoff over
    # ~300k tests; the pooled null is calibrated on random gene sets (see calibration()).
    res = res.with_columns(pl.Series("q", bh(res["p_pooled"].to_numpy())))
    res.write_parquet(OUT)
    checks = textbook(res)
    fidelity = cell_level_check(X, mu, sd, labels, sets, res)
    sig = res.filter(pl.col("q") <= Q_MAX)
    stats = {"census_version": CENSUS_VERSION, "cells": X.shape[0], "cell_types": len(np.unique(labels)),
             "tissues": obs["tissue_general"].n_unique(), "genes": len(genes), "n_per_type": N_PER_TYPE, "k_ctrl": K_CTRL,
             "w_min": W_MIN, "max_genes": MAX_GENES, "min_genes": MIN_GENES, "diseases": res["disease"].n_unique(),
             "tests": res.height, "significant": sig.height, "diseases_with_significant_type": sig["disease"].n_unique(),
             "min_p": 1 / (K_CTRL + 1), "calibration": calibration(Mz, mu, bins), "textbook": checks, "cell_level_check": fidelity,
             "hpa_lens": hpa_comparison(), "seconds": round(time.time() - t0, 1)}
    write_json("celltype_genetic", stats)
    figure(stats)
    from .index import celltype_genetic_md
    celltype_genetic_md(stats)
    return stats


def _textbook_ids() -> dict[str, list[str]]:
    nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name"])
    return {re.sub(r"[\^$]", "", dp): nd.filter(pl.col("name").str.contains(dp))["id"].to_list() for dp, _ in CHECKS}


def cell_level_check(X, mu, sd, labels, sets: dict, res: pl.DataFrame) -> list[dict]:
    """Full scDRS-style per-cell normalisation for the textbook diseases: does it change the cell-type ranking?"""
    from scipy.stats import spearmanr
    out = []
    for name, ids in _textbook_ids().items():
        for d in ids:
            if d not in sets:
                continue
            idx, w, ctrl = sets[d]
            types, z, _ = celltype_stats(score_cells(X, mu, sd, idx, w, ctrl), labels)
            pb = dict(res.filter(pl.col("disease") == d).select("cell_type", "z").iter_rows())
            zp = np.array([pb[t] for t in types])
            out.append({"disease": name, "id": d, "spearman_z": float(spearmanr(z, zp).statistic),
                        "top_cell_level": types[int(np.argmax(z))], "top_pseudobulk": types[int(np.argmax(zp))]})
    return out


def textbook(res: pl.DataFrame) -> list[dict]:
    nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name"])
    out = []
    for dpat, cpat in CHECKS:
        ids = nd.filter(pl.col("name").str.contains(dpat))["id"].to_list()
        x = res.filter(pl.col("disease").is_in(ids)).sort("z", descending=True)
        name = re.sub(r"[\^$]", "", dpat)
        if not x.height:
            out.append({"disease": name, "expected": cpat, "tested": False})
            continue
        hit = x.with_row_index("r").filter(pl.col("cell_type").str.contains(f"(?i){cpat}"))
        out.append({"disease": name, "expected": cpat, "tested": True, "n_genes": int(x["n_genes"][0]),
                    "top3": x.head(3)["cell_type"].to_list(), "rank": int(hit["r"][0]) + 1 if hit.height else None,
                    "of": x.height, "best_q": float(hit["q"][0]) if hit.height else None})
    return out


def hpa_comparison() -> list[dict]:
    """The v2 HPA lens's ranks for the same textbook pairs (reports/v2/celltype.json)."""
    from ..config import REPORTS
    p = REPORTS / "v2" / "celltype.json"
    if not p.exists():
        return []
    return json.loads(p.read_text()).get("sanity_checks", [])


def figure(s: dict) -> None:
    t = [x for x in s["textbook"] if x["tested"]]
    fig, ax = new_fig(1, 1, (7, 3.4))
    y = np.arange(len(t))[::-1]
    ax.barh(y, [x["rank"] or x["of"] for x in t], color=BLUE)
    ax.set_yticks(y, [x["disease"] for x in t], fontsize=8)
    ax.set_xscale("log")
    ax.set_xlabel("rank of the expected cell type (1 = top; log scale)")
    ax.set_title("Genetics-weighted cell types: does the textbook cell type come out on top?", loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "v3_celltype_genetic.png", "Source: reports/v3/celltype_genetic.json")


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str)[:3000])
