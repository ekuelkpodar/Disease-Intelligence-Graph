"""Roadmap R7: are the Austrian comorbidity pairs and life-course communities seen in a second country?

`python -m dig.v3.replication` (`make v3-replication`). Inputs: the committed Austrian tables
(reports/v2/comorbidity_pairs.parquet, reports/v3/trajectory_communities.parquet) and the files from `make fetch-r7`.

Second country: Denmark, two published tables from the Danish National Patient Registry, both CC BY 4.0.
  Westergaard et al., Nat Commun 2019, Supplementary Data 3. 6.9M patients, 1994-2015. One row per ORDER of two
      three-character ICD-10 diagnoses (A first, then B): relative risk of B after A against matched patients, with a
      95% credible interval, adjusted for sex. Rows with fewer than 5 women and 5 men are absent or NA.
  Siggaard et al., Nat Commun 2020, Supplementary Data 1. 7.2M patients, 1994-2018. Only pairs that passed that
      paper's own significance filter, again one row per order, with a relative risk that may be below 1.

Every rule below was fixed before the numbers were looked at. Do not change one after seeing results.
  pair status in Westergaard   `reproduced`: in at least one order the lower bound of the adjusted relative risk is
                               above 1. `opposite`: every listed order has its upper bound below 1. `inconclusive`:
                               listed, neither of these. `not listed`: the pair is not in the file.
  pair status in Siggaard      `reproduced`: listed with relative risk above 1 in at least one order. `opposite`:
                               listed, never above 1. `not listed` otherwise (the file holds significant pairs only,
                               so this is not a negative).
  headline                     share of Austrian pairs listed in Westergaard that are reproduced, for all significant
                               pairs and for the backbone, beside the same share among listed Danish pairs that are
                               NOT Austrian comorbidity pairs (the comparison rate), over the same codes.
  community                    codes that share a community in the same age group. A community is `reproduced` when at
                               least MIN_LISTED of its code pairs are listed in Westergaard and the reproduced share
                               among them is higher than among listed pairs of life-course codes that never share a
                               community (one-sided Fisher exact test, Benjamini-Hochberg q < Q_MAX over the
                               communities that can be tested).
  phecodes (local only)        a three-character code takes the phecode of its own row in Phecode Map 1.2; without
                               such a row, the single phecode all its subcodes share; otherwise it is unmapped. Two
                               codes are in the same group when their phecodes have the same integer part.

What this can and cannot show
  * The statistics differ. Austria: an odds ratio for being in hospital with both diagnoses, pooled over age, sex and
    period strata. Denmark: a relative risk of a later diagnosis given an earlier one. A pair can be real in both and
    still disagree in size, so sizes are compared by rank only.
  * Denmark counts outpatient and emergency contacts, Austria hospital stays only.
  * Neither Danish table has age strata, so the age layers of the life-course view are NOT tested: a community is
    tested as a set of codes, whatever the age.
  * The communities were built from the Austrian significant pairs, so pairs inside a community are mostly Austrian
    comorbidity pairs already. The community test is therefore not independent of the pair test. A stricter version
    (inside against outside, among Austrian significant pairs only) is reported beside it.
  * "Not Austrian" pairs are those absent from the committed table: tested and not significant, or under 10 patients.
    The full tested list is not committed, so the two cannot be told apart here.
  * One second country, one registry, one research group: the two Danish tables are not independent of each other.
  * The Austrian age ordering is not in the committed tables, so the Danish directions are not compared with it.

Outputs: reports/v3/comorbidity_replication.json, comorbidity_replication_pairs.parquet (Austrian pair with its
Danish status; Danish values are CC BY 4.0, Westergaard 2019 and Siggaard 2020), the figure, and the markdown from
`replication_md` in dig/v3/index.py. Phecode Map 1.2 states no licence: its rows stay in data/raw and only counts
are written.
"""
from __future__ import annotations

import io
import json
import zipfile
from itertools import combinations
from pathlib import Path

import numpy as np
import polars as pl
from scipy.stats import fisher_exact, spearmanr

from ..config import FIGURES, RAW, REPORTS

V2, V3 = REPORTS / "v2", REPORTS / "v3"
WESTERGAARD = RAW / "danish_westergaard_2019" / "41467_2019_8475_MOESM6_ESM.txt"
SIGGAARD = RAW / "danish_siggaard_2020" / "41467_2020_18682_MOESM1_ESM.tsv"
PHECODE = RAW / "phecode_map_1_2_icd10" / "Phecode_map_v1_2_icd10_WHO_beta.csv.zip"
MIN_LISTED = 10
Q_MAX = 0.05
STATUSES = ("reproduced", "opposite", "inconclusive", "not listed")


def _unordered(df: pl.DataFrame, a: str, b: str) -> pl.DataFrame:
    return df.with_columns(pl.min_horizontal(a, b).alias("i"), pl.max_horizontal(a, b).alias("j")).filter(pl.col("i") != pl.col("j"))


def read_westergaard(path: Path) -> pl.DataFrame:
    """One row per unordered pair: status, the mean log relative risk over its listed orders, orders listed."""
    w = pl.read_csv(path, separator="\t", infer_schema_length=0).select(
        "A", "B", *[pl.col(c).cast(pl.Float64, strict=False).alias(k) for c, k in
                    (("adjustedRR2.5", "lo"), ("adjustedRR50", "rr"), ("adjustedRR97.5", "hi"))])
    return westergaard_pairs(w)


def westergaard_pairs(w: pl.DataFrame) -> pl.DataFrame:
    g = _unordered(w, "A", "B").group_by("i", "j").agg(
        (pl.col("lo") > 1).any().fill_null(False).alias("pos"),
        ((pl.col("hi") < 1).fill_null(False)).all().alias("neg"),
        pl.col("rr").filter(pl.col("rr") > 0).log().mean().alias("dk_log_rr"),
        pl.len().alias("dk_orders"))
    return g.with_columns(pl.when("pos").then(pl.lit("reproduced")).when("neg").then(pl.lit("opposite"))
                          .otherwise(pl.lit("inconclusive")).alias("dk_status")).drop("pos", "neg").sort("i", "j")


def read_siggaard(path: Path) -> pl.DataFrame:
    s = pl.read_csv(path, separator="\t", infer_schema_length=None, null_values=["nan"]).select("D1", "D2", "RR")
    return siggaard_pairs(s)


def siggaard_pairs(s: pl.DataFrame) -> pl.DataFrame:
    g = _unordered(s, "D1", "D2").group_by("i", "j").agg((pl.col("RR") > 1).any().fill_null(False).alias("pos"))
    return g.with_columns(pl.when("pos").then(pl.lit("reproduced")).otherwise(pl.lit("opposite")).alias("dk2_status")
                          ).drop("pos").sort("i", "j")


def _counts(status: pl.Series) -> dict:
    c = dict(status.fill_null("not listed").value_counts().iter_rows())
    out = {k.replace(" ", "_"): int(c.get(k, 0)) for k in STATUSES}
    listed = sum(out.values()) - out["not_listed"]
    out["pairs"] = sum(out.values())
    out["listed"] = listed
    out["reproduced_share_of_listed"] = out["reproduced"] / listed if listed else None
    out["opposite_share_of_listed"] = out["opposite"] / listed if listed else None
    return out


def _fisher(a: int, b: int, c: int, d: int, alternative: str = "two-sided") -> dict:
    """2x2 table [[a, b], [c, d]] = [[group yes, group no], [comparison yes, comparison no]]."""
    odds, p = fisher_exact([[a, b], [c, d]], alternative=alternative)
    return {"table": [[a, b], [c, d]], "odds_ratio": None if not np.isfinite(odds) else float(odds), "p": float(p)}


def bh(p: list[float]) -> list[float]:
    """Benjamini-Hochberg q-values, in the input order."""
    n = len(p)
    order = np.argsort(p)
    q = np.empty(n)
    running = 1.0
    for rank, idx in zip(range(n, 0, -1), order[::-1], strict=True):
        running = min(running, p[idx] * n / rank)
        q[idx] = running
    return q.tolist()


def pair_replication(at: pl.DataFrame, dk: pl.DataFrame, dk2: pl.DataFrame) -> tuple[pl.DataFrame, dict]:
    """at: Austrian significant pairs (i < j, or_mh, backbone). Returns the joined table and the summary."""
    at = at.select("i", "j", "or_mh", "backbone").join(dk, on=["i", "j"], how="left").join(dk2, on=["i", "j"], how="left")
    at = at.with_columns(pl.col("dk_status").fill_null("not listed"), pl.col("dk2_status").fill_null("not listed"))
    codes = set(at["i"]) | set(at["j"])
    # comparison rate: listed Danish pairs over the same codes that are not Austrian comorbidity pairs
    other = dk.filter(pl.col("i").is_in(list(codes)) & pl.col("j").is_in(list(codes))).join(
        at.select("i", "j"), on=["i", "j"], how="anti")
    w_all, w_bb, w_other = _counts(at["dk_status"]), _counts(at.filter("backbone")["dk_status"]), _counts(other["dk_status"])
    both = at.filter(pl.col("dk_log_rr").is_not_null() & (pl.col("or_mh") > 0))
    rho = spearmanr(np.log(both["or_mh"].to_numpy()), both["dk_log_rr"].to_numpy()) if both.height > 2 else None
    summary = {
        "austrian_pairs": at.height, "austrian_backbone_pairs": at.filter("backbone").height, "codes": len(codes),
        "westergaard": {
            "all_significant": w_all, "backbone": w_bb, "danish_pairs_not_austrian": w_other,
            "austrian_vs_not": _fisher(w_all["reproduced"], w_all["listed"] - w_all["reproduced"],
                                       w_other["reproduced"], w_other["listed"] - w_other["reproduced"]),
            "size_rank_correlation": None if rho is None else {"pairs": both.height, "spearman": float(rho.statistic),
                                                               "p": float(rho.pvalue)}},
        "siggaard": {"all_significant": _counts(at["dk2_status"]), "backbone": _counts(at.filter("backbone")["dk2_status"])},
        "both_tables": {"reproduced_in_both": at.filter((pl.col("dk_status") == "reproduced") & (pl.col("dk2_status") == "reproduced")).height,
                        "listed_in_neither": at.filter((pl.col("dk_status") == "not listed") & (pl.col("dk2_status") == "not listed")).height},
    }
    return at, summary


def community_replication(comm: pl.DataFrame, dk: pl.DataFrame, at: pl.DataFrame,
                          min_listed: int = MIN_LISTED, q_max: float = Q_MAX) -> dict:
    """comm: icd, age, community. See the module docstring for the rule."""
    inside: dict[tuple[str, str], set[int]] = {}
    for (_, c), g in comm.group_by(["age", "community"]):
        for a, b in combinations(sorted(set(g["icd"])), 2):
            inside.setdefault((a, b), set()).add(int(c))
    codes = sorted(set(comm["icd"]))
    status = {(i, j): s for i, j, s in dk.select("i", "j", "dk_status").iter_rows()}
    significant = set(at.select("i", "j").iter_rows())
    ref = [status[p] == "reproduced" for p in combinations(codes, 2) if p not in inside and p in status]
    ref_sig = [status[p] == "reproduced" for p in combinations(codes, 2) if p not in inside and p in status and p in significant]
    rows = []
    for c in sorted({int(x) for x in comm["community"]}):
        n_codes = comm.filter(pl.col("community") == c)["icd"].n_unique()
        mine = [p for p, cs in inside.items() if c in cs]
        listed = [p for p in mine if p in status]
        rep = sum(status[p] == "reproduced" for p in listed)
        row = {"community": c, "codes": n_codes, "ages": comm.filter(pl.col("community") == c)["age"].n_unique(),
               "pairs": len(mine), "listed": len(listed), "reproduced": rep,
               "reproduced_share": rep / len(listed) if listed else None, "testable": len(listed) >= min_listed}
        if row["testable"]:
            row["p"] = _fisher(rep, len(listed) - rep, sum(ref), len(ref) - sum(ref), "greater")["p"]
            ls = [p for p in listed if p in significant]
            rs = sum(status[p] == "reproduced" for p in ls)
            row["strict"] = {"listed": len(ls), "reproduced": rs,
                             "p": _fisher(rs, len(ls) - rs, sum(ref_sig), len(ref_sig) - sum(ref_sig), "greater")["p"] if ls else None}
        rows.append(row)
    test = [r for r in rows if r["testable"]]
    for r, q in zip(test, bh([r["p"] for r in test]), strict=True):
        r["q"] = q
        r["is_reproduced"] = bool(q < q_max and r["reproduced_share"] > (sum(ref) / len(ref) if ref else 1))
    strict = [r for r in test if r["strict"]["p"] is not None]
    for r, q in zip(strict, bh([r["strict"]["p"] for r in strict]), strict=True):
        r["strict"]["q"] = q
    return {"communities": len(rows), "testable": len(test), "min_listed": min_listed, "q_max": q_max,
            "reproduced": sum(r["is_reproduced"] for r in test),
            "reproduced_strict": sum(1 for r in strict if r["strict"]["q"] < q_max),
            "testable_strict": len(strict),
            "reference": {"listed": len(ref), "reproduced": sum(ref), "share": sum(ref) / len(ref) if ref else None},
            "reference_strict": {"listed": len(ref_sig), "reproduced": sum(ref_sig),
                                 "share": sum(ref_sig) / len(ref_sig) if ref_sig else None},
            "rows": rows}


def phecode_of(codes: list[str], pmap: pl.DataFrame) -> dict[str, str | None]:
    """Three-character ICD-10 code -> phecode by the fixed roll-up rule, or None. pmap columns: ICD10, PHECODE."""
    by: dict[str, set[str]] = {}
    for icd, ph in pmap.select("ICD10", "PHECODE").drop_nulls().iter_rows():
        by.setdefault(str(icd).strip(), set()).add(str(ph).strip())
    out: dict[str, str | None] = {}
    for c in codes:
        own = by.get(c, set())
        if len(own) == 1:
            out[c] = next(iter(own))
            continue
        sub = set().union(*[v for k, v in by.items() if k.startswith(c + ".")]) if not own else own
        out[c] = next(iter(sub)) if len(sub) == 1 else None
    return out


def phecode_summary(joined: pl.DataFrame, pmap: pl.DataFrame) -> dict:
    """Counts only: the map's rows are never written out."""
    codes = sorted(set(joined["i"]) | set(joined["j"]))
    ph = phecode_of(codes, pmap)
    group = {c: p.split(".")[0] for c, p in ph.items() if p}
    j = joined.with_columns(pl.col("i").replace_strict(group, default=None).alias("gi"),
                            pl.col("j").replace_strict(group, default=None).alias("gj"))
    both = j.filter(pl.col("gi").is_not_null() & pl.col("gj").is_not_null())
    same = both.filter(pl.col("gi") == pl.col("gj"))
    diff = both.filter(pl.col("gi") != pl.col("gj"))
    return {"codes": len(codes), "codes_mapped": len(group), "codes_unmapped": len(codes) - len(group),
            "phecodes": len(set(ph.values()) - {None}), "phecode_groups": len(set(group.values())),
            "pairs_both_mapped": both.height, "pairs_same_group": same.height,
            "same_group_share": same.height / both.height if both.height else None,
            "backbone_both_mapped": both.filter("backbone").height, "backbone_same_group": same.filter("backbone").height,
            "westergaard_same_group": _counts(same["dk_status"]), "westergaard_different_group": _counts(diff["dk_status"])}


def figure(joined: pl.DataFrame, summary: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    from ..netsci.plotstyle import BLUE, GRAY, finish, new_fig
    fig, axes = new_fig(1, 2, size=(9.5, 4))
    w = summary["pairs"]["westergaard"]
    groups = [("Austrian\nbackbone", w["backbone"]), ("Austrian\nsignificant", w["all_significant"]),
              ("Danish pairs,\nnot Austrian", w["danish_pairs_not_austrian"])]
    ax = axes[0]
    ax.bar([g for g, _ in groups], [c["reproduced_share_of_listed"] or 0 for _, c in groups], color=[BLUE, BLUE, GRAY])
    for x, (_, c) in enumerate(groups):
        ax.text(x, (c["reproduced_share_of_listed"] or 0) + 0.02, f"{c['reproduced']:,} / {c['listed']:,}", ha="center", fontsize=8)
    ax.set_ylim(0, 1.1)
    ax.set_ylabel("share with Danish relative risk above 1\n(lower credible bound, any order)")
    ax.set_title("Pairs listed in the Danish table", fontsize=10)
    both = joined.filter(pl.col("dk_log_rr").is_not_null())
    ax = axes[1]
    ax.scatter(np.log10(both["or_mh"].to_numpy()), both["dk_log_rr"].to_numpy() / np.log(10), s=3, alpha=0.25, color=BLUE, linewidths=0)
    ax.axhline(0, color=GRAY, lw=0.8)
    ax.set_xlabel("Austria: log10 pooled odds ratio")
    ax.set_ylabel("Denmark: log10 relative risk (mean over orders)")
    ax.set_title("Size of the association, pair by pair", fontsize=10)
    finish(fig, FIGURES / "v3_comorbidity_replication.png",
           "Austria: Dervić et al. 2025. Denmark: Westergaard et al. 2019 (CC BY 4.0). Different statistics; compare by rank.")


def run() -> dict:
    missing = [str(p) for p in (WESTERGAARD, SIGGAARD) if not p.exists()]
    if missing:
        raise SystemExit("dig.v3.replication needs the Danish tables (run `make fetch-r7`); missing: " + ", ".join(missing))
    at = pl.read_parquet(V2 / "comorbidity_pairs.parquet", columns=["i", "j", "or_mh", "backbone"])
    at = _unordered(at.rename({"i": "_a", "j": "_b"}), "_a", "_b").drop("_a", "_b")       # the table is not always i < j
    assert at.select("i", "j").is_duplicated().sum() == 0, "an Austrian pair is listed twice"
    dk, dk2 = read_westergaard(WESTERGAARD), read_siggaard(SIGGAARD)
    joined, pairs = pair_replication(at, dk, dk2)
    comm = pl.read_parquet(V3 / "trajectory_communities.parquet")
    out = {"sources": {"austria": "Dervić et al., Sci Data 2025 (figshare 27102553 v2)",
                       "westergaard": "Westergaard et al., Nat Commun 2019, Supplementary Data 3 (CC BY 4.0)",
                       "siggaard": "Siggaard et al., Nat Commun 2020, Supplementary Data 1 (CC BY 4.0)"},
           "danish_tables": {"westergaard_pairs": dk.height, "westergaard_status": _counts(dk["dk_status"]),
                             "siggaard_pairs": dk2.height, "siggaard_status": _counts(dk2["dk2_status"])},
           "pairs": pairs, "communities": community_replication(comm, dk, at),
           "not_done": ["age layers (no Danish table has age strata)", "sex-specific pairs (the committed Austrian table is pooled over sex)",
                        "direction of pairs (the Austrian age ordering is not in the committed tables)",
                        "a third country (Catalonia and England are held at the licence gate)"]}
    if PHECODE.exists():
        with zipfile.ZipFile(PHECODE) as z:
            pmap = pl.read_csv(io.BytesIO(z.read(z.namelist()[0])), infer_schema_length=0)
        out["phecodes"] = phecode_summary(joined, pmap)
    else:
        out["phecodes"] = None
    joined.select("i", "j", "or_mh", "backbone", "dk_status", pl.col("dk_log_rr").exp().round(3).alias("dk_rr"),
                  "dk_orders", "dk2_status").write_parquet(V3 / "comorbidity_replication_pairs.parquet")
    (V3 / "comorbidity_replication.json").write_text(json.dumps(out, indent=2))
    figure(joined, out)
    from .index import replication_md
    replication_md(out)
    return out


if __name__ == "__main__":
    s = run()
    print(json.dumps({"pairs": s["pairs"], "communities": {k: v for k, v in s["communities"].items() if k != "rows"},
                      "phecodes": s["phecodes"]}, indent=2))
