"""Phase 5: export the graph and analysis results as static files for the web app (web/public/data).

Layout (all small JSON unless noted; the app lazy-loads everything but meta + diseases):
  meta.json                 sources, versions, licences, graph stats, mapping rates, caveats
  diseases.json             columnar index: id, name, category, rare, synonyms, per-layer evidence counts
  disease/<k>.json          per-disease detail (64 chunks, k = numeric MONDO id mod 64)
  diseasome/<layer>.json    precomputed layout (igraph DrL), Leiden community, capped edges
  interactome.json + interactome_edges.bin (uint16 pairs)
  modules.json              analysis diseases: interactome gene indices, LCC z/FDR, DIAMOnD additions
  sab.bin                   s_AB matrix for the analysis diseases (int16, s_AB * 1000)
  proximity.json            repurposing hypotheses with shortest interactome paths
  tissue.json + tissue_z.bin (int8, z * 16) gene x GTEx tissue expression z-scores
  umap.json                 disease embedding coordinates
Numbers shown in the app come from these files, which come from reports/ and data/graph/.
"""
from __future__ import annotations

import json
import shutil
import time
from collections import defaultdict
from pathlib import Path

import igraph as ig
import numpy as np
import polars as pl

from .config import DATA, PROCESSED, REPORTS, ROOT, sources
from .netsci import common as c
from .netsci.diamond import SHOWCASE
from .schema import LAYER_OF

OUT = ROOT / "web" / "public" / "data"
N_CHUNKS = 64
EDGE_CAP = 8  # strongest edges kept per node in diseasome views
TOP = {"genes": 40, "phenotypes": 40, "drugs": 30, "signals": 30, "cpg": 10, "metabolites": 30}
HUB_LAYERS = ["genomics", "transcriptomics", "proteomics", "metabolomics", "lipidomics", "ionomics",
              "epigenomics", "interactomics", "phenomics"]


def _w(path: Path, obj) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    s = json.dumps(obj, separators=(",", ":"), default=lambda o: o.item() if hasattr(o, "item") else str(o))
    path.write_text(s)
    return len(s)


def short_q(pred: str, q: str | None) -> str | None:
    """One short human-readable detail per edge (the full qualifiers stay in the graph/KGX export)."""
    if not q:
        return None
    try:
        per_src = json.loads(q)
    except ValueError:
        return None
    vals = [v for v in per_src.values() if isinstance(v, dict)]
    for v in vals:
        if pred in ("HAS_PHENOTYPE", "NOT_HAS_PHENOTYPE") and v.get("frequency_raw"):
            return "freq " + "/".join(v["frequency_raw"][:2])
        if pred in ("TREATED_BY", "INVESTIGATED_FOR") and v.get("max_clinical_stage"):
            return v["max_clinical_stage"].replace("_", " ").lower()
        if pred == "CAUSED_BY_GENE" and v.get("classifications"):
            return "GenCC " + "/".join(v["classifications"])
        if pred == "GWAS_LOCUS" and v.get("n_loci"):
            return f"{v['n_loci']} loci"
        if pred == "HAS_DIAGNOSTIC_SIGNAL" and v.get("signal_class"):
            return v["signal_class"].replace("_", " ")
        if pred == "CONTRAINDICATED_FOR" and v.get("reliability"):
            return "reliability " + "/".join(v["reliability"])
        if pred == "CPG_ASSOCIATED" and v.get("annotated_gene"):
            return v["annotated_gene"]
    return None


def chunk_of(mondo_id: str) -> int:
    return int(mondo_id.split(":")[1]) % N_CHUNKS


# ------------------------------------------------------------------ meta
def meta(stats: dict) -> dict:
    src = sources()
    keep = ["name", "layer", "version", "license", "status", "note", "deviation"]
    out = {
        "built": time.strftime("%Y-%m-%d"),
        "sources": {k: {f: v.get(f) for f in keep if v.get(f)} for k, v in src.items()},
        "graph": json.loads((REPORTS / "graph_stats.json").read_text()),
        "id_mapping": json.loads((REPORTS / "id_mapping.json").read_text())["per_prefix"],
        "ingest_mapping": {k: v.get("id_mapping") or v.get("disease_mapping")
                           for k, v in json.loads((REPORTS / "ingest_summary.json").read_text())["modules"].items()
                           if isinstance(v, dict) and (v.get("id_mapping") or v.get("disease_mapping"))},
        "netsci": {n: json.loads((c.NETSCI / f"{n}.json").read_text()) for n in
                   ("disease_modules", "drug_proximity", "diamond", "separation", "diseasome", "embeddings")},
        "caveats": [
            "Research tool. Not for clinical decision-making, diagnosis or treatment.",
            "Statistical, text-mined and predicted edges are associations, not causal claims.",
            "Diagnostic signals are lab-measurable phenotypes and biomarkers, not ordered tests.",
            "Repurposing pairs and predicted gene links are hypotheses, not recommendations.",
            "The interactome is incomplete and biased toward well-studied genes.",
            "ID mapping between sources is lossy; unmapped records are logged in reports/ingest/.",
        ],
        "export_stats": stats,
    }
    for k in ("netsci",):  # trim bulky lists
        out[k]["drug_proximity"].pop("top_hypotheses", None)
        out[k]["separation"].pop("tests", None)
    return out


# ------------------------------------------------------------------ disease index + details
def disease_tables(E: pl.DataFrame, names: dict[str, str]):
    nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet")
    gn = pl.read_parquet(DATA / "graph" / "nodes.parquet", columns=["id", "name", "node_type"])
    ntype = dict(zip(gn["id"], gn["node_type"]))

    # per-disease evidence counts for the multi-omics hub
    disease_end = {"INVESTIGATED_FOR": "object", "CONTRAINDICATED_FOR": "object", "OFF_LABEL": "object"}
    layer_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for pred, layer in {**LAYER_OF, "INTERACTS_WITH": None}.items():
        if layer is None:
            continue
        sub = E.filter(pl.col("predicate") == pred)
        col = disease_end.get(pred, "subject")
        for d, n in sub.group_by(col).len().iter_rows():
            layer_counts[d][layer] += n
    # transcriptomics/proteomics/interactomics via the disease's curated + GWAS genes
    dg = E.filter(pl.col("predicate").is_in(["CAUSED_BY_GENE", "GWAS_LOCUS"])).select("subject", "object")
    expr = set(E.filter(pl.col("predicate") == "GENE_EXPRESSED_IN")["subject"].unique())
    prot = set(E.filter(pl.col("predicate") == "PROTEIN_IN")["subject"].unique())
    ppi = set(c.interactome().names)
    for d, genes in dg.group_by("subject").agg(pl.col("object")).iter_rows():
        gs = set(genes)
        layer_counts[d]["transcriptomics"] = len(gs & expr)
        layer_counts[d]["proteomics"] = len(gs & prot)
        layer_counts[d]["interactomics"] = len(gs & ppi)
    hub_map = {"genomics": "genomics", "transcriptomics": "transcriptomics", "proteomics": "proteomics",
               "metabolomics": "metabolomics", "lipidomics": "lipidomics", "ionomics": "ionomics",
               "epigenomics": "epigenomics", "interactomics": "interactomics", "phenomics": "phenomics"}
    cats = sorted(nd["top_category"].unique().to_list())
    cat_idx = {k: i for i, k in enumerate(cats)}
    index = {
        "ids": nd["id"].to_list(), "names": nd["name"].to_list(),
        "cat": [cat_idx[x] for x in nd["top_category"]], "categories": cats,
        "rare": [int(x) for x in nd["rare"]], "core": [int(t == "core") for t in nd["tier"]],
        "syn": [list(s[:3]) for s in nd["synonyms"]],
        "hubLayers": HUB_LAYERS,
        "hub": [[layer_counts.get(d, {}).get(hub_map[h], 0) for h in HUB_LAYERS] for d in nd["id"]],
        "otherLayers": ["pharmacology", "pathogen", "anatomy", "diagnostics"],
        "other": [[layer_counts.get(d, {}).get(x, 0) for x in ("pharmacology", "pathogen", "anatomy", "diagnostics")]
                  for d in nd["id"]],
    }

    # lineage: one path to the root (first parent each step)
    par = defaultdict(list)
    for s, o in E.filter(pl.col("predicate") == "IS_A").select("subject", "object").iter_rows():
        par[s].append(o)

    def lineage(d):
        path, cur, seen = [], d, set()
        while par.get(cur) and cur not in seen:
            seen.add(cur)
            cur = par[cur][0]
            path.append(cur)
        return path[::-1]

    codes: dict[str, dict[str, int]] = {"pred": {}, "ev": {}, "src": {}}

    def code(kind: str, v: str) -> int:
        return codes[kind].setdefault(v, len(codes[kind]))

    def items(df: pl.DataFrame, other: str, n: int, sort: list[str]) -> dict:
        out = defaultdict(list)
        df = df.sort(sort, descending=[True] * len(sort), nulls_last=True)
        for d, g in df.group_by("_d", maintain_order=True):
            rows = g.head(n)
            # compact item: [id, name, predicate#, evidence#, score, [source#...], detail]
            out[d[0]] = [[r[other], names.get(r[other], r[other]), code("pred", r["predicate"]),
                          code("ev", r["evidence_type"]), None if r["score"] is None else round(r["score"], 3),
                          [code("src", x) for x in r["sources"]], short_q(r["predicate"], r["qualifiers"])]
                         for r in rows.iter_rows(named=True)]
        return out

    ev_rank = {"curated": 3, "statistical": 2, "text_mined": 1, "predicted": 0}
    # genes: causal first, then GWAS, then associations; within those, evidence type then score
    p_rank = {"CAUSED_BY_GENE": 3, "GWAS_LOCUS": 2, "ASSOCIATED_WITH_GENE": 1}
    Ex = E.with_columns(pl.col("evidence_type").replace_strict(ev_rank, return_dtype=pl.Int8).alias("_ev"),
                        pl.col("predicate").replace_strict(p_rank, default=0, return_dtype=pl.Int8).alias("_pr"))
    as_subj = Ex.with_columns(pl.col("subject").alias("_d"))
    as_obj = Ex.with_columns(pl.col("object").alias("_d"))
    sel = {
        "genes": (as_subj.filter(pl.col("predicate").is_in(["CAUSED_BY_GENE", "GWAS_LOCUS", "ASSOCIATED_WITH_GENE"])
                                 & (pl.col("evidence_type") != "predicted")), "object", TOP["genes"], ["_pr", "_ev", "score"]),
        "phenotypes": (as_subj.filter(pl.col("predicate").is_in(["HAS_PHENOTYPE", "NOT_HAS_PHENOTYPE"])), "object",
                       TOP["phenotypes"], ["_ev", "score"]),
        "approved": (as_subj.filter(pl.col("predicate") == "TREATED_BY"), "object", TOP["drugs"], ["_ev", "score"]),
        "trials": (as_obj.filter(pl.col("predicate") == "INVESTIGATED_FOR"), "subject", TOP["drugs"], ["_ev"]),
        "contraindicated": (as_obj.filter(pl.col("predicate") == "CONTRAINDICATED_FOR"), "subject", TOP["drugs"],
                            ["score"]),
        "offLabel": (as_obj.filter(pl.col("predicate") == "OFF_LABEL"), "subject", TOP["drugs"], ["_ev"]),
        "pathogens": (as_subj.filter(pl.col("predicate") == "HAS_INFECTIOUS_AGENT"), "object", 20, ["_ev"]),
        "anatomy": (as_subj.filter(pl.col("predicate") == "LOCATED_IN"), "object", 20, ["_ev"]),
        "signals": (as_subj.filter(pl.col("predicate") == "HAS_DIAGNOSTIC_SIGNAL"), "object", TOP["signals"],
                    ["_ev", "score"]),
        "metabolites": (as_subj.filter(pl.col("predicate").is_in(["METABOLITE_ASSOCIATED", "LIPID_ASSOCIATED",
                                                                  "ION_ASSOCIATED"])), "object", TOP["metabolites"],
                        ["_ev", "score"]),
        "cpg": (as_subj.filter(pl.col("predicate") == "CPG_ASSOCIATED"), "object", TOP["cpg"], ["score"]),
    }
    groups = {k: items(df, other, n, s) for k, (df, other, n, s) in sel.items()}
    totals = {k: dict(df.group_by("_d").len().iter_rows()) for k, (df, *_) in sel.items()}
    chunks: dict[int, dict] = defaultdict(dict)
    for r in nd.iter_rows(named=True):
        d = r["id"]
        rec = {"def": r["definition"], "xrefs": r["xrefs"][:12], "depth": r["depth"], "cats": r["categories"],
               "parents": par.get(d, []), "lineage": [[a, names.get(a, a)] for a in lineage(d)],
               "totals": {k: totals[k].get(d, 0) for k in sel}}
        for k in sel:
            if groups[k].get(d):
                rec[k] = groups[k][d]
        chunks[chunk_of(d)][d] = rec
    index["codes"] = {k: list(v) for k, v in codes.items()}
    index["itemFields"] = ["id", "name", "predicate", "evidence", "score", "sources", "detail"]
    return index, chunks, ntype


# ------------------------------------------------------------------ diseasome layouts
def _layout(edges: pl.DataFrame, seed: int) -> tuple[list[str], np.ndarray]:
    g = ig.Graph.TupleList(edges.select("a", "b", "weight").iter_rows(), directed=False, weights=True)
    np.random.seed(seed)
    import random
    random.seed(seed)
    xy = np.array(g.layout_drl(weights="weight").coords)
    xy = (xy - xy.mean(0)) / (xy.std(0) + 1e-9)
    return g.vs["name"], xy


def _cap(edges: pl.DataFrame, k: int) -> pl.DataFrame:
    both = pl.concat([edges, edges.select(pl.col("b").alias("a"), pl.col("a").alias("b"), "weight")])
    top = both.sort("weight", descending=True).group_by("a", maintain_order=True).head(k)
    top = top.with_columns(pl.min_horizontal("a", "b").alias("x"), pl.max_horizontal("a", "b").alias("y"))
    return top.select(pl.col("x").alias("a"), pl.col("y").alias("b"), "weight").unique(["a", "b"])


def diseasome(index_ids: dict[str, int]) -> dict:
    comm = pl.read_parquet(c.NETSCI / "diseasome_communities.parquet")
    out = {}
    proj = {k: pl.read_parquet(c.NETSCI / f"projection_{k}.parquet") for k in ("genes", "symptoms", "drugs",
                                                                              "gwas", "pathways", "diagnostics")}
    # multiplex view: pairs linked in >= 2 layers; weight = number of layers
    cnt = pl.concat([p.select("a", "b") for p in proj.values()]).group_by("a", "b").len()
    proj["multiplex"] = cnt.filter(pl.col("len") >= 2).select("a", "b", pl.col("len").cast(pl.Float64).alias("weight"))
    for layer in ("genes", "symptoms", "drugs", "multiplex"):
        e = _cap(proj[layer], EDGE_CAP)
        names, xy = _layout(e, c.SEED)
        pos = {n: i for i, n in enumerate(names)}
        cm = comm.filter(pl.col("layer") == layer)
        cmap = dict(zip(cm["disease"], cm["community"]))
        if layer == "multiplex":  # Leiden on the multiplex view itself
            from .netsci.diseasome import leiden
            cmap, _ = leiden(e)
        obj = {"layer": layer, "nodes": [index_ids[n] for n in names],
               "x": np.round(xy[:, 0], 3).tolist(), "y": np.round(xy[:, 1], 3).tolist(),
               "community": [cmap.get(n, -1) for n in names],
               "edges": [v for a, b in e.select("a", "b").iter_rows() for v in (pos[a], pos[b])],
               "weights": np.round(e["weight"].to_numpy(), 3).tolist(),
               "edgeCap": EDGE_CAP, "edgesBeforeCap": proj[layer].height}
        out[layer] = _w(OUT / "diseasome" / f"{layer}.json", obj)
    return out


# ------------------------------------------------------------------ interactome, modules, s_AB, tissue
def interactome_and_modules(index_ids: dict[str, int], names: dict[str, str]) -> dict:
    I = c.interactome()
    sizes = {}
    el = np.array(I.g.get_edgelist(), dtype=np.uint16)
    (OUT / "interactome_edges.bin").write_bytes(el.tobytes())
    sizes["interactome"] = _w(OUT / "interactome.json", {"ids": I.names, "symbols": [names.get(x, x) for x in I.names],
                                                         "nEdges": len(el)})
    sizes["interactome_edges_bin"] = el.nbytes
    G = c.disease_genes()
    dis = c.analysis_diseases()
    mods = pl.read_parquet(c.NETSCI / "disease_modules.parquet")
    mz = {r["disease"]: r for r in mods.iter_rows(named=True)}
    dmod = pl.read_parquet(c.NETSCI / "diamond_modules.parquet")
    diamond = {}
    for (d,), sub in dmod.group_by("disease"):
        add = sub.filter(~pl.col("is_seed")).sort("rank")
        diamond[d] = [I.index[g] for g in add["gene"]]
    dAA = dict(pl.read_parquet(c.NETSCI / "separation_dAA.parquet").select("disease", "d_AA").iter_rows())
    sizes["modules"] = _w(OUT / "modules.json", {
        "diseases": [index_ids[d] for d in dis],
        "genes": [sorted(G[d]) for d in dis],
        "lcc": [mz[d]["lcc"] for d in dis], "z": [round(mz[d]["z"], 2) for d in dis],
        "fdr": [round(mz[d]["fdr"], 4) for d in dis], "dAA": [round(dAA[d], 3) for d in dis],
        "diamond": {str(index_ids[d]): diamond[d] for d, _ in SHOWCASE if d in diamond},
        "showcase": [index_ids[d] for d, _ in SHOWCASE]})
    # s_AB matrix
    from .netsci.separation import _bfs_rows, separation_matrix
    DS = np.load(DATA / "netsci_cache" / "DS.npy")
    order = (DATA / "netsci_cache" / "DS_diseases.txt").read_text().split("\n")
    assert order == dis, "DS cache is stale: re-run `python -m dig.netsci separation`"
    sets = [np.array(sorted(G[d])) for d in dis]
    gene_dist = _bfs_rows(np.array(sorted({g for s in sets for g in s})))
    _, S = separation_matrix(sets, gene_dist, DS)
    S16 = np.clip(np.round(S * 1000), -32000, 32000).astype(np.int16)
    (OUT / "sab.bin").write_bytes(S16.tobytes())
    sizes["sab_bin"] = S16.nbytes
    # tissue z-scores for genes of analysis diseases
    tpm = pl.read_parquet(PROCESSED / "gtex_tpm.parquet").pivot(on="tissue", index="gene", values="tpm")
    tissues = [t for t in tpm.columns if t != "gene"]
    X = np.log2(tpm.drop("gene").to_numpy() + 1)
    Z = (X - X.mean(1, keepdims=True)) / np.maximum(X.std(1, keepdims=True), 1e-9)
    gi = {g: i for i, g in enumerate(tpm["gene"])}
    union = sorted({g for s in sets for g in s})
    have = [g for g in union if I.names[g] in gi]
    Zs = np.clip(np.round(np.stack([Z[gi[I.names[g]]] for g in have]) * 16), -127, 127).astype(np.int8)
    (OUT / "tissue_z.bin").write_bytes(Zs.tobytes())
    sizes["tissue_z_bin"] = Zs.nbytes
    sizes["tissue"] = _w(OUT / "tissue.json", {"tissues": [t.removeprefix("GTEX:").replace("_", " ") for t in tissues],
                                               "genes": have, "scale": 16})
    return sizes


def proximity(index_ids: dict[str, int], names: dict[str, str], E: pl.DataFrame, n: int = 400) -> int:
    hyp = pl.read_parquet(ROOT / "predictions" / "drug_repurposing_hypotheses.parquet").sort("z").head(n)
    I = c.interactome()
    G = c.disease_genes()
    tgt = defaultdict(list)
    for d, g in E.filter(pl.col("predicate") == "DRUG_TARGETS").select("subject", "object").iter_rows():
        if g in I.index:
            tgt[d].append(I.index[g])
    rows = []
    for r in hyp.iter_rows(named=True):
        T, S = tgt[r["drug"]], sorted(G[r["disease"]])
        dist = np.array(I.g.distances(source=T, target=S))
        ti, si = np.unravel_index(np.argmin(dist), dist.shape)
        path = I.g.get_shortest_paths(T[ti], to=S[si], output="vpath")[0]
        rows.append({"drug": r["drug"], "drugName": r["drug_name"], "disease": index_ids[r["disease"]],
                     "z": round(r["z"], 2), "dc": round(r["d_c"], 3), "nTargets": r["n_targets"],
                     "inTrials": r["in_trials"], "path": [names.get(I.names[v], I.names[v]) for v in path],
                     "pathIds": [I.names[v] for v in path]})
    s = json.loads((c.NETSCI / "drug_proximity.json").read_text())
    return _w(OUT / "proximity.json", {"label": s["label"], "auroc": s["auroc_neg_z"], "pairs": s["pairs"],
                                       "hypotheses": s["hypotheses_z_le_-2"], "shown": len(rows), "rows": rows})


def umap(index_ids: dict[str, int]) -> int:
    u = pl.read_parquet(c.NETSCI / "umap_diseases.parquet")
    return _w(OUT / "umap.json", {"nodes": [index_ids[d] for d in u["id"]],
                                  "x": np.round(u["x"].to_numpy(), 3).tolist(),
                                  "y": np.round(u["y"].to_numpy(), 3).tolist()})


def run() -> dict:
    t0 = time.time()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    E = pl.read_parquet(DATA / "graph" / "edges.parquet")
    N = pl.read_parquet(DATA / "graph" / "nodes.parquet", columns=["id", "name"])
    names = dict(zip(N["id"], N["name"]))
    index, chunks, _ = disease_tables(E, names)
    index_ids = {d: i for i, d in enumerate(index["ids"])}
    sizes = {"diseases": _w(OUT / "diseases.json", index)}
    sizes["disease_chunks"] = sum(_w(OUT / "disease" / f"{k}.json", v) for k, v in chunks.items())
    sizes["diseasome"] = diseasome(index_ids)
    sizes.update(interactome_and_modules(index_ids, names))
    sizes["proximity"] = proximity(index_ids, names, E)
    sizes["umap"] = umap(index_ids)
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    stats = {"bytes_total": total, "bytes": sizes, "seconds": round(time.time() - t0, 1)}
    _w(OUT / "meta.json", meta(stats))
    (REPORTS / "web_export.json").write_text(json.dumps(stats, indent=2, default=str))
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str))
