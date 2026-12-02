"""Time-split holdout for gene-disease prediction, and multimodal gene embeddings (2D).

v1 evaluated link prediction on random edge splits, which leaks the future: an association found in 2025 can train
the model that is scored on one found in 2019. Here the model sees only Open Targets 21.09 (September 2021) genetic
associations and is scored on genetic associations that are new in 26.09.

  genetic association   datasource score >= SCORE_MIN from genetic sources present in both releases
                        (GWAS: ot_genetics_portal in 21.09, gwas_credible_sets in 26.09; plus EVA/ClinVar,
                        Gene2Phenotype, Genomics England, Orphanet, ClinGen, UniProt; gene_burden is new in 26.09)
  new positive          associated in 26.09, no genetic evidence at any score in 21.09
  evaluated diseases    >= MIN_TRAIN interactome genes in 21.09 and >= MIN_NEW new genes
  candidates            every interactome gene not associated with the disease in 21.09

Scorers (all see only 2021 associations):
  popularity            number of diseases the gene was associated with in 2021
  RWR                   random walk with restart (restart RESTART) on the STRING interactome from the 2021 genes
  embeddings            cosine of the gene's embedding to the centroid of the disease's 2021 genes, for
                        PPI (truncated SVD of the normalised adjacency), expression (GTEx v10 tissue profile, PCA),
                        pathways (Reactome membership, TF-IDF + SVD), and multimodal (the three blocks concatenated)
Metrics: per-disease AUROC and recall in the top 100 (hits@100); medians and means over diseases.
"""
from __future__ import annotations

import time
from collections import defaultdict

import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.sparse.linalg import svds
from sklearn.metrics import roc_auc_score

from ..config import FIGURES, PROCESSED, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import CATEGORICAL, TEXT, TEXT2, finish, new_fig
from . import common as c

SCORE_MIN = 0.5
MIN_TRAIN, MIN_NEW = 5, 3
RESTART = 0.5
DIM = 64
SRC_2109 = {"ot_genetics_portal", "eva", "gene2phenotype", "genomics_england", "orphanet", "clingen",
            "uniprot_literature", "uniprot_variants"}
SRC_2609 = {"gwas_credible_sets", "eva", "gene2phenotype", "genomics_england", "orphanet", "clingen",
            "uniprot_literature", "uniprot_variants", "gene_burden"}


def to_mondo() -> dict[str, str]:
    x = pl.read_parquet(PROCESSED / "xref_index.parquet")
    m = {f"{p}_{v.split(':', 1)[1]}": mid for p, v, mid in x.select("prefix", "xref", "mondo_id").iter_rows() if ":" in v}
    m |= {k.replace("ORPHA_", "Orphanet_"): v for k, v in m.items() if k.startswith("ORPHA_")}
    b = pl.read_parquet(PROCESSED / "xref_bridge_ot.parquet")
    m |= {x.replace(":", "_"): mid for x, mid in b.select("xref", "mondo_id").iter_rows()}
    return m


def pairs(release: str, srcs: set[str], min_score: float, mp: dict[str, str]) -> pl.DataFrame:
    if release == "21.09":
        lf = pl.scan_parquet(RAW / "open_targets_2109" / "associationByDatasourceDirect" / "*.parquet") \
            .filter(pl.col("datasourceId").is_in(srcs) & (pl.col("score") >= min_score)).select("diseaseId", "targetId")
    else:
        lf = pl.scan_parquet(RAW / "open_targets" / "association_by_datasource_direct" / "*.parquet") \
            .filter((pl.col("aggregationType") == "datasourceId") & pl.col("aggregationValue").is_in(srcs)
                    & (pl.col("associationScore") >= min_score)).select("diseaseId", "targetId")
    df = lf.unique().collect()
    df = df.with_columns(pl.when(pl.col("diseaseId").str.starts_with("MONDO_"))
                         .then(pl.col("diseaseId").str.replace("_", ":"))
                         .otherwise(pl.col("diseaseId").replace_strict(mp, default=None)).alias("mondo"))
    return df.drop_nulls("mondo").select("mondo", pl.col("targetId").alias("gene")).unique()


def embeddings(I) -> dict[str, np.ndarray]:
    n = len(I.names)
    out = {}
    deg = np.asarray(I.A.sum(1)).ravel()
    Dm = sp.diags(1 / np.sqrt(np.maximum(deg, 1)))
    u, s, _ = svds((Dm @ I.A @ Dm).astype(np.float64), k=DIM)
    out["PPI"] = u * s
    tpm = pl.read_parquet(PROCESSED / "gtex_tpm.parquet").pivot(on="tissue", index="gene", values="tpm")
    tissues = [t for t in tpm.columns if t != "gene"]
    X = np.zeros((n, len(tissues)))
    for g, *v in tpm.select("gene", *tissues).iter_rows():
        if g in I.index:
            X[I.index[g]] = np.log2(np.array(v, dtype=float) + 1)
    X = (X - X.mean(1, keepdims=True)) / np.maximum(X.std(1, keepdims=True), 1e-9)
    Xc = X - X.mean(0)
    U, S, _ = np.linalg.svd(Xc, full_matrices=False)
    out["expression"] = U[:, :32] * S[:32]
    pw = nc.edges().filter(pl.col("predicate") == "PARTICIPATES_IN").select("subject", "object")
    paths = {p: j for j, p in enumerate(sorted(set(pw["object"])))}
    r, cidx = [], []
    for g, p in pw.iter_rows():
        if g in I.index:
            r.append(I.index[g])
            cidx.append(paths[p])
    P = sp.csr_matrix((np.ones(len(r)), (r, cidx)), shape=(n, len(paths)))
    idf = np.log(n / np.maximum(np.asarray((P > 0).sum(0)).ravel(), 1))
    u, s, _ = svds((P @ sp.diags(idf)).astype(np.float64), k=DIM)
    out["pathways"] = u * s

    def unit(M):
        return M / np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-12)
    out["multimodal"] = np.hstack([unit(out["PPI"]), unit(out["expression"]), unit(out["pathways"])])
    return {k: unit(v) for k, v in out.items()}


def rwr(I, seeds: list[np.ndarray], restart: float = RESTART, iters: int = 40) -> np.ndarray:
    deg = np.asarray(I.A.sum(0)).ravel()
    W = I.A @ sp.diags(1 / np.maximum(deg, 1))
    P0 = np.zeros((I.A.shape[0], len(seeds)))
    for j, s in enumerate(seeds):
        P0[s, j] = 1 / len(s)
    P = P0.copy()
    for _ in range(iters):
        P = (1 - restart) * (W @ P) + restart * P0
    return P.T  # diseases x genes


def run() -> dict:
    t0 = time.time()
    I = nc.interactome()
    mp = to_mondo()
    old = pairs("21.09", SRC_2109, SCORE_MIN, mp)
    old_any = pairs("21.09", SRC_2109, 0.0, mp)
    new = pairs("26.09", SRC_2609, SCORE_MIN, mp)
    tr: dict[str, set[int]] = defaultdict(set)
    for d, g in old.iter_rows():
        if g in I.index:
            tr[d].add(I.index[g])
    seen: dict[str, set[int]] = defaultdict(set)
    for d, g in old_any.iter_rows():
        if g in I.index:
            seen[d].add(I.index[g])
    te: dict[str, set[int]] = defaultdict(set)
    for d, g in new.iter_rows():
        if g in I.index and I.index[g] not in seen[d]:
            te[d].add(I.index[g])
    diseases = sorted(d for d in tr if len(tr[d]) >= MIN_TRAIN and len(te.get(d, ())) >= MIN_NEW)
    pop = np.zeros(len(I.names))
    for s in tr.values():
        pop[list(s)] += 1
    emb = embeddings(I)
    seeds = [np.array(sorted(tr[d])) for d in diseases]
    R = rwr(I, seeds)
    scorers = ["popularity", "RWR", "PPI", "expression", "pathways", "multimodal", "multimodal+popularity"]
    res = {k: {"auroc": [], "hits100": []} for k in scorers}
    for j, d in enumerate(diseases):
        mask = np.ones(len(I.names), dtype=bool)
        mask[list(seen[d])] = False
        y = np.zeros(len(I.names), dtype=bool)
        y[list(te[d])] = True
        cand_y = y[mask]
        sc = {"popularity": pop, "RWR": R[j]}
        for k in ("PPI", "expression", "pathways", "multimodal"):
            cen = emb[k][seeds[j]].mean(0)
            sc[k] = emb[k] @ (cen / max(np.linalg.norm(cen), 1e-12))
        # exploratory, added after seeing that popularity wins: average of the two rank percentiles
        rk = lambda v: np.argsort(np.argsort(v)) / len(v)
        sc["multimodal+popularity"] = rk(sc["multimodal"]) + rk(pop)
        for k in scorers:
            s = sc[k][mask]
            res[k]["auroc"].append(roc_auc_score(cand_y, s))
            top = np.argsort(-s)[:100]
            res[k]["hits100"].append(cand_y[top].sum() / cand_y.sum())
    summ = {k: {"median_auroc": float(np.median(v["auroc"])), "mean_auroc": float(np.mean(v["auroc"])),
                "mean_hits100": float(np.mean(v["hits100"]))} for k, v in res.items()}
    beats_pop = {k: float(np.mean(np.array(res[k]["auroc"]) > np.array(res["popularity"]["auroc"]))) for k in scorers if k != "popularity"}
    stats = {"train_release": "21.09", "test_release": "26.09", "score_min": SCORE_MIN, "restart": RESTART, "dim": DIM,
             "train_pairs": old.height, "test_pairs_all": new.height,
             "new_pairs_evaluated": int(sum(len(te[d]) for d in diseases)), "diseases": len(diseases),
             "min_train": MIN_TRAIN, "min_new": MIN_NEW, "results": summ, "fraction_diseases_beating_popularity": beats_pop,
             "seconds": round(time.time() - t0, 1)}
    c.write_json("timesplit", stats)
    figure(res, stats)
    report(stats)
    return stats


def figure(res: dict, s: dict) -> None:
    fig, ax = new_fig(1, 1, (7.5, 4))
    ks = list(res)
    ax.boxplot([res[k]["auroc"] for k in ks], vert=False, widths=0.5, showfliers=False,
               medianprops={"color": CATEGORICAL[0], "linewidth": 2})
    ax.set_yticks(range(1, len(ks) + 1), ks)
    ax.axvline(0.5, color=TEXT2, ls="--", lw=1)
    ax.set_xlabel("per-disease AUROC for genetic associations that are new since 2021")
    ax.set_title("Predicting the future: trained on 2021, tested on 2026", loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "timesplit.png", f"{s['diseases']} diseases, {s['new_pairs_evaluated']:,} new gene-disease pairs. Source: reports/v2/timesplit.json")


def report(s: dict) -> None:
    beat = s["fraction_diseases_beating_popularity"]
    rows = "\n".join(f"| {k} | {v['median_auroc']:.3f} | {v['mean_auroc']:.3f} | {v['mean_hits100']:.3f} | "
                     + ("" if k == "popularity" else f"{100 * beat[k]:.0f}%") + " |" for k, v in s["results"].items())
    R = s["results"]
    single = [k for k in R if k not in ("popularity", "multimodal+popularity")]
    best = max(single, key=lambda k: R[k]["median_auroc"])
    hits = max(R, key=lambda k: R[k]["mean_hits100"])
    pop = R["popularity"]["median_auroc"]
    comb = R.get("multimodal+popularity")
    verdict = (f"no network or embedding scorer beats gene popularity on AUROC: popularity (how many diseases a gene was "
               f"already linked to) reaches a median of {pop:.3f}, the best network scorer, {best}, {R[best]['median_auroc']:.3f}. "
               if R[best]["median_auroc"] < pop else
               f"the best scorer is {best} (median AUROC {R[best]['median_auroc']:.3f} vs {pop:.3f} for popularity). ")
    verdict += (f"For recall in the top 100 candidates the best is {hits} (mean hits@100 {R[hits]['mean_hits100']:.3f} vs "
                f"{R['popularity']['mean_hits100']:.3f} for popularity). ")
    if comb:
        verdict += (f"Combining multimodal embeddings with popularity (exploratory, added after seeing this result) gives "
                    f"{comb['median_auroc']:.3f}. ")
    verdict += "v1 evaluated on random edge splits, which cannot show whether a scorer predicts discoveries made later."
    c.write_md("timesplit", f"""
# Time-split holdout: predicting genetic associations found after 2021

**Finding.** Trained only on Open Targets {s['train_release']} and scored on {s['new_pairs_evaluated']:,} genetic
associations that are new in {s['test_release']} ({s['diseases']} diseases), {verdict}

| Scorer | median AUROC | mean AUROC | mean hits@100 | diseases where it beats popularity |
|---|---|---|---|---|
{rows}

**Method.** Genetic sources present in both releases, datasource score >= {s['score_min']}; a "new" pair had no
genetic evidence at any score in {s['train_release']}. RWR restart {s['restart']}; embeddings of dimension {s['dim']}
(expression 32). Candidates are all interactome genes not associated with the disease in {s['train_release']}.

**Caveats.** The interactome (STRING 12.5), GTEx v10 and Reactome 98 are newer than 2021 and partly built from the
literature, so some future knowledge leaks in through the features; the popularity baseline shares that advantage.
New GWAS associations favour genes near already-known loci, which makes the task easier than discovering a new
mechanism. Hits@100 is recall among roughly 17,000 candidate genes.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str))
