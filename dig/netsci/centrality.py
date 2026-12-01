"""Centrality and robustness of the core biological graph (and of the interactome alone).

Brin S, Page L. The anatomy of a large-scale hypertextual web search engine (1998)   PageRank
Brandes U, Pich C. Centrality estimation in large networks. IJBC 17:2303 (2007)       sampled betweenness
Albert R, Jeong H, Barabasi AL. Error and attack tolerance of complex networks. Nature 406:378 (2000)

* degree, PageRank (damping 0.85), betweenness estimated from K_SAMPLE random BFS sources
  (Brandes-Pich), ranked within each node type (gene, disease, drug).
* robustness: remove nodes in decreasing initial-degree order ('targeted') or uniformly at random
  (mean of 5 runs) in 2% steps up to 30%; track the giant component as a share of the original
  node count. Done for the core graph and for the interactome.
"""
from __future__ import annotations

import json
import time

import networkx as nx
import numpy as np
import polars as pl

from ..config import FIGURES
from . import common as c
from .core_graph import KEEP, core_graph
from .plotstyle import CATEGORICAL, TEXT, finish, new_fig

K_SAMPLE = 256
STEPS = np.round(np.arange(0, 0.301, 0.02), 2)
RANDOM_RUNS = 5


def robustness(g, rng) -> dict:
    n0 = g.vcount()
    order = np.argsort(-np.array(g.degree()), kind="stable")
    out = {"fraction_removed": STEPS.tolist(), "targeted": [], "random": []}
    for f in STEPS:
        k = int(np.rint(f * n0))
        h = g.copy()
        h.delete_vertices(order[:k].tolist())
        out["targeted"].append(max(h.connected_components().sizes(), default=0) / n0)
    for f in STEPS:
        k = int(np.rint(f * n0))
        vals = []
        for _ in range(RANDOM_RUNS):
            h = g.copy()
            h.delete_vertices(rng.choice(n0, k, replace=False).tolist())
            vals.append(max(h.connected_components().sizes(), default=0) / n0)
        out["random"].append(float(np.mean(vals)))
    gc = lambda xs, f: xs[list(STEPS).index(f)]
    out["giant_at_10pct"] = {"targeted": gc(out["targeted"], 0.1), "random": gc(out["random"], 0.1)}
    return out


def run() -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 7)
    g = core_graph()
    name = c.name_of()
    deg = np.array(g.degree())
    pr = np.array(g.pagerank(damping=0.85))
    G = nx.Graph()
    G.add_nodes_from(range(g.vcount()))
    G.add_edges_from(g.get_edgelist())
    bt = nx.betweenness_centrality(G, k=K_SAMPLE, seed=c.SEED, normalized=True)
    btw = np.array([bt[i] for i in range(g.vcount())])
    df = pl.DataFrame({"id": g.vs["name"], "type": g.vs["type"], "degree": deg, "pagerank": pr, "betweenness": btw}) \
        .with_columns(pl.col("id").replace_strict(name, default=None).alias("name"))
    df.write_parquet(c.NETSCI / "centrality.parquet")
    top = {}
    for t in ("gene", "disease", "drug"):
        sub = df.filter(pl.col("type") == t)
        top[t] = {m: sub.sort(m, descending=True).head(10).select("id", "name", m).to_dicts()
                  for m in ("degree", "pagerank", "betweenness")}
    # rank agreement between metrics per type
    agree = {}
    for t in ("gene", "disease", "drug"):
        sub = df.filter(pl.col("type") == t)
        agree[t] = {f"{a}~{b}": float(sub.select(pl.corr(a, b, method="spearman")).item())
                    for a, b in (("degree", "pagerank"), ("degree", "betweenness"), ("pagerank", "betweenness"))}
    rob_core = robustness(g, rng)
    rob_ppi = robustness(c.interactome().g, rng)
    stats = {
        "graph": {"predicates": KEEP, "nodes": g.vcount(), "edges": g.ecount(),
                  "nodes_by_type": dict(df.group_by("type").len().sort("type").iter_rows())},
        "betweenness_samples": K_SAMPLE, "top": top, "spearman_between_metrics": agree,
        "robustness_core_graph": rob_core, "robustness_interactome": rob_ppi,
        "seconds": round(time.time() - t0, 1),
    }
    c.write_json("centrality", stats)
    figure(rob_core, rob_ppi)
    summary(stats)
    return stats


def figure(core: dict, ppi: dict) -> None:
    fig, axes = new_fig(1, 2, (10.5, 3.8))
    for ax, r, title in ((axes[0], core, "Core disease knowledge graph"), (axes[1], ppi, "Protein interactome")):
        x = np.array(r["fraction_removed"]) * 100
        ax.plot(x, r["random"], color=CATEGORICAL[0], marker="o", markersize=3.5)
        ax.plot(x, r["targeted"], color=CATEGORICAL[1], marker="o", markersize=3.5)
        ax.text(x[-1], r["random"][-1], "  random failure", va="center", fontsize=8, color=TEXT)
        ax.text(x[-1], r["targeted"][-1], "  hub attack", va="center", fontsize=8, color=TEXT)
        ax.set_xlim(0, x[-1] * 1.32)
        ax.set_xticks(np.arange(0, x[-1] + 1, 5))
        ax.set_ylim(0, 1.02)
        ax.set_xlabel("% of nodes removed")
        ax.set_title(title, loc="left", fontsize=10, color=TEXT)
    axes[0].set_ylabel("giant component (share of original nodes)")
    finish(fig, FIGURES / "robustness.png", "Hub attack = highest initial degree first; random = mean of 5 runs. "
           "Source: reports/netsci/centrality.json")


def summary(s: dict) -> None:
    def lst(t, m):
        return ", ".join(r["name"] or r["id"] for r in s["top"][t][m][:8])
    rc, rp = s["robustness_core_graph"]["giant_at_10pct"], s["robustness_interactome"]["giant_at_10pct"]
    (c.NETSCI / "centrality.md").write_text(f"""# Centrality and robustness

**Finding.** Both networks are robust to random failure and fragile to hub attack. Removing 10% of
nodes at random leaves a giant component of {100 * rc['random']:.0f}% of the core knowledge graph
({100 * rp['random']:.0f}% of the interactome); removing the 10% best-connected nodes leaves
{100 * rc['targeted']:.0f}% ({100 * rp['targeted']:.0f}%).

| Type | top by PageRank | top by betweenness (sampled) |
|---|---|---|
| genes | {lst('gene', 'pagerank')} | {lst('gene', 'betweenness')} |
| diseases | {lst('disease', 'pagerank')} | {lst('disease', 'betweenness')} |
| drugs | {lst('drug', 'pagerank')} | {lst('drug', 'betweenness')} |

**Method.** Core graph: {s['graph']['nodes']:,} nodes, {s['graph']['edges']:,} edges from
{', '.join(s['graph']['predicates'])} (selection and reasons in `dig/netsci/core_graph.py`). PageRank
(d = 0.85); betweenness estimated from {s['betweenness_samples']} sampled sources (Brandes & Pich 2007);
attack tolerance after Albert et al., *Nature* 2000.

**Caveats.** Centrality measures annotation, not importance: a gene is a hub because it is
well studied and well curated. Disease hubs are often broad or syndromic entries with many
phenotype annotations. Sampled betweenness is an estimate; ranks beyond the top few are noisy.
""")


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: v for k, v in out.items() if k not in ("top",)}, indent=2)[:3000])
