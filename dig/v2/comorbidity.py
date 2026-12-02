"""Population comorbidity (2C): Austrian hospital data, FDR + backbone, the non-genetic share, age ordering.

Data: Dervić E, Ledebur K, Thurner S, Klimek P. Comorbidity networks from population-wide health data:
aggregated data of 8.9M hospital patients (1997-2014). Sci Data 12:217 (2025), figshare 27102553 v2, CC BY 4.0.
The release ships, for 1,080 three-character ICD-10 codes (A00-N99), a 2x2 contingency table for every code pair
in each of 96 strata (2 sexes x 8 age groups x 6 two-year periods 2003-2014). Cell order, checked against the
diagonal (prevalence) entries: [both, j only, i only, neither].

Statistics (all ours, from the contingency tables):
  pooled odds ratio   Mantel-Haenszel over the 96 strata, so age, sex and period cannot confound it
  95% CI              Robins-Breslow-Greenland variance of ln OR_MH
  test                Cochran-Mantel-Haenszel chi-square (continuity-corrected, 1 df)
  multiple testing    Benjamini-Hochberg over every tested pair (>= MIN_BOTH co-occurring patients)
  comorbidity edge    q < Q_MAX and OR_MH > 1
  backbone            disparity filter (Serrano, Boguna, Vespignani, PNAS 2009) on weight = co-occurring patients,
                      alpha < ALPHA
                      for either endpoint. With 8.9M patients almost any pair is "significant"; the backbone
                      keeps the edges that are strong relative to each disease's other edges.
Non-genetic share: among backbone pairs where both codes have disease genes, the fraction that share no gene
and whose interactome modules do not overlap (s_AB >= 0, Menche 2015). Comorbidity there has no detectable
shared-gene basis; environment, treatment, health-care use or unmeasured genetics may explain it.
Age ordering: each code's prevalence-weighted mean age group; a backbone edge is drawn from the code with the
younger mean age to the older one when they differ by >= 1 age group (10 years). This is population-level
age ordering from cross-sectional strata, not observed patient sequences.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict

import numpy as np
import polars as pl
from scipy.stats import chi2, mannwhitneyu

from ..config import FIGURES, PROCESSED, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, GRAY, TEXT, finish, new_fig
from ..netsci.separation import _bfs_rows, separation_matrix
from . import common as c

SRC = RAW / "austrian_comorbidity" / "x" / "Data"
AGES = ["0-9", "10-19", "20-29", "30-39", "40-49", "50-59", "60-69", "70-79"]
MIN_BOTH = 10
Q_MAX = 0.01
ALPHA = 0.05
MAX_GENES_SEP = 1500
# ICD-10 asterisk ("in diseases classified elsewhere") and agent (B95-B98) codes must be coded together with their
# underlying condition, so their co-occurrence is a coding rule, not comorbidity. They are excluded from testing.
ASTERISK_DE = re.compile(r"bei (sonstigen )?anderenorts klassifizierten|als Ursache von Krankheiten", re.IGNORECASE)
ASTERISK_EN = re.compile(r"in (other )?diseases classified elsewhere|as the cause of diseases classified elsewhere", re.IGNORECASE)


def codes() -> pl.DataFrame:
    import xml.etree.ElementTree as ET
    ns = {"g": "http://www.gexf.net/1.3"}
    root = ET.parse(SRC / "4.Graphs-gexffiles" / "Graph_Male_ICD_Age_3.gexf").getroot()
    rows = []
    for nd in root.iterfind(".//g:node", ns):
        att = {a.get("for"): a.get("value") or "" for a in nd.iterfind(".//g:attvalue", ns)}
        en = att.get("att5") or att.get("att4")
        rows.append((int(nd.get("id")), att["att1"], en or f"{att.get('att3', '')} [German label; no English in source]",
                     bool(ASTERISK_DE.search(att.get("att3", "")) or ASTERISK_EN.search(att.get("att5", "")))))
    df = pl.DataFrame(rows, schema=["k", "icd", "name", "asterisk"], orient="row").sort("k")
    assert df["k"].to_list() == list(range(1, len(df) + 1)), "gexf node ids must be 1..n in table order"
    return df.with_columns(pl.col("k") - 1)


def icd_to_mondo(icd: list[str]) -> pl.DataFrame:
    """exact: a MONDO class carries this 3-character code. narrower: only finer codes (E11.x) map; we keep the
    highest such MONDO classes (dropping any whose ancestor is also matched)."""
    nd = (pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "xrefs"]).explode("xrefs").drop_nulls()
          .filter(pl.col("xrefs").str.contains(r"^ICD10(CM|WHO):"))
          .with_columns(pl.col("xrefs").str.replace(r"^ICD10(CM|WHO):", "").alias("code")))
    by_code: dict[str, set[str]] = defaultdict(set)
    for m, code in nd.select("id", "code").iter_rows():
        by_code[code].add(m)
    anc = nc.ancestors()
    rows = []
    for code in icd:
        if code in by_code:
            rows += [(code, m, "exact") for m in sorted(by_code[code])]
            continue
        sub = set().union(*(v for k, v in by_code.items() if k.startswith(code + ".")), set())
        top = {m for m in sub if not (anc.get(m, set()) & sub)}
        rows += [(code, m, "narrower") for m in sorted(top)]
    return pl.DataFrame(rows, schema=["icd", "mondo", "match"], orient="row")


def accumulate() -> dict[str, np.ndarray]:
    """Mantel-Haenszel / CMH / RBG sums over all 96 strata, plus per-age MH sums and prevalence."""
    import rdata
    n = 1080
    z = lambda *s: np.zeros(s or (n, n))
    acc = {k: z() for k in ("A", "E", "V", "R", "S", "PR", "PSQR", "QS")}
    acc |= {k: z(8, n, n) for k in ("Ra", "Sa", "Aa", "Ea", "Va")}
    acc["prev"] = np.zeros((2, 8, n))
    acc["pop"] = np.zeros((2, 8))
    for si, sex in enumerate(("Female", "Male")):
        t = time.time()
        x = rdata.conversion.convert(rdata.parser.parse_file(
            SRC / "2.ContingencyTables" / f"ICD_ContingencyTables_{sex}_Final.rds"))
        assert x.shape == (n, n, 6, 8, 4), x.shape
        for per in range(6):
            for age in range(8):
                T = x[:, :, per, age, :]
                a, bj, ci, d = T[..., 0], T[..., 1], T[..., 2], T[..., 3]  # both, j only, i only, neither
                N = a + bj + ci + d
                ok = N > 1
                Ns = np.where(ok, N, 1.0)
                R, S = a * d / Ns, ci * bj / Ns
                P, Q = (a + d) / Ns, (ci + bj) / Ns
                E = (a + ci) * (a + bj) / Ns
                V = np.where(ok, (a + ci) * (bj + d) * (a + bj) * (ci + d) / (Ns ** 2 * np.maximum(Ns - 1, 1)), 0)
                for k, v in (("A", a), ("E", E), ("V", V), ("R", R), ("S", S), ("PR", P * R),
                             ("PSQR", P * S + Q * R), ("QS", Q * S)):
                    acc[k] += v
                for k, v in (("Ra", R), ("Sa", S), ("Aa", a), ("Ea", E), ("Va", V)):
                    acc[k][age] += v
                acc["prev"][si, age] += np.diag(a)
                acc["pop"][si, age] += float(np.median(np.diag(N)))
        del x
        print(f"  {sex}: {time.time() - t:.0f}s", flush=True)
    return acc


def disparity_keep(i: np.ndarray, j: np.ndarray, w: np.ndarray, n: int, alpha: float) -> np.ndarray:
    k = np.bincount(i, minlength=n) + np.bincount(j, minlength=n)
    s = np.bincount(i, weights=w, minlength=n) + np.bincount(j, weights=w, minlength=n)

    def a(node):
        kk = k[node]
        return np.where(kk > 1, (1 - w / s[node]) ** np.maximum(kk - 1, 1), 1.0)
    return (a(i) < alpha) | (a(j) < alpha)


def run() -> dict:
    t0 = time.time()
    cd = codes()
    icd, cname = cd["icd"].to_list(), cd["name"].to_list()
    n = len(icd)
    cache = c.CACHE / "comorbidity_acc.npz"
    if cache.exists():
        acc = dict(np.load(cache))
    else:
        acc = accumulate()
        np.savez(cache, **acc)
    iu, ju = np.triu_indices(n, 1)
    A, E, V = acc["A"][iu, ju], acc["E"][iu, ju], acc["V"][iu, ju]
    R, S = acc["R"][iu, ju], acc["S"][iu, ju]
    ast = cd["asterisk"].to_numpy()
    tested = (A >= MIN_BOTH) & (S > 0) & (V > 0) & ~ast[iu] & ~ast[ju]
    orr = np.where(S > 0, R / np.where(S > 0, S, 1), np.inf)
    var = (acc["PR"][iu, ju] / (2 * R ** 2 + 1e-300) + acc["PSQR"][iu, ju] / (2 * R * S + 1e-300)
           + acc["QS"][iu, ju] / (2 * S ** 2 + 1e-300))
    se = np.sqrt(var)
    stat = (np.abs(A - E) - 0.5).clip(min=0) ** 2 / np.where(V > 0, V, 1)
    p = chi2.sf(stat, 1)
    q = np.ones_like(p)
    q[tested] = nc.bh_fdr(p[tested])
    sig = tested & (q < Q_MAX) & (orr > 1)
    w = A[sig]  # co-occurring patients: the extensive weight the disparity filter was designed for
    bi, bj = iu[sig], ju[sig]
    bb = disparity_keep(bi, bj, w, n, ALPHA)
    # per-age MH OR and significance
    age_or = np.full((8, len(iu)), np.nan)
    age_sig = np.zeros((8, len(iu)), dtype=bool)
    for g in range(8):
        Ra, Sa = acc["Ra"][g][iu, ju], acc["Sa"][g][iu, ju]
        Aa, Ea, Va = acc["Aa"][g][iu, ju], acc["Ea"][g][iu, ju], acc["Va"][g][iu, ju]
        okg = (Aa >= MIN_BOTH) & (Sa > 0) & (Va > 0)
        age_or[g, okg] = Ra[okg] / Sa[okg]
        pg = chi2.sf((np.abs(Aa - Ea) - 0.5).clip(min=0) ** 2 / np.where(Va > 0, Va, 1), 1)
        qg = np.ones_like(pg)
        qg[okg] = nc.bh_fdr(pg[okg])
        age_sig[g] = okg & (qg < Q_MAX) & (age_or[g] > 1)
    # prevalence-weighted mean age group per code
    rate = acc["prev"].sum(0) / np.maximum(acc["pop"].sum(0)[:, None], 1)  # 8 x n
    mean_age = (rate * np.arange(8)[:, None]).sum(0) / np.maximum(rate.sum(0), 1e-12)

    pairs = pl.DataFrame({
        "i": icd and [icd[x] for x in iu[sig]], "j": [icd[x] for x in ju[sig]],
        "both": A[sig].astype(np.int64), "or_mh": orr[sig], "ci_lo": np.exp(np.log(orr[sig]) - 1.96 * se[sig]),
        "ci_hi": np.exp(np.log(orr[sig]) + 1.96 * se[sig]), "p": p[sig], "q": q[sig], "backbone": bb,
        "age_or": [list(np.round(age_or[:, k], 3)) for k in np.flatnonzero(sig)],
        "age_sig": [list(age_sig[:, k]) for k in np.flatnonzero(sig)],
    }).with_columns(pl.lit("statistical").alias("evidence_type"),
                    pl.lit("Austrian hospital comorbidity (Dervic 2025), MH OR over 96 strata").alias("source"))
    pairs.write_parquet(c.V2 / "comorbidity_pairs.parquet")

    # ---------------------------------------------------------------- genes and the non-genetic share
    mp = icd_to_mondo(icd)
    mp.write_parquet(c.V2 / "icd10_mondo_map.parquet")
    G = nc.disease_genes()
    code_genes: dict[str, set[int]] = defaultdict(set)
    for code, m, _ in mp.iter_rows():
        code_genes[code] |= set(G.get(m, ()))
    with_genes = [k for k in range(n) if 0 < len(code_genes[icd[k]]) <= MAX_GENES_SEP]
    sets = [np.array(sorted(code_genes[icd[k]])) for k in with_genes]
    allg = np.array(sorted(set().union(*map(set, sets))))
    gd = _bfs_rows(allg)
    DS = nc.bfs_to_sets(sets)
    _, sAB = separation_matrix(sets, gd, DS)
    pos = {k: x for x, k in enumerate(with_genes)}
    gsets = [set(s.tolist()) for s in sets]

    def genetic(ii, jj):
        a, b = pos.get(ii), pos.get(jj)
        if a is None or b is None:
            return None
        sh = len(gsets[a] & gsets[b])
        return sh, float(sAB[a, b])
    rows = []
    sig_idx = np.flatnonzero(sig)
    tested_idx = np.flatnonzero(tested)
    sig_set = set(sig_idx.tolist())
    bb_set = set(sig_idx[bb].tolist())
    for k in tested_idx:
        r = genetic(iu[k], ju[k])
        if r is None:
            continue
        rows.append((int(k), r[0], r[1], float(orr[k]), k in sig_set, k in bb_set))
    gp = pl.DataFrame(rows, schema=["k", "shared", "sab", "or_mh", "sig", "backbone"], orient="row")
    gp = gp.with_columns(((pl.col("shared") > 0) | (pl.col("sab") < 0)).alias("genetic_link"))
    bbg = gp.filter(pl.col("backbone"))
    non_gen = float((~bbg["genetic_link"]).mean()) if bbg.height else float("nan")
    lo = np.log(gp["or_mh"].to_numpy())
    gl = gp["genetic_link"].to_numpy()
    mw = mannwhitneyu(lo[gl], lo[~gl], alternative="greater")
    p_bb_gl = float(gp.filter(pl.col("genetic_link"))["backbone"].mean())
    p_bb_nogl = float(gp.filter(~pl.col("genetic_link"))["backbone"].mean())

    # per-code summary for the web (partners, non-genetic share)
    gen_lookup = {(icd[iu[k]], icd[ju[k]]): (s, a) for k, s, a in gp.select("k", "shared", "sab").iter_rows()}
    per_code = defaultdict(list)
    for r in pairs.filter(pl.col("backbone")).iter_rows(named=True):
        gk = gen_lookup.get((r["i"], r["j"]))
        for x, y in ((r["i"], r["j"]), (r["j"], r["i"])):
            per_code[x].append({"icd": y, "or": r["or_mh"], "lo": r["ci_lo"], "hi": r["ci_hi"], "q": r["q"],
                                "both": r["both"], "ageOr": r["age_or"], "ageSig": r["age_sig"],
                                "shared": None if gk is None else gk[0], "sab": None if gk is None else gk[1]})
    ma = dict(zip(icd, mean_age.tolist()))
    directed = sum(1 for r in pairs.filter(pl.col("backbone")).iter_rows(named=True) if abs(ma[r["i"]] - ma[r["j"]]) >= 1)
    import json
    (c.CACHE / "comorbidity_by_code.json").write_text(json.dumps({
        "codes": {k: {"name": nm, "meanAge": round(ma[k], 2), "prev": [round(float(v), 6) for v in rate[:, x]]}
                  for x, (k, nm) in enumerate(zip(icd, cname))},
        "partners": per_code, "ages": AGES}))

    by_match = mp.group_by("match").agg(pl.col("icd").n_unique().alias("codes"), pl.col("mondo").n_unique().alias("mondo"))
    stats = {
        "source": "Dervic et al., Sci Data 2025 (figshare 27102553 v2, CC BY 4.0)",
        "icd_codes": n, "asterisk_codes_excluded": int(ast.sum()), "strata": 96, "pairs_total": len(iu), "pairs_tested": int(tested.sum()),
        "min_cooccurring_patients": MIN_BOTH, "q_max": Q_MAX, "significant_positive": int(sig.sum()),
        "fraction_tested_significant": float(sig.sum() / tested.sum()),
        "backbone_alpha": ALPHA, "backbone_edges": int(bb.sum()),
        "backbone_median_or": float(np.median(orr[sig][bb])), "significant_median_or": float(np.median(orr[sig])),
        "codes_mapped_to_mondo": int(mp["icd"].n_unique()),
        "mapping": {r["match"]: {"codes": r["codes"], "mondo": r["mondo"]} for r in by_match.to_dicts()},
        "codes_with_genes": len(with_genes),
        "genetic_pairs_tested": gp.height, "genetic_pairs_backbone": bbg.height,
        "non_genetic_share_backbone": non_gen,
        "no_shared_gene_share_backbone": float((bbg["shared"] == 0).mean()) if bbg.height else float("nan"),
        "backbone_rate_if_genetic_link": p_bb_gl, "backbone_rate_if_no_genetic_link": p_bb_nogl,
        "median_or_genetic_link": float(np.exp(np.median(lo[gl]))), "median_or_no_genetic_link": float(np.exp(np.median(lo[~gl]))),
        "mannwhitney_p_or_genetic_gt_not": float(mw.pvalue),
        "age_ordered_backbone_edges": directed,
        "seconds": round(time.time() - t0, 1),
    }
    c.write_json("comorbidity", stats)
    figure(gp, stats)
    report(stats)
    return stats


def figure(gp: pl.DataFrame, s: dict) -> None:
    fig, (a1, a2) = new_fig(1, 2, (10.5, 4))
    lo = np.log10(gp["or_mh"].to_numpy())
    gl = gp["genetic_link"].to_numpy()
    bins = np.linspace(-0.5, 2.5, 61)
    a1.hist(lo[~gl], bins=bins, density=True, histtype="step", lw=2, color=GRAY, label="no shared gene, s_AB >= 0")
    a1.hist(lo[gl], bins=bins, density=True, histtype="step", lw=2, color=BLUE, label="shared gene or s_AB < 0")
    a1.set_xlabel("log10 Mantel-Haenszel odds ratio")
    a1.set_ylabel("density")
    a1.set_title("Genetically linked pairs co-occur more", loc="left", fontsize=10, color=TEXT)
    a1.legend(frameon=False, fontsize=8)
    vals = [100 * (1 - s["non_genetic_share_backbone"]), 100 * s["non_genetic_share_backbone"]]
    a2.barh(["shared gene or\noverlapping module", "no detectable\nshared-gene basis"], vals, color=[BLUE, GRAY])
    for y, v in enumerate(vals):
        a2.text(v + 1, y, f"{v:.0f}%", va="center", fontsize=9, color=TEXT)
    a2.set_xlim(0, 100)
    a2.set_xlabel(f"% of {s['genetic_pairs_backbone']:,} backbone comorbidity pairs (both codes have genes)")
    a2.set_title("Most strong comorbidity has no shared-gene basis", loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "comorbidity_genetics.png",
           "Austrian hospital data (Dervic 2025), 1,080 ICD-10 codes. Source: reports/v2/comorbidity.json")


def report(s: dict) -> None:
    m = s["mapping"]
    c.write_md("comorbidity", f"""
# Population comorbidity (Austrian hospital data)

**Finding.** Of {s['pairs_tested']:,} ICD-10 code pairs with at least {s['min_cooccurring_patients']} co-occurring
patients, {s['significant_positive']:,} ({100 * s['fraction_tested_significant']:.0f}%) are positively associated at
FDR < {s['q_max']} after adjusting for age, sex and period. Significance is cheap with 8.9M patients, so the
disparity-filter backbone keeps {s['backbone_edges']:,} edges (median OR {s['backbone_median_or']:.1f} vs
{s['significant_median_or']:.1f} for all significant pairs).

**Non-genetic share.** Among {s['genetic_pairs_backbone']:,} backbone pairs where both codes have disease genes,
{100 * s['non_genetic_share_backbone']:.0f}% share no gene and have non-overlapping interactome modules
(s_AB >= 0); {100 * s['no_shared_gene_share_backbone']:.0f}% share no gene at all (module overlap counted or not).
Over all {s['genetic_pairs_tested']:,} tested pairs with genes on both sides, genetically linked pairs co-occur
more strongly (median OR {s['median_or_genetic_link']:.2f} vs
{s['median_or_no_genetic_link']:.2f}; both are below 1, plausibly because every patient was hospitalised, which induces
negative associations (Berkson's bias); one-sided Mann-Whitney p = {s['mannwhitney_p_or_genetic_gt_not']:.1e}) and are
more often in the backbone ({100 * s['backbone_rate_if_genetic_link']:.0f}% vs
{100 * s['backbone_rate_if_no_genetic_link']:.0f}%).

**Age ordering.** {s['age_ordered_backbone_edges']:,} backbone edges join codes whose prevalence-weighted mean age
differs by at least one 10-year group; the web app shows them as "usually diagnosed earlier / later".

**Method.** Mantel-Haenszel OR over {s['strata']} strata (sex x 8 age groups x 6 periods) from the published 2x2
tables; Robins-Breslow-Greenland CI; CMH test; Benjamini-Hochberg; disparity filter alpha {s['backbone_alpha']}
on co-occurrence counts. {s['asterisk_codes_excluded']} ICD-10 asterisk and agent codes ("... in diseases classified
elsewhere", B95-B98) are excluded: coding rules force them to appear with their underlying condition, which produced
odds ratios in the thousands before the fix. ICD-10 to MONDO: {m.get('exact', {}).get('codes', 0)} codes map exactly (a MONDO class carries the code),
{m.get('narrower', {}).get('codes', 0)} only through finer codes (the ICD category is broader than the MONDO classes);
{s['codes_with_genes']} codes have interactome disease genes.

**Caveats.**
* Austria only, hospital stays only, 2003-2014. Outpatient-only conditions are missing or undercounted.
* Three-character ICD-10 codes are coarse; "narrower" mappings attach a whole ICD category to MONDO subclasses.
* "Non-genetic" means no shared gene *in this graph* (curated causal + GWAS L2G >= 0.5) and no module overlap;
  missing genetics, shared environment, treatment side effects and coding practice all land here.
* Age ordering is population-level and cross-sectional. It is not a patient trajectory and not causal.
* Codes without genes (most injuries, infections) are excluded from the genetic comparison.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2))
