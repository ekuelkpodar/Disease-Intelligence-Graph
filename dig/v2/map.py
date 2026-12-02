"""The Map (Phase 3): a fused disease embedding, labelled regions, per-disease overlays, and the statistical audit
of the disease-disease projections (2C) that the Map's backbone slider exposes.

Fused embedding (2D, Kellis "geometry of meaning"): three blocks per disease, each L2-normalised, concatenated,
reduced by PCA to 50 dimensions, then UMAP to 2-D:
  graph       node2vec (v1, 64-d; core graph without the MONDO hierarchy)
  text        v3 (Phase 5a): PubMedBERT sentence embedding (NeuML/pubmedbert-base-embeddings, local, pinned) of the
              MONDO name, synonyms and definition, PCA to 64-d. Falls back to TF-IDF + truncated SVD (64-d) when
              the encoder cache is absent; TF-IDF is always evaluated as an ablation ("text_tfidf").
  phenotype   IDF-weighted HPO profile (true-path propagated), truncated SVD to 32-d
Evaluated on held-out structure: does a disease's 10 nearest neighbours share curated genes (biology) or a MONDO
top category (taxonomy)? Text sees disease names, so it is expected to win on taxonomy; that is a leak, not insight.

Regions: Leiden (modularity, fixed seed) on the 15-NN graph of the fused embedding. Each region is labelled with its
dominant MONDO top category and its most enriched Reactome pathway (hypergeometric over the member diseases'
curated + GWAS genes, pathways of 10-300 genes, >= 3 hits, BH-FDR over all region x pathway tests).

Projection audit (2C): for the shared-gene and shared-drug projections an overlap p-value (hypergeometric) with
BH-FDR, and for every projection the disparity-filter alpha of each edge (Serrano 2009). The Map's slider filters
edges by alpha; this module reports how a downstream task changes with the threshold.
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict

import igraph as ig
import leidenalg
import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.stats import hypergeom
from sklearn.decomposition import PCA, TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import roc_auc_score
from sklearn.neighbors import NearestNeighbors

from ..config import FIGURES, PROCESSED, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
from . import common as c

K_NN = 15
ALPHAS = [0.01, 0.05, 0.1, 0.2, 0.5, 1.0]
UNDERSTUDIED_Q = 0.25


def unit(M: np.ndarray) -> np.ndarray:
    return M / np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-12)


# ------------------------------------------------------------------ embedding blocks
def blocks(ids: list[str]) -> dict[str, np.ndarray]:
    emb = pl.read_parquet(nc.NETSCI / "embeddings.parquet").filter(pl.col("id").is_in(ids))
    vec = dict(zip(emb["id"], emb["vector"]))
    G = np.stack([np.asarray(vec[d], dtype=float) for d in ids])
    T_tfidf = tfidf_block(ids)
    T = T_tfidf
    try:  # v3 Phase 5a: a biomedical sentence encoder replaces TF-IDF when its cache exists (TF-IDF kept as ablation)
        from ..v3 import text as tx
        if tx.path("disease").exists():
            E, has = tx.matrix("disease", ids)
            T = PCA(64, random_state=c.SEED).fit_transform(E) * has[:, None]
    except ImportError:
        pass
    # phenotypes: HPO propagated up the HPO hierarchy (as in separation.py)
    e = nc.edges()
    par = defaultdict(list)
    for a, b in e.filter(pl.col("predicate") == "PHENOTYPE_IS_A").select("subject", "object").iter_rows():
        par[a].append(b)
    memo: dict[str, set] = {}

    def up(t):
        if t not in memo:
            s = {t}
            for p in par.get(t, ()):
                s |= up(p)
            memo[t] = s
        return memo[t]
    prof = defaultdict(set)
    want = set(ids)
    for d, t in e.filter(pl.col("predicate") == "HAS_PHENOTYPE").select("subject", "object").iter_rows():
        if d in want:
            prof[d] |= up(t)
    vocab = {t: i for i, t in enumerate(sorted({t for s in prof.values() for t in s}))}
    rows, cols = [], []
    pos = {d: i for i, d in enumerate(ids)}
    for d, s in prof.items():
        for t in s:
            rows.append(pos[d])
            cols.append(vocab[t])
    P = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(ids), len(vocab)))
    idf = np.log(len(ids) / np.maximum(np.asarray((P > 0).sum(0)).ravel(), 1))
    Ph = TruncatedSVD(32, random_state=c.SEED).fit_transform(P @ sp.diags(idf))
    has_ph = np.asarray(P.sum(1)).ravel() > 0
    out = {"graph": unit(G), "text": unit(T), "phenotype": unit(Ph) * has_ph[:, None]}
    out["fused"] = PCA(50, random_state=c.SEED).fit_transform(np.hstack([out["graph"], out["text"], out["phenotype"]]))
    if T is not T_tfidf:
        out["text_tfidf"] = unit(T_tfidf)  # ablation only; not part of the fused embedding
    return out


def tfidf_block(ids: list[str]) -> np.ndarray:
    """TF-IDF (1-2 grams) of MONDO name + synonyms + definition, truncated SVD to 64-d."""
    nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name", "synonyms", "definition"])
    txt = {r["id"]: " ".join([r["name"] or "", " ".join(r["synonyms"] or []), r["definition"] or ""]) for r in nd.iter_rows(named=True)}
    tf = TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True, stop_words="english")
    X = tf.fit_transform([txt.get(d, "") for d in ids])
    return unit(TruncatedSVD(64, random_state=c.SEED).fit_transform(X))


def evaluate(ids: list[str], B: dict[str, np.ndarray], genes: dict[str, set], cat: dict[str, str]) -> dict:
    res = {}
    has_g = np.array([len(genes.get(d, ())) > 0 for d in ids])
    gl = [genes.get(d, set()) for d in ids]
    cats = [cat.get(d) for d in ids]
    rng = np.random.default_rng(c.SEED)
    # disease pairs sharing >= 1 curated gene vs random pairs: AUROC of cosine similarity
    by_gene = defaultdict(list)
    for i, s in enumerate(gl):
        for g in s:
            by_gene[g].append(i)
    pos = set()
    for v in by_gene.values():
        if 2 <= len(v) <= 50:
            for a in range(len(v)):
                for b in range(a + 1, len(v)):
                    pos.add((v[a], v[b]))
    pos = list(pos)
    pos = [pos[i] for i in rng.choice(len(pos), min(20000, len(pos)), replace=False)]
    pset = set(pos)
    cand = np.flatnonzero(has_g)
    neg = []
    while len(neg) < len(pos):
        a, b = rng.choice(cand, 2, replace=False)
        if (min(a, b), max(a, b)) not in pset:
            neg.append((a, b))
    for k, M in B.items():
        U = unit(M)
        nn = NearestNeighbors(n_neighbors=11, metric="cosine").fit(U)
        _, idx = nn.kneighbors(U)
        idx = idx[:, 1:]
        share = np.mean([np.mean([bool(gl[i] & gl[j]) for j in idx[i]]) for i in np.flatnonzero(has_g)])
        same = np.mean([np.mean([cats[i] == cats[j] for j in idx[i]]) for i in range(len(ids))])
        sp_ = np.array([U[a] @ U[b] for a, b in pos])
        sn_ = np.array([U[a] @ U[b] for a, b in neg])
        y = np.r_[np.ones(len(pos)), np.zeros(len(neg))]
        res[k] = {"knn10_share_gene": float(share), "knn10_same_category": float(same),
                  "auroc_shared_gene_pairs": float(roc_auc_score(y, np.r_[sp_, sn_]))}
    return res


# ------------------------------------------------------------------ regions
def regions(ids, F, xy, genes_all: dict[str, set], cat: dict[str, str]) -> tuple[np.ndarray, list[dict]]:
    nn = NearestNeighbors(n_neighbors=K_NN + 1, metric="cosine").fit(unit(F))
    dist, idx = nn.kneighbors(unit(F))
    edges = {(min(i, j), max(i, j)): 1 - d for i in range(len(ids)) for j, d in zip(idx[i, 1:], dist[i, 1:])}
    g = ig.Graph(n=len(ids), edges=list(edges), edge_attrs={"weight": list(edges.values())})
    part = leidenalg.find_partition(g, leidenalg.ModularityVertexPartition, weights="weight", seed=c.SEED)
    memb = np.array(part.membership)
    return memb, label_groups(ids, memb, xy, genes_all, cat)


def label_groups(ids, memb, xy, genes_all: dict[str, set], cat: dict[str, str], min_size: int = 1) -> list[dict]:
    # pathway enrichment per region
    pw = nc.edges().filter(pl.col("predicate") == "PARTICIPATES_IN").select("subject", "object")
    pgenes = defaultdict(set)
    for gname, p in pw.iter_rows():
        pgenes[p].add(gname)
    universe = set().union(*genes_all.values())
    pgenes = {p: s & universe for p, s in pgenes.items() if 10 <= len(s & universe) <= 300}
    name = nc.name_of()
    N = len(universe)
    tests, info = [], []
    for r in range(memb.max() + 1):
        mem = np.flatnonzero(memb == r)
        if len(mem) < min_size:
            continue
        gs = set().union(*(genes_all.get(ids[i], set()) for i in mem))
        cc = Counter(cat.get(ids[i]) for i in mem)
        top_cat, n_cat = cc.most_common(1)[0]
        best = []
        if len(gs) >= 5:
            for p, s in pgenes.items():
                k = len(gs & s)
                if k >= 3:
                    best.append((hypergeom.sf(k - 1, N, len(s), len(gs)), p, k))
        tests += [b[0] for b in best]
        best.sort()
        info.append({"id": r, "size": len(mem), "category": top_cat, "category_share": n_cat / len(mem),
                     "x": float(np.median(xy[mem, 0])), "y": float(np.median(xy[mem, 1])), "genes": len(gs),
                     "_best": best[:15]})
    q = nc.bh_fdr(np.array(tests)) if tests else np.array([])
    pmin = {p: qq for p, qq in zip(tests, q)}  # p -> q (monotone, ties fine)
    # distinctive labels: each region takes its best significant pathway that a larger region has not already used
    # (broad GWAS-driven pathways would otherwise label many unrelated regions)
    used: set[str] = set()
    for r in sorted(info, key=lambda x: -x["size"]):
        top = [(name.get(pid, pid), k, float(pmin.get(p, 1.0))) for p, pid, k in r.pop("_best")]
        sig = [t for t in top if t[2] < 0.05]
        pick = next((t for t in sig if t[0] not in used), None)
        r["pathway"] = pick[0] if pick else None
        if pick:
            used.add(pick[0])
        r["pathways"] = [{"name": n, "hits": k, "q": qq} for n, k, qq in top[:3]]
        r["label"] = f"{(r['category'] or 'other').replace('_', ' ')}" + (f" · {r['pathway']}" if r["pathway"] else "")
    return info


# ------------------------------------------------------------------ projection audit
def disparity_alpha(a: np.ndarray, b: np.ndarray, w: np.ndarray) -> np.ndarray:
    nodes, inv = np.unique(np.r_[a, b], return_inverse=True)
    ia, ib = inv[: len(a)], inv[len(a):]
    k = np.bincount(ia, minlength=len(nodes)) + np.bincount(ib, minlength=len(nodes))
    s = np.bincount(ia, weights=w, minlength=len(nodes)) + np.bincount(ib, weights=w, minlength=len(nodes))

    def al(i):
        return np.where(k[i] > 1, (1 - w / s[i]) ** np.maximum(k[i] - 1, 1), 1.0)
    return np.minimum(al(ia), al(ib))


def projection_audit(sets: dict[str, dict[str, set]]) -> dict[str, pl.DataFrame]:
    out = {}
    for layer in ("genes", "drugs", "symptoms"):
        p = pl.read_parquet(nc.NETSCI / f"projection_{layer}.parquet")
        a, b, w = p["a"].to_numpy(), p["b"].to_numpy(), p["weight"].to_numpy().astype(float)
        alpha = disparity_alpha(a, b, w)
        q = np.full(len(a), np.nan)
        if layer in sets:
            S = sets[layer]
            N = len(set().union(*S.values()))
            pv = np.array([hypergeom.sf(int(k) - 1, N, len(S.get(x, ())), len(S.get(y, ()))) for x, y, k in zip(a, b, w)])
            q = nc.bh_fdr(pv)
        out[layer] = p.with_columns(pl.Series("alpha", alpha), pl.Series("q", q))
    return out


def sweep(aud: dict[str, pl.DataFrame], drugs: dict[str, set], comorb: set[tuple[str, str]]) -> list[dict]:
    """How well do kept shared-gene edges predict a shared approved drug, or clinical comorbidity?"""
    rows = []
    e = aud["genes"]
    for al in ALPHAS:
        k = e.filter(pl.col("alpha") <= al) if al < 1 else e
        pairs = list(zip(k["a"], k["b"]))
        shd = np.array([bool(drugs.get(x, set()) & drugs.get(y, set())) for x, y in pairs]) if pairs else np.array([])
        both_cm = [(x, y) for x, y in pairs if x in comorb_nodes and y in comorb_nodes] if pairs else []
        cm = np.array([(min(x, y), max(x, y)) in comorb for x, y in both_cm]) if both_cm else np.array([])
        rows.append({"alpha": al, "edges": len(pairs), "diseases": len(set(k["a"]) | set(k["b"])),
                     "fdr_significant": int((k["q"] < 0.05).sum()),
                     "precision_shared_drug": float(shd.mean()) if len(shd) else None,
                     "shared_drug_pairs": int(shd.sum()) if len(shd) else 0,
                     "precision_comorbid": float(cm.mean()) if len(cm) else None, "comorbid_testable_edges": len(cm)})
    return rows


comorb_nodes: set[str] = set()


def layout(a: list[str], b: list[str], w: np.ndarray, seed: int) -> tuple[list[str], np.ndarray]:
    g = ig.Graph.TupleList(zip(a, b, w), directed=False, weights=True)
    import random
    random.seed(seed)
    np.random.seed(seed)
    ig.set_random_number_generator(random)
    xy = pack_components(g)
    return g.vs["name"], (xy - xy.mean(0)) / (xy.std(0) + 1e-9)


def pack_components(g: ig.Graph, pad: float = 0.6) -> np.ndarray:
    """Lay out each connected component on its own (DrL for >= 1000 nodes, Fruchterman-Reingold below), scale it to
    a disc of radius ~sqrt(size), then shelf-pack the discs largest first. A single DrL run over a fragmented graph
    (the multiplex layer has 571 components) flings the small components into a ring and crushes the big ones."""
    xy = np.zeros((g.vcount(), 2))
    comps = sorted(g.connected_components(), key=len, reverse=True)
    placed = []
    for mem in comps:
        sub = g.subgraph(mem)
        if len(mem) == 1:
            p = np.zeros((1, 2))
        else:
            p = np.array((sub.layout_drl(weights="weight") if len(mem) >= 1000 else
                          sub.layout_fruchterman_reingold(weights="weight", niter=500)).coords)
            p = p - p.mean(0)
            # scale by the 90th-percentile radius (DrL leaves a few far outliers), then pull outliers in
            d = np.linalg.norm(p, axis=1)
            p = p / (np.percentile(d, 90) + 1e-9)
            d = np.linalg.norm(p, axis=1, keepdims=True)
            p = np.where(d > 1.15, p / d * 1.15, p) * np.sqrt(len(mem))
        placed.append((mem, p, 1.15 * max(np.sqrt(len(mem)), 0.5) + pad))
    width = 1.15 * np.sqrt(sum((2 * r) ** 2 for _, _, r in placed))
    x = y = row_h = 0.0
    for mem, p, r in placed:
        if x > 0 and x + 2 * r > width:
            x, y, row_h = 0.0, y + row_h, 0.0
        xy[mem] = p + [x + r, -(y + r)]
        x += 2 * r
        row_h = max(row_h, 2 * r)
    return xy


def network_layers(aud: dict[str, pl.DataFrame], genes_all, cat) -> dict:
    """Layouts, labelled Leiden communities and per-edge alpha/q for the Map's network mode. Layout and communities use
    edges with alpha <= LAYOUT_ALPHA (capped to the 15 strongest per disease), so the slider never moves nodes."""
    out = {}
    layers = dict(aud)
    cp = c.V2 / "comorbidity_pairs.parquet"
    if cp.exists():
        mp = pl.read_parquet(c.V2 / "icd10_mondo_map.parquet").filter(pl.col("match") == "exact")
        i2m = defaultdict(list)
        for icd, m, _ in mp.iter_rows():
            i2m[icd].append(m)
        rows = []
        for a, b, both, orr, q in pl.read_parquet(cp).select("i", "j", "both", "or_mh", "q").iter_rows():
            for x in i2m.get(a, ()):
                for y in i2m.get(b, ()):
                    if x != y:
                        rows.append((min(x, y), max(x, y), float(both), float(orr), float(q)))
        cm = pl.DataFrame(rows, schema=["a", "b", "weight", "or", "q"], orient="row").unique(["a", "b"], keep="first", maintain_order=True).sort("a", "b")
        cm = cm.with_columns(pl.Series("alpha", disparity_alpha(cm["a"].to_numpy(), cm["b"].to_numpy(), cm["weight"].to_numpy())))
        layers["comorbidity"] = cm
    layers["multiplex"] = multiplex_layer(layers)
    for k, df in layers.items():
        lay = df.filter(pl.col("alpha") <= LAYOUT_ALPHA[k])
        both = pl.concat([lay.select("a", "b", "weight"), lay.select(pl.col("b").alias("a"), pl.col("a").alias("b"), "weight")])
        top = both.sort("weight", descending=True, maintain_order=True).group_by("a", maintain_order=True).head(15)
        top = top.with_columns(pl.min_horizontal("a", "b").alias("x"), pl.max_horizontal("a", "b").alias("y")).unique(["x", "y"], keep="first", maintain_order=True).sort("x", "y")  # fixed order -> reproducible Leiden
        names, xy = layout(top["x"].to_list(), top["y"].to_list(), top["weight"].to_numpy().astype(float), c.SEED)
        pos = {n: i for i, n in enumerate(names)}
        g = ig.Graph(n=len(names), edges=[(pos[a], pos[b]) for a, b in zip(top["x"], top["y"])],
                     edge_attrs={"weight": top["weight"].to_list()})
        memb = np.array(leidenalg.find_partition(g, leidenalg.ModularityVertexPartition, weights="weight", seed=c.SEED).membership)
        groups = label_groups(names, memb, xy, genes_all, cat, min_size=10)
        keep = df.filter(pl.col("a").is_in(names) & pl.col("b").is_in(names))
        ship_max = SHIP_ALPHA.get(k, 1.0)
        keep = keep.filter(pl.col("alpha") <= ship_max)  # symptoms: 130k edges, ship only the stronger ones
        cols = ["a", "b", "weight", "alpha", "q"] + (["mask"] if "mask" in keep.columns else [])
        out[k] = {"nodes": names, "x": np.round(xy[:, 0], 3).tolist(), "y": np.round(xy[:, 1], 3).tolist(),
                  "community": memb.tolist(), "groups": groups,
                  "edges": [[pos[r[0]], pos[r[1]], round(float(r[2]), 3), round(float(r[3]), 4),
                             None if r[4] is None or not np.isfinite(r[4]) else float(f"{r[4]:.3g}"), *r[5:]]
                            for r in keep.select(cols).iter_rows()],
                  "layoutAlpha": LAYOUT_ALPHA[k], "alphaMax": ship_max, "edgesTotal": df.height,
                  # small layers label smaller communities (the comorbidity layer has 178 diseases)
                  "labelMin": 10 if len(names) < 2000 else 20}
        if k == "multiplex":
            out[k]["layers"] = list(MULTIPLEX_FROM)
    return out


def multiplex_layer(layers: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Diseases linked in >= 2 evidence layers (Battiston 2014 multiplex, as in v1's "linked in >= 2 layers" view).
    A link's alpha is the second-smallest of its per-layer disparity alphas, so the backbone slider at alpha keeps
    exactly the links that are backbone links in at least two layers. weight = number of layers with the link
    (any alpha); mask = bit i set if present in MULTIPLEX_FROM[i]. No overlap test across layers, so q is null."""
    parts = [layers[k].select("a", "b", "alpha").with_columns(pl.lit(1 << i).alias("bit"))
             for i, k in enumerate(MULTIPLEX_FROM) if k in layers]
    return (pl.concat(parts).group_by("a", "b")
            .agg(pl.len().alias("n"), pl.col("bit").sum().alias("mask"), pl.col("alpha").sort().get(1, null_on_oob=True).alias("alpha"))
            .filter(pl.col("n") >= 2)
            .select("a", "b", pl.col("n").cast(pl.Float64).alias("weight"), "alpha", pl.lit(None, pl.Float64).alias("q"), "mask")
            .sort("a", "b"))


MULTIPLEX_FROM = ("genes", "drugs", "symptoms", "comorbidity")
LAYOUT_ALPHA = {"genes": 0.5, "drugs": 0.5, "symptoms": 0.5, "comorbidity": 0.5, "multiplex": 0.5}
SHIP_ALPHA = {"symptoms": 0.3}


def run() -> dict:
    global comorb_nodes
    t0 = time.time()
    u = pl.read_parquet(nc.NETSCI / "umap_diseases.parquet")
    ids = u["id"].to_list()
    meta = nc.disease_meta()
    cat = dict(zip(meta["id"], meta["top_category"]))
    e = nc.edges()
    curated = defaultdict(set)
    for d, g in e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object").iter_rows():
        curated[d].add(g)
    allg = defaultdict(set)
    for d, g in pl.concat([e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object"),
                           e.filter((pl.col("predicate") == "GWAS_LOCUS") & (pl.col("score") >= nc.L2G_MIN)).select("subject", "object")]).iter_rows():
        allg[d].add(g)
    drugs = defaultdict(set)
    for d, x in e.filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated")).select("subject", "object").iter_rows():
        drugs[d].add(x)
    B = blocks(ids)
    ev = evaluate(ids, B, curated, cat)
    import umap
    xy = umap.UMAP(n_neighbors=K_NN, min_dist=0.15, metric="cosine", random_state=c.SEED).fit_transform(B["fused"])
    memb, reg = regions(ids, B["fused"], xy, allg, cat)
    # comorbidity pairs mapped to MONDO (exact matches only) for the sweep
    comorb = set()
    cp = c.V2 / "comorbidity_pairs.parquet"
    if cp.exists():
        mp = pl.read_parquet(c.V2 / "icd10_mondo_map.parquet").filter(pl.col("match") == "exact")
        i2m = defaultdict(list)
        for icd, m, _ in mp.iter_rows():
            i2m[icd].append(m)
        comorb_nodes = {m for v in i2m.values() for m in v}
        for a, b in pl.read_parquet(cp).filter(pl.col("backbone")).select("i", "j").iter_rows():
            for x in i2m.get(a, ()):
                for y in i2m.get(b, ()):
                    comorb.add((min(x, y), max(x, y)))
    aud = projection_audit({"genes": curated, "drugs": drugs})
    sw = sweep(aud, drugs, comorb)
    for k, df in aud.items():
        df.write_parquet(c.V2 / f"projection_{k}_audit.parquet")
    pl.DataFrame({"id": ids, "x": xy[:, 0], "y": xy[:, 1], "region": memb}).write_parquet(c.V2 / "map_fused_umap.parquet")
    net = network_layers(aud, allg, cat)
    (c.CACHE / "map_networks.json").write_text(json.dumps(net))
    (c.CACHE / "map_regions.json").write_text(json.dumps(reg))
    # understudied genes (papers per gene, PubTator3) for the overlay
    us = understudied()
    stats = {"diseases": len(ids), "blocks": {"graph": 64, "text": 64, "phenotype": 32, "fused_pca": 50},
             "diseases_with_phenotypes": int((np.linalg.norm(B["phenotype"], axis=1) > 0).sum()),
             "evaluation": ev, "regions": len(reg), "regions_ge_20": sum(r["size"] >= 20 for r in reg),
             "regions_with_pathway_label": sum(1 for r in reg if r["pathway"]),
             "median_region_category_share": float(np.median([r["category_share"] for r in reg if r["size"] >= 20])),
             "projection_audit": {k: {"edges": df.height, "fdr_significant": int((df["q"] < 0.05).sum()) if df["q"].is_not_nan().any() else None,
                                      "backbone_0_05": int((df["alpha"] <= 0.05).sum())} for k, df in aud.items()},
             "sweep_genes_layer": sw,
             "network_layers": {k: {"nodes": len(v["nodes"]), "edges_shipped": len(v["edges"]), "edges_total": v["edgesTotal"],
                                    "communities_ge_10": len(v["groups"])} for k, v in net.items()}, "understudied": us, "seconds": round(time.time() - t0, 1)}
    c.write_json("map", stats)
    figure(stats)
    report(stats)
    return stats


def understudied() -> dict:
    p = RAW / "pubtator3" / "gene_paper_counts.parquet"
    if not p.exists():
        return {"available": False}
    import gzip
    ens = {}
    ensp2g = {}
    with gzip.open(RAW / "string" / "9606.protein.aliases.v12.5.txt.gz", "rt") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 3:
                continue
            if f[2] == "Ensembl_gene":
                ensp2g[f[0]] = f[1]
            elif f[2] == "Ensembl_HGNC_entrez_id":
                ens[f[0]] = f[1]
    ncbi2g = {v: ensp2g[k] for k, v in ens.items() if k in ensp2g}
    pc = pl.read_parquet(p).with_columns(pl.col("ncbi_gene").replace_strict(ncbi2g, default=None).alias("gene")).drop_nulls("gene")
    pc = pc.group_by("gene").agg(pl.col("papers").max())
    genes = pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name", "biotype"]).filter(pl.col("biotype") == "protein_coding")
    df = genes.join(pc, left_on="id", right_on="gene", how="left").with_columns(pl.col("papers").fill_null(0))
    mapped = df.filter(pl.col("papers") > 0)
    cut = float(mapped["papers"].quantile(UNDERSTUDIED_Q))
    # a gene with no PubTator count is a mapping gap (no NCBI id link), not an unstudied gene
    df = df.with_columns(((pl.col("papers") > 0) & (pl.col("papers") <= cut)).alias("understudied"))
    df.write_parquet(c.V2 / "gene_attention.parquet")
    # understudied genes inside significant disease modules
    mods = pl.read_parquet(nc.NETSCI / "disease_modules.parquet").filter(pl.col("fdr") < 0.05)
    G = nc.disease_genes()
    I = nc.interactome()
    us = set(df.filter(pl.col("understudied"))["id"])
    papers = dict(zip(df["id"], df["papers"]))
    per = {}
    hits = Counter()
    for d in mods["disease"]:
        gs = [I.names[i] for i in G.get(d, ())]
        u_ = [g for g in gs if g in us]
        per[d] = u_
        hits.update(u_)
    (c.CACHE / "understudied_by_disease.json").write_text(json.dumps(per))
    name = nc.name_of()
    return {"available": True, "genes_protein_coding": df.height, "papers_cutoff_q25": cut,
            "genes_mapped_with_papers": int((df["papers"] > 0).sum()), "genes_unmapped": int((df["papers"] == 0).sum()),
            "understudied_genes": len(us),
            "significant_modules": mods.height, "modules_with_understudied": sum(1 for v in per.values() if v),
            "top_understudied_module_genes": [{"gene": g, "symbol": name.get(g, g), "modules": n, "papers": int(papers.get(g, 0))}
                                              for g, n in hits.most_common(15)]}


def figure(s: dict) -> None:
    ev = s["evaluation"]
    ks = list(ev)
    fig, (a1, a2) = new_fig(1, 2, (10.5, 3.8))
    for ax, key, title in ((a1, "knn10_share_gene", "10 nearest neighbours share a curated gene"),
                           (a2, "knn10_same_category", "10 nearest neighbours share a MONDO category")):
        ax.bar(ks, [ev[k][key] for k in ks], color=[CATEGORICAL[i] for i in range(len(ks))])
        for i, k in enumerate(ks):
            ax.text(i, ev[k][key] + 0.01, f"{ev[k][key]:.2f}", ha="center", fontsize=8, color=TEXT)
        ax.set_ylim(0, 1)
        ax.set_title(title, loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "map_embedding_eval.png", f"{s['diseases']:,} diseases. Source: reports/v2/map.json")


def report(s: dict) -> None:
    ev = s["evaluation"]
    rows = "\n".join(f"| {k} | {v['knn10_share_gene']:.3f} | {v['knn10_same_category']:.3f} | {v['auroc_shared_gene_pairs']:.3f} |" for k, v in ev.items())
    lines = []
    for r in s["sweep_genes_layer"]:
        pd_ = "n/a" if r["precision_shared_drug"] is None else f"{r['precision_shared_drug']:.3f}"
        pc_ = "n/a" if r["precision_comorbid"] is None else f"{r['precision_comorbid']:.3f}"
        lines.append(f"| {r['alpha']:g} | {r['edges']:,} | {r['diseases']:,} | {r['fdr_significant']:,} | {pd_} | {pc_} ({r['comorbid_testable_edges']:,}) |")
    sw = "\n".join(lines)
    best_bio = max(ev, key=lambda k: ev[k]["knn10_share_gene"])
    best_tax = max(ev, key=lambda k: ev[k]["knn10_same_category"])
    us = s["understudied"]
    ustext = (f"{us['understudied_genes']:,} of {us['genes_protein_coding']:,} protein-coding genes have <= {us['papers_cutoff_q25']:.0f} "
              f"papers (bottom quartile of the {us['genes_mapped_with_papers']:,} genes with a PubTator count; {us['genes_unmapped']:,} have no "
              f"NCBI-id link and are left out); {us['modules_with_understudied']} of {us['significant_modules']} significant disease modules contain "
              f"at least one. Most frequent: " + ", ".join(f"{g['symbol']} ({g['modules']} modules, {g['papers']} papers)"
                                                       for g in us["top_understudied_module_genes"][:6]) + "."
              if us.get("available") else "Gene paper counts were not available.")
    pa = s["projection_audit"]
    c.write_md("map", f"""
# The Map: fused embedding, regions, overlays and the projection audit

**Embedding.** {s['diseases']:,} diseases. Nearest neighbours in the **{best_bio}** embedding share curated genes most
often; **{best_tax}** best reproduces MONDO categories (expected for text: it reads the disease names).

| Embedding | 10-NN share a curated gene | 10-NN same MONDO category | AUROC, gene-sharing pairs |
|---|---|---|---|
{rows}

**Regions.** Leiden on the 15-NN graph gives {s['regions']} regions ({s['regions_ge_20']} with >= 20 diseases);
{s['regions_with_pathway_label']} carry a significantly enriched Reactome pathway in their label (FDR < 0.05). Median share of
the dominant MONDO category in regions of >= 20 diseases: {100 * s['median_region_category_share']:.0f}%.

**Projection audit (2C).** Shared genes: {pa['genes']['edges']:,} edges, {pa['genes']['fdr_significant']:,} significant at FDR < 0.05
(hypergeometric overlap), {pa['genes']['backbone_0_05']:,} in the disparity backbone at alpha 0.05. Shared drugs:
{pa['drugs']['edges']:,} edges, {pa['drugs']['fdr_significant']:,} significant, {pa['drugs']['backbone_0_05']:,} in the backbone.
Shared symptoms (cosine, no exact test): {pa['symptoms']['edges']:,} edges, {pa['symptoms']['backbone_0_05']:,} in the backbone.

How the shared-gene network's usefulness changes with the backbone threshold (the Map's slider):

| alpha <= | edges | diseases | FDR-significant | precision: pair shares an approved drug | precision: pair is clinically comorbid (testable edges) |
|---|---|---|---|---|---|
{sw}

There is no single "true" network: stricter thresholds keep fewer, more specific edges, and the task decides which is useful.

**Understudied genes.** {ustext}

**Caveats.** The graph block was trained on a graph that contains the disease-gene edges, so its gene-sharing scores are
optimistic. The text block reads disease names and definitions, so its category agreement is partly lexical. UMAP distances between far-apart regions are not
meaningful. Region labels are automatic summaries.
""")


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str)[:4000])
