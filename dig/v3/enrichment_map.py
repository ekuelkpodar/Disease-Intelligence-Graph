"""Roadmap R9 item 2: an enrichment map of each disease's pathways.

    python -m dig.v3.enrichment_map        (make v3-enrichment-map)

Needs the assembled graph (data/graph). Writes `reports/v3/enrichment_map.json` (counts only), two tables
`reports/v3/enrichment_map.parquet` (one row per disease and enriched pathway) and
`reports/v3/enrichment_map_edges.parquet` (pathway pairs to draw), and the markdown through `enrichment_map_md` in
`dig/v3/index.py`. `dig/web_v3.py` exports one small file per disease from the two tables.

What it is
  For one disease: which Reactome pathways hold more of its genes than chance, drawn as a network in which two
  pathways are linked when their gene sets overlap. Overlapping pathways then appear as one cluster, so a reader
  sees a handful of themes rather than a long list (the "enrichment map" of Merico et al., PLoS One 2010).

Rules, fixed here. Do not tune them after seeing results.
  Disease genes   curated (CAUSED_BY_GENE) and GWAS (L2G >= 0.5) genes, read through `shippable_edges` and inherited
                  up IS_A, exactly as `dig/ndex.py` does. Never predicted genes (DIAMOnD and the like).
  Diseases        those with a tested module in reports/netsci/disease_modules.parquet.
  Pathways        PARTICIPATES_IN (gene to Reactome pathway, curated).
  Universe        genes with at least one pathway. A disease gene outside the universe is left out and counted.
  Family          every pathway with MIN_SIZE to MAX_SIZE universe genes is tested for every disease.
  Test            one-sided hypergeometric (more disease genes in the pathway than expected), Benjamini-Hochberg
                  within a disease over the whole family.
  Kept            q < Q_MAX and at least MIN_OVERLAP disease genes in the pathway.
  Links           two kept pathways are linked when the overlap coefficient of their full gene sets,
                  |A & B| / min(|A|, |B|), is at least MIN_COEF. The value 0.5 is this module's choice; it was not
                  checked against the defaults of the published tool.

What it cannot say
  Enrichment is not mechanism. Pathway annotation follows research attention, and so do known disease genes, so a
  well-studied disease in a well-studied pathway is enriched partly because both were studied. The summary reports
  how strongly the number of enriched pathways follows the number of disease genes, as a reminder. Evidence type:
  statistical. Nothing here enters the graph, the store or `predictions/`.
"""
from __future__ import annotations

import json
from collections import defaultdict

import numpy as np
import polars as pl
from scipy.stats import hypergeom, spearmanr

from ..config import DATA, REPORTS

V3 = REPORTS / "v3"
MIN_SIZE = 5
MAX_SIZE = 500
MIN_OVERLAP = 3
Q_MAX = 0.05
MIN_COEF = 0.5
SCHEMA = "dig-enrichment-map/1"


def bh(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg q-values."""
    p = np.asarray(p, dtype=float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    q = p[order] * n / np.arange(1, n + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(q, 1.0)
    return out


def family(pathway_genes: dict[str, set[str]], min_size: int = MIN_SIZE, max_size: int = MAX_SIZE) -> tuple[set[str], dict[str, set[str]]]:
    """The universe (genes with a pathway) and the pathways whose size is inside the limits."""
    universe = set().union(*pathway_genes.values()) if pathway_genes else set()
    return universe, {p: g for p, g in pathway_genes.items() if min_size <= len(g) <= max_size}


def enrich(genes: set[str], universe: set[str], tested: dict[str, set[str]], min_overlap: int = MIN_OVERLAP,
           q_max: float = Q_MAX) -> dict:
    """Enriched pathways of one gene set. rows: pathway, size, overlap, expected, p, q, genes (sorted overlap)."""
    mine = genes & universe
    n_univ, n_mine = len(universe), len(mine)
    names = sorted(tested)
    k = np.array([len(tested[p] & mine) for p in names])
    size = np.array([len(tested[p]) for p in names])
    p = hypergeom.sf(k - 1, n_univ, size, n_mine) if names and n_mine else np.ones(len(names))
    q = bh(p)
    rows = [{"pathway": names[i], "size": int(size[i]), "overlap": int(k[i]), "expected": float(size[i] * n_mine / n_univ),
             "p": float(p[i]), "q": float(q[i]), "genes": sorted(tested[names[i]] & mine)}
            for i in range(len(names)) if q[i] < q_max and k[i] >= min_overlap]
    rows.sort(key=lambda r: (r["q"], -r["overlap"], r["pathway"]))
    return {"genes": len(genes), "genes_in_universe": n_mine, "tested": len(names), "rows": rows}


def overlap_links(kept: list[str], tested: dict[str, set[str]], min_coef: float = MIN_COEF) -> list[tuple[str, str, float, int]]:
    """Pairs of kept pathways whose full gene sets overlap: (a, b, overlap coefficient, shared genes), a < b."""
    out = []
    ks = sorted(kept)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            shared = len(tested[a] & tested[b])
            coef = shared / min(len(tested[a]), len(tested[b]))
            if shared and coef >= min_coef:
                out.append((a, b, coef, shared))
    return out


def clusters(kept: list[str], links: list[tuple[str, str, float, int]]) -> dict[str, int]:
    """Connected components of the map, numbered from 0 by size (largest first, ties by smallest member)."""
    parent = {p: p for p in kept}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b, *_ in links:
        parent[find(a)] = find(b)
    groups: dict[str, list[str]] = defaultdict(list)
    for p in kept:
        groups[find(p)].append(p)
    ordered = sorted(groups.values(), key=lambda g: (-len(g), min(g)))
    return {p: i for i, g in enumerate(ordered) for p in g}


def analyse(disease_genes: dict[str, set[str]], pathway_genes: dict[str, set[str]]) -> tuple[list[dict], list[dict], dict]:
    """All diseases. Returns enrichment rows, link rows and the summary (counts only)."""
    universe, tested = family(pathway_genes)
    rows, links, per = [], [], {}
    for d in sorted(disease_genes):
        e = enrich(disease_genes[d], universe, tested)
        kept = [r["pathway"] for r in e["rows"]]
        ls = overlap_links(kept, tested)
        cl = clusters(kept, ls)
        rows += [{"disease": d, **r, "cluster": cl[r["pathway"]]} for r in e["rows"]]
        links += [{"disease": d, "a": a, "b": b, "coef": c, "shared": s} for a, b, c, s in ls]
        per[d] = {"genes": e["genes"], "genes_in_universe": e["genes_in_universe"], "pathways": len(kept),
                  "clusters": len(set(cl.values()))}
    n = np.array([v["pathways"] for v in per.values()])
    g = np.array([v["genes_in_universe"] for v in per.values()])
    rho = spearmanr(n, g) if len(n) >= 3 and len(set(n)) > 1 and len(set(g)) > 1 else None
    with_any = [v for v in per.values() if v["pathways"]]
    summary = {"schema": SCHEMA, "rules": {"min_size": MIN_SIZE, "max_size": MAX_SIZE, "min_overlap": MIN_OVERLAP, "q_max": Q_MAX,
                                           "min_coef": MIN_COEF},
               "universe_genes": len(universe), "pathways": len(pathway_genes), "pathways_tested": len(tested),
               "diseases": len(per), "diseases_with_a_pathway": len(with_any),
               "genes_outside_universe_share": float(1 - g.sum() / max(sum(v["genes"] for v in per.values()), 1)) if per else None,
               "median_pathways": float(np.median([v["pathways"] for v in with_any])) if with_any else None,
               "median_clusters": float(np.median([v["clusters"] for v in with_any])) if with_any else None,
               "pathways_vs_genes_spearman": None if rho is None else float(rho.statistic),
               "enrichment_rows": len(rows), "links": len(links), "per_disease": per}
    return rows, links, summary


def run() -> dict:
    graph = DATA / "graph"
    if not (graph / "edges.parquet").exists():
        raise SystemExit("dig.v3.enrichment_map needs data/graph/edges.parquet and nodes.parquet (run `make graph` first); "
                         "nothing was written.")
    from ..ndex import EVIDENCE_OF, disease_gene_links
    have = set(pl.read_parquet_schema(graph / "edges.parquet"))
    cols = [c for c in ("subject", "predicate", "object", "evidence_type", "score", "sources", "source_versions",
                        "source_scores", "n_sources", "qualifiers") if c in have]
    E = pl.read_parquet(graph / "edges.parquet", columns=cols).filter(
        pl.col("predicate").is_in([*EVIDENCE_OF, "PARTICIPATES_IN", "IS_A"]))
    N = pl.read_parquet(graph / "nodes.parquet", columns=["id", "name"])
    label = dict(zip(N["id"], N["name"], strict=True))
    pathway_genes: dict[str, set[str]] = defaultdict(set)
    for g, p in E.filter(pl.col("predicate") == "PARTICIPATES_IN").select("subject", "object").iter_rows():
        pathway_genes[p].add(g)
    parents: dict[str, list[str]] = defaultdict(list)
    for child, parent in E.filter(pl.col("predicate") == "IS_A").select("subject", "object").iter_rows():
        parents[child].append(parent)
    all_genes = set(E.filter(pl.col("predicate").is_in(list(EVIDENCE_OF)))["object"].to_list())
    links, counts = disease_gene_links(E, all_genes, parents)
    tested_diseases = pl.read_parquet(REPORTS / "netsci" / "disease_modules.parquet")["disease"].to_list()
    disease_genes = {d: set(links.get(d, {})) for d in tested_diseases}
    rows, ls, s = analyse(disease_genes, dict(pathway_genes))
    s["local_only_filter"] = counts
    for r in rows:
        r["name"] = label.get(r["pathway"], r["pathway"])
        r["disease_name"] = label.get(r["disease"], r["disease"])
        r["gene_names"] = [label.get(g, g) for g in r["genes"]]
    V3.mkdir(parents=True, exist_ok=True)
    if not rows:                                         # keep the columns even when nothing is enriched
        raise SystemExit("no pathway is enriched for any disease: check the gene and pathway tables before writing a report")
    pl.DataFrame(rows, infer_schema_length=None).write_parquet(V3 / "enrichment_map.parquet")
    pl.DataFrame(ls, schema={"disease": pl.Utf8, "a": pl.Utf8, "b": pl.Utf8, "coef": pl.Float64, "shared": pl.Int64}
                 ).write_parquet(V3 / "enrichment_map_edges.parquet")
    (V3 / "enrichment_map.json").write_text(json.dumps(s, indent=1))
    from .index import enrichment_map_md
    enrichment_map_md(s)
    return s


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: v for k, v in out.items() if k != "per_disease"}, indent=1))
