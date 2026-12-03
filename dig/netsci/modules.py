"""Disease modules in the interactome.

Menche J, Sharma A, Kitsak M, et al. Uncovering disease-disease relationships through the
incomplete interactome. Science 347:1257601 (2015).

For each disease with 20-500 interactome genes: size of the largest connected component (LCC)
of its genes, compared with 1,000 degree-matched random gene sets. z = (LCC - mean) / sd;
empirical p = (1 + #random >= observed) / (1 + n); Benjamini-Hochberg FDR across diseases.
A disease "forms a significant module" at FDR < 0.05.

Outputs: reports/netsci/disease_modules.{parquet,json,md}, reports/figures/disease_modules.png
"""
from __future__ import annotations

import time

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import itertools

import numpy as np
import polars as pl

from ..config import FIGURES
from . import common as c
from .plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig

N_PERM = 1000


def lcc_zscore(genes: np.ndarray, n_perm: int, rng: np.random.Generator,
               null: str = "degree") -> tuple[int, float, float, float]:
    obs = c.lcc_size(genes)
    R = c.random_sets(genes, n_perm, rng, null=null)
    null = np.fromiter((c.lcc_size(r) for r in R), dtype=float, count=n_perm)
    sd = null.std(ddof=1)
    z = (obs - null.mean()) / sd if sd > 0 else 0.0
    p = (1 + (null >= obs).sum()) / (1 + n_perm)
    return obs, float(null.mean()), float(z), float(p)


def run(n_perm: int = N_PERM) -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED)
    G = c.disease_genes()
    meta = c.disease_meta()
    rows = []
    for d in c.analysis_diseases():
        genes = np.array(sorted(G[d]))
        obs, mu, z, p = lcc_zscore(genes, n_perm, rng)
        rows.append({"disease": d, "n_genes": len(genes), "lcc": obs, "lcc_random_mean": mu,
                     "lcc_fraction": obs / len(genes), "z": z, "p": p})
    df = pl.DataFrame(rows).with_columns(pl.Series("fdr", c.bh_fdr(np.array([r["p"] for r in rows]))))
    df = df.join(meta.rename({"id": "disease"}), on="disease", how="left").sort("z", descending=True)
    df.write_parquet(c.NETSCI / "disease_modules.parquet")

    sig = df.filter(pl.col("fdr") < 0.05)
    leaf_like = df.filter(pl.col("n_genes") <= 100)
    by_cat = (df.group_by("top_category").agg(pl.len().alias("n"), (pl.col("fdr") < 0.05).mean().alias("frac_sig"),
                                              pl.col("z").median().alias("median_z"))
              .filter(pl.col("n") >= 10).sort("frac_sig", descending=True))
    stats = {
        "method": "Menche 2015 LCC z-score, degree-binned random sets", "n_permutations": n_perm, "seed": c.SEED,
        "interactome": {"nodes": c.interactome().A.shape[0], "edges": int(c.interactome().A.nnz // 2)},
        "disease_gene_definition": f"CAUSED_BY_GENE + GWAS_LOCUS (L2G >= {c.L2G_MIN}), propagated up MONDO",
        "diseases_tested": df.height,
        "significant_fdr_0.05": sig.height,
        "fraction_significant": round(sig.height / df.height, 4),
        "median_z": float(df["z"].median()),
        "diseases_20_100_genes": {"n": leaf_like.height,
                                  "significant": int((leaf_like["fdr"] < 0.05).sum())},
        "top_modules": df.head(15).select("disease", "name", "n_genes", "lcc", "lcc_random_mean", "z", "fdr")
        .to_dicts(),
        "by_category": by_cat.to_dicts(),
        "seconds": round(time.time() - t0, 1),
    }
    c.write_json("disease_modules", stats)
    figure(df)
    summary(stats)
    return stats


def figure(df: pl.DataFrame) -> None:
    fig, (ax1, ax2) = new_fig(1, 2, (11, 4.2))
    sig = df["fdr"].to_numpy() < 0.05
    x, y = df["n_genes"].to_numpy(), df["lcc"].to_numpy()
    ax1.scatter(x[~sig], y[~sig], s=10, color=GRAY, label="not significant", linewidths=0)
    ax1.scatter(x[sig], y[sig], s=10, color=BLUE, label="significant module (FDR < 0.05)", linewidths=0)
    # random expectation: median of the per-disease null mean within log-spaced size bins
    rnd = df["lcc_random_mean"].to_numpy()
    edges = np.geomspace(x.min(), x.max() + 1, 14)
    mids, med = [], []
    for lo, hi in itertools.pairwise(edges):
        m = (x >= lo) & (x < hi)
        if m.sum() >= 5:
            mids.append(np.sqrt(lo * hi))
            med.append(np.median(rnd[m]))
    ax1.plot(mids, med, color=TEXT2, lw=1.5, ls="--", label="random expectation (binned median)")
    ax1.set_xscale("log")
    ticks = [t for t in (20, 50, 100, 200, 500) if x.min() <= t <= x.max() * 1.05]
    ax1.set_xticks(ticks, [str(t) for t in ticks])
    ax1.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax1.set_xlabel("disease genes in interactome")
    ax1.set_ylabel("largest connected component (genes)")
    ax1.set_title("Disease genes cluster more than chance", loc="left", fontsize=10, color=TEXT)
    ax1.legend(frameon=False, fontsize=8)
    z = df["z"].to_numpy()
    bins = np.linspace(min(z.min(), -3), max(z.max(), 10), 50)
    ax2.hist(z, bins=bins, color=BLUE, edgecolor="white", linewidth=0.5)
    ax2.axvline(0, color=TEXT2, lw=1)
    ax2.set_xlabel("LCC z-score vs 1,000 degree-matched random gene sets")
    ax2.set_ylabel("diseases")
    ax2.set_title(f"{int(sig.sum()):,} of {len(z):,} diseases form a significant module", loc="left",
                  fontsize=10, color=TEXT)
    finish(fig, FIGURES / "disease_modules.png", "Source: reports/netsci/disease_modules.parquet")


def summary(s: dict) -> None:
    top = "\n".join(f"| {r['name']} | {r['n_genes']} | {r['lcc']} | {r['lcc_random_mean']:.1f} | {r['z']:.1f} |"
                    for r in s["top_modules"][:10])
    (c.NETSCI / "disease_modules.md").write_text(f"""# Disease modules in the interactome

**Finding.** {s['significant_fdr_0.05']:,} of {s['diseases_tested']:,} diseases
({100 * s['fraction_significant']:.0f}%) have disease genes that sit closer together in the
protein interaction network than degree-matched random genes (FDR < 0.05). Median z = {s['median_z']:.2f}.
Among the more specific diseases (20-100 genes) it is {s['diseases_20_100_genes']['significant']:,} of
{s['diseases_20_100_genes']['n']:,}.

**Method.** Menche et al., *Science* 2015. LCC of each disease's genes in the STRING 12.5 physical
interactome (score >= 700, LCC: {s['interactome']['nodes']:,} genes, {s['interactome']['edges']:,} edges)
vs {s['n_permutations']:,} degree-matched random sets (seed {s['seed']}).
Disease genes: {s['disease_gene_definition']}.

| Disease | genes | LCC | random LCC | z |
|---|---|---|---|---|
{top}

**Caveats.** The interactome is incomplete and biased toward well-studied proteins, which inflates
LCCs for well-studied diseases. GWAS genes (L2G) are predictions of the causal gene at a locus.
Grouping classes inherit their descendants' genes, so broad classes are not independent of their
children. ID mapping drops genes without an Ensembl match or outside the interactome LCC.
""")


if __name__ == "__main__":
    import json
    print(json.dumps({k: v for k, v in run().items() if k not in ("top_modules", "by_category")}, indent=2))
