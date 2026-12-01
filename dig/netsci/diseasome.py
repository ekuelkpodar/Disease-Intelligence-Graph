"""The diseasome: disease-disease projections, communities, and 'seemingly unrelated' pairs.
Also builds the per-layer projections reused by the multiplex analysis.

Goh K-I, Cusick ME, Valle D, et al. The human disease network. PNAS 104:8685 (2007)  (shared genes)
Zhou X, Menche J, Barabasi AL, Sharma A. Human symptoms-disease network. Nat Commun 5:4212 (2014)
Traag VA, Waltman L, van Eck NJ. From Louvain to Leiden. Sci Rep 9:5233 (2019)

Projections use *direct* annotations (not propagated up MONDO), so a parent and child are linked
only if they share evidence in their own right.
  genes      CAUSED_BY_GENE; link = >= 1 shared gene, weight = shared count            (Goh 2007)
  drugs      TREATED_BY (approved, curated); link = >= 1 shared drug
  symptoms   HAS_PHENOTYPE, HPO terms propagated up HPO; IDF-weighted cosine >= 0.3    (Zhou 2014)
  gwas       GWAS_LOCUS (L2G >= 0.5); IDF-cosine >= 0.3
  pathways   Reactome pathways of the disease's curated + GWAS genes; IDF-cosine >= 0.3
  epigenome  CPG_ASSOCIATED; IDF-cosine >= 0.3
  diagnostics HAS_DIAGNOSTIC_SIGNAL objects; IDF-cosine >= 0.3
Communities: Leiden (modularity, seed fixed) per layer; agreement with MONDO top-level category by
adjusted Rand index (ARI) and normalised mutual information (NMI) on the diseases in that layer.
'Seemingly unrelated': linked in >= 2 layers but sharing no MONDO ancestor below depth 2 (only the
top-level grouping axes) and with different top-level categories.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict

import igraph as ig
import leidenalg
import numpy as np
import polars as pl
import scipy.sparse as sp
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

from ..config import FIGURES
from . import common as c
from .plotstyle import BLUE, TEXT, TEXT2, finish, new_fig

COS_MIN = 0.3
MIN_LAYER_DISEASES = 50  # smaller layers are reported but not compared (ARI of 6 nodes means nothing)
SHARE_LAYERS = {"genes", "drugs"}
LAYER_ORDER = ["genes", "gwas", "symptoms", "drugs", "pathways", "epigenome", "diagnostics"]


# ------------------------------------------------------------------ annotations
def annotations() -> dict[str, dict[str, set]]:
    e = c.edges()
    out: dict[str, dict[str, set]] = {k: defaultdict(set) for k in LAYER_ORDER}

    def add(layer, df):
        for d, x in df.iter_rows():
            out[layer][d].add(x)
    add("genes", e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object"))
    add("gwas", e.filter((pl.col("predicate") == "GWAS_LOCUS") & (pl.col("score") >= c.L2G_MIN))
        .select("subject", "object"))
    add("drugs", e.filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated"))
        .select("subject", "object"))
    add("epigenome", e.filter(pl.col("predicate") == "CPG_ASSOCIATED").select("subject", "object"))
    add("diagnostics", e.filter(pl.col("predicate") == "HAS_DIAGNOSTIC_SIGNAL").select("subject", "object"))
    # symptoms, propagated up HPO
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
    for d, t in e.filter(pl.col("predicate") == "HAS_PHENOTYPE").select("subject", "object").iter_rows():
        out["symptoms"][d] |= up(t)
    for d in out["symptoms"]:
        out["symptoms"][d] -= {"HP:0000001", "HP:0000118"}
    # pathways of disease genes (curated + GWAS)
    g2p = defaultdict(set)
    for g, p in e.filter(pl.col("predicate") == "PARTICIPATES_IN").select("subject", "object").iter_rows():
        g2p[g].add(p)
    for layer in ("genes", "gwas"):
        for d, genes in out[layer].items():
            for g in genes:
                out["pathways"][d] |= g2p.get(g, set())
    return {k: {d: s for d, s in v.items() if s} for k, v in out.items()}


# ------------------------------------------------------------------ projections
def _incidence(prof: dict[str, set]) -> tuple[list[str], sp.csr_matrix]:
    ds = sorted(prof)
    vocab = {t: i for i, t in enumerate(sorted({t for s in prof.values() for t in s}))}
    r, col = [], []
    for i, d in enumerate(ds):
        for t in prof[d]:
            r.append(i)
            col.append(vocab[t])
    return ds, sp.csr_matrix((np.ones(len(r), dtype=np.float32), (r, col)), shape=(len(ds), len(vocab)))


def project(prof: dict[str, set], layer: str, chunk: int = 1500) -> pl.DataFrame:
    """Disease-disease edges (a < b) with weight."""
    ds, X = _incidence(prof)
    if layer in SHARE_LAYERS:
        C = (X @ X.T).tocoo()
        m = C.row < C.col
        return pl.DataFrame({"a": np.array(ds)[C.row[m]], "b": np.array(ds)[C.col[m]],
                             "weight": C.data[m].astype(float)})
    df_t = np.asarray((X > 0).sum(0)).ravel()
    X = X.multiply(np.log(len(ds) / np.maximum(df_t, 1)).astype(np.float32)).tocsr()
    nrm = np.sqrt(np.asarray(X.multiply(X).sum(1)).ravel())
    nrm[nrm == 0] = np.inf
    X = (sp.diags((1 / nrm).astype(np.float32)) @ X).tocsr()
    XT = X.T.tocsc()
    parts = []
    for i in range(0, len(ds), chunk):
        S = (X[i:i + chunk] @ XT).tocoo()
        rows = S.row + i
        m = (rows < S.col) & (S.data >= COS_MIN)
        parts.append(pl.DataFrame({"a": np.array(ds)[rows[m]], "b": np.array(ds)[S.col[m]],
                                   "weight": S.data[m].astype(float)}))
    return pl.concat(parts)


def build_projections() -> dict[str, pl.DataFrame]:
    ann = annotations()
    out = {}
    for layer in LAYER_ORDER:
        p = project(ann[layer], layer)
        p.write_parquet(c.NETSCI / f"projection_{layer}.parquet")
        out[layer] = p
    return out


# ------------------------------------------------------------------ communities
def leiden(edges: pl.DataFrame) -> dict[str, int]:
    g = ig.Graph.TupleList(edges.select("a", "b", "weight").iter_rows(), directed=False, weights=True)
    part = leidenalg.find_partition(g, leidenalg.ModularityVertexPartition, weights="weight", seed=c.SEED)
    return {v["name"]: m for v, m in zip(g.vs, part.membership)}, part.modularity


def _lca_depth(a: str, b: str, depth: dict[str, int]) -> int:
    A = c.ancestors()
    common = (A.get(a, set()) | {a}) & (A.get(b, set()) | {b})
    return max((depth.get(x, 0) for x in common), default=0)


def run() -> dict:
    t0 = time.time()
    proj = build_projections()
    meta = c.disease_meta()
    cat = dict(zip(meta["id"], meta["top_category"]))
    depth = dict(zip(meta["id"], meta["depth"]))
    name = c.name_of()

    layer_stats, communities = {}, []
    for layer, e in proj.items():
        if e.height == 0:
            layer_stats[layer] = {"edges": 0}
            continue
        memb, Q = leiden(e)
        if len(memb) < MIN_LAYER_DISEASES:
            layer_stats[layer] = {"diseases": len(memb), "edges": e.height, "too_small": True}
            continue
        ids = [d for d in memb if cat.get(d) not in (None, "other")]
        comm = [memb[d] for d in ids]
        cats = [cat[d] for d in ids]
        sizes = np.bincount(list(memb.values()))
        layer_stats[layer] = {
            "diseases": len(memb), "edges": e.height, "communities": len(sizes),
            "communities_ge_10": int((sizes >= 10).sum()), "modularity": round(Q, 4),
            "ari_vs_mondo_category": round(adjusted_rand_score(cats, comm), 4),
            "nmi_vs_mondo_category": round(normalized_mutual_info_score(cats, comm), 4),
            "mean_degree": round(2 * e.height / len(memb), 2)}
        communities += [{"layer": layer, "disease": d, "community": m} for d, m in memb.items()]
    pl.DataFrame(communities).write_parquet(c.NETSCI / "diseasome_communities.parquet")

    # seemingly unrelated pairs: linked in >= 2 layers, no shared MONDO ancestor below depth 2
    links: dict[tuple[str, str], dict] = defaultdict(dict)
    for layer, e in proj.items():
        for a, b, w in e.iter_rows():
            links[(a, b)][layer] = w
    multi = [(k, v) for k, v in links.items() if len(v) >= 2]
    unrelated = []
    for (a, b), ls in multi:
        if cat.get(a) == cat.get(b) or c.related(a, b):
            continue
        na, nb = (name.get(a) or "").lower(), (name.get(b) or "").lower()
        if na and nb and (na in nb or nb in na):  # e.g. "X" vs "symptomatic form of X": a naming gap, not a finding
            continue
        lca = _lca_depth(a, b, depth)
        if lca <= 1:
            unrelated.append({"a": a, "a_name": name.get(a), "a_category": cat.get(a), "b": b,
                              "b_name": name.get(b), "b_category": cat.get(b), "n_layers": len(ls),
                              "layers": sorted(ls), "shared_genes": ls.get("genes"),
                              "symptom_cosine": ls.get("symptoms"), "mondo_lca_depth": lca})
    un = pl.DataFrame(unrelated, infer_schema_length=None).sort(["n_layers", "shared_genes"], descending=[True, True], nulls_last=True)
    un.write_parquet(c.NETSCI / "diseasome_unrelated_pairs.parquet")
    stats = {
        "method": "Goh 2007 / Zhou 2014 projections; Leiden (Traag 2019); ARI/NMI vs MONDO top-level category",
        "cosine_threshold": COS_MIN, "layers": layer_stats,
        "pairs_linked_in_ge_2_layers": len(multi),
        "seemingly_unrelated_pairs": un.height,
        "top_seemingly_unrelated": un.head(20).drop("layers").to_dicts() if un.height else [],
        "seconds": round(time.time() - t0, 1),
    }
    c.write_json("diseasome", stats)
    figure(layer_stats)
    summary(stats)
    return stats


def figure(ls: dict) -> None:
    layers = [k for k in LAYER_ORDER if ls[k].get("edges") and not ls[k].get("too_small")]
    fig, ax = new_fig(1, 1, (7.5, 3.6))
    ari = [ls[k]["ari_vs_mondo_category"] for k in layers]
    nmi = [ls[k]["nmi_vs_mondo_category"] for k in layers]
    y = np.arange(len(layers))
    ax.barh(y + 0.2, nmi, height=0.36, color=BLUE, label="NMI")
    ax.barh(y - 0.2, ari, height=0.36, color="#9dc8f7", label="adjusted Rand index")
    for yy, a, n in zip(y, ari, nmi):
        ax.text(n, yy + 0.2, f" {n:.2f}", va="center", fontsize=7.5, color=TEXT)
        ax.text(a, yy - 0.2, f" {a:.2f}", va="center", fontsize=7.5, color=TEXT)
    ax.set_yticks(y, [f"{k} ({ls[k]['diseases']:,} diseases)" for k in layers])
    ax.invert_yaxis()
    ax.set_xlabel("agreement between Leiden communities and MONDO top-level category")
    ax.set_title("Network communities only partly follow the disease classification", loc="left",
                 fontsize=10, color=TEXT)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    ax.grid(axis="y", visible=False)
    ax.axvline(0, color=TEXT2, lw=0.8)
    finish(fig, FIGURES / "diseasome_vs_mondo.png", "Source: reports/netsci/diseasome.json")


def summary(s: dict) -> None:
    L = s["layers"]
    rows = "\n".join(f"| {k} | {v['diseases']:,} | {v['edges']:,} | {v['communities_ge_10']} | {v['modularity']:.2f} | "
                     f"{v['ari_vs_mondo_category']:.2f} | {v['nmi_vs_mondo_category']:.2f} |"
                     for k, v in L.items() if v.get("edges") and not v.get("too_small"))
    small = ", ".join(f"{k} ({v['diseases']} diseases)" for k, v in L.items() if v.get("too_small"))
    un = "\n".join(f"| {r['a_name']} ({r['a_category']}) | {r['b_name']} ({r['b_category']}) | {r['n_layers']} | "
                   f"{r['shared_genes'] or ''} |" for r in s["top_seemingly_unrelated"][:12])
    ok = [k for k in L if L[k].get("edges") and not L[k].get("too_small")]
    best = max(ok, key=lambda k: L[k]["nmi_vs_mondo_category"])
    (c.NETSCI / "diseasome.md").write_text(f"""# The diseasome

**Finding.** Disease-disease networks built from shared genes, symptoms, drugs and other layers form
clear communities (modularity up to {max(L[k]['modularity'] for k in ok):.2f}), but those communities
agree only partly with MONDO's top-level classification (best NMI: {best},
{L[best]['nmi_vs_mondo_category']:.2f}). {s['seemingly_unrelated_pairs']:,} disease pairs are linked in at least
two layers yet share no MONDO ancestor below the top-level grouping axes.

| Layer | diseases | links | communities (>= 10) | modularity | ARI | NMI |
|---|---|---|---|---|---|---|
{rows}

## "Seemingly unrelated" pairs (linked in >= 2 layers, far apart in MONDO)
| Disease A | Disease B | layers | shared genes |
|---|---|---|---|
{un}

Full list: `reports/netsci/diseasome_unrelated_pairs.parquet`. Pairs whose names contain one
another (e.g. a disease and its "symptomatic form") are excluded as naming gaps.
Layers too small to compare (< {MIN_LAYER_DISEASES} diseases): {small or 'none'}.

**Method.** Goh et al. *PNAS* 2007 (shared genes), Zhou et al. *Nat Commun* 2014 (symptom
similarity), Leiden communities (Traag et al. 2019, seed {c.SEED}). Projection rules in
`dig/netsci/diseasome.py`.

**Caveats.** NMI rewards fragmentation: a layer split into many tiny communities (the GWAS layer
has {L['gwas']['communities']} communities for {L['gwas']['diseases']} diseases) scores a high NMI with a low ARI, so
read the two together. ARI/NMI depend on the single-label category rule from Phase 1, which forces one
label on diseases MONDO files under several branches. Shared-gene links are dominated by
pleiotropic genes; one gene can link dozens of diseases. HPO-based symptom links are dense for
rare syndromes and sparse for common disease. A shared gene or symptom is association, not a
shared mechanism.
""")


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: v for k, v in out.items() if k != "top_seemingly_unrelated"}, indent=2))
