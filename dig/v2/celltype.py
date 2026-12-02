"""Cell-type lens (2D): which cell types specifically express a disease's genes.

Data: Human Protein Atlas 26.0 single-cell type consensus (nCPM per gene in 154 cell types; scRNA-seq).
Specific genes per cell type: z-score of log2(nCPM + 1) across cell types >= Z_MIN and nCPM >= NCPM_MIN.
Disease genes: curated causal + GWAS (L2G >= 0.5), propagated up MONDO (a class inherits subclass genes); any gene
measured by HPA, not only interactome genes.
Test: one-sided hypergeometric enrichment per (disease, cell type) against all HPA genes; Benjamini-Hochberg over
every test. Diseases: >= MIN_GENES measured genes.
Sanity check: for diseases with a textbook cell type (e.g. retinitis pigmentosa and rod photoreceptors) we report
where that cell type ranks. Kellis-lab analyses such as Mathys et al. (Nature 2019) motivate the lens.
"""
from __future__ import annotations

import io
import re
import time
import zipfile
from collections import defaultdict

import numpy as np
import polars as pl
from scipy.stats import hypergeom

from ..config import FIGURES, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, TEXT, TEXT2, finish, new_fig
from . import common as c

Z_MIN, NCPM_MIN = 2.0, 10.0
MIN_GENES = 5
Q_MAX = 0.05
TOP_WEB = 12
# (disease name regex, expected cell-type regex) -- textbook pairs used only as a sanity check. The cell-type regexes
# use HPA's own names (HPA calls skeletal muscle fibres "myonuclei"); HPA has no enteric neurons.
CHECKS = [
    (r"^retinitis pigmentosa$", r"rod photoreceptor"),
    (r"^Alzheimer disease$", r"microglia"),
    (r"^type 1 diabetes mellitus$", r"T-cells|pancreatic endocrine|beta"),
    (r"^atrial fibrillation$", r"cardiomyocyte"),
    (r"^celiac disease$", r"T-cells"),
    (r"^familial hypercholesterolemia$", r"hepatocytes"),
    (r"^nephronophthisis$", r"proximal tubule|collecting duct|distal convoluted|connecting tubule"),
    (r"^epidermolysis bullosa$", r"basal keratinocytes|keratinocytes"),
    (r"^congenital myasthenic syndrome$", r"myonuclei|myosatellite"),
    (r"^Hirschsprung disease$", r"enteric neurons|enteric glia"),
]


def expression() -> tuple[list[str], list[str], np.ndarray]:
    with zipfile.ZipFile(RAW / "hpa_single_cell" / "rna_single_cell_type.tsv.zip") as z:
        raw = z.read(z.namelist()[0])
    df = pl.read_csv(io.BytesIO(raw), separator="\t").rename({"Cell type": "cell", "Gene": "gene"})
    wide = df.pivot(on="cell", index="gene", values="nCPM").fill_null(0)
    cells = [x for x in wide.columns if x != "gene"]
    return wide["gene"].to_list(), cells, wide.select(cells).to_numpy()


def run() -> dict:
    t0 = time.time()
    genes, cells, X = expression()
    L = np.log2(X + 1)
    Z = (L - L.mean(1, keepdims=True)) / np.maximum(L.std(1, keepdims=True), 1e-9)
    spec = (Z >= Z_MIN) & (X >= NCPM_MIN)  # genes x cells
    gi = {g: i for i, g in enumerate(genes)}
    e = nc.edges()
    dg = pl.concat([e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object"),
                    e.filter((pl.col("predicate") == "GWAS_LOCUS") & (pl.col("score") >= nc.L2G_MIN)).select("subject", "object")]).unique()
    direct: dict[str, set[int]] = defaultdict(set)
    for d, g in dg.iter_rows():
        if g in gi:
            direct[d].add(gi[g])
    anc = nc.ancestors()
    prop: dict[str, set[int]] = defaultdict(set)
    for d, s in direct.items():
        prop[d] |= s
        for a in anc.get(d, ()):
            prop[a] |= s
    diseases = sorted(d for d, s in prop.items() if len(s) >= MIN_GENES)
    N, K = len(genes), spec.sum(0)  # population, specific genes per cell
    n_d = []
    M = np.zeros((len(diseases), len(cells)), dtype=np.int32)
    for i, d in enumerate(diseases):
        idx = np.fromiter(prop[d], dtype=np.int64)
        M[i] = spec[idx].sum(0)
        n_d.append(len(idx))
    n_d = np.array(n_d)
    P = hypergeom.sf(M - 1, N, K[None, :], n_d[:, None])
    Q = nc.bh_fdr(P.ravel()).reshape(P.shape)
    fold = (M / n_d[:, None]) / (K[None, :] / N)
    name = nc.name_of()
    recs = {}
    for i, d in enumerate(diseases):
        o = np.argsort(P[i])[:TOP_WEB]
        recs[d] = [{"cell": cells[j], "k": int(M[i, j]), "n": int(n_d[i]), "fold": round(float(fold[i, j]), 2),
                    "q": float(Q[i, j])} for j in o if M[i, j] > 0]
    import json
    (c.CACHE / "celltype_by_disease.json").write_text(json.dumps({"cells": cells, "diseases": recs}))
    long = pl.DataFrame({"disease": np.repeat(diseases, len(cells)), "cell": np.tile(cells, len(diseases)),
                         "k": M.ravel(), "n": np.repeat(n_d, len(cells)), "fold": fold.ravel(), "p": P.ravel(), "q": Q.ravel()})
    long.filter(pl.col("q") < Q_MAX).with_columns(pl.lit("statistical").alias("evidence_type")).write_parquet(c.V2 / "celltype_enrichment.parquet")
    # sanity checks
    checks = []
    by_name = {name.get(d, ""): i for i, d in enumerate(diseases)}
    for drx, crx in CHECKS:
        hit = next((nm for nm in by_name if re.search(drx, nm, re.IGNORECASE)), None)
        if hit is None:
            checks.append({"disease": drx.strip("^$"), "expected": crx, "found": False})
            continue
        i = by_name[hit]
        order = np.argsort(P[i])
        ranks = [int(np.where(order == j)[0][0]) + 1 for j, cl in enumerate(cells) if re.search(crx, cl, re.IGNORECASE)]
        best = min(ranks) if ranks else None
        jbest = order[best - 1] if best else None
        checks.append({"disease": hit, "expected": crx, "found": True, "genes": int(n_d[i]), "best_rank": best,
                       "of": len(cells), "cell": cells[jbest] if best else None,
                       "q": float(Q[i, jbest]) if best else None, "top_cell": cells[order[0]]})
    found = [x for x in checks if x["found"] and x["best_rank"]]
    sig_any = int((Q < Q_MAX).any(1).sum())
    stats = {"source": "HPA 26.0 single-cell type consensus (nCPM)", "cell_types": len(cells), "genes": N,
             "specificity": {"z_min": Z_MIN, "ncpm_min": NCPM_MIN, "median_specific_genes_per_cell": float(np.median(K))},
             "diseases": len(diseases), "min_genes": MIN_GENES, "q_max": Q_MAX,
             "diseases_with_enriched_cell_type": sig_any, "tests": int(P.size),
             "sanity_checks": checks, "sanity_top3": sum(1 for x in found if x["best_rank"] <= 3),
             "sanity_top10": sum(1 for x in found if x["best_rank"] <= 10), "sanity_n": len(found),
             "seconds": round(time.time() - t0, 1)}
    c.write_json("celltype", stats)
    figure(stats)
    report(stats)
    return stats


def figure(s: dict) -> None:
    ok = [x for x in s["sanity_checks"] if x["found"] and x["best_rank"]]
    fig, ax = new_fig(1, 1, (7, 0.42 * len(ok) + 1.2))
    y = np.arange(len(ok))
    ax.barh(y, [x["best_rank"] for x in ok], color=BLUE)
    ax.set_yticks(y, [f"{x['disease'][:30]} -> {x['cell'][:26]}" for x in ok], fontsize=7.5)
    ax.invert_yaxis()
    for i, x in enumerate(ok):
        ax.text(x["best_rank"] + 0.5, i, f"rank {x['best_rank']} of {x['of']}", va="center", fontsize=7.5, color=TEXT2)
    ax.set_xlabel("rank of the expected cell type (1 = most enriched)")
    ax.set_title("Sanity check: does the textbook cell type come out on top?", loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "celltype_sanity.png", "HPA single-cell types. Source: reports/v2/celltype.json")


def report(s: dict) -> None:
    rows = "\n".join(
        f"| {x['disease']} | {x['expected']} | " + (f"{x['best_rank']} of {x['of']} ({x['cell']}) | {x['top_cell']} |"
                                                   if x.get("best_rank") else "expected cell type not in HPA | |")
        for x in s["sanity_checks"])
    c.write_md("celltype", f"""
# Cell-type lens

**Finding.** {s['diseases_with_enriched_cell_type']:,} of {s['diseases']:,} diseases (>= {s['min_genes']} genes) have at
least one cell type whose specific genes are enriched among the disease's genes (FDR < {s['q_max']} over
{s['tests']:,} tests). In the textbook sanity check the expected cell type ranks in the top 3 for {s['sanity_top3']} of
{s['sanity_n']} testable diseases and in the top 10 for {s['sanity_top10']}.

| Disease | expected cell type | rank of expected | top cell type |
|---|---|---|---|
{rows}

**Method.** HPA {s['cell_types']} cell types; specific gene = z >= {s['specificity']['z_min']:g} on log2 nCPM across cell
types and nCPM >= {s['specificity']['ncpm_min']:g} (median {s['specificity']['median_specific_genes_per_cell']:.0f} specific genes
per cell type). One-sided hypergeometric test; Benjamini-Hochberg.

**Caveats.** HPA cell types are pooled across tissues and donors; rare and disease-state cell types are missing.
Enrichment of expression is not evidence that the cell type causes the disease. Large GWAS gene sets dilute enrichment;
small Mendelian sets are noisy.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str)[:3000])
