"""Graph embeddings, gene-disease link prediction, and a UMAP of disease space.

Grover A, Leskovec J. node2vec: scalable feature learning for networks. KDD 2016.
Perozzi B, Al-Rfou R, Skiena S. DeepWalk. KDD 2014.   (node2vec with p = q = 1 is DeepWalk)
Adamic LA, Adar E. Friends and neighbors on the web. Soc Networks 25:211 (2003).
McInnes L, Healy J, Melville J. UMAP. arXiv:1802.03426 (2018).

Embedding: uniform random walks on the core biological graph (dig/netsci/core_graph.py),
WALKS_PER_NODE x WALK_LENGTH, then skip-gram word2vec (gensim). That is node2vec with p = q = 1;
the biased p/q walk library (pecanpy) does not support NumPy 2.

Link prediction (curated CAUSED_BY_GENE):
  * hold out 10% of disease-gene pairs; remove every direct edge between held-out pairs from the
    training graph (CAUSED_BY_GENE and GWAS_LOCUS alike) before walking;
  * test negatives, two kinds, same count as positives:
      uniform    gene drawn uniformly from genes in the graph
      popularity gene drawn in proportion to its number of curated disease links (removes the
                 'famous gene' shortcut that inflates scores against uniform negatives)
  * scorers: cosine(disease, gene); logistic regression on the Hadamard product (trained on the
    training pairs vs uniform negatives); Adamic-Adar on the training graph as the baseline.
Final embeddings are retrained on the full core graph for the UMAP and for predictions/.
Predicted links are written only to predictions/ and never enter the curated graph.
"""
from __future__ import annotations

import json
import time

import numpy as np
import polars as pl
from gensim.models import Word2Vec
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from ..config import FIGURES, PREDICTIONS
from . import common as c
from .core_graph import core_edges
from .plotstyle import BLUE, GRAY, TEXT, finish, new_fig

DIM, WALKS_PER_NODE, WALK_LENGTH, WINDOW = 64, 10, 40, 5
TEST_FRAC = 0.10
TOP_K_PRED = 20
LABEL = "predicted link: hypothesis, not curated evidence"


def _graph(edges: pl.DataFrame):
    import igraph as ig
    g = ig.Graph.TupleList(edges.select("subject", "object").iter_rows(), directed=False)
    g.simplify()
    return g


def embed(g, seed: int) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    names = g.vs["name"]
    walks = []
    for _ in range(WALKS_PER_NODE):
        for v in rng.permutation(g.vcount()):
            if g.degree(v) == 0:
                continue
            w = g.random_walk(int(v), WALK_LENGTH)
            walks.append([names[i] for i in w])
    model = Word2Vec(walks, vector_size=DIM, window=WINDOW, min_count=0, sg=1, negative=5, workers=8,
                     epochs=1, seed=seed)
    return {n: model.wv[n] for n in names}


def adamic_adar(g, pairs: list[tuple[str, str]]) -> np.ndarray:
    idx = {n: i for i, n in enumerate(g.vs["name"])}
    nb = [set(x) for x in g.neighborhood(mindist=1)]
    logdeg = np.log(np.maximum(np.array(g.degree()), 2))
    out = np.zeros(len(pairs))
    for k, (a, b) in enumerate(pairs):
        i, j = idx.get(a), idx.get(b)
        if i is None or j is None:
            continue
        out[k] = sum(1 / logdeg[w] for w in nb[i] & nb[j])
    return out


def _cos(E, pairs):
    a = np.stack([E[x] for x, _ in pairs])
    b = np.stack([E[y] for _, y in pairs])
    return (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1))


def _had(E, pairs):
    return np.stack([E[x] * E[y] for x, y in pairs])


def run() -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 8)
    E_all = core_edges()
    pos = E_all.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object").unique()
    pos_list = list(pos.iter_rows())
    perm = rng.permutation(len(pos_list))
    n_test = int(TEST_FRAC * len(pos_list))
    test = [pos_list[i] for i in perm[:n_test]]
    train_pos = [pos_list[i] for i in perm[n_test:]]
    test_set = set(test)
    keep = [(s, o) not in test_set for s, o in E_all.select("subject", "object").iter_rows()]
    train_edges = E_all.filter(pl.Series(keep))
    g_train = _graph(train_edges)
    present = set(g_train.vs["name"])
    test = [(d, x) for d, x in test if d in present and x in present]

    genes = sorted({n for n in present if n.startswith("ENSG")})
    known = set(pos_list)
    diseases_test = [d for d, _ in test]
    gene_pop = pos.group_by("object").len()
    pop = {gn: n for gn, n in gene_pop.iter_rows() if gn in present}
    pop_genes, pop_w = list(pop), np.array(list(pop.values()), dtype=float)
    pop_w /= pop_w.sum()

    def negatives(kind):
        out = []
        while len(out) < len(test):
            d = diseases_test[rng.integers(len(diseases_test))]
            gname = genes[rng.integers(len(genes))] if kind == "uniform" else pop_genes[rng.choice(len(pop_genes), p=pop_w)]
            if (d, gname) not in known:
                out.append((d, gname))
        return out
    neg = {"uniform": negatives("uniform"), "popularity": negatives("popularity")}

    t_emb = time.time()
    E = embed(g_train, c.SEED)
    t_emb = time.time() - t_emb
    # LR on Hadamard features: training positives vs uniform random negatives
    tr_neg = []
    while len(tr_neg) < len(train_pos):
        d = train_pos[rng.integers(len(train_pos))][0]
        gname = genes[rng.integers(len(genes))]
        if (d, gname) not in known:
            tr_neg.append((d, gname))
    tr = [(d, x) for d, x in train_pos if d in E and x in E]
    X = np.vstack([_had(E, tr), _had(E, tr_neg)])
    y = np.r_[np.ones(len(tr)), np.zeros(len(tr_neg))]
    clf = LogisticRegression(max_iter=2000).fit(X, y)

    results = {}
    for kind, ng in neg.items():
        pairs = test + ng
        yy = np.r_[np.ones(len(test)), np.zeros(len(ng))]
        scores = {"embedding_cosine": _cos(E, pairs), "embedding_logreg": clf.predict_proba(_had(E, pairs))[:, 1],
                  "adamic_adar": adamic_adar(g_train, pairs)}
        results[kind] = {m: {"auroc": float(roc_auc_score(yy, s)), "auprc": float(average_precision_score(yy, s))}
                         for m, s in scores.items()}

    # final embeddings on the full core graph -> UMAP + predictions
    g_full = _graph(E_all)
    E_full = embed(g_full, c.SEED + 1)
    emb_df = pl.DataFrame({"id": list(E_full), "vector": [v.tolist() for v in E_full.values()]})
    emb_df.write_parquet(c.NETSCI / "embeddings.parquet")
    um = umap_diseases(E_full)
    preds = predict(E_full, clf, known)
    stats = {
        "method": "node2vec p=q=1 (DeepWalk) + skip-gram; logistic regression on Hadamard features; Adamic-Adar baseline",
        "params": {"dim": DIM, "walks_per_node": WALKS_PER_NODE, "walk_length": WALK_LENGTH, "window": WINDOW},
        "graph": {"nodes": g_full.vcount(), "edges": g_full.ecount()},
        "positives": len(pos_list), "test_positives": len(test), "results": results,
        "umap_diseases": um, "predictions": preds, "label": LABEL,
        "seconds_embedding": round(t_emb, 1), "seconds": round(time.time() - t0, 1),
    }
    c.write_json("embeddings", stats)
    figure(results)
    summary(stats)
    return stats


def predict(E, clf, known) -> dict:
    """Top-K new genes for each analysis disease; written to predictions/, never to the graph."""
    diseases = [d for d in c.analysis_diseases() if d in E]
    genes = [n for n in E if n.startswith("ENSG")]
    Gm = np.stack([E[x] for x in genes])
    excl = set(known)
    e = c.edges().filter(pl.col("predicate").is_in(["GWAS_LOCUS", "ASSOCIATED_WITH_GENE"])
                         & pl.col("evidence_type").is_in(["curated", "statistical"]))
    excl |= set(e.select("subject", "object").iter_rows())
    name = c.name_of()
    rows = []
    for d in diseases:
        p = clf.predict_proba(Gm * E[d])[:, 1]
        rank = 0
        for i in np.argsort(-p):
            if (d, genes[i]) in excl:
                continue
            rank += 1
            rows.append({"disease": d, "disease_name": name.get(d), "gene": genes[i], "gene_name": name.get(genes[i]),
                         "score": float(p[i]), "rank": rank})
            if rank == TOP_K_PRED:
                break
    df = pl.DataFrame(rows).with_columns(pl.lit(LABEL).alias("label"),
                                         pl.lit("node2vec(p=q=1) + logistic regression").alias("method"))
    PREDICTIONS.mkdir(exist_ok=True)
    df.write_parquet(PREDICTIONS / "gene_disease_link_predictions.parquet")
    return {"diseases": len(diseases), "rows": df.height, "top_k": TOP_K_PRED,
            "file": "predictions/gene_disease_link_predictions.parquet"}


def umap_diseases(E) -> dict:
    import umap
    meta = c.disease_meta()
    ids = [d for d in meta["id"] if d in E]
    X = np.stack([E[d] for d in ids])
    xy = umap.UMAP(n_neighbors=30, min_dist=0.1, metric="cosine", random_state=c.SEED).fit_transform(X)
    df = pl.DataFrame({"id": ids, "x": xy[:, 0], "y": xy[:, 1]}).join(meta, on="id", how="left")
    df.write_parquet(c.NETSCI / "umap_diseases.parquet")
    umap_figure(df)
    # how well do embeddings separate categories? kNN purity in embedding space
    from sklearn.neighbors import NearestNeighbors
    lab = df["top_category"].to_numpy()
    nn = NearestNeighbors(n_neighbors=11, metric="cosine").fit(X)
    _, ind = nn.kneighbors(X)
    purity = float((lab[ind[:, 1:]] == lab[:, None]).mean())
    counts = df.group_by("top_category").len()["len"].to_numpy()
    chance = float(((counts / counts.sum()) ** 2).sum())
    return {"diseases": len(ids), "knn10_same_category": round(purity, 4), "chance_same_category": round(chance, 4)}


def umap_figure(df: pl.DataFrame) -> None:
    """Small multiples: one MONDO category highlighted per panel (scatter forms cap colour at 3
    series, so categories are faceted, not painted). View clipped to the 1st-99th percentile."""
    x, y = df["x"].to_numpy(), df["y"].to_numpy()
    (x0, x1), (y0, y1) = np.percentile(x, [1, 99]), np.percentile(y, [1, 99])
    px, py = 0.08 * (x1 - x0), 0.08 * (y1 - y0)
    cats = df.group_by("top_category").len().sort("len", descending=True)
    cats = [k for k in cats["top_category"] if k != "other"][:6]
    fig, axes = new_fig(2, 3, (11, 7))
    for ax, cat in zip(axes.ravel(), cats):
        m = (df["top_category"] == cat).to_numpy()
        ax.scatter(x[~m], y[~m], s=1.5, color=GRAY, alpha=0.35, linewidths=0)
        ax.scatter(x[m], y[m], s=2.5, color=BLUE, linewidths=0)
        ax.set_xlim(x0 - px, x1 + px)
        ax.set_ylim(y0 - py, y1 + py)
        ax.set_title(f"{cat.replace('_', ' ')} (n={int(m.sum()):,})", loc="left", fontsize=9, color=TEXT)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.grid(False)
    finish(fig, FIGURES / "umap_diseases.png",
           f"UMAP of {len(x):,} disease embeddings (node2vec p=q=1 on the core graph, no MONDO hierarchy edges); "
           "one category per panel; view clipped to the 1st-99th percentile. Source: reports/netsci/umap_diseases.parquet")


def figure(results: dict) -> None:
    labels = {"embedding_logreg": "node2vec + logistic regression", "embedding_cosine": "node2vec cosine",
              "adamic_adar": "Adamic-Adar (baseline)"}
    fig, axes = new_fig(1, 2, (10.5, 3.4))
    for ax, kind in zip(axes, ("uniform", "popularity")):
        ms = list(labels)
        v = [results[kind][m]["auroc"] for m in ms]
        ax.barh([labels[m] for m in ms], v, color=[BLUE, BLUE, GRAY], height=0.55)
        for y, x in enumerate(v):
            ax.text(x, y, f"  {x:.3f}", va="center", fontsize=8, color=TEXT)
        ax.axvline(0.5, color=GRAY, lw=1, ls="--")
        ax.text(0.5, len(ms) - 0.45, " chance", fontsize=7.5, color=GRAY, va="bottom")
        ax.set_xlim(0, 1.08)
        ax.invert_yaxis()
        ax.grid(axis="y", visible=False)
        ax.set_xlabel("AUROC on held-out curated gene-disease links")
        ax.set_title({"uniform": "vs random genes", "popularity": "vs popularity-matched genes (harder)"}[kind],
                     loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "link_prediction.png", "10% of curated links held out. Source: reports/netsci/embeddings.json")


def summary(s: dict) -> None:
    r = s["results"]
    rows = "\n".join(f"| {m} | {r['uniform'][m]['auroc']:.3f} / {r['uniform'][m]['auprc']:.3f} | "
                     f"{r['popularity'][m]['auroc']:.3f} / {r['popularity'][m]['auprc']:.3f} |" for m in r["uniform"])
    u = s["umap_diseases"]
    (c.NETSCI / "embeddings.md").write_text(f"""# Embeddings and link prediction

**Finding.** Held-out curated gene-disease links are recovered with AUROC
{r['uniform']['embedding_logreg']['auroc']:.3f} against random genes and
{r['popularity']['embedding_logreg']['auroc']:.3f} against popularity-matched genes
(Adamic-Adar baseline: {r['uniform']['adamic_adar']['auroc']:.3f} / {r['popularity']['adamic_adar']['auroc']:.3f}).
In embedding space, {100 * u['knn10_same_category']:.0f}% of each disease's 10 nearest neighbours share its MONDO
top-level category (chance: {100 * u['chance_same_category']:.0f}%), although no MONDO hierarchy edge was used.

| Scorer | AUROC / AUPRC vs random genes | AUROC / AUPRC vs popularity-matched genes |
|---|---|---|
{rows}

{s['test_positives']:,} held-out positives of {s['positives']:,}; equal numbers of negatives.
Predictions: top {s['predictions']['top_k']} new genes for each of {s['predictions']['diseases']:,} diseases in
`{s['predictions']['file']}`, labelled "{s['label']}". They never enter the curated graph.

**Method.** node2vec with p = q = 1 (equivalent to DeepWalk; Grover & Leskovec 2016, Perozzi et al.
2014), {s['params']['walks_per_node']} walks x {s['params']['walk_length']} steps per node, {s['params']['dim']}-d skip-gram.
Graph: {s['graph']['nodes']:,} nodes, {s['graph']['edges']:,} edges (see `dig/netsci/core_graph.py`).
Every direct edge between held-out pairs is removed from the training graph.

**Caveats.** Literature bias: well-studied genes have more edges and are easier to predict,
which is why the popularity-matched benchmark is the more honest number. A held-out pair can
still be bridged through siblings (e.g. the same gene linked to a subtype). Predicted links
are hypotheses for follow-up, not evidence.
""")


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: v for k, v in out.items()}, indent=2))
