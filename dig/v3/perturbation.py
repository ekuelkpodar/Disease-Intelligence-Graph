"""v3 Phase 4c: perturbation signatures and a signature-reversal (connectivity) scorer.

Drug signatures
  * Tahoe-100M (CC0, huggingface tahoebio/Tahoe-100M@349e2a5): DESeq2 pseudobulk drug vs DMSO per cell line x dose.
    The 1,026 shards (~89 GB) are streamed one at a time and never stored. Per shard we keep the Wald statistic of
    the 978 L1000 landmark genes (every dose), written to CACHE/tahoe/part-*.parquet
    (resumable). The drug signature is the mean of that statistic over cell lines.
  * LINCS L1000 consensus signatures (Himmelstein et al., figshare 3085426, CC BY 4.0): moderated z per DrugBank drug,
    restricted to the same landmark genes.
Disease signatures: Open Targets Expression Atlas evidence (CC0), log2 fold change of differentially expressed genes
per disease, restricted to the landmark genes.
Connectivity: cosine between the disease signature and the drug signature on shared landmark genes; reversal score =
-cosine (a drug that pushes the disease genes the other way scores high). Evaluated as a Scorer on the eval harness.
"""
from __future__ import annotations

import bz2
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import polars as pl
import requests

from ..config import FIGURES, PROCESSED, RAW
from ..download import UA
from ..eval.baselines import Scorer
from ..eval.common import CACHE, SEED, write_json
from ..eval.splits import Split
from . import regulatory as R

TAHOE_REV = "349e2a55f5538a3e73b32a06c6bdd8e9e87011e8"
TAHOE = f"https://huggingface.co/datasets/tahoebio/Tahoe-100M/resolve/{TAHOE_REV}/metadata/"
N_SHARDS = 1026
TAHOE_CACHE = CACHE / "tahoe"
STREAM_LOG = CACHE / "tahoe_stream.json"
LINCS = RAW / "lincs"
OUT = PROCESSED / "v3_reversal.parquet"


def landmarks() -> pl.DataFrame:
    """The 978 L1000 landmark genes (entrez id, symbol)."""
    g = pl.read_csv(LINCS / "genes.tsv", separator="\t", schema_overrides={"entrez_gene_id": pl.String})
    return g.filter(pl.col("status") == "measured").select(pl.col("entrez_gene_id").alias("entrez"), "symbol")


def reduce_shard(df: pl.DataFrame, genes: list[str]) -> pl.DataFrame:
    """Landmark genes only, Wald stat and log2 fold change. A shard holds one cell line x dose slice, so the
    highest-dose choice happens later, across shards (drug_signatures)."""
    return (df.filter(pl.col("gene_name").is_in(genes))
              .select("drug", pl.col("Cell_ID_DepMap").alias("cell_line"), pl.col("concentration").cast(pl.Float32),
                      pl.col("gene_name").alias("gene"), pl.col("stat").cast(pl.Float32),
                      pl.col("log2FoldChange").cast(pl.Float32).alias("lfc")))


def _shard(i: int, genes: list[str]) -> int:
    out = TAHOE_CACHE / f"part-{i:05d}.parquet"
    if out.exists():
        return 0
    url = TAHOE + f"pseudobulk_differential_expression/train-{i:05d}-of-{N_SHARDS:05d}.parquet"
    for attempt in range(5):
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=600)
            r.raise_for_status()
            break
        except requests.RequestException:
            if attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))
    cols = ["gene_name", "stat", "log2FoldChange", "drug", "Cell_ID_DepMap", "concentration"]
    red = reduce_shard(pl.read_parquet(io.BytesIO(r.content), columns=cols), genes)
    tmp = out.with_suffix(".tmp")
    red.write_parquet(tmp)
    tmp.rename(out)
    return len(r.content)


def _stream_log() -> dict:
    """Measured size of the full stream (written by stream_tahoe), so reports never hand-type it."""
    return {"stream": json.loads(STREAM_LOG.read_text())} if STREAM_LOG.exists() else {}


def stream_tahoe(shards: range = range(N_SHARDS), workers: int = 4) -> dict:
    TAHOE_CACHE.mkdir(parents=True, exist_ok=True)
    genes = landmarks()["symbol"].to_list()
    t0, done, nbytes = time.time(), 0, 0
    with ThreadPoolExecutor(workers) as ex:
        for b in ex.map(lambda i: _shard(i, genes), shards):
            done += 1
            nbytes += b
            if done % 25 == 0:
                print(f"{done}/{len(shards)} shards, {nbytes / 1e9:.1f} GB read, {time.time() - t0:.0f}s", flush=True)
    out = {"shards": len(shards), "gb_read": round(nbytes / 1e9, 1), "seconds": round(time.time() - t0)}
    if len(shards) == N_SHARDS:
        STREAM_LOG.write_text(json.dumps(out))
    return out


# ------------------------------------------------------------------------------------------------ signatures
def _chembl_maps() -> tuple[dict[str, str], dict[str, str]]:
    """DrugBank id -> ChEMBL parent, and lower-case name/synonym/trade name -> ChEMBL parent (OT 26.09)."""
    m = pl.read_parquet(RAW / "open_targets" / "drug_molecule" / "*.parquet",
                        columns=["id", "name", "parentId", "synonyms", "tradeNames", "crossReferences"])
    db, nm = {}, {}
    for cid, name, parent, syn, trade, xr in m.iter_rows():
        tgt = parent or cid
        for x in xr or []:
            if x["source"] == "drugbank":
                for i in x["ids"]:
                    db.setdefault(i, tgt)
        for s in [name, *(x["label"] for x in syn or []), *(x["label"] for x in trade or [])]:
            if s:
                nm.setdefault(s.lower(), tgt)
    return db, nm


def _zrows(df: pl.DataFrame, genes: list[str]) -> pl.DataFrame:
    """Wide (id, genes...) -> each row z-scored across genes (signature shape, not magnitude)."""
    X = df.select(genes).to_numpy().astype(np.float64)
    X = (X - X.mean(1, keepdims=True)) / (X.std(1, keepdims=True) + 1e-12)
    return pl.DataFrame(X, schema=genes).insert_column(0, df["id"])


def lincs_signatures() -> pl.DataFrame:
    """(id = ChEMBL, landmark symbols...) from the L1000 consensus moderated z (DrugBank-keyed)."""
    lm = landmarks()
    sym = dict(lm.iter_rows())
    raw = bz2.decompress((LINCS / "consensi-drugbank.tsv.bz2").read_bytes())
    df = pl.read_csv(io.BytesIO(raw), separator="\t", infer_schema_length=0)
    keep = [c for c in df.columns[1:] if c in sym]
    df = df.select(pl.col("perturbagen").alias("db"), *[pl.col(c).cast(pl.Float64).alias(sym[c]) for c in keep])
    db, _ = _chembl_maps()
    df = df.with_columns(pl.col("db").replace_strict(db, default=None).alias("id")).drop_nulls("id")
    genes = [sym[c] for c in keep]
    df = df.group_by("id").agg([pl.col(g).mean() for g in genes])
    return _zrows(df, genes)


def tahoe_signatures() -> tuple[pl.DataFrame, dict]:
    """(id = ChEMBL, landmark symbols...): per drug x cell line the highest dose, then the mean Wald stat over cell
    lines, z-scored across genes."""
    parts = sorted(TAHOE_CACHE.glob("part-*.parquet"))
    lf = pl.scan_parquet(parts)
    top = lf.group_by("drug", "cell_line").agg(pl.col("concentration").max().alias("_c"))
    x = (lf.join(top, on=["drug", "cell_line"]).filter(pl.col("concentration") == pl.col("_c"))
           .group_by("drug", "gene").agg(pl.col("stat").mean(), pl.col("cell_line").n_unique().alias("n_cell_lines"))
           .collect(engine="streaming"))
    wide = x.pivot(on="gene", index="drug", values="stat").fill_null(0.0)
    _, nm = _chembl_maps()
    wide = wide.with_columns(pl.col("drug").str.to_lowercase().replace_strict(nm, default=None).alias("id"))
    meta = {"shards": len(parts), "drugs": wide.height, "drugs_mapped_to_chembl": int(wide["id"].is_not_null().sum()),
            "cell_lines": int(x["n_cell_lines"].max()) if x.height else 0}
    wide = wide.drop("drug").drop_nulls("id")
    genes = [c for c in wide.columns if c != "id"]
    wide = wide.group_by("id").agg([pl.col(g).mean() for g in genes])
    return _zrows(wide, genes), meta


def disease_signatures(min_genes: int = 10) -> pl.DataFrame:
    """(id = MONDO, landmark symbols...): mean Expression Atlas log2 fold change per gene over contrasts (genes not
    differentially expressed = 0), on landmark genes; diseases with >= min_genes landmark DE genes."""
    lm = set(landmarks()["symbol"])
    sym = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).drop_nulls().iter_rows())
    e = pl.read_parquet(RAW / "open_targets" / "evidence_expression_atlas" / "*.parquet",
                        columns=["targetId", "diseaseId", "log2FoldChangeValue"])
    e = (e.with_columns(pl.col("targetId").replace_strict(sym, default=None).alias("gene"),
                        pl.col("diseaseId").str.replace("_", ":").alias("id"))
          .filter(pl.col("gene").is_in(list(lm)) & pl.col("id").str.starts_with("MONDO:"))
          .group_by("id", "gene").agg(pl.col("log2FoldChangeValue").mean().alias("lfc")))
    ok = e.group_by("id").len().filter(pl.col("len") >= min_genes)["id"]
    return e.filter(pl.col("id").is_in(ok.implode())).pivot(on="gene", index="id", values="lfc").fill_null(0.0)


def reversal(dis: pl.DataFrame, drug: pl.DataFrame) -> tuple[np.ndarray, list[str], list[str]]:
    """diseases x drugs: -cosine(disease lfc, drug z) on shared landmark genes."""
    genes = sorted(set(dis.columns[1:]) & set(drug.columns[1:]))
    A = dis.select(genes).to_numpy()
    B = drug.select(genes).to_numpy()
    A = A / (np.linalg.norm(A, axis=1, keepdims=True) + 1e-12)
    B = B / (np.linalg.norm(B, axis=1, keepdims=True) + 1e-12)
    return -(A @ B.T), dis["id"].to_list(), drug["id"].to_list()


def replicability(a: pl.DataFrame, b: pl.DataFrame, n_null: int = 2000) -> dict:
    """Same-drug cosine between two signature sources vs random drug pairs (a known-answer check on the data)."""
    genes = sorted(set(a.columns[1:]) & set(b.columns[1:]))
    shared = sorted(set(a["id"]) & set(b["id"]))
    if len(shared) < 5:
        return {"shared_drugs": len(shared)}
    A = a.filter(pl.col("id").is_in(shared)).sort("id").select(genes).to_numpy()
    B = b.filter(pl.col("id").is_in(shared)).sort("id").select(genes).to_numpy()
    A = A / (np.linalg.norm(A, axis=1, keepdims=True) + 1e-12)
    B = B / (np.linalg.norm(B, axis=1, keepdims=True) + 1e-12)
    same = (A * B).sum(1)
    rng = np.random.default_rng(SEED)
    i, j = rng.integers(0, len(shared), n_null), rng.integers(0, len(shared), n_null)
    m = i != j
    null = (A[i[m]] * B[j[m]]).sum(1)
    from scipy.stats import mannwhitneyu
    return {"shared_drugs": len(shared), "genes": len(genes), "same_drug_median_cosine": float(np.median(same)),
            "random_pair_median_cosine": float(np.median(null)), "share_same_above_null_95pct": float((same > np.quantile(null, 0.95)).mean()),
            "p_mannwhitney": float(mannwhitneyu(same, null, alternative="greater").pvalue)}


# ------------------------------------------------------------------------------------------------ evaluation
def restrict(split: Split, diseases: list[str], cols: list[int]) -> Split:
    """Sub-split on a subset of candidate columns (re-indexed) and diseases that keep >= 1 positive."""
    new = {c: k for k, c in enumerate(cols)}

    def m(s: set[int]) -> set[int]:
        return {new[c] for c in s if c in new}
    test = {d: m(split.test[d]) for d in diseases}
    keep = [d for d in diseases if test[d]]
    return Split(name=split.name + "_signatures", task=split.task, candidates=[split.candidates[c] for c in cols],
                 diseases=keep, seeds={d: split.seeds[d] for d in keep}, test={d: test[d] for d in keep},
                 exclude={d: m(split.exclude[d]) for d in keep}, folds={d: split.folds[d] for d in keep},
                 fold_train={f: {d: m(s) for d, s in tr.items()} for f, tr in split.fold_train.items()},
                 targets=[split.targets[c] for c in cols] if split.targets else None, genes_all=split.genes_all,
                 notes=split.notes, meta={**split.meta, "restricted_to": "drugs and diseases with signatures"})


class SignatureReversal(Scorer):
    """-cosine(disease Expression Atlas signature, drug signature) on L1000 landmark genes (Phase 4c)."""
    tasks = ("drug",)
    kind = "method"

    def __init__(self, name: str, R_: np.ndarray, dis: list[str], drugs: list[str]):
        self.name, self.R, self.di, self.dj = name, R_, {d: i for i, d in enumerate(dis)}, {x: j for j, x in enumerate(drugs)}
        self.description = "signature reversal: -cosine of disease and drug landmark-gene signatures"

    def score(self, split: Split) -> np.ndarray:
        S = np.zeros((len(split.diseases), len(split.candidates)))
        cj = [(k, self.dj[c]) for k, c in enumerate(split.candidates) if c in self.dj]
        for i, d in enumerate(split.diseases):
            if d in self.di and cj:
                k, j = zip(*cj, strict=True)
                S[i, list(k)] = self.R[self.di[d], list(j)]
        return S


def evaluate_split(split: Split, scorers: list[SignatureReversal]) -> dict:
    """Each scorer on the drugs and diseases it covers (union over scorers would hide coverage differences)."""
    out = {}
    for s in scorers:
        cols = [k for k, c in enumerate(split.candidates) if c in s.dj]
        dis = [d for d in split.diseases if d in s.di]
        sub = restrict(split, dis, cols)
        if len(sub.diseases) < 5:
            out[s.name] = {"diseases": len(sub.diseases), "note": "fewer than 5 diseases with positives"}
            continue
        r = R.evaluate(sub, {"popularity": R.popularity(sub), s.name: s.score(sub)})
        out[s.name] = {**r, "candidate_drugs": len(cols)}
    return out


def run() -> dict:
    t0 = time.time()
    dis = disease_signatures()
    li = lincs_signatures()
    ta, tmeta = tahoe_signatures() if any(TAHOE_CACHE.glob("part-*.parquet")) else (None, {"shards": 0})
    sources = {"lincs": li} | ({"tahoe": ta} if ta is not None else {})
    scorers = []
    for k, sig in sources.items():
        R_, di, dj = reversal(dis, sig)
        scorers.append(SignatureReversal(f"reversal_{k}", R_, di, dj))
        pl.DataFrame({"disease": np.repeat(di, len(dj)), "drug": np.tile(dj, len(di)), "reversal": R_.ravel()}) \
          .filter(pl.col("reversal") > 0).write_parquet(OUT.with_name(f"v3_reversal_{k}.parquet"))
    from ..eval.splits import time_split_indications, zero_shot_disease
    tests = {sp.name: evaluate_split(sp, scorers) for sp in (time_split_indications(), zero_shot_disease())}
    stats = {"disease_signatures": dis.height, "landmark_genes": landmarks().height,
             "lincs": {"drugs": li.height}, "tahoe": {**tmeta, **_stream_log(), "drugs_with_signature": ta.height if ta is not None else 0},
             "replicability_lincs_vs_tahoe": replicability(li, ta) if ta is not None else None,
             "evaluation": tests, "seconds": round(time.time() - t0, 1)}
    write_json("perturbation", stats)
    figure(stats)
    from .index import perturbation_md
    perturbation_md(stats)
    return stats



def figure(s: dict) -> None:
    """Reversal vs popularity AUROC (median, 95% CI) per split x drug source."""
    from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
    lab = {"reversal_lincs": "LINCS", "reversal_tahoe": "Tahoe"}
    spl = {"time_split_indications": "time split", "zero_shot_disease": "zero-shot"}
    rows = [(f"{spl[sp]}\n{lab[k]}", r["scorers"][k], r["scorers"]["popularity"])
            for sp, by in s["evaluation"].items() for k, r in by.items() if "scorers" in r]
    fig, ax = new_fig(1, 1, size=(7, 3.4))
    for j, (name, col) in enumerate([("signature reversal", 0), ("popularity", 1)]):
        for i, (_, rv, pp) in enumerate(rows):
            m = (rv, pp)[j]
            x = i + (j - 0.5) * 0.3
            lo, hi = m["auroc_ci"]
            ax.errorbar(x, m["median_auroc"], yerr=[[m["median_auroc"] - lo], [hi - m["median_auroc"]]], fmt="o",
                        color=CATEGORICAL[col], capsize=3, label=name if i == 0 else None)
    ax.axhline(0.5, color=TEXT, lw=0.8, ls=":")
    ax.set_xticks(range(len(rows)), [r[0] for r in rows], fontsize=8)
    ax.set_ylabel("median AUROC (95% CI)", color=TEXT)
    ax.set_title("Does reversing a disease signature find its drugs?", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    finish(fig, FIGURES / "v3_perturbation.png",
           "Expression Atlas via Open Targets 26.09 (CC0); LINCS L1000 consensus (CC BY 4.0); Tahoe-100M (CC0).")


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["stream"]:
        n = int(sys.argv[2]) if len(sys.argv) > 2 else N_SHARDS
        print(json.dumps(stream_tahoe(range(n))))
    else:
        print(json.dumps(run(), indent=1, default=str)[:4000])
