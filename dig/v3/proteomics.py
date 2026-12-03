"""v3 Phase 4a: protein -> disease from pQTL x GWAS colocalisation (shippable) + observational check (local only).

PROTEIN_BIOMARKER_OF (gene -> disease, evidence class statistical): a GWAS credible set for the disease and a pQTL
credible set for the protein (UKB-PPP EUR, Sun 2018; Open Targets 26.09, CC0) colocalise (eCAVIAR CLPP >= 0.01;
pairs reused from the Phase 2 cache, dig/v3/direction.py). Direction: sign of sum PP_gwas * PP_pqtl * sign(beta_gwas *
beta_pqtl), so +1 means alleles that raise the protein raise disease risk.

Checks
  * known genes: share of pQTL-coloc pairs whose gene is already linked to the disease by NON-GWAS evidence
    (curated, burden, literature; OT 26.09 score >= 0.5), against a permutation null (disease labels shuffled
    across pairs) and against eQTL-coloc pairs.
  * time split (non-GWAS new positives, the fair test from Phase 3a): pQTL CLPP vs eQTL CLPP vs L2G vs popularity.
  * textbook pairs (PCSK9 / LPA -> coronary artery disease, APOE -> Alzheimer disease, ...).
  * observational: agreement with Deng et al. Cell 2025 (CC BY-NC; local only) when its tables are present in
    data/raw/deng_proteome/.
"""
from __future__ import annotations

import time

import numpy as np
import polars as pl

from ..config import FIGURES, PROCESSED, RAW
from ..eval.common import CACHE, SEED, write_json
from ..eval.splits import genetic_pairs, time_split_genes
from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
from . import direction as D
from . import regulatory as R

OUT = PROCESSED / "v3_protein_biomarker.parquet"
DENG = RAW / "deng_proteome"
N_PERM = 1000
# (protein, disease, name, expected sign of risk per higher plasma protein; None = not settled in the literature)
# PCSK9, LPA: higher -> more CAD (PCSK9 inhibitors, Lp(a) MR). IL6R: Asp358Ala raises soluble IL6R and protects.
# CFH: higher factor H protects against AMD. APOE: e4 lowers plasma apoE and raises Alzheimer risk.
TEXTBOOK = [("PCSK9", "MONDO:0005010", "coronary artery disease", 1), ("LPA", "MONDO:0005010", "coronary artery disease", 1),
            ("APOE", "MONDO:0004975", "Alzheimer disease", -1), ("IL6R", "MONDO:0005010", "coronary artery disease", -1),
            ("IL1RL1", "MONDO:0004979", "asthma", None), ("TYK2", "MONDO:0005011", "Crohn disease", None),
            ("CFH", "MONDO:0005150", "age-related macular degeneration", -1),
            ("SORT1", "MONDO:0005010", "coronary artery disease", None)]


def qtl_study_types() -> dict[str, str]:
    st = pl.read_parquet(RAW / "open_targets" / "study" / "*.parquet", columns=["studyId", "studyType", "projectId"])
    return dict(st.filter(pl.col("studyType").is_in(D.QTL_TYPES)).select("studyId", "studyType").iter_rows())


def coloc_pairs() -> pl.DataFrame:
    """(disease, gene, qtl_type, project, clpp, vote) for every colocalising GWAS x QTL credible-set pair (cached)."""
    files = sorted((CACHE / "coloc").glob("chr*.parquet"))
    if len(files) < len(D.CHROMS):
        D.coloc_votes()
        files = sorted((CACHE / "coloc").glob("chr*.parquet"))
    gw, qg = D._study_maps()
    st = pl.read_parquet(RAW / "open_targets" / "study" / "*.parquet", columns=["studyId", "studyType", "projectId"])
    p = pl.concat([pl.read_parquet(f) for f in files])
    p = (p.join(st.rename({"studyId": "studyId_q", "studyType": "qtl_type", "projectId": "project"}), on="studyId_q")
          .with_columns(pl.col("studyId").replace_strict(gw, default=None, return_dtype=pl.List(pl.String)).alias("disease"),
                        pl.col("studyId_q").replace_strict(qg, default=None).alias("gene"))
          .explode("disease").drop_nulls(["disease", "gene"]))
    return p.select("disease", "gene", "qtl_type", "project", "clpp", "vote")


def cis_pqtl_pairs() -> pl.DataFrame:
    """Coloc of GWAS credible sets with cis-pQTL credible sets only (OT isTransQtl == false); same CLPP rule as
    Phase 2. Trans-pQTL hubs (ABO, APOE, ...) shift hundreds of proteins at once and are not evidence about the
    protein's own gene."""
    f = CACHE / "coloc_cis_pqtl.parquet"
    if f.exists():
        return pl.read_parquet(f)
    gw, qg = D._study_maps()
    cs = pl.scan_parquet(R.CS)

    def rows(lf: pl.LazyFrame) -> pl.LazyFrame:
        return (lf.select("studyLocusId", "studyId", "locus").explode("locus").unnest("locus")
                  .filter(pl.col("is95CredibleSet") & pl.col("beta").is_not_null() & (pl.col("beta") != 0))
                  .select("studyLocusId", "studyId", "variantId", "posteriorProbability", pl.col("beta").sign().cast(pl.Int8).alias("s")))
    q = rows(cs.filter((pl.col("studyType") == "pqtl") & pl.col("isTransQtl").not_() & pl.col("studyId").is_in(list(qg)))).collect(engine="streaming")
    g = rows(cs.filter((pl.col("studyType") == "gwas") & pl.col("studyId").is_in(list(gw)))
             ).filter(pl.col("variantId").is_in(q["variantId"].unique().implode())).collect(engine="streaming")
    j = g.join(q, on="variantId", suffix="_q")
    w = pl.col("posteriorProbability") * pl.col("posteriorProbability_q")
    pair = (j.group_by("studyLocusId", "studyLocusId_q", "studyId", "studyId_q")
              .agg(w.sum().alias("clpp"), (w * pl.col("s") * pl.col("s_q")).sum().alias("signed"))
              .filter(pl.col("clpp") >= D.CLPP_MIN))
    out = (pair.with_columns(pl.col("signed").sign().cast(pl.Int8).alias("vote"),
                             pl.col("studyId").replace_strict(gw, default=None, return_dtype=pl.List(pl.String)).alias("disease"),
                             pl.col("studyId_q").replace_strict(qg, default=None).alias("gene"))
              .explode("disease").drop_nulls(["disease", "gene"]).filter(pl.col("vote") != 0)
              .join(pl.read_parquet(RAW / "open_targets" / "study" / "*.parquet", columns=["studyId", "projectId"])
                    .rename({"studyId": "studyId_q", "projectId": "project"}), on="studyId_q")
              .select("disease", "gene", pl.lit("pqtl_cis").alias("qtl_type"), "project", "clpp", "vote",
                      pl.lit(1).alias("_cis"), "studyLocusId", "studyLocusId_q"))
    out.drop("_cis").write_parquet(f)
    return out.drop("_cis")


def summarise(p: pl.DataFrame) -> pl.DataFrame:
    """Per (disease, gene): max CLPP, pairs, direction (CLPP-weighted vote sign, 0 if split)."""
    return (p.group_by("disease", "gene")
             .agg(pl.col("clpp").max(), pl.len().alias("n_pairs"), (pl.col("clpp") * pl.col("vote")).sum().alias("_s"),
                  pl.col("project").unique().sort().str.join(",").alias("projects"))
             .with_columns(pl.when(pl.col("_s").abs() < 1e-9).then(0).otherwise(pl.col("_s").sign()).cast(pl.Int8).alias("direction"))
             .drop("_s"))


def known_share(pairs: pl.DataFrame, known: set[tuple[str, str]], n_perm: int = N_PERM, seed: int = SEED) -> dict:
    """Observed share of (disease, gene) pairs in `known` vs the same pairs with disease labels permuted."""
    d, g = pairs["disease"].to_list(), pairs["gene"].to_list()
    obs = float(np.mean([(a, b) in known for a, b in zip(d, g, strict=True)])) if d else 0.0
    rng = np.random.default_rng(seed)
    da = np.array(d, dtype=object)
    null = [float(np.mean([(a, b) in known for a, b in zip(rng.permutation(da), g, strict=True)])) for _ in range(n_perm)]
    null = np.array(null)
    return {"pairs": len(d), "share_known": obs, "null_mean": float(null.mean()),
            "fold": obs / null.mean() if null.mean() > 0 else None, "p_perm": float((1 + (null >= obs).sum()) / (n_perm + 1))}


def textbook(direct: pl.DataFrame, sym: dict[str, str]) -> list[dict]:
    rev = {}
    for gid, s in sym.items():
        rev.setdefault(s, gid)
    out = []
    for s, d, dn, exp in TEXTBOOK:
        g = rev.get(s)
        hit = direct.filter((pl.col("disease") == d) & (pl.col("gene") == g))
        out.append({"gene": s, "disease": dn, "found": hit.height > 0,
                    "clpp": float(hit["clpp"][0]) if hit.height else None,
                    "direction": int(hit["direction"][0]) if hit.height else None, "expected": exp})
    return out


def deng_check(direct: pl.DataFrame, sym: dict[str, str]) -> dict:
    """Observational agreement (local only). Activated when the Deng et al. supplementary tables are present."""
    files = sorted(DENG.glob("*.xlsx")) + sorted(DENG.glob("*.csv")) + sorted(DENG.glob("*.tsv"))
    if not files:
        return {"available": False, "note": "Deng et al. Cell 2025 tables not present (manual download; CC BY-NC, local only)"}
    return {"available": True, "files": [f.name for f in files], "note": "parser not written yet: table layout unknown"}


EDGES = PROCESSED / "edges_protein_biomarker_of.parquet"


def edges(pq_: pl.DataFrame) -> pl.DataFrame:
    """Direct (unpropagated) cis-pQTL coloc pairs as PROTEIN_BIOMARKER_OF edges, gene -> disease."""
    from ..schema import conform
    q = pq_.select(pl.struct(n_pairs="n_pairs", direction="direction", projects="projects",
                             score=pl.lit("max CLPP, cis-pQTL x GWAS credible sets (eCAVIAR)"))
                   .struct.json_encode().alias("qualifiers"))
    e = pl.DataFrame({"subject": pq_["gene"], "predicate": "PROTEIN_BIOMARKER_OF", "object": pq_["disease"],
                      "source": "OpenTargets:credible_set (pQTL x GWAS coloc, DIG)", "source_version": "26.09",
                      "evidence_type": "statistical", "score": pq_["clpp"]}).with_columns(q)
    return conform(e)


def run() -> dict:
    t0 = time.time()
    p = coloc_pairs()
    sym = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).drop_nulls().iter_rows())
    pq_all = summarise(p.filter(pl.col("qtl_type") == "pqtl"))           # cis + trans, for comparison only
    cis = cis_pqtl_pairs()
    pq_ = summarise(cis)
    eq_ = summarise(p.filter(pl.col("qtl_type") == "eqtl"))
    pq_.with_columns(pl.col("gene").replace_strict(sym, default=None).alias("symbol")).write_parquet(OUT)
    nodes = set(pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id"])["id"])
    shipped = pq_.filter(pl.col("disease").is_in(list(nodes)))      # OT uses a few MONDO terms absent from DIG's MONDO
    edges(shipped).write_parquet(EDGES)
    known = set(genetic_pairs("26.09", R.NON_GWAS, 0.5).iter_rows())
    ks = {"pqtl": known_share(pq_, known), "pqtl_cis_and_trans": known_share(pq_all, known), "eqtl": known_share(eq_, known)}
    full = time_split_genes()
    fair = R.non_gwas_split(full)
    _, dg_l2g = R.l2g_frames()
    tests = {}
    for split in (full, fair):
        sc = {"popularity": R.popularity(split),
              "pqtl_coloc": R._matrix(split, R.propagate_max(pq_, "gene", "clpp"), "clpp"),
              "pqtl_cis_and_trans": R._matrix(split, R.propagate_max(pq_all, "gene", "clpp"), "clpp"),
              "eqtl_coloc": R._matrix(split, R.propagate_max(eq_, "gene", "clpp"), "clpp"),
              "l2g": R._matrix(split, dg_l2g, "l2g")}
        tests[split.name] = R.evaluate(split, sc)
    pg, eg = set(pq_["gene"]), set(eq_["gene"])
    qg = D._study_maps()[1]
    measured = {qg[s] for s, t in qtl_study_types().items() if t == "pqtl" and s in qg}
    stats = {"pairs": pq_.height, "edges_shipped": shipped.height, "edges_dropped_disease_not_in_mondo": pq_.height - shipped.height, "diseases": pq_["disease"].n_unique(), "genes": pq_["gene"].n_unique(),
             "proteins_measured": len(measured),
             "projects": dict(cis.group_by("project").len().iter_rows()),
             "cis_and_trans": {"pairs": pq_all.height, "genes": pq_all["gene"].n_unique(), "diseases": pq_all["disease"].n_unique()},
             "direction": {"risk_up": int((pq_["direction"] == 1).sum()), "risk_down": int((pq_["direction"] == -1).sum()),
                           "split": int((pq_["direction"] == 0).sum())},
             "eqtl_pairs": eq_.height, "gene_overlap_with_eqtl": len(pg & eg), "genes_pqtl_only": len(pg - eg),
             "pairs_also_eqtl": pq_.join(eq_.select("disease", "gene"), on=["disease", "gene"]).height,
             "known_share": ks, "time_split": tests, "textbook": textbook(pq_, sym), "deng": deng_check(pq_, sym),
             "seconds": round(time.time() - t0, 1)}
    write_json("protein_biomarker", stats)
    figure(stats)
    try:
        from .index import protein_biomarker_md
        protein_biomarker_md(stats)
    except ImportError:
        pass
    return stats


def figure(s: dict) -> None:
    fig, (a, b) = new_fig(1, 2, size=(10, 3.6))
    ks = s["known_share"]
    lab = ["pQTL coloc", "eQTL coloc"]
    obs = [100 * ks["pqtl"]["share_known"], 100 * ks["eqtl"]["share_known"]]
    nul = [100 * ks["pqtl"]["null_mean"], 100 * ks["eqtl"]["null_mean"]]
    x = np.arange(2)
    a.bar(x - 0.2, obs, 0.4, color=CATEGORICAL[0], label="observed")
    a.bar(x + 0.2, nul, 0.4, color="#c4c4c4", label="disease labels permuted")
    a.set_xticks(x, lab)
    a.set_ylabel("% of pairs already linked by non-GWAS evidence", color=TEXT)
    a.legend(frameon=False, fontsize=8)
    a.set_title("Known disease genes among colocalising pairs", fontsize=10)
    t = s["time_split"]["time_split_genes_non_gwas"]["scorers"]
    names = ["popularity", "l2g", "eqtl_coloc", "pqtl_coloc"]
    v = [t[n]["median_auroc"] for n in names]
    lo = [max(0.0, t[n]["median_auroc"] - t[n]["auroc_ci"][0]) for n in names]
    hi = [max(0.0, t[n]["auroc_ci"][1] - t[n]["median_auroc"]) for n in names]
    b.barh(range(4), v, xerr=[lo, hi], color=[CATEGORICAL[i] for i in range(4)])
    b.set_yticks(range(4), ["popularity", "L2G", "eQTL coloc", "pQTL coloc"])
    b.axvline(0.5, color="#999", lw=0.8, ls="--")
    b.set_xlabel("AUROC, new non-GWAS disease genes (time split)", color=TEXT)
    b.set_title("Held-out prediction", fontsize=10)
    finish(fig, FIGURES / "v3_protein_biomarker.png",
           "pQTL (UKB-PPP, Sun 2018) and GWAS credible sets: Open Targets 26.09 (CC0). Error bars: bootstrap 95% CI over diseases.")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=1, default=str)[:3000])
