"""v3 Phase 1d: run the network analyses on every interactome and measure how much the conclusions depend on it.

Networks (dig/ingest/networks_v3.py): string (STRING 12.5 physical >= 700; integrated literature), huri (binary
Y2H), bioplex (AP-MS, local only), consensus (edges in >= 2 method classes). Each analysis runs on the network's
own LCC with disease genes restricted to it (nc.use_network).

  modules     Menche 2015 LCC z for every disease with 20-500 genes on that network, under two nulls:
              degree-matched (v1) and degree+literature-matched (v3, nc.random_sets null="degree+literature").
              N_PERM permutations; BH-FDR per network x null on the z-score's normal p (empirical p kept).
  proximity   closest distance d_c from approved drugs' targets to the disease genes, z against N_PERM random
              target sets matched on degree (disease genes fixed: the cheaper null used in the v3 benchmark).
              Same diseases and drugs as v1 proximity (diseases with >= 3 approved drugs; approved drugs).
Concordance: Jaccard of FDR-significant module sets between networks (diseases testable on both), Spearman of
proximity z over pairs testable on both. Hypotheses: v1 repurposing hypotheses (STRING, z <= -2, not in lineage)
get n_networks_supporting = networks where z <= -2, out of n_networks_tested; >= 3 = "network-robust".
"""
from __future__ import annotations

import itertools
import json
import time
from collections import defaultdict

import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.stats import norm, spearmanr

from ..config import FIGURES, PREDICTIONS
from ..eval.common import SEED, V3, write_json
from ..netsci import common as nc
from ..netsci.modules import lcc_zscore
from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig

N_PERM = 200
Z_HYP = -2.0
ROBUST_MIN = 3


def modules(net: str) -> pl.DataFrame:
    rows = []
    for null in nc.NULLS:
        rng = np.random.default_rng(SEED)
        G = nc.disease_genes()
        for d in nc.analysis_diseases():
            genes = np.array(sorted(G[d]))
            obs, _mu, z, p = lcc_zscore(genes, N_PERM, rng, null=null)
            rows.append({"network": net, "null": null, "disease": d, "n_genes": len(genes), "lcc": obs, "z": z, "p": p})
    df = pl.DataFrame(rows).rename({"p": "p_empirical"})
    # FDR from the z-score's normal tail: with N_PERM permutations the empirical p cannot go below 1/(N_PERM+1),
    # which is above the BH threshold once ~100 diseases sit at that floor (an artefact, not a result)
    df = df.with_columns(pl.Series("p", norm.sf(np.nan_to_num(df["z"].to_numpy(), nan=0.0))))
    return pl.concat([g.with_columns(pl.Series("fdr", nc.bh_fdr(g["p"].to_numpy())))
                      for _, g in df.group_by("null", maintain_order=True)])


def approved_drugs() -> tuple[dict[str, set[str]], list[str]]:
    """v1 proximity's diseases (approved incl. descendants' indications) and approved drugs with targets."""
    e = nc.edges()
    anc = nc.ancestors()
    approved: dict[str, set[str]] = defaultdict(set)
    for dis, drug in e.filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated")) \
            .select("subject", "object").iter_rows():
        approved[dis].add(drug)
        for a in anc.get(dis, ()):
            approved[a].add(drug)
    drugs = sorted({x for s in approved.values() for x in s})
    return approved, drugs


def proximity(net: str, approved: dict[str, set[str]], drugs: list[str], diseases: list[str]) -> pl.DataFrame:
    I = nc.interactome()
    N = I.A.shape[0]
    G = nc.disease_genes()
    tg: dict[str, set[int]] = defaultdict(set)
    for x, g in nc.edges().filter(pl.col("predicate") == "DRUG_TARGETS").select("subject", "object").iter_rows():
        if g in I.index:
            tg[x].add(I.index[g])
    ds = [d for d in diseases if len(G.get(d, ())) >= nc.MIN_GENES]
    dr = [x for x in drugs if tg.get(x)]
    T = [np.array(sorted(tg[x])) for x in dr]
    rng = np.random.default_rng(SEED + 1)
    rows, cols, vals = [], [], []
    for j, t in enumerate(T):
        R = nc.random_sets(t, N_PERM, rng)
        for r in range(N_PERM):
            rows += [j * N_PERM + r] * len(t)
            cols += R[r].tolist()
            vals += [1 / len(t)] * len(t)
    Mr = sp.csr_matrix((vals, (rows, cols)), shape=(len(T) * N_PERM, N))
    M = sp.csr_matrix(([1 / len(t) for t in T for _ in t], ([j for j, t in enumerate(T) for _ in t], np.concatenate(T))),
                      shape=(len(T), N))
    D = nc.bfs_to_sets([np.array(sorted(G[d])) for d in ds]).astype(np.float64)
    out = []
    for a in range(0, len(ds), 32):
        Dd = D[a:a + 32]
        dc = np.asarray((M @ Dd.T).T)
        rnd = np.asarray((Mr @ Dd.T).T).reshape(len(Dd), len(T), N_PERM)
        z = (dc - rnd.mean(2)) / np.maximum(rnd.std(2), 1e-9)
        for i, d in enumerate(ds[a:a + 32]):
            out.append(pl.DataFrame({"network": net, "disease": d, "drug": dr, "dc": dc[i].astype(np.float32),
                                     "z": z[i].astype(np.float32), "known": [x in approved.get(d, ()) for x in dr]}))
    return pl.concat(out)


def run() -> dict:
    t0 = time.time()
    approved, drugs = approved_drugs()
    v1 = pl.read_parquet(nc.NETSCI / "drug_proximity.parquet")
    diseases = sorted(set(v1["disease"]))
    mods, prox, sizes = [], [], {}
    for net in nc.NETWORKS:
        with nc.use_network(net) as I:
            t1 = time.time()
            m = modules(net)
            p = proximity(net, approved, drugs, diseases)
            mods.append(m)
            prox.append(p)
            sizes[net] = {"lcc_genes": I.A.shape[0], "lcc_edges": int(I.A.nnz // 2),
                          "module_diseases": m.filter(pl.col("null") == "degree").height,
                          "proximity_pairs": p.height, "seconds": round(time.time() - t1, 1)}
            print(net, sizes[net], flush=True)
    M = pl.concat(mods)
    P = pl.concat(prox)
    M.write_parquet(V3 / "modules_by_network.parquet")
    stats = {"n_perm": N_PERM, "networks": sizes, "modules": module_stats(M), "proximity": proximity_stats(P),
             "hypotheses": hypotheses(P)}
    stats["seconds"] = round(time.time() - t0, 1)
    write_json("interactomes", stats)
    figure(stats)
    report(stats)
    return stats


def module_stats(M: pl.DataFrame) -> dict:
    out = {"significant": {}, "jaccard": {}, "literature_null_effect": {}}
    sig = {}
    for (net, null), g in M.group_by("network", "null", maintain_order=True):
        s = set(g.filter(pl.col("fdr") < 0.05)["disease"])
        sig[(net, null)] = (s, set(g["disease"]))
        out["significant"][f"{net}|{null}"] = {"tested": g.height, "significant": len(s),
                                                "fraction": len(s) / max(g.height, 1), "median_z": float(g["z"].median())}
    for a, b in itertools.combinations(nc.NETWORKS, 2):
        sa, ta = sig[(a, "degree")]
        sb, tb = sig[(b, "degree")]
        both = ta & tb
        x, y = sa & both, sb & both
        out["jaccard"][f"{a}|{b}"] = {"tested_on_both": len(both), "jaccard": len(x & y) / max(len(x | y), 1),
                                      "sig_a": len(x), "sig_b": len(y), "sig_both": len(x & y)}
    for net in nc.NETWORKS:
        d = M.filter(pl.col("network") == net).pivot(on="null", index="disease", values="z")
        lost = M.filter(pl.col("network") == net).pivot(on="null", index="disease", values="fdr")
        out["literature_null_effect"][net] = {
            "median_z_degree": float(d["degree"].median()), "median_z_degree_lit": float(d["degree+literature"].median()),
            "significant_degree_only": int(((lost["degree"] < 0.05) & (lost["degree+literature"] >= 0.05)).sum()),
            "significant_lit_only": int(((lost["degree"] >= 0.05) & (lost["degree+literature"] < 0.05)).sum())}
    return out


def proximity_stats(P: pl.DataFrame) -> dict:
    from sklearn.metrics import roc_auc_score
    out = {"auroc_known_neg_z": {}, "spearman_z": {}}
    for (net,), g in P.group_by("network", maintain_order=True):
        out["auroc_known_neg_z"][net] = {"pairs": g.height, "known": int(g["known"].sum()),
                                          "auroc": float(roc_auc_score(g["known"], -g["z"]))}
    W = P.select("network", "disease", "drug", "z").pivot(on="network", index=["disease", "drug"], values="z")
    for a, b in itertools.combinations(nc.NETWORKS, 2):
        x = W.select(a, b).drop_nulls()
        out["spearman_z"][f"{a}|{b}"] = {"pairs": x.height, "rho": float(spearmanr(x[a], x[b]).statistic) if x.height > 2 else None}
    return out


def hypotheses(P: pl.DataFrame) -> dict:
    h = pl.read_parquet(PREDICTIONS / "drug_repurposing_hypotheses.parquet")
    W = P.select("network", "disease", "drug", "z").pivot(on="network", index=["disease", "drug"], values="z")
    h = h.join(W.rename({n: f"z_{n}" for n in nc.NETWORKS}), on=["disease", "drug"], how="left")
    zc = [f"z_{n}" for n in nc.NETWORKS]
    h = h.with_columns(pl.sum_horizontal([pl.col(c).is_not_null().cast(pl.Int8) for c in zc]).alias("n_networks_tested"),
                       pl.sum_horizontal([(pl.col(c) <= Z_HYP).fill_null(False).cast(pl.Int8) for c in zc]).alias("n_networks_supporting"))
    h.write_parquet(PREDICTIONS / "drug_repurposing_hypotheses_v3_networks.parquet")
    dist = dict(h.group_by("n_networks_supporting").len().sort("n_networks_supporting").iter_rows())
    return {"hypotheses": h.height, "z_threshold": Z_HYP, "robust_min_networks": ROBUST_MIN,
            "network_robust": int((h["n_networks_supporting"] >= ROBUST_MIN).sum()),
            "supported_on_string_reproduced": int((h["z_string"] <= Z_HYP).sum()),
            "by_n_networks_supporting": {str(k): v for k, v in dist.items()},
            "tested_on_all_networks": int((h["n_networks_tested"] == len(nc.NETWORKS)).sum())}


def figure(s: dict) -> None:
    nets = list(nc.NETWORKS)
    fig, (a1, a2) = new_fig(1, 2, (10.5, 3.8))
    sig = s["modules"]["significant"]
    x = np.arange(len(nets))
    for k, null in enumerate(nc.NULLS):
        a1.bar(x + (k - 0.5) * 0.38, [sig[f"{n}|{null}"]["fraction"] for n in nets], 0.38, color=CATEGORICAL[k], label=f"null: {null}")
    a1.set_xticks(x, nets)
    a1.set_ylabel("share of diseases with a significant module")
    a1.legend(fontsize=8, frameon=False)
    a1.set_title("Disease modules by network and null", loc="left", fontsize=10, color=TEXT)
    rho = np.full((len(nets), len(nets)), np.nan)
    for i, j in itertools.combinations(range(len(nets)), 2):
        r = s["proximity"]["spearman_z"][f"{nets[i]}|{nets[j]}"]["rho"]
        rho[i, j] = rho[j, i] = r
    np.fill_diagonal(rho, 1)
    im = a2.imshow(rho, vmin=0, vmax=1, cmap="Blues")
    for i in range(len(nets)):
        for j in range(len(nets)):
            a2.text(j, i, f"{rho[i, j]:.2f}", ha="center", va="center", fontsize=8, color=TEXT if rho[i, j] < 0.6 else "white")
    a2.set_xticks(range(len(nets)), nets)
    a2.set_yticks(range(len(nets)), nets)
    a2.set_title("Drug proximity z: Spearman between networks", loc="left", fontsize=10, color=TEXT)
    fig.colorbar(im, ax=a2, fraction=0.04)
    finish(fig, FIGURES / "v3_interactomes.png", "Source: reports/v3/interactomes.json")


def report(s: dict) -> None:
    from .index import interactomes_md
    interactomes_md(s)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str))
