"""Locus-to-gene vs nearest gene: how often is the gene Open Targets ranks first at a GWAS locus not the nearest gene?

Mountjoy E, et al. An open approach to systematically prioritize causal variants and genes at all published
human GWAS trait-associated loci. Nat Genet 53:1527 (2021).            (the L2G model)
Claussnitzer M, et al. FTO obesity variant circuitry and adipocyte browning in humans. NEJM 373:895 (2015).

Unit: one GWAS credible set (studyLocusId) mapped to one MONDO disease (same trait -> MONDO mapping as the
GWAS_LOCUS edges in dig/ingest/ot.py).
  lead variant  credible_set.chromosome/position (GRCh38), p = pValueMantissa x 10^pValueExponent
  L2G gene      the gene with the highest L2G score for that credible set (evidence_gwas_credible_sets.score)
  nearest gene  (primary, body-aware) the protein-coding gene whose body contains the lead variant; if several
                do, the one whose TSS is closest; if none, the gene with the closest TSS (gene start on + strand,
                end on - strand). OT target.genomicLocation, GRCh38.
  nearest TSS   (secondary) the protein-coding gene with the closest TSS, ignoring gene bodies. It is reported
                because it is a common shortcut, and because it can mislabel intronic hits: at FTO the lead
                variant sits in an FTO intron but RPGRIP1L's TSS (head-to-head with FTO's) is a little closer.
L2G scores protein-coding genes, so the comparison is restricted to them. A locus "disagrees" when the L2G gene
is not the nearest gene. Reported for all loci and for confident loci (top L2G score >= 0.5, the threshold the
module analyses use).

Output: reports/netsci/locus_to_gene.{json,md}, locus_to_gene_loci.parquet (row-level, untracked),
reports/figures/locus_to_gene.png.
"""
from __future__ import annotations

import itertools
import json
import time

import numpy as np
import polars as pl

from ..config import REPORTS
from ..idmap import to_mondo
from ..ingest.common import ot_scan
from . import common as c
from .plotstyle import finish, new_fig

CONFIDENT = 0.5
SHOWCASE = "MONDO:0011122"  # obesity disorder


def gene_index() -> tuple[dict, dict[str, str]]:
    """Per chromosome: TSS-sorted arrays (for nearest TSS) and start-sorted gene bodies (for containment)."""
    t = ot_scan("target").select("id", "approvedSymbol", "biotype", "genomicLocation").collect()
    t = t.filter(pl.col("biotype") == "protein_coding").unnest("genomicLocation").filter(pl.col("start").is_not_null())
    t = t.with_columns(pl.when(pl.col("strand") == -1).then(pl.col("end")).otherwise(pl.col("start")).alias("tss"))
    idx = {}
    for (ch,), sub in t.group_by("chromosome"):
        a = sub.sort("tss")
        b = sub.sort("start")
        idx[str(ch)] = {"tss": a["tss"].to_numpy(), "tss_ids": np.array(a["id"].to_list()),
                        "start": b["start"].to_numpy(), "end": b["end"].to_numpy(), "btss": b["tss"].to_numpy(),
                        "ids": np.array(b["id"].to_list()), "maxlen": int((b["end"] - b["start"]).max())}
    return idx, dict(zip(t["id"], t["approvedSymbol"]))


def nearest(idx, ch: str, pos: int) -> tuple[str | None, int | None]:
    """Nearest TSS, ignoring gene bodies."""
    if ch not in idx:
        return None, None
    tss, ids = idx[ch]["tss"], idx[ch]["tss_ids"]
    k = int(np.searchsorted(tss, pos))
    best = min((j for j in (k - 1, k) if 0 <= j < len(tss)), key=lambda j: abs(int(tss[j]) - pos))
    return str(ids[best]), abs(int(tss[best]) - pos)


def nearest_body(idx, ch: str, pos: int) -> tuple[str | None, int | None, bool]:
    """Gene whose body contains pos (closest TSS among them), else nearest TSS. Returns (gene, |pos - TSS|, inside)."""
    if ch not in idx:
        return None, None, False
    x = idx[ch]
    lo = int(np.searchsorted(x["start"], pos - x["maxlen"]))
    hi = int(np.searchsorted(x["start"], pos, side="right"))
    inside = [j for j in range(lo, hi) if x["end"][j] >= pos]
    if inside:
        j = min(inside, key=lambda j: abs(int(x["btss"][j]) - pos))
        return str(x["ids"][j]), abs(int(x["btss"][j]) - pos), True
    g, d = nearest(idx, ch, pos)
    return g, d, False


def loci() -> pl.DataFrame:
    ev = ot_scan("evidence_gwas_credible_sets").select(
        pl.coalesce("diseaseFromSourceMappedId", "diseaseId").alias("d"), "targetId", "score", "studyLocusId").collect()
    m, _ = to_mondo(pl.DataFrame({"d": ev["d"].unique()}), "d")
    ev = ev.join(m.select("d", "mondo_id"), on="d").drop_nulls("mondo_id")
    top = (ev.sort("score", descending=True)
             .group_by("mondo_id", "studyLocusId", maintain_order=True)
             .agg(pl.col("targetId").first().alias("l2g_gene"), pl.col("score").first().alias("l2g_score"),
                  pl.col("targetId").alias("cands"), pl.col("score").alias("cand_scores")))
    cs = ot_scan("credible_set").select("studyLocusId", "variantId", "chromosome", "position", "pValueMantissa",
                                        "pValueExponent", "studyType").collect()
    df = top.join(cs, on="studyLocusId", how="inner").filter(pl.col("position").is_not_null())
    return df.with_columns((-(pl.col("pValueMantissa").cast(pl.Float64).log10() + pl.col("pValueExponent")))
                           .alias("neg_log10_p"))


def run() -> dict:
    t0 = time.time()
    idx, sym = gene_index()
    df = loci()
    n_raw = df.height
    nb = [nearest_body(idx, str(ch), int(p)) for ch, p in zip(df["chromosome"], df["position"])]
    nt = [nearest(idx, str(ch), int(p))[0] for ch, p in zip(df["chromosome"], df["position"])]
    df = df.with_columns(pl.Series("nearest_gene", [g for g, _, _ in nb]),
                         pl.Series("nearest_tss_kb", [None if d is None else round(d / 1000, 1) for _, d, _ in nb]),
                         pl.Series("in_gene_body", [i for _, _, i in nb]), pl.Series("nearest_tss_gene", nt))
    # restrict to loci whose L2G gene is protein-coding (has a TSS in the index) and that have a nearest gene
    pc = set(sym)
    df = df.filter(pl.col("l2g_gene").is_in(list(pc)) & pl.col("nearest_gene").is_not_null())
    # rank of the nearest gene among L2G candidates (null = nearest gene not scored by L2G at this locus)
    df = df.with_columns(pl.struct("cands", "nearest_gene").map_elements(
        lambda r: (r["cands"].index(r["nearest_gene"]) + 1) if r["nearest_gene"] in r["cands"] else None,
        return_dtype=pl.Int32).alias("nearest_rank_in_l2g"))
    df = df.with_columns((pl.col("l2g_gene") != pl.col("nearest_gene")).alias("disagree"),
                         (pl.col("l2g_gene") != pl.col("nearest_tss_gene")).alias("disagree_tss_only"),
                         pl.col("mondo_id").alias("disease"))
    names = c.name_of()
    out = df.select(
        "disease", pl.col("disease").replace_strict(names, default=None).alias("disease_name"), "studyLocusId",
        pl.col("variantId").alias("variant"), "neg_log10_p", "studyType", "l2g_gene",
        pl.col("l2g_gene").replace_strict(sym, default=None).alias("l2g_symbol"), "l2g_score", "nearest_gene",
        pl.col("nearest_gene").replace_strict(sym, default=None).alias("nearest_symbol"), "nearest_tss_kb",
        "in_gene_body", pl.col("nearest_tss_gene").replace_strict(sym, default=None).alias("nearest_tss_symbol"),
        "nearest_rank_in_l2g", "disagree", "disagree_tss_only")
    out.write_parquet(c.NETSCI / "locus_to_gene_loci.parquet")

    conf = out.filter(pl.col("l2g_score") >= CONFIDENT)
    bins = [0, 0.1, 0.25, 0.5, 0.75, 1.01]
    by_bin = []
    for lo, hi in itertools.pairwise(bins):
        b = out.filter((pl.col("l2g_score") >= lo) & (pl.col("l2g_score") < hi))
        by_bin.append({"l2g_from": lo, "l2g_to": min(hi, 1.0), "loci": b.height,
                       "fraction_disagree": round(float(b["disagree"].mean()), 4) if b.height else None})
    # per-disease share for diseases with >= 20 confident loci
    per = (conf.group_by("disease", "disease_name").agg(pl.len().alias("loci"), pl.col("disagree").mean().alias("f"))
               .filter(pl.col("loci") >= 20).sort("f", descending=True))
    # showcase: obesity disorder
    ob = out.filter(pl.col("disease") == SHOWCASE)
    ob_conf = ob.filter(pl.col("l2g_score") >= CONFIDENT)
    fto = ob.filter((pl.col("l2g_symbol") == "FTO") | (pl.col("nearest_symbol") == "FTO")).sort("neg_log10_p",
                                                                                               descending=True)
    # example: the most confident disagreement (highest L2G score, then strongest p), so the card shows a case
    # where the model is sure and still does not pick the nearest gene
    ex = (ob_conf.filter(pl.col("disagree")).sort(["l2g_score", "neg_log10_p"], descending=True)
                 .unique(["l2g_gene", "nearest_gene"], keep="first", maintain_order=True).head(8))
    story = None
    if ex.height:
        e0 = ex.row(0, named=True)
        story = {"disease": SHOWCASE, "title": "Obesity: when the top-ranked gene is not the nearest gene",
                 "loci": ob.height, "confident_loci": ob_conf.height,
                 "confident_disagree": int(ob_conf["disagree"].sum()),
                 "confident_disagree_tss_only": int(ob_conf["disagree_tss_only"].sum()),
                 "example": {k: e0[k] for k in ("variant", "neg_log10_p", "l2g_gene", "l2g_symbol", "l2g_score",
                                                "nearest_gene", "nearest_symbol", "nearest_tss_kb")},
                 "fto": [{k: r[k] for k in ("variant", "neg_log10_p", "l2g_symbol", "l2g_score", "nearest_symbol",
                                            "nearest_tss_kb", "in_gene_body", "nearest_tss_symbol")}
                         for r in fto.head(3).iter_rows(named=True)]}
    s = {
        "method": "L2G top gene vs nearest protein-coding TSS to the lead variant, per (credible set, MONDO disease)",
        "credible_sets_joined": n_raw, "loci": out.height,
        "loci_l2g_ne_nearest": int(out["disagree"].sum()),
        "fraction_l2g_ne_nearest": round(float(out["disagree"].mean()), 4),
        "confident_loci": conf.height, "confident_l2g_ne_nearest": int(conf["disagree"].sum()),
        "fraction_confident_l2g_ne_nearest": round(float(conf["disagree"].mean()), 4) if conf.height else None,
        "nearest_not_scored_by_l2g": int(out["nearest_rank_in_l2g"].is_null().sum()),
        "lead_variant_in_gene_body": int(out["in_gene_body"].sum()),
        "fraction_l2g_ne_nearest_tss_only": round(float(out["disagree_tss_only"].mean()), 4),
        "fraction_confident_l2g_ne_nearest_tss_only": round(float(conf["disagree_tss_only"].mean()), 4)
        if conf.height else None,
        "median_nearest_tss_kb_when_disagree": float(out.filter(pl.col("disagree"))["nearest_tss_kb"].median()),
        "by_l2g_bin": by_bin, "diseases": out["disease"].n_unique(),
        "per_disease_confident": {"diseases_ge_20_loci": per.height,
                                  "top": per.head(10).to_dicts(), "bottom": per.tail(5).to_dicts()},
        "story": story, "examples_obesity": ex.to_dicts(), "seconds": round(time.time() - t0, 1),
    }
    c.write_json("locus_to_gene", s)
    figure(out, by_bin)
    summary(s)
    return s


def figure(df: pl.DataFrame, by_bin: list[dict]) -> None:
    fig, ax = new_fig(1, 2, size=(10, 3.6))
    lab = [f"{b['l2g_from']:g}-{b['l2g_to']:g}" for b in by_bin]
    ax[0].bar(lab, [100 * (b["fraction_disagree"] or 0) for b in by_bin], color="#257de0")
    ax[0].set_xlabel("top L2G score at the locus")
    ax[0].set_ylabel("% loci where L2G gene ≠ nearest gene")
    d = df.filter(pl.col("disagree"))["nearest_tss_kb"].drop_nulls().to_numpy()
    ax[1].hist(np.clip(d, 0, 500), bins=50, color="#257de0")
    ax[1].set_xlabel("distance from lead variant to nearest TSS (kb, clipped at 500)")
    ax[1].set_ylabel("disagreeing loci")
    finish(fig, REPORTS / "figures" / "locus_to_gene.png",
           "Open Targets 26.09 credible sets + L2G; nearest protein-coding TSS (GRCh38)")


def summary(s: dict) -> None:
    st = s["story"] or {}
    ex = st.get("example") or {}
    def pct(f):
        return "" if f is None else f"{100 * f:.0f}%"
    bins = "\n".join(f"| {b['l2g_from']:g}–{b['l2g_to']:g} | {b['loci']:,} | {pct(b['fraction_disagree'])} |"
                     for b in s["by_l2g_bin"])
    fto = "\n".join(f"| {r['variant']} | {r['neg_log10_p']:.1f} | {r['l2g_symbol']} ({r['l2g_score']:.2f}) | "
                    f"{r['nearest_symbol']} ({'in gene body' if r['in_gene_body'] else str(r['nearest_tss_kb']) + ' kb'}) | "
                    f"{r['nearest_tss_symbol']} |" for r in st.get("fto", []))
    text = f"""# Locus-to-gene vs nearest gene

**Finding.** Across {s['loci']:,} GWAS credible sets mapped to {s['diseases']:,} MONDO diseases, the gene
Open Targets' L2G model ranks first is **not** the nearest protein-coding gene at
{100 * s['fraction_l2g_ne_nearest']:.0f}% of loci ({s['loci_l2g_ne_nearest']:,}). Among confident loci (top L2G
≥ {CONFIDENT}) the share is {100 * (s['fraction_confident_l2g_ne_nearest'] or 0):.0f}%
({s['confident_l2g_ne_nearest']:,} of {s['confident_loci']:,}). At {s['nearest_not_scored_by_l2g']:,} loci the
nearest gene is not among L2G's scored candidates at all. The lead variant lies inside a protein-coding gene
at {s['lead_variant_in_gene_body']:,} loci. With the TSS-only shortcut (ignoring gene bodies) the disagreement
would be {100 * s['fraction_l2g_ne_nearest_tss_only']:.0f}% overall and
{100 * (s['fraction_confident_l2g_ne_nearest_tss_only'] or 0):.0f}% for confident loci: the definition of "nearest"
matters.

| Top L2G score | Loci | L2G gene ≠ nearest |
|---|---|---|
{bins}

Disagreement falls as L2G confidence rises: L2G uses distance as one of its features, so confident calls
often *are* the nearest gene. Disagreement is therefore not evidence that L2G is right; it marks loci where
"nearest gene" and a learned, multi-feature assignment point to different genes.

## Obesity disorder (story card)

{st.get('loci', 0):,} loci; {st.get('confident_loci', 0):,} confident, of which {st.get('confident_disagree', 0):,}
have an L2G gene that is not the nearest gene. Most confident example: {ex.get('variant', '—')}
(−log10 p = {ex.get('neg_log10_p', 0):.1f}): nearest gene **{ex.get('nearest_symbol', '—')}**
({ex.get('nearest_tss_kb', '—')} kb), L2G gene **{ex.get('l2g_symbol', '—')}** ({ex.get('l2g_score', 0):.2f}).

**The FTO locus is not an example of disagreement in this data.**

| Lead variant | −log10 p | L2G gene | Nearest gene (body-aware) | Nearest TSS only |
|---|---|---|---|---|
{fto}

The IRX3/IRX5 mechanism (Claussnitzer et al., NEJM 2015) came from functional follow-up that L2G does not
capture, so it cannot be shown with L2G vs nearest gene.

## Method and caveats
L2G gene = highest-scoring gene per credible set in `evidence_gwas_credible_sets`; nearest gene = the
protein-coding gene containing the credible set's lead variant, else the closest protein-coding TSS (GRCh38, OT
`target`). One credible set can map to several
MONDO diseases and one disease has loci from many studies, so loci are (credible set, disease) pairs, not
independent genomic regions. L2G is itself a prediction (trained on gold-standard genes), so neither column is
ground truth.
"""
    (c.NETSCI / "locus_to_gene.md").write_text(text)


if __name__ == "__main__":
    print(json.dumps({k: v for k, v in run().items() if k not in ("examples_obesity",)}, indent=2, default=str))
