"""Multiplex view: each evidence layer is its own disease-disease network.

Battiston F, Nicosia V, Latora V. Structural measures for multiplex networks.
Phys Rev E 89:032804 (2014).

Layers are the projections from diseasome.py, on the shared set of diseases present in >= 2 layers.
  layer overlap            Jaccard index of the edge sets of every pair of layers
  participation coeff.     P_i = M/(M-1) * [1 - sum_a (k_i^a / o_i)^2], o_i = sum_a k_i^a
                           (P = 1: links spread evenly over all M layers; P = 0: all in one layer)
"""
from __future__ import annotations

import json
import time

import numpy as np
import polars as pl

from ..config import FIGURES
from . import common as c
from .diseasome import LAYER_ORDER
from .plotstyle import BLUE, SEQ, SURFACE, TEXT, finish, new_fig


def run() -> dict:
    t0 = time.time()
    proj = {k: pl.read_parquet(c.NETSCI / f"projection_{k}.parquet") for k in LAYER_ORDER}
    from .diseasome import MIN_LAYER_DISEASES
    proj = {k: v for k, v in proj.items()
            if v.height and len(set(v["a"]) | set(v["b"])) >= MIN_LAYER_DISEASES}
    layers = list(proj)
    M = len(layers)
    present = {k: set(v["a"]) | set(v["b"]) for k, v in proj.items()}
    count = {}
    for s in present.values():
        for d in s:
            count[d] = count.get(d, 0) + 1
    universe = sorted(d for d, n in count.items() if n >= 2)
    U = set(universe)
    esets = {k: {(a, b) for a, b in v.select("a", "b").iter_rows() if a in U and b in U} for k, v in proj.items()}

    J = np.zeros((M, M))
    for i, a in enumerate(layers):
        for j, b in enumerate(layers):
            inter = len(esets[a] & esets[b])
            uni = len(esets[a] | esets[b])
            J[i, j] = inter / uni if uni else 0.0

    idx = {d: i for i, d in enumerate(universe)}
    K = np.zeros((len(universe), M))
    for j, k in enumerate(layers):
        for a, b in esets[k]:
            K[idx[a], j] += 1
            K[idx[b], j] += 1
    o = K.sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        P = M / (M - 1) * (1 - ((K / o[:, None]) ** 2).sum(1))
    P[o == 0] = np.nan
    active = (K > 0).sum(1)
    meta = c.disease_meta()
    df = pl.DataFrame({"disease": universe, "participation": P, "total_degree": o, "active_layers": active,
                       **{f"k_{k}": K[:, j] for j, k in enumerate(layers)}}) \
        .join(meta.rename({"id": "disease"}), on="disease", how="left")
    df.write_parquet(c.NETSCI / "multiplex_participation.parquet")
    connected = df.filter(pl.col("total_degree") > 0)
    all_layers = connected.filter(pl.col("active_layers") == M)
    one_layer = connected.filter(pl.col("active_layers") == 1)
    by_rare = connected.group_by("rare").agg(pl.col("participation").median().alias("median_P"),
                                             pl.col("active_layers").mean().alias("mean_active_layers"), pl.len())
    stats = {
        "method": "Battiston 2014 multiplex participation coefficient", "layers": layers,
        "diseases_in_ge_2_layers": len(universe), "diseases_with_any_link": connected.height,
        "edges_per_layer": {k: len(v) for k, v in esets.items()},
        "layer_overlap_jaccard": {f"{a}|{b}": round(J[i, j], 4) for i, a in enumerate(layers)
                                  for j, b in enumerate(layers) if i < j},
        "median_participation": float(np.nanmedian(P)),
        "diseases_linked_in_all_layers": all_layers.height,
        "diseases_linked_in_one_layer_only": one_layer.height,
        "active_layers_distribution": dict(connected.group_by("active_layers").len().sort("active_layers").iter_rows()),
        "by_rare": by_rare.to_dicts(),
        "most_multiplex": connected.sort(["active_layers", "participation", "total_degree"], descending=True).head(15)
        .select("disease", "name", "active_layers", "participation", "total_degree").to_dicts(),
        "seconds": round(time.time() - t0, 1),
    }
    c.write_json("multiplex", stats)
    figure(layers, J, connected)
    summary(stats)
    return stats


def figure(layers, J, df) -> None:
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("seq", SEQ)
    fig, (ax1, ax2) = new_fig(1, 2, (11.5, 4.4))
    off = J.copy()
    np.fill_diagonal(off, np.nan)
    vmax = np.nanmax(off) if np.isfinite(np.nanmax(off)) else 1
    for i in range(len(layers)):
        for j in range(len(layers)):
            if i == j:
                ax1.add_patch(matplotlib_rect(j, i, "#efefef"))
                continue
            ax1.add_patch(matplotlib_rect(j, i, cmap(J[i, j] / vmax if vmax else 0)))
            dark = (J[i, j] / vmax if vmax else 0) > 0.55
            ax1.text(j + 0.5, i + 0.5, f"{J[i, j]:.3f}", ha="center", va="center", fontsize=7,
                     color=SURFACE if dark else TEXT)
    ax1.set_xlim(0, len(layers))
    ax1.set_ylim(len(layers), 0)
    ax1.set_xticks(np.arange(len(layers)) + 0.5, layers, rotation=35, ha="right")
    ax1.set_yticks(np.arange(len(layers)) + 0.5, layers)
    ax1.grid(False)
    for s in ax1.spines.values():
        s.set_visible(False)
    ax1.set_title("Layers barely overlap (Jaccard of disease-disease links)", loc="left", fontsize=10, color=TEXT)
    counts = df.group_by("active_layers").len().sort("active_layers")
    ax2.bar(counts["active_layers"], counts["len"], color=BLUE, width=0.7)
    for x, n in zip(counts["active_layers"], counts["len"]):
        ax2.text(x, n, f"{n:,}", ha="center", va="bottom", fontsize=7.5, color=TEXT)
    ax2.set_xlabel("number of layers in which the disease has at least one link")
    ax2.set_ylabel("diseases")
    ax2.set_title("Most diseases are connected in only a few layers", loc="left", fontsize=10, color=TEXT)
    ax2.grid(axis="x", visible=False)
    finish(fig, FIGURES / "multiplex_layers.png", "Source: reports/netsci/multiplex.json")


def matplotlib_rect(x, y, color):
    import matplotlib.patches as mp
    return mp.Rectangle((x + 0.03, y + 0.03), 0.94, 0.94, facecolor=color, edgecolor="none")


def summary(s: dict) -> None:
    ov = sorted(s["layer_overlap_jaccard"].items(), key=lambda kv: -kv[1])
    top_ov = ", ".join(f"{k.replace('|', ' & ')} {v:.3f}" for k, v in ov[:3])
    mm = "\n".join(f"| {r['name']} | {r['active_layers']} | {r['participation']:.2f} | {int(r['total_degree'])} |"
                   for r in s["most_multiplex"][:10])
    (c.NETSCI / "multiplex.md").write_text(f"""# Multiplex disease network

**Finding.** Each evidence layer draws a largely different disease network. Edge overlap between
layers is small (highest Jaccard: {top_ov}). Of {s['diseases_with_any_link']:,} diseases with any link,
{s['diseases_linked_in_all_layers']:,} are connected in all {len(s['layers'])} layers and
{s['diseases_linked_in_one_layer_only']:,} in only one. Median participation coefficient:
{s['median_participation']:.2f}.

## Diseases connected across the most layers
| Disease | layers | participation | total links |
|---|---|---|---|
{mm}

**Method.** Battiston et al., *Phys Rev E* 2014. Layers: {', '.join(s['layers'])} (projection rules in
`dig/netsci/diseasome.py`), restricted to the {s['diseases_in_ge_2_layers']:,} diseases annotated in
at least two layers.

**Caveats.** Layers differ hugely in size and in which diseases they cover (EWAS covers a few dozen
diseases, HPO about ten thousand), so low overlap partly reflects coverage, not only biology. The
cosine threshold ({0.3}) and the share->=1 rule are choices; overlap shifts with them.
""")


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: v for k, v in out.items() if k not in ("most_multiplex",)}, indent=2))
