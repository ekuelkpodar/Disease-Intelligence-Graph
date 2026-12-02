"""GWAS module builder (2B): disease modules from GWAS loci at user-chosen thresholds.

v1 tested only diseases with 20-500 genes, so the best-powered GWAS diseases (type 2 diabetes: >1,000 L2G >= 0.5
genes) were never tested. Here the gene set is rebuilt from the loci themselves (Open Targets 26.09 credible sets,
lead-variant p-value, top L2G gene per locus) at stricter thresholds, and the module's largest connected component
(LCC) is tested against degree-matched random gene sets (Menche 2015). Two gene rules are compared:
  L2G      top locus-to-gene gene per locus, L2G >= threshold
  nearest  nearest gene to the lead variant (body-aware; see locus_to_gene.py), same loci
The web app's builder runs the same test in the browser on the same data (dig/web_entities.py exports the loci).
"""
from __future__ import annotations

import time

import numpy as np
import polars as pl

from ..config import FIGURES
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig
from . import common as c

P_GRID = [8.0, 12.0, 20.0, 30.0]  # -log10 p thresholds
L2G_GRID = [0.5, 0.7, 0.9]
N_PERM = 1000
FOCUS = ["MONDO:0005148", "MONDO:0004975", "MONDO:0011122", "MONDO:0004981", "MONDO:0005010"]


def lcc_test(genes: set[str], rng, n_perm: int) -> dict:
    I = nc.interactome()
    idx = np.array(sorted(I.index[g] for g in genes if g in I.index))
    if len(idx) < 5:
        return {"n": len(idx), "lcc": None, "z": None}
    obs = nc.lcc_size(idx)
    r = np.array([nc.lcc_size(x) for x in nc.random_sets(idx, n_perm, rng)])
    sd = r.std(ddof=1)
    return {"n": len(idx), "lcc": int(obs), "lcc_random": float(r.mean()), "z": float((obs - r.mean()) / sd) if sd else None,
            "p_empirical": float(((r >= obs).sum() + 1) / (n_perm + 1))}


def run(n_perm: int = N_PERM) -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 6)
    loci = pl.read_parquet(nc.NETSCI / "locus_to_gene_loci.parquet")
    out = {}
    for d in FOCUS:
        sub = loci.filter(pl.col("disease") == d)
        if sub.is_empty():
            continue
        grid = []
        for p in P_GRID:
            for l2 in L2G_GRID:
                s = sub.filter((pl.col("neg_log10_p") >= p) & (pl.col("l2g_score") >= l2))
                gl = set(s["l2g_gene"].drop_nulls())
                gn = set(s["nearest_gene"].drop_nulls())
                a, b = lcc_test(gl, rng, n_perm), lcc_test(gn, rng, n_perm)
                grid.append({"neg_log10_p": p, "l2g_min": l2, "loci": s.height, "l2g": a, "nearest": b,
                             "in_v1_range": nc.MIN_GENES <= a["n"] <= nc.MAX_GENES})
        out[d] = {"name": sub["disease_name"][0], "loci": sub.height, "grid": grid}
    t2d = out.get("MONDO:0005148")
    best = None
    if t2d:
        ok = [g for g in t2d["grid"] if g["in_v1_range"] and g["l2g"]["z"] is not None]
        best = max(ok, key=lambda g: g["l2g"]["z"]) if ok else None
    stats = {"method": "Menche 2015 LCC z of GWAS-derived gene sets at varying thresholds", "n_permutations": n_perm,
             "seed": c.SEED + 6, "p_grid": P_GRID, "l2g_grid": L2G_GRID, "diseases": out,
             "t2d_best_in_range": best, "seconds": round(time.time() - t0, 1)}
    c.write_json("gwas_builder", stats)
    figure(stats)
    report(stats)
    return stats


def figure(s: dict) -> None:
    d = s["diseases"].get("MONDO:0005148")
    if not d:
        return
    fig, ax = new_fig(1, 1, (7, 4))
    for l2, ls in zip(L2G_GRID, ["-", "--", ":"]):
        g = [x for x in d["grid"] if x["l2g_min"] == l2]
        ax.plot([x["neg_log10_p"] for x in g], [x["l2g"]["z"] or np.nan for x in g], color=BLUE, ls=ls, marker="o",
                label=f"L2G gene, L2G >= {l2}")
        ax.plot([x["neg_log10_p"] for x in g], [x["nearest"]["z"] or np.nan for x in g], color=GRAY, ls=ls, marker="o",
                label=f"nearest gene, L2G >= {l2}")
    ax.axhline(1.645, color=TEXT2, lw=1, ls="--")
    ax.set_xlabel("lead variant -log10 p threshold")
    ax.set_ylabel("module LCC z-score")
    ax.set_title("Type 2 diabetes: module signal vs GWAS threshold", loc="left", fontsize=10, color=TEXT)
    ax.legend(frameon=False, fontsize=7, ncol=2)
    finish(fig, FIGURES / "gwas_builder_t2d.png", "Open Targets 26.09 credible sets. Source: reports/v2/gwas_builder.json")


def report(s: dict) -> None:
    lines = []
    for v in s["diseases"].values():
        lines.append(f"\n### {v['name']} ({v['loci']:,} loci)\n\n| -log10 p >= | L2G >= | loci | L2G genes | LCC | z | nearest genes | z (nearest) |\n|---|---|---|---|---|---|---|---|\n")
        for g in v["grid"]:
            a, b = g["l2g"], g["nearest"]
            z = lambda x: "n/a" if x["z"] is None else f"{x['z']:.1f}"
            lines.append(f"| {g['neg_log10_p']:g} | {g['l2g_min']:g} | {g['loci']:,} | {a['n']} | {a['lcc'] or 'n/a'} | {z(a)} | {b['n']} | {z(b)} |\n")
    cells = [g for v in s["diseases"].values() for g in v["grid"] if g["l2g"]["z"] is not None and g["nearest"]["z"] is not None]
    l2g_wins = sum(g["l2g"]["z"] > g["nearest"]["z"] for g in cells)
    share = l2g_wins / max(len(cells), 1)
    verdict = ("L2G genes usually form the tighter interactome module, although the two rules pick the same gene at most "
               "strong loci, so the gap is modest." if share >= 0.6 else
               "The module test barely distinguishes L2G from nearest genes; the two rules pick the same gene at most strong loci.")
    b = s["t2d_best_in_range"]
    best = (f"For type 2 diabetes, the strongest module within v1's 20-500 gene range is at -log10 p >= {b['neg_log10_p']:g} and "
            f"L2G >= {b['l2g_min']:g}: {b['l2g']['n']} genes, LCC {b['l2g']['lcc']}, z = {b['l2g']['z']:.1f}." if b else "")
    c.write_md("gwas_builder", f"""
# GWAS module builder

**Finding.** Diseases with very large GWAS gene sets (v1 excluded anything above {nc.MAX_GENES} genes) can be tested by
building the module from stricter loci. {best} Across all {len(cells)} grid cells of the {len(s['diseases'])} diseases, L2G genes
give a higher module z than nearest genes in {l2g_wins} ({100 * l2g_wins / max(len(cells), 1):.0f}%). {verdict}

{''.join(lines)}

**Method.** Lead-variant p-values from Open Targets 26.09 credible sets; one top-L2G gene per locus; nearest gene by the
body-aware rule. LCC z against {s['n_permutations']:,} degree-matched random gene sets. Thresholds are a grid, so the
best cell is selected after looking: treat it as exploratory.

**Caveats.** Stricter p-values favour loci with large effects or large studies, not necessarily core biology. Many loci
share genes across studies, so locus counts overstate independent signals. The browser builder uses fewer permutations
(shown on screen) and its z will vary slightly between runs.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str)[:3000])
