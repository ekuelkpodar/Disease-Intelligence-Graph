"""Web data bundle (web/public/data). Shared files are written here; per-entity files in dig/web_entities.py.

  meta.json                 sources, versions, licences, graph stats, mapping rates, caveats
  diseasome/<layer>.json    precomputed layout (igraph DrL), Leiden community, capped edges (Map view)
  umap.json                 disease embedding coordinates (Map view)
  interactome.json + interactome_edges.bin (uint16 pairs) + interactome_scores.bin (uint8 STRING score)
  sab.bin + sab_ids.json    s_AB matrix for the module-tested diseases (int16, s_AB * 1000)
  (see dig/web_entities.py for search, entity pages, hypotheses, distributions and home stories)
Numbers shown in the app come from these files, which come from reports/, predictions/ and data/graph/.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import igraph as ig
import numpy as np
import polars as pl

from .config import DATA, PROCESSED, REPORTS, ROOT, sources
from .netsci import common as c

OUT = ROOT / "web" / "public" / "data"
EDGE_CAP = 8  # strongest edges kept per node in diseasome views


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


# ------------------------------------------------------------------ meta
def meta(stats: dict) -> dict:
    src = sources()
    keep = ["name", "layer", "version", "license", "status", "note", "deviation"]
    out = {
        "built": time.strftime("%Y-%m-%d"),
        "sources": {k: {f: v.get(f) for f in keep if v.get(f)} for k, v in src.items() if isinstance(v, dict)},
        "graph": json.loads((REPORTS / "graph_stats.json").read_text()),
        "id_mapping": json.loads((REPORTS / "id_mapping.json").read_text())["per_prefix"],
        "ingest_mapping": {k: v.get("id_mapping") or v.get("disease_mapping")
                           for k, v in json.loads((REPORTS / "ingest_summary.json").read_text())["modules"].items()
                           if isinstance(v, dict) and (v.get("id_mapping") or v.get("disease_mapping"))},
        "netsci": {n: json.loads((c.NETSCI / f"{n}.json").read_text()) for n in
                   ("disease_modules", "drug_proximity", "diamond", "separation", "diseasome", "embeddings",
                    "locus_to_gene") if (c.NETSCI / f"{n}.json").exists()},
        "caveats": [
            "Research tool. Not for clinical decision-making, diagnosis or treatment.",
            "Statistical, text-mined and predicted edges are associations, not causal claims.",
            "Diagnostic signals are lab-measurable phenotypes and biomarkers, not ordered tests.",
            "Repurposing pairs and predicted gene links are hypotheses, not recommendations.",
            "The interactome is incomplete and biased toward well-studied genes.",
            "ID mapping between sources is lossy; unmapped records are logged in reports/ingest/.",
            ("Comorbidity comes from Austrian hospital stays (2003-2014) coded in three-character ICD-10; it is population "
             "association, not shared biology, and ICD codes map coarsely to MONDO."),
            "Off-target binding is measured in assays; it does not show that a drug reaches that target in patients.",
            "Network proximity cannot tell a drug that treats a disease from one that causes it.",
            "FooDB (non-commercial) and CTD (no redistribution) are used on the build machine only.",
            ("Links whose only source may not be redistributed (HMDB, LOINC and others listed in sources.yaml) are counted "
             "in the graph totals but are not listed on this site."),
        ],
        "export_stats": stats,
    }
    ts = REPORTS / "v2" / "timesplit.json"
    if ts.exists():
        r = json.loads(ts.read_text())["results"]
        best = max(v["median_auroc"] for k, v in r.items() if k not in ("popularity", "multimodal+popularity"))
        if best < r["popularity"]["median_auroc"]:
            out["caveats"].append("In a time-split test (Open Targets 21.09 -> 26.09), gene popularity predicts new gene-disease "
                                  "links better than any network method here (reports/v2/timesplit.md).")
    for k in ("netsci",):  # trim bulky lists
        out[k]["drug_proximity"].pop("top_hypotheses", None)
        out[k]["separation"].pop("tests", None)
        out[k].get("locus_to_gene", {}).pop("examples_obesity", None)
    return out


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
def interactome_and_sab(index_ids: dict[str, int], names: dict[str, str]) -> dict:
    I = c.interactome()
    sizes = {}
    el = np.array(I.g.get_edgelist(), dtype=np.uint16)
    (OUT / "interactome_edges.bin").write_bytes(el.tobytes())
    sizes["interactome"] = _w(OUT / "interactome.json", {"ids": I.names, "symbols": [names.get(x, x) for x in I.names],
                                                         "nEdges": len(el)})
    sizes["interactome_edges_bin"] = el.nbytes
    G = c.disease_genes()
    dis = c.analysis_diseases()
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
    sizes["sab_ids"] = _w(OUT / "sab_ids.json", {"ids": dis, "scale": 1000})
    return sizes


def umap(index_ids: dict[str, int]) -> int:
    u = pl.read_parquet(c.NETSCI / "umap_diseases.parquet")
    return _w(OUT / "umap.json", {"nodes": [index_ids[d] for d in u["id"]],
                                  "x": np.round(u["x"].to_numpy(), 3).tolist(),
                                  "y": np.round(u["y"].to_numpy(), 3).tolist()})


def run() -> dict:
    """v2 bundle: shared files here (meta, diseasome, umap, interactome, s_AB); entity files in web_entities."""
    from . import web_entities
    t0 = time.time()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    N = pl.read_parquet(DATA / "graph" / "nodes.parquet", columns=["id", "name"])
    names = dict(zip(N["id"], N["name"]))
    nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id"])
    index_ids = {d: i for i, d in enumerate(nd["id"])}  # same order as search.json "d"
    sizes = {"diseasome": diseasome(index_ids)}
    sizes.update(interactome_and_sab(index_ids, names))
    sizes["umap"] = umap(index_ids)
    sizes.update(web_entities.run())
    from . import web_v2
    sizes.update(web_v2.run())
    from . import web_v3
    sizes.update(web_v3.run())
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    nfiles = sum(1 for p in OUT.rglob("*") if p.is_file())
    stats = {"bytes_total": total, "files": nfiles, "bytes": sizes, "seconds": round(time.time() - t0, 1)}
    _w(OUT / "meta.json", meta(stats))
    (REPORTS / "web_export.json").write_text(json.dumps(stats, indent=2, default=str))
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str))
