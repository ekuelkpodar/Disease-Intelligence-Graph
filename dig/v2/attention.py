"""Research attention vs evidence: the attention iceberg (2A).

How many papers mention a disease, against how much genetic evidence and how much hospital burden it has.
Papers: PubTator3 disease annotations (NCBI, public domain), one count per PMID per concept, mapped to MONDO through
MeSH and OMIM cross-references. Genetic evidence: distinct genes with curated causal or GWAS (L2G >= 0.5) links
annotated directly on the disease (not inherited from subclasses). Burden: mean age-group hospital prevalence from
the Austrian comorbidity data, for diseases whose ICD-10 code maps exactly.

Attention residual: OLS of log10(papers + 1) on log10(genes + 1) over diseases with >= 1 gene and >= 1 paper; a
negative residual means fewer papers than diseases with the same genetic evidence usually get.
"""
from __future__ import annotations

import json
import time

import numpy as np
import polars as pl
from scipy.stats import spearmanr

from ..config import FIGURES, PROCESSED, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig
from . import common as c

MIN_GENES_LIST = 10


def gini(x: np.ndarray) -> float:
    x = np.sort(x)
    n = len(x)
    return float((2 * np.arange(1, n + 1) - n - 1).dot(x) / (n * x.sum()))


def run() -> dict:
    t0 = time.time()
    pt = pl.read_parquet(RAW / "pubtator3" / "disease_paper_counts.parquet")
    xr = (pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "xrefs"]).explode("xrefs").drop_nulls()
          .filter(pl.col("xrefs").str.contains(r"^(MESH|OMIM):")).rename({"xrefs": "concept"}))
    mp = xr.join(pt, on="concept")
    shared = mp.group_by("concept").agg(pl.col("id").n_unique().alias("k"))
    papers = (mp.join(shared, on="concept").group_by("id")
              .agg(pl.col("papers").max(), pl.col("concept").first(), (pl.col("k") > 1).any().alias("concept_shared")))
    e = nc.edges()
    genes = (pl.concat([e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object"),
                        e.filter((pl.col("predicate") == "GWAS_LOCUS") & (pl.col("score") >= nc.L2G_MIN)).select("subject", "object")])
             .unique().group_by("subject").agg(pl.len().alias("genes")).rename({"subject": "id"}))
    meta = nc.disease_meta().select("id", "name", "top_category", "rare")
    df = meta.join(papers, on="id", how="left").join(genes, on="id", how="left").with_columns(
        pl.col("papers").fill_null(0), pl.col("genes").fill_null(0))
    # hospital prevalence (exact ICD-10 matches only)
    cm_path = c.CACHE / "comorbidity_by_code.json"
    if cm_path.exists():
        cm = json.loads(cm_path.read_text())["codes"]
        icd = pl.read_parquet(c.V2 / "icd10_mondo_map.parquet").filter(pl.col("match") == "exact")
        prev = icd.with_columns(pl.col("icd").map_elements(lambda k: float(np.mean(cm[k]["prev"])), return_dtype=pl.Float64)
                                .alias("hospital_prev")).group_by("mondo").agg(pl.col("hospital_prev").max(), pl.col("icd").first())
        df = df.join(prev.rename({"mondo": "id"}), on="id", how="left")
    fit = df.filter((pl.col("genes") > 0) & (pl.col("papers") > 0))
    x, yv = np.log10(fit["genes"].to_numpy() + 1), np.log10(fit["papers"].to_numpy() + 1)
    b, a = np.polyfit(x, yv, 1)
    df = df.with_columns(pl.when((pl.col("genes") > 0) & (pl.col("papers") > 0))
                         .then((pl.col("papers") + 1).log10() - (a + b * (pl.col("genes") + 1).log10())).alias("residual"))
    df = df.with_columns(pl.col("residual").rank("average").truediv(pl.col("residual").count()).alias("residual_pct"))
    df.write_parquet(c.V2 / "attention.parquet")
    rho_g = spearmanr(fit["genes"], fit["papers"])
    pv = df.filter(pl.col("hospital_prev").is_not_null() & (pl.col("papers") > 0)) if "hospital_prev" in df.columns else None
    rho_p = spearmanr(pv["hospital_prev"], pv["papers"]) if pv is not None and pv.height > 10 else None
    p_all = df.filter(pl.col("papers") > 0)["papers"].to_numpy()
    top1 = np.sort(p_all)[::-1][: max(1, len(p_all) // 100)].sum() / p_all.sum()
    cols = ["name", "papers", "genes", "residual"]
    listable = df.filter((pl.col("genes") >= MIN_GENES_LIST) & pl.col("residual").is_not_null() & ~pl.col("concept_shared"))
    under = listable.sort("residual").head(12).select(cols).to_dicts()
    over = listable.sort("residual", descending=True).head(12).select(cols).to_dicts()
    stats = {
        "source": "PubTator3 disease annotations (NCBI), MeSH/OMIM -> MONDO", "concepts": pt.height,
        "diseases_with_papers": int((df["papers"] > 0).sum()), "diseases_total": df.height,
        "diseases_with_genes": int((df["genes"] > 0).sum()), "fit_diseases": fit.height,
        "fit_slope": float(b), "fit_intercept": float(a),
        "spearman_papers_genes": float(rho_g.statistic), "spearman_papers_genes_p": float(rho_g.pvalue),
        "spearman_papers_hospital_prev": None if rho_p is None else float(rho_p.statistic),
        "prevalence_diseases": 0 if pv is None else pv.height,
        "gini_papers": gini(p_all), "share_papers_top1pct_diseases": float(top1),
        "diseases_with_genes_no_papers": int(((df["genes"] > 0) & (df["papers"] == 0)).sum()),
        "under_studied": under, "over_studied": over, "min_genes_for_list": MIN_GENES_LIST,
        "seconds": round(time.time() - t0, 1),
    }
    c.write_json("attention", stats)
    figure(df, stats)
    report(stats)
    return stats


def figure(df: pl.DataFrame, s: dict) -> None:
    fig, ax = new_fig(1, 1, (7, 4.4))
    d = df.filter((pl.col("genes") > 0) & (pl.col("papers") > 0))
    rng = np.random.default_rng(0)
    gx = d["genes"].to_numpy() * np.exp(rng.uniform(-0.12, 0.12, d.height))
    ax.scatter(gx, d["papers"].to_numpy(), s=5, alpha=0.35, color=GRAY, edgecolors="none")
    xs = np.logspace(0, np.log10(d["genes"].max() + 1), 50)
    ax.plot(xs, 10 ** (s["fit_intercept"] + s["fit_slope"] * np.log10(xs + 1)) - 1, color=BLUE, lw=2, label="expected papers for the evidence")
    for r in s["under_studied"][:5]:
        ax.annotate(r["name"][:34], (r["genes"], max(r["papers"], 1)), fontsize=6.5, color=TEXT2, xytext=(4, -3), textcoords="offset points")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("disease genes (curated causal + GWAS L2G >= 0.5)")
    ax.set_ylabel("papers mentioning the disease (PubTator3)")
    ax.set_title("Research attention follows genetic evidence only loosely", loc="left", fontsize=10, color=TEXT)
    ax.legend(frameon=False, fontsize=8)
    finish(fig, FIGURES / "attention_iceberg.png", f"{s['fit_diseases']:,} diseases. Source: reports/v2/attention.json")


def report(s: dict) -> None:
    def tab(rows):
        return "\n".join(f"| {r['name']} | {r['papers']:,} | {r['genes']} | {r['residual']:.2f} |" for r in rows)
    prev = (f"Papers track hospital prevalence with Spearman rho {s['spearman_papers_hospital_prev']:.2f} over "
            f"{s['prevalence_diseases']} diseases with an exact ICD-10 match." if s["spearman_papers_hospital_prev"] is not None else "")
    c.write_md("attention", f"""
# Research attention vs evidence (the attention iceberg)

**Finding.** Attention is concentrated: the top 1% of diseases account for {100 * s['share_papers_top1pct_diseases']:.0f}%
of disease-paper mentions (Gini {s['gini_papers']:.2f}). Paper counts rise with genetic evidence (Spearman rho
{s['spearman_papers_genes']:.2f} over {s['fit_diseases']:,} diseases) but loosely, so diseases with the same genetic
evidence differ by orders of magnitude in attention. {prev}
{s['diseases_with_genes_no_papers']:,} diseases with genes have no paper count because no MeSH/OMIM cross-reference links
them to a PubTator concept; that is a mapping gap, not an absence of research, and they are left out of the fit.

Fewest papers for their genetic evidence (>= {s['min_genes_for_list']} genes, MeSH/OMIM concept not shared with another
MONDO class; residual in log10 papers):

| Disease | papers | genes | residual |
|---|---|---|---|
{tab(s['under_studied'])}

Most papers for their genetic evidence (same filters):

| Disease | papers | genes | residual |
|---|---|---|---|
{tab(s['over_studied'])}

**Method.** PubTator3 ({s['concepts']:,} disease concepts), counted once per PMID; MeSH/OMIM xrefs to MONDO; when
several MeSH ids map to one disease the largest count is used. OLS on log10 scales.

**Caveats.** PubTator's disease recognition misses and merges names; a MeSH heading can be broader than the MONDO class
it maps to (shared concepts are flagged in `attention.parquet`). Genetic evidence is itself shaped by attention (more
studied diseases get more GWAS), so the residual understates the gap. Some gene counts are inflated by GWAS of related
quantitative traits that Open Targets maps to the disease (a disease-level "thrombocytopenia" can inherit platelet-count
loci); check the Genes tab before reading a residual as neglect. Papers measure attention, not quality.
""")


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str)[:2500])
