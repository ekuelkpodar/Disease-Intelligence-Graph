"""v3 Phase 2a/2b: direction of disease genes and drugs, and the signed-directed network (SIGNOR).

Gene risk direction per (disease, gene), +1 = "higher activity / expression increases risk", -1 = "decreases":
  coloc     GWAS and molecular-QTL (eQTL, pQTL, sc-eQTL; not sQTL/tuQTL, whose sign is not about abundance)
            credible sets from OT 26.09 `credible_set` that share 95%-set variants. Per pair of credible sets:
            CLPP = sum over shared variants of PP_gwas * PP_qtl (eCAVIAR); pairs with CLPP >= 0.01 vote
            sign(sum PP_gwas * PP_qtl * sign(beta_gwas * beta_qtl)). A lightweight stand-in for OT's
            `colocalisation` table (15.8 GB, not downloaded). Betas are on the variantId alt allele in both.
  burden    OT 26.09 `evidence_gene_burden` directionOnTarget x directionOnTrait (LoF + risk => -1; LoF + protect
            => +1; GoF the other way round). OT 26.09 has these fields for burden but not for GWAS credible-set
            evidence (checked), hence coloc above.
  expression  Expression Atlas log2 fold change in disease vs normal (up => +1). Weaker (reverse causation,
            tissue mix): kept in its own column, never combined with the genetic direction.
Genetic direction = coloc and burden combined: votes summed per source, a source contributes sign(sum) when at
least AGREE of its votes agree; coloc and burden disagreeing => conflicting (0). Propagated up MONDO like the
disease-gene sets (a parent inherits the direction its descendants agree on).

Drug direction per drug-target edge: ChEMBL action_type -> -1 (inhibits activity/abundance), +1 (increases it),
0 (binding agent, modulator, enzyme, ...).

Signed network: SIGNOR causal interactions, protein -> protein (UniProt -> Ensembl), effect "up-regulates*" => +1,
"down-regulates*" => -1; a directed pair with both signs is dropped. Complexes and families are not expanded.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict

import numpy as np
import polars as pl

from ..config import PROCESSED, RAW
from ..eval.common import CACHE
from ..eval.splits import to_mondo
from ..ingest.networks_v3 import _acc_map
from ..netsci import common as nc

CLPP_MIN = 0.01
JOIN_ROWS = 15_000_000
AGREE = 2 / 3
QTL_TYPES = ("eqtl", "pqtl", "sceqtl")
CHROMS = [str(i) for i in range(1, 23)] + ["X"]
OUT_GENE = PROCESSED / "nodes_gene_direction.parquet"
OUT_NET = PROCESSED / "networks" / "signor_signed.parquet"

DRUG_SIGN = {
    -1: {"INHIBITOR", "ANTAGONIST", "BLOCKER", "NEGATIVE ALLOSTERIC MODULATOR", "INVERSE AGONIST", "ANTISENSE INHIBITOR",
         "RNAI INHIBITOR", "ALLOSTERIC ANTAGONIST", "DEGRADER", "NEGATIVE MODULATOR", "DISRUPTING AGENT",
         "GENE EDITING NEGATIVE MODULATOR"},
    +1: {"AGONIST", "POSITIVE ALLOSTERIC MODULATOR", "POSITIVE MODULATOR", "STABILISER", "PARTIAL AGONIST", "ACTIVATOR",
         "OPENER", "EXOGENOUS PROTEIN", "EXOGENOUS GENE", "RELEASING AGENT"},
}


def action_sign(action: str | None) -> int:
    a = (action or "").upper()
    return next((s for s, names in DRUG_SIGN.items() if a in names), 0)


def drug_target_signs() -> pl.DataFrame:
    """drug, gene, sign (-1/0/+1), action_type. A drug-target edge with contradictory action types gets 0."""
    e = pl.read_parquet(PROCESSED / "edges_drug_targets.parquet").select("subject", "object", "qualifiers")
    rows = []
    for drug, gene, q in e.iter_rows():
        acts = json.loads(q).get("action_type") or []
        signs = {action_sign(a) for a in acts} - {0}
        rows.append((drug, gene, signs.pop() if len(signs) == 1 else 0, ";".join(acts)))
    df = pl.DataFrame(rows, schema=["drug", "gene", "sign", "action_type"], orient="row")
    return df.group_by("drug", "gene").agg(pl.col("sign").first(), pl.col("action_type").first()).sort("drug", "gene")


# ---------------------------------------------------------------------------------------------- gene direction
def _study_maps() -> tuple[dict[str, list[str]], dict[str, str]]:
    st = pl.read_parquet(RAW / "open_targets" / "study" / "*.parquet", columns=["studyId", "studyType", "geneId", "diseaseIds"])
    mp = to_mondo()
    gw = {}
    for sid, ds in st.filter(pl.col("studyType") == "gwas").select("studyId", "diseaseIds").iter_rows():
        m = sorted({mp.get(d, d.replace("_", ":") if d.startswith("MONDO_") else None) for d in (ds or [])} - {None})
        if m:
            gw[sid] = m
    qg = dict(st.filter(pl.col("studyType").is_in(QTL_TYPES) & pl.col("geneId").is_not_null())
              .select("studyId", "geneId").iter_rows())
    return gw, qg


def coloc_votes() -> pl.DataFrame:
    """(disease, gene, vote, clpp) per colocalising GWAS x QTL credible-set pair."""
    gw, qg = _study_maps()
    cs = pl.scan_parquet(RAW / "open_targets" / "credible_set" / "*.parquet")
    out = []
    cache = CACHE / "coloc"
    cache.mkdir(parents=True, exist_ok=True)

    def loci(ch: str, types: list[str], ids: list[str]) -> pl.LazyFrame:
        return (cs.filter((pl.col("chromosome") == ch) & pl.col("studyType").is_in(types) & pl.col("studyId").is_in(ids))
                .select("studyLocusId", "studyId", "locus").explode("locus").unnest("locus")
                .filter(pl.col("is95CredibleSet") & pl.col("beta").is_not_null() & (pl.col("beta") != 0))
                .select("studyLocusId", "studyId", "variantId", "posteriorProbability", "beta"))
    gw_ids, qg_ids = list(gw), list(qg)
    for ch in CHROMS:
        f = cache / f"chr{ch}.parquet"
        if f.exists():
            out.append(pl.read_parquet(f))
            continue
        # GWAS side first (small); then only QTL rows at GWAS variants, a chromosome at a time (8 GB machines)
        g = loci(ch, ["gwas"], gw_ids).collect(engine="streaming")
        q = loci(ch, list(QTL_TYPES), qg_ids).filter(pl.col("variantId").is_in(g["variantId"].unique().implode())).collect(engine="streaming")
        # The variant join is many-to-many and explodes in long-LD regions (chr17q21.31: 161M joined rows), so ids are
        # integer-coded (64-char locus hashes made each joined row ~300 bytes) and it runs in batches of GWAS credible
        # sets holding about JOIN_ROWS joined rows each. Pairs are grouped per GWAS locus, so batching is exact.
        gl = g.select("studyLocusId", "studyId").unique().with_row_index("gl")
        ql = q.select("studyLocusId", "studyId").unique().with_row_index("ql")
        vv = g.select("variantId").unique().with_row_index("v")

        def enc(x: pl.DataFrame, ix: pl.DataFrame, key: str, vv: pl.DataFrame = vv) -> pl.DataFrame:
            return (x.join(ix, on=["studyLocusId", "studyId"]).join(vv, on="variantId")
                    .select(key, "v", pl.col("posteriorProbability").alias(f"pp_{key}"), pl.col("beta").sign().cast(pl.Int8).alias(f"s_{key}")))
        gi, qi = enc(g, gl, "gl"), enc(q, ql, "ql")
        del g, q
        nq = qi.group_by("v").len("nq")
        load = (gi.join(nq, on="v", how="left").group_by("gl").agg(pl.col("nq").fill_null(0).sum().alias("rows"))
                .sort("gl").with_columns((pl.col("rows").cum_sum() // JOIN_ROWS).alias("batch")))
        parts = []
        for (_,), ids in load.group_by("batch", maintain_order=True):
            j = gi.filter(pl.col("gl").is_in(ids["gl"].implode())).join(qi, on="v")
            w = pl.col("pp_gl") * pl.col("pp_ql")
            parts.append(j.group_by("gl", "ql").agg(w.sum().alias("clpp"), (w * (pl.col("s_gl") * pl.col("s_ql"))).sum().alias("signed"))
                         .filter(pl.col("clpp") >= CLPP_MIN))
            del j
        pair = (pl.concat(parts).join(gl.select("gl", "studyId"), on="gl")
                .join(ql.select("ql", pl.col("studyId").alias("studyId_q")), on="ql"))
        r = pair.select("studyId", "studyId_q", "clpp", pl.col("signed").sign().cast(pl.Int8).alias("vote"))
        r.write_parquet(f)
        out.append(r)
        print(f"  coloc chr{ch}: {pair.height:,} colocalising pairs ({load['batch'].max() + 1} batches)", flush=True)
    p = pl.concat(out).filter(pl.col("vote") != 0)
    p = p.with_columns(pl.col("studyId").replace_strict(gw, default=None, return_dtype=pl.List(pl.String)).alias("disease"),
                       pl.col("studyId_q").replace_strict(qg, default=None).alias("gene")).explode("disease")
    return p.select("disease", "gene", "vote", "clpp").drop_nulls()


def burden_votes() -> pl.DataFrame:
    b = pl.read_parquet(RAW / "open_targets" / "evidence_gene_burden" / "*.parquet",
                        columns=["targetId", "diseaseId", "directionOnTarget", "directionOnTrait"]).drop_nulls()
    mp = to_mondo()
    tgt = pl.when(pl.col("directionOnTarget") == "GoF").then(1).when(pl.col("directionOnTarget") == "LoF").then(-1).otherwise(0)
    tr = pl.when(pl.col("directionOnTrait") == "risk").then(1).when(pl.col("directionOnTrait") == "protect").then(-1).otherwise(0)
    b = b.with_columns((tgt * tr).cast(pl.Int8).alias("vote"),
                       pl.col("diseaseId").map_elements(lambda d: mp.get(d, d.replace("_", ":") if d.startswith("MONDO_") else None),
                                                        return_dtype=pl.String).alias("disease"))
    return b.filter(pl.col("vote") != 0).select("disease", pl.col("targetId").alias("gene"), "vote").drop_nulls()


def expression_votes() -> pl.DataFrame:
    x = pl.read_parquet(RAW / "open_targets" / "evidence_expression_atlas" / "*.parquet",
                        columns=["targetId", "diseaseId", "log2FoldChangeValue"]).drop_nulls()
    mp = to_mondo()
    x = x.with_columns(pl.col("log2FoldChangeValue").sign().cast(pl.Int8).alias("vote"),
                       pl.col("diseaseId").map_elements(lambda d: mp.get(d, d.replace("_", ":") if d.startswith("MONDO_") else None),
                                                        return_dtype=pl.String).alias("disease"))
    return x.filter(pl.col("vote") != 0).select("disease", pl.col("targetId").alias("gene"), "vote").drop_nulls()


def resolve(votes: pl.DataFrame, weight: str | None = None) -> pl.DataFrame:
    """(disease, gene) -> direction where >= AGREE of the (weighted) votes agree, else 0; with vote count."""
    if weight:   # note: pl.lit(1.0).sum() is 1 per group, not the group size, so the unweighted case is explicit
        s, tot = (pl.col(weight) * pl.col("vote")).sum(), pl.col(weight).sum()
    else:
        s, tot = pl.col("vote").cast(pl.Float64).sum(), pl.len().cast(pl.Float64)
    g = votes.group_by("disease", "gene").agg(s.alias("s"), tot.alias("tot"), pl.len().alias("n"))
    return g.with_columns(pl.when((pl.col("s").abs() / pl.col("tot")) >= AGREE).then(pl.col("s").sign()).otherwise(0)
                          .cast(pl.Int8).alias("dir")).select("disease", "gene", "dir", "n")


def propagate(d: pl.DataFrame, col: str) -> pl.DataFrame:
    """Add every MONDO ancestor: a parent's direction = AGREE-majority over its own and its descendants' calls."""
    anc = nc.ancestors()
    rows: dict[tuple[str, str], list[int]] = defaultdict(list)
    for dis, gene, v in d.select("disease", "gene", col).iter_rows():
        if v == 0:
            continue
        rows[(dis, gene)].append(v)
        for a in anc.get(dis, ()):
            rows[(a, gene)].append(v)
    out = []
    for (dis, gene), vs in rows.items():
        s = sum(vs)
        out.append((dis, gene, int(np.sign(s)) if abs(s) / len(vs) >= AGREE else 0, len(vs)))
    return pl.DataFrame(out, schema={"disease": pl.String, "gene": pl.String, col: pl.Int8, f"{col}_n_terms": pl.Int32},
                        orient="row")


def gene_direction() -> tuple[pl.DataFrame, dict]:
    t0 = time.time()
    cv, bv, ev = coloc_votes(), burden_votes(), expression_votes()
    c = resolve(cv, "clpp").rename({"dir": "coloc", "n": "coloc_n"})
    b = resolve(bv).rename({"dir": "burden", "n": "burden_n"})
    gen = c.join(b, on=["disease", "gene"], how="full", coalesce=True)
    gen = gen.with_columns(pl.col("coloc").fill_null(0), pl.col("burden").fill_null(0))
    gen = gen.with_columns(pl.when(pl.col("coloc") * pl.col("burden") < 0).then(0)
                           .otherwise((pl.col("coloc") + pl.col("burden")).sign()).cast(pl.Int8).alias("genetic"))
    e = resolve(ev).rename({"dir": "expression", "n": "expression_n"})
    gp = propagate(gen, "genetic")
    ep = propagate(e, "expression")
    out = gp.join(ep, on=["disease", "gene"], how="full", coalesce=True).sort("disease", "gene")
    out.write_parquet(OUT_GENE)
    stats = {"coloc_pairs": cv.height, "burden_evidence": bv.height, "expression_evidence": ev.height,
             "direct": {"coloc_calls": int((c["coloc"] != 0).sum()), "coloc_conflicting": int((c["coloc"] == 0).sum()),
                        "burden_calls": int((b["burden"] != 0).sum()),
                        "genetic_calls": int((gen["genetic"] != 0).sum()),
                        "coloc_vs_burden_both": int(((gen["coloc"] != 0) & (gen["burden"] != 0)).sum()),
                        "coloc_agrees_burden": int(((gen["coloc"] * gen["burden"]) > 0).sum())},
             "propagated": {"genetic_pairs": int((out["genetic"].fill_null(0) != 0).sum()),
                            "genetic_diseases": out.filter(pl.col("genetic").fill_null(0) != 0)["disease"].n_unique(),
                            "expression_pairs": int((out["expression"].fill_null(0) != 0).sum())},
             "genetic_vs_expression": _agreement(out, "genetic", "expression"), "seconds": round(time.time() - t0, 1)}
    return out, stats


def _agreement(df: pl.DataFrame, a: str, b: str) -> dict:
    x = df.filter((pl.col(a).fill_null(0) != 0) & (pl.col(b).fill_null(0) != 0))
    return {"pairs": x.height, "agree": int((x[a] == x[b]).sum()), "fraction": float((x[a] == x[b]).mean()) if x.height else None}


# ---------------------------------------------------------------------------------------------- signed network
def signor_network() -> tuple[pl.DataFrame, dict]:
    s = pl.read_csv(RAW / "signor" / "signor_human_2026-12-02.tsv", separator="\t", has_header=False, infer_schema=False,
                    quote_char=None)
    s = s.select(pl.col("column_1").alias("ta"), pl.col("column_2").alias("a"), pl.col("column_5").alias("tb"),
                 pl.col("column_6").alias("b"), pl.col("column_8").alias("effect"), pl.col("column_9").alias("mechanism"))
    n_all = s.height
    s = s.filter((pl.col("ta") == "protein") & (pl.col("tb") == "protein"))
    s = s.with_columns(pl.when(pl.col("effect").str.starts_with("up-regulates")).then(1)
                       .when(pl.col("effect").str.starts_with("down-regulates")).then(-1).otherwise(0).alias("sign"))
    s = s.filter(pl.col("sign") != 0)
    acc = _acc_map()
    s = s.with_columns(pl.col("a").str.replace(r"-\d+$", "").replace_strict(acc, default=None).alias("source"),
                       pl.col("b").str.replace(r"-\d+$", "").replace_strict(acc, default=None).alias("target")).drop_nulls(["source", "target"])
    s = s.filter(pl.col("source") != pl.col("target"))
    g = s.group_by("source", "target").agg(pl.col("sign").min().alias("lo"), pl.col("sign").max().alias("hi"), pl.len().alias("n"),
                                           pl.col("mechanism").drop_nulls().unique().sort().str.join(";").alias("mechanism"))
    conflict = int((g["lo"] != g["hi"]).sum())
    g = g.filter(pl.col("lo") == pl.col("hi")).select("source", "target", pl.col("lo").cast(pl.Int8).alias("sign"), "n", "mechanism")
    g = g.sort("source", "target")
    OUT_NET.parent.mkdir(parents=True, exist_ok=True)
    g.write_parquet(OUT_NET)
    genes = set(g["source"]) | set(g["target"])
    return g, {"signor_rows": n_all, "signed_protein_rows": s.height, "edges": g.height, "conflicting_pairs_dropped": conflict,
               "genes": len(genes), "positive": int((g["sign"] > 0).sum()), "negative": int((g["sign"] < 0).sum())}
