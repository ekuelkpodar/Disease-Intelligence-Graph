"""v3 Phase 3a: enhancer -> gene (ENCODE-rE2G via OT 26.09 `enhancer_to_gene`) on GWAS credible sets, vs L2G.

Inputs: OT 26.09 `credible_set` (GWAS studies mapped to MONDO, 95% credible-set variants with posterior probability
PP) and `enhancer_to_gene` (48.8M links over 322 biosamples, already thresholded by OT at rE2G score >= 0.6).

Locus -> gene regulatory support (per GWAS credible set L and gene g):
    support(L, g) = sum over variants v in L of PP_v * max over biosamples b of score(v in an enhancer of g in b)
i.e. the expected rE2G score of the causal variant, if it sits in an enhancer linked to g (0 otherwise). The biosample
contributing most PP-weighted score is kept as the link's cell type / tissue.
Disease -> gene support = max over the disease's loci, propagated up MONDO (max over descendants), like the
L2G-based disease genes elsewhere in DIG.

Disease -> biosample: the PP mass of the disease's loci that falls in any enhancer of that biosample, compared with
the biosample's share of the genome covered by enhancers (enrichment = observed share / covered fraction; the
binomial-style z uses the number of loci). This is a simple heuristic, not S-LDSC.

Comparison with L2G (OT 26.09 evidence_gwas_credible_sets, one L2G score per locus x gene):
  - per locus: does the top rE2G gene equal the top L2G gene?
  - time split (dig/eval): new 26.09 gene-disease associations. The 26.09 GWAS positives are DEFINED by L2G >= 0.5,
    so that test is circular for L2G; the fair test uses the new associations from non-GWAS sources only
    (burden, ClinVar/EVA, Orphanet, G2P, Genomics England, ClinGen, UniProt). Both scorers use 26.09 GWAS, so both
    see GWAS published after 21.09 (shared time leakage; the comparison between them is still like for like).
"""
from __future__ import annotations

import json
import time
from collections import defaultdict

import duckdb
import numpy as np
import polars as pl

from ..config import FIGURES, PROCESSED, RAW
from ..eval import metrics as M
from ..eval.common import CACHE, SEED, write_json
from ..eval.splits import SRC_2609, Split, genetic_pairs, time_split_genes
from ..netsci import common as nc
from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
from . import direction as D

CHROMS = D.CHROMS
OUT = PROCESSED / "v3_regulatory"
CS = RAW / "open_targets" / "credible_set" / "*.parquet"
E2G = RAW / "open_targets" / "enhancer_to_gene" / "*.parquet"
L2G = RAW / "open_targets" / "evidence_gwas_credible_sets" / "*.parquet"
NON_GWAS = SRC_2609 - {"gwas_credible_sets"}
TOP_BIOSAMPLES = 10


# ------------------------------------------------------------------------------------------------ variant x enhancer
def _chrom(con: duckdb.DuckDBPyConnection, ch: str, loci_ids: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(locus, gene) support and (locus, biosample) PP mass for one chromosome."""
    con.register("keep", loci_ids.to_arrow())
    con.execute(f"""
        create or replace temp table v as
        select studyLocusId, l.variantId as variantId, l.posteriorProbability as pp,
               try_cast(split_part(l.variantId, '_', 2) as bigint) as pos   -- null for alt-contig ids (dropped)
        from (select studyLocusId, unnest(locus) as l from read_parquet('{CS}')
              where chromosome = '{ch}' and studyType = 'gwas' and studyLocusId in (select studyLocusId from keep))
        where l.is95CredibleSet and l.posteriorProbability > 0 and try_cast(split_part(l.variantId, '_', 2) as bigint) is not null""")
    con.execute(f"""
        create or replace temp table e as
        select biosampleId, geneId, "start" as s, "end" as t, score
        from read_parquet('{E2G}') where chromosome = '{ch}'""")
    con.execute("""
        create or replace temp table j as
        select v.studyLocusId, v.variantId, v.pp, e.geneId, e.biosampleId, max(e.score) as score
        from v join e on v.pos >= e.s and v.pos < e.t
        group by all""")
    lg = con.sql("""
        with per_v as (select studyLocusId, variantId, geneId, any_value(pp) as pp, max(score) as score from j group by all),
             sup as (select studyLocusId, geneId, sum(pp * score) as support, count(*) as n_variants from per_v group by all),
             per_b as (select studyLocusId, geneId, biosampleId, sum(pp * score) as w from j group by all),
             best as (select studyLocusId, geneId, arg_max(biosampleId, w) as biosample from per_b group by all)
        select sup.*, best.biosample from sup join best using (studyLocusId, geneId)""").pl()
    lb = con.sql("""
        with u as (select distinct studyLocusId, variantId, pp, biosampleId from j)
        select studyLocusId, biosampleId, sum(pp) as pp_mass from u group by all""").pl()
    return lg, lb


def coverage(con: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    """Fraction of the genome inside >= 1 enhancer interval of each biosample (intervals merged per chromosome)."""
    return con.sql(f"""
        with x as (select biosampleId, chromosome, "start" as s, "end" as t from read_parquet('{E2G}') group by all),
             o as (select *, max(t) over (partition by biosampleId, chromosome order by s
                                          rows between unbounded preceding and 1 preceding) as prev_t from x),
             g as (select *, sum(case when prev_t is null or s > prev_t then 1 else 0 end)
                               over (partition by biosampleId, chromosome order by s) as grp from o),
             m as (select biosampleId, chromosome, grp, min(s) as s, max(t) as t from g group by all)
        select biosampleId, sum(t - s) / 3.1e9 as covered from m group by all""").pl()


def build() -> dict:
    """Write OUT/locus_gene.parquet, locus_biosample.parquet, biosample_coverage.parquet (cached per chromosome)."""
    OUT.mkdir(parents=True, exist_ok=True)
    cache = CACHE / "re2g"
    cache.mkdir(parents=True, exist_ok=True)
    gw, _ = D._study_maps()
    loci = (pl.scan_parquet(CS).filter((pl.col("studyType") == "gwas") & pl.col("studyId").is_in(list(gw)))
            .select("studyLocusId", "studyId", "chromosome").collect())
    con = duckdb.connect()
    con.execute("set memory_limit='4GB'; set threads=4")
    lgs, lbs = [], []
    for ch in CHROMS:
        fg, fb = cache / f"lg_chr{ch}.parquet", cache / f"lb_chr{ch}.parquet"
        if not fg.exists():
            lg, lb = _chrom(con, ch, loci.filter(pl.col("chromosome") == ch).select("studyLocusId"))
            lg.write_parquet(fg)
            lb.write_parquet(fb)
            print(f"  rE2G chr{ch}: {lg.height:,} locus-gene links, {lb.height:,} locus-biosample", flush=True)
        lgs.append(pl.read_parquet(fg))
        lbs.append(pl.read_parquet(fb))
    lg = pl.concat(lgs).join(loci.select("studyLocusId", "studyId"), on="studyLocusId")
    lb = pl.concat(lbs).join(loci.select("studyLocusId", "studyId"), on="studyLocusId")
    lg.write_parquet(OUT / "locus_gene.parquet")
    lb.write_parquet(OUT / "locus_biosample.parquet")
    cov = coverage(con)
    cov.write_parquet(OUT / "biosample_coverage.parquet")
    return {"gwas_loci_mapped_to_mondo": loci.height, "loci_with_enhancer_link": lg["studyLocusId"].n_unique(),
            "locus_gene_links": lg.height, "genes_linked": lg["geneId"].n_unique(), "biosamples": cov.height}


# ------------------------------------------------------------------------------------------------ disease level
def _by_disease(df: pl.DataFrame) -> pl.DataFrame:
    gw, _ = D._study_maps()
    m = pl.DataFrame({"studyId": list(gw), "disease": list(gw.values())}, schema={"studyId": pl.String, "disease": pl.List(pl.String)})
    return df.join(m, on="studyId").explode("disease")


def propagate_max(d: pl.DataFrame, key: str, val: str) -> pl.DataFrame:
    """(disease, key, val) -> add every MONDO ancestor with the max over its descendants."""
    anc = nc.ancestors()
    best: dict[tuple[str, str], float] = {}
    for dis, k, v in d.select("disease", key, val).iter_rows():
        for a in (dis, *anc.get(dis, ())):
            if v > best.get((a, k), -1.0):
                best[(a, k)] = v
    return pl.DataFrame([(a, k, v) for (a, k), v in best.items()], schema={"disease": pl.String, key: pl.String, val: pl.Float64},
                        orient="row")


def disease_gene_support() -> pl.DataFrame:
    lg = _by_disease(pl.read_parquet(OUT / "locus_gene.parquet"))
    direct = lg.group_by("disease", "geneId").agg(pl.col("support").max())
    return propagate_max(direct, "geneId", "support").rename({"geneId": "gene", "support": "re2g"})


def l2g_frames() -> tuple[pl.DataFrame, pl.DataFrame]:
    """(locus, gene, l2g) and propagated (disease, gene, l2g max)."""
    ev = pl.read_parquet(L2G, columns=["studyLocusId", "targetId", "diseaseId", "score"])
    lg = ev.group_by("studyLocusId", "targetId").agg(pl.col("score").max().alias("l2g"))
    from ..eval.splits import _mondo_col
    dg = _mondo_col(ev).group_by("mondo", "targetId").agg(pl.col("score").max().alias("l2g"))
    dg = propagate_max(dg.rename({"mondo": "disease"}), "targetId", "l2g").rename({"targetId": "gene"})
    return lg, dg


def locus_agreement(lg_l2g: pl.DataFrame) -> dict:
    """Top rE2G gene vs top L2G gene per locus (loci with both)."""
    r = pl.read_parquet(OUT / "locus_gene.parquet").sort("support", descending=True).group_by("studyLocusId").first()
    t = lg_l2g.sort("l2g", descending=True).group_by("studyLocusId").first()
    j = r.join(t, on="studyLocusId")
    both = j.height
    agree = int((j["geneId"] == j["targetId"]).sum())
    # where they disagree: is the rE2G gene still among the locus's L2G candidates, and with what L2G?
    dis = j.filter(pl.col("geneId") != pl.col("targetId"))
    cand = dis.join(lg_l2g.rename({"targetId": "geneId", "l2g": "l2g_of_re2g_gene"}), on=["studyLocusId", "geneId"], how="left")
    return {"loci_with_both": both, "top_gene_agrees": agree, "fraction": agree / max(both, 1),
            "disagree_re2g_gene_has_l2g": int(cand["l2g_of_re2g_gene"].is_not_null().sum()),
            "disagree_re2g_gene_median_l2g": float(cand["l2g_of_re2g_gene"].median() or 0)}


# ------------------------------------------------------------------------------------------------ time split
def non_gwas_split(split: Split) -> Split:
    """Same diseases, training sets and exclusions; positives = new 26.09 associations from non-GWAS sources."""
    I = nc.interactome()
    new = genetic_pairs("26.09", NON_GWAS, 0.5)
    te: dict[str, set[int]] = defaultdict(set)
    for d, g in new.iter_rows():
        if g in I.index and d in split.exclude and I.index[g] not in split.exclude[d]:
            te[d].add(I.index[g])
    diseases = [d for d in split.diseases if len(te.get(d, ())) >= 1]
    return Split(name="time_split_genes_non_gwas", task="gene", candidates=split.candidates, diseases=diseases,
                 seeds={d: split.seeds[d] for d in diseases}, test={d: te[d] for d in diseases},
                 exclude={d: split.exclude[d] for d in diseases}, folds={d: "all" for d in diseases},
                 fold_train=split.fold_train, notes=split.notes, meta={**split.meta, "positives": "non-GWAS sources"})


def _matrix(split: Split, pairs: pl.DataFrame, val: str) -> np.ndarray:
    pos = {c: j for j, c in enumerate(split.candidates)}
    di = {d: i for i, d in enumerate(split.diseases)}
    S = np.zeros((len(split.diseases), len(split.candidates)))
    for d, g, v in pairs.select("disease", "gene", val).iter_rows():
        if d in di and g in pos:
            S[di[d], pos[g]] = v
    return S


def evaluate(split: Split, scores: dict[str, np.ndarray]) -> dict:
    """Per-disease AUROC / AUPRC (excluded columns dropped), bootstrap CI over diseases, paired deltas vs popularity."""
    out, per = {}, {}
    logpop = np.log1p(scores["popularity"])
    for name, S in scores.items():
        au, ap, cov, res = [], [], [], []
        for i, d in enumerate(split.diseases):
            m = np.ones(len(split.candidates), bool)
            m[list(split.exclude[d])] = False
            y = np.zeros(len(split.candidates), bool)
            y[list(split.test[d])] = True
            s = S[i, m] + 1e-9 * np.random.default_rng(SEED + i).random(m.sum())   # random tie-break among zeros
            au.append(M.auroc(s, y[m]))
            ap.append(M.auprc(s, y[m]))
            cov.append(float((S[i, m][y[m]] > 0).mean()) if y[m].any() else np.nan)
            res.append(M.residual_auroc(s, logpop[i, m], y[m]) if name != "popularity" else np.nan)
        per[name] = np.array(au)
        out[name] = {"median_auroc": float(np.nanmedian(au)), "auroc_ci": list(M.bootstrap_ci(np.array(au))),
                     "median_auprc": float(np.nanmedian(ap)), "positives_with_score": float(np.nanmean(cov)),
                     "median_residual_auroc": float(np.nanmedian(res)) if name != "popularity" else None}
    for name in scores:
        if name != "popularity":
            dlt = per[name] - per["popularity"]
            out[name]["delta_vs_popularity_mean"] = float(np.nanmean(dlt))
            out[name]["delta_vs_popularity_ci"] = list(M.paired_bootstrap_ci(per[name], per["popularity"]))
    if "re2g" in per and "l2g" in per:
        out["re2g_minus_l2g"] = {"mean": float(np.nanmean(per["re2g"] - per["l2g"])),
                                 "ci": list(M.paired_bootstrap_ci(per["re2g"], per["l2g"]))}
    return {"diseases": len(split.diseases), "positives": int(sum(len(v) for v in split.test.values())), "scorers": out}


def popularity(split: Split) -> np.ndarray:
    from ..eval.registry import REGISTRY
    return REGISTRY["popularity"].score(split)


# ------------------------------------------------------------------------------------------------ cell types
def biosample_enrichment(min_loci: int = 10) -> pl.DataFrame:
    """disease x biosample: share of the disease's locus PP mass in the biosample's enhancers vs covered fraction."""
    lb = _by_disease(pl.read_parquet(OUT / "locus_biosample.parquet"))
    cov = pl.read_parquet(OUT / "biosample_coverage.parquet")
    n = (_by_disease(pl.scan_parquet(CS).filter(pl.col("studyType") == "gwas").select("studyLocusId", "studyId").collect())
         .group_by("disease").agg(pl.col("studyLocusId").n_unique().alias("n_loci")))
    x = (lb.group_by("disease", "biosampleId").agg(pl.col("pp_mass").sum().alias("mass"))
         .join(n, on="disease").join(cov, on="biosampleId")
         .filter(pl.col("n_loci") >= min_loci)
         .with_columns((pl.col("mass") / pl.col("n_loci")).alias("share"))
         .with_columns((pl.col("share") / pl.col("covered")).alias("enrichment"),
                       ((pl.col("share") - pl.col("covered")) / (pl.col("covered") * (1 - pl.col("covered")) / pl.col("n_loci")).sqrt())
                       .alias("z")))
    names = pl.read_parquet(RAW / "open_targets" / "biosample" / "*.parquet", columns=["biosampleId", "biosampleName"])
    return x.join(names, on="biosampleId", how="left")


TEXTBOOK = [  # disease, expected biosample keyword (same 9 pairs as the v2 HPA cell-type lens where they map)
    ("MONDO:0005148", "pancrea"), ("MONDO:0004975", "microglia|brain|macrophage"), ("MONDO:0005011", "T cell|T-cell|lymph"),
    ("MONDO:0005147", "pancrea|islet|T cell"), ("MONDO:0004979", "lung|airway|T cell|eosinophil"),
    ("MONDO:0005301", "T cell|B cell|lymph"), ("MONDO:0008383", "T cell|lymph|synovial"),
    ("MONDO:0005010", "heart|coronary|aort|endothel|liver"), ("MONDO:0005044", "heart|aort|kidney|vascular|endothel"),
]


def textbook_check(enr: pl.DataFrame) -> list[dict]:
    names = dict(pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name"]).iter_rows())
    out = []
    for d, pat in TEXTBOOK:
        x = enr.filter(pl.col("disease") == d).sort("z", descending=True)
        if not x.height:
            out.append({"disease": d, "name": names.get(d, d), "expected": pat, "tested": False})
            continue
        top = x.head(5)["biosampleName"].fill_null("").to_list()
        hit = x.with_row_index("r").filter(pl.col("biosampleName").fill_null("").str.contains(f"(?i){pat}"))
        out.append({"disease": d, "name": names.get(d, d), "expected": pat, "tested": True, "top5": top,
                    "best_expected_rank": int(hit["r"][0]) + 1 if hit.height else None, "biosamples": x.height})
    return out


# ------------------------------------------------------------------------------------------------ run
def run() -> dict:
    t0 = time.time()
    built = build() if not (OUT / "biosample_coverage.parquet").exists() else json.loads((OUT / "_build.json").read_text())
    (OUT / "_build.json").write_text(json.dumps(built))
    sup = disease_gene_support()
    sup.write_parquet(OUT / "disease_gene_re2g.parquet")
    lg_l2g, dg_l2g = l2g_frames()
    agree = locus_agreement(lg_l2g)
    full = time_split_genes()
    fair = non_gwas_split(full)
    tests = {}
    for split in (full, fair):
        sc = {"popularity": popularity(split), "re2g": _matrix(split, sup, "re2g"), "l2g": _matrix(split, dg_l2g, "l2g")}
        sc["re2g_or_l2g"] = np.maximum(sc["re2g"], sc["l2g"])
        tests[split.name] = evaluate(split, sc)
    enr = biosample_enrichment()
    enr.write_parquet(OUT / "disease_biosample_enrichment.parquet")
    tb = textbook_check(enr)
    stats = {"build": built, "disease_gene_pairs": sup.height, "diseases_with_support": sup["disease"].n_unique(),
             "locus_agreement": agree, "time_split": tests, "textbook": tb,
             "biosample_enrichment": {"diseases": enr["disease"].n_unique(), "pairs": enr.height},
             "seconds": round(time.time() - t0, 1)}
    write_json("regulatory", stats)
    figure(stats)
    from .index import regulatory_md
    regulatory_md(stats)
    return stats


def figure(s: dict) -> None:
    fig, axes = new_fig(1, 2, (10, 3.6))
    for ax, (k, title) in zip(axes, (("time_split_genes", "All new 26.09 associations\n(GWAS positives are defined by L2G)"),
                                     ("time_split_genes_non_gwas", "New associations from non-GWAS sources")), strict=True):
        sc = s["time_split"][k]["scorers"]
        names = [n for n in ("popularity", "l2g", "re2g", "re2g_or_l2g") if n in sc]
        y = np.arange(len(names))[::-1]
        for i, n in enumerate(names):
            v = sc[n]
            ax.errorbar(v["median_auroc"], y[i], xerr=[[v["median_auroc"] - v["auroc_ci"][0]], [v["auroc_ci"][1] - v["median_auroc"]]],
                        fmt="o", color=CATEGORICAL[i], capsize=3)
        ax.axvline(0.5, color=TEXT, lw=0.8, ls="--")
        ax.set_yticks(y, names, fontsize=8)
        ax.set_xlabel("median per-disease AUROC (95% CI)")
        ax.set_title(title, loc="left", fontsize=9, color=TEXT)
    finish(fig, FIGURES / "v3_regulatory.png", "Source: reports/v3/regulatory.json")


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str)[:4000])
