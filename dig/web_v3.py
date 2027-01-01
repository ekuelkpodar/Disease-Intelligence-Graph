"""v3 additions to the web bundle, written under web/public/data/v3/.

  v3/disease/<ID>.json.gz   "where does the genetics act": genetics-weighted cell types (Tabula Sapiens, Phase 3b),
                            enhancer biosamples enriched for the disease's GWAS loci and the top enhancer-linked
                            genes with the biosample of their strongest link (ENCODE-rE2G, Phase 3a); MOFA+ factor
                            membership (Phase 4d): the disease's strongest factors, standardised per factor
  v3/factors.json           MOFA+ factor summaries: variance per layer, category eta2, leading features and diseases
  v3/hypotheses_ensemble.json.gz   Phase 5e, one row per repurposing hypothesis: calibrated ensemble probability, rank,
                            conformal-set flags, components agreeing, contraindication in the lineage, target safety
                            events, supporting paths of the path model; plus the stacker's calibration and whether it
                            beat popularity on the zero-shot split (read from benchmark.json). Columns are an explicit
                            allow-list (ENSEMBLE_COLS): nothing derived from ClinicalTrials.gov can be exported.
  v3/hypotheses_novelty.json.gz    Roadmap R9.3, one row per repurposing hypothesis: paper percentiles of the drug's
                            mechanism targets and of the disease, the least-studied target, and target development
                            levels when the table exists (reports/v3/hypothesis_novelty.parquet; PubTator3 counts,
                            public domain; Pharos/TCRD levels, CC BY-SA 4.0). A description, not a score. Columns
                            are an allow-list (NOVELTY_COLS)
  v3/benchmark.json.gz      Phase 8f, one row per scorer per split from reports/v3/benchmark.json (median AUROC with CI,
                            difference to popularity with CI, share of diseases won, leaky flag, coverage, description)
  v3/lifecourse.json.gz     Phase 6, the age-layered comorbidity communities: for each ICD-10 code its community in
                            each ten-year age layer (reports/v3/trajectory_communities.parquet), the communities
                            with at least `min_codes` codes, and the headline statistics, caveat inputs and skipped
                            analyses from reports/v3/trajectories.json. Source: Austrian hospital data, CC BY 4.0
Only derived statistics ship (Tabula Sapiens and Census CC BY 4.0, OT CC0). Run on its own with `python -m dig.web_v3`.
"""
from __future__ import annotations

import json
import time

import polars as pl

from .config import PREDICTIONS, PROCESSED, RAW, REPORTS
from .netsci import common as nc
from .v3 import celltype_genetic as CG
from .v3 import multiomics as MO
from .v3 import regulatory as RG
from .web_entities import OUT, _r, _w, fname

V3OUT = OUT / "v3"
TOP_CELLS, TOP_BIOSAMPLES, TOP_GENES, TOP_FACTORS = 8, 6, 8, 3


def gene_links() -> pl.DataFrame:
    """(disease, gene, support, biosample) with MONDO propagation, keeping the biosample of the strongest link."""
    lg = RG._by_disease(pl.read_parquet(RG.OUT / "locus_gene.parquet"))
    direct = lg.sort("support", descending=True).group_by("disease", "geneId").first().select("disease", "geneId", "support", "biosample")
    anc = nc.ancestors()
    best: dict[tuple[str, str], tuple[float, str]] = {}
    for d, g, s, b in direct.iter_rows():
        for a in (d, *anc.get(d, ())):
            if s > best.get((a, g), (-1.0, ""))[0]:
                best[(a, g)] = (s, b)
    return pl.DataFrame([(d, g, s, b) for (d, g), (s, b) in best.items()],
                        schema={"disease": pl.String, "gene": pl.String, "support": pl.Float64, "biosample": pl.String}, orient="row")


# Phase 5e columns that may ship (source parquet column -> app column). Anything else is ignored, so a
# trial-derived column added to the parquet by mistake still cannot reach the bundle.
ENSEMBLE_COLS = {"drug": "drug", "disease": "disease", "ensemble_probability": "p", "ensemble_rank": "rank",
                 "in_conformal_80": "in80", "in_conformal_90": "in90", "n_components_top10": "nAgree",
                 "components_top10": "agree", "contraindicated_in_lineage": "contra", "contraindications": "contraNames",
                 "target_safety_events": "safetyEvents", "target_safety_examples": "safetyExamples", "paths_json": "paths"}
ENSEMBLE_SRC = PREDICTIONS / "drug_repurposing_hypotheses_v3_ensemble.parquet"
ENSEMBLE_SPLIT = "zero_shot_disease"   # the split whose stacker artifacts score the hypotheses


def ensemble_meta(bench: dict | None, hyp: dict | None) -> dict:
    """What the app needs to label the calibrated score honestly: calibration error, conformal coverage, and whether
    the stacker beat popularity on the split its weights come from (None = not benchmarked)."""
    meta: dict = {"split": ENSEMBLE_SPLIT, "validated": None}
    s = ((bench or {}).get("splits") or {}).get(ENSEMBLE_SPLIT)
    if s:
        row = next((r for r in s["leaderboard"] if r["scorer"] == "ensemble_stacker"), None)
        if row and row.get("delta_vs_popularity_ci"):
            meta["validated"] = bool(row["delta_vs_popularity_ci"][0] > 0)
            meta["deltaVsPopularity"] = [_r(row["delta_vs_popularity_mean"], 3), *(_r(x, 3) for x in row["delta_vs_popularity_ci"])]
        st = (s.get("phase5") or {}).get("stacker")
        if st:
            meta["ece"] = _r(st["ece"], 4)
            meta["baseRate"] = _r(st["base_rate"], 5)
            meta["coverage"] = {k: [_r(c["target_coverage"], 2), _r(c["coverage"], 3), _r(c["median_set_share"], 3)]
                                for k, c in st["conformal"].items()}
    if hyp:
        meta["components"] = hyp["components"]
        meta["thresholds"] = {k: _r(v, 5) for k, v in hyp["conformal_thresholds"].items()}
    return meta


def ensemble_payload(df: pl.DataFrame, names: dict[str, str], bench: dict | None = None, hyp: dict | None = None) -> dict:
    """Compact table of the Phase 5e fields. Path nodes become [id, name] pairs so the card needs no lookups."""
    src = [c for c in ENSEMBLE_COLS if c in df.columns]
    rows = []
    for r in df.select(src).iter_rows(named=True):
        out = []
        for c in src:
            v = r[c]
            if c == "ensemble_probability":
                v = _r(v, 5)
            elif c == "paths_json":
                v = [{"score": _r(x["score"], 4), "nodes": [[n, names.get(n, n)] for n in x["nodes"]], "relations": x["relations"]}
                     for x in json.loads(v or "[]")]
            elif c in ("contraindications",):
                v = [[x, names.get(x, x)] for x in (v or [])]
            elif isinstance(v, pl.Series):
                v = v.to_list()
            out.append(v)
        rows.append(out)
    n_comp = int(df["n_components"][0]) if "n_components" in df.columns and df.height else None
    return {"cols": [ENSEMBLE_COLS[c] for c in src], "rows": rows, "nComponents": n_comp, "meta": ensemble_meta(bench, hyp)}


def hypotheses_ensemble() -> int:
    """Write v3/hypotheses_ensemble.json.gz; 0 if Phase 5e has not been run."""
    if not ENSEMBLE_SRC.exists():
        return 0
    names = nc.name_of()
    load = lambda n: json.loads((REPORTS / "v3" / n).read_text()) if (REPORTS / "v3" / n).exists() else None
    return _w(V3OUT / "hypotheses_ensemble.json.gz",
              ensemble_payload(pl.read_parquet(ENSEMBLE_SRC), names, load("benchmark.json"), load("hypotheses.json")))


# Roadmap R9.3 columns that may ship (source parquet column -> app column).
NOVELTY_COLS = {"drug": "drug", "disease": "disease", "n_targets_with_papers": "nT", "target_papers_median": "medPapers",
                "target_pct_median": "medPct", "least_studied_target": "least", "least_studied_papers": "leastPapers",
                "least_studied_pct": "leastPct", "n_targets_understudied": "nUnder", "disease_papers": "disPapers",
                "disease_pct": "disPct", "tdl_counts": "tdl"}
NOVELTY_SRC = REPORTS / "v3" / "hypothesis_novelty.parquet"


def novelty_payload(df: pl.DataFrame, names: dict[str, str], stats: dict | None = None) -> dict:
    """Compact table of the novelty description. The least-studied target becomes an [id, name] pair. `tdl` is
    [Tdark, Tbio, Tchem, Tclin] counts, and the column is left out when no row has development levels."""
    src = [c for c in NOVELTY_COLS if c in df.columns and not (c == "tdl_counts" and df[c].null_count() == df.height)]
    rows = []
    for r in df.select(src).iter_rows(named=True):
        out = []
        for c in src:
            v = r[c]
            if c.endswith("_pct") or c == "target_pct_median":
                v = _r(v, 3)
            elif c == "least_studied_target":
                v = [v, names.get(v, v)] if v else None
            elif c == "target_papers_median":
                v = _r(v, 1)
            out.append(v)
        rows.append(out)
    meta = {"hasTdl": "tdl_counts" in src}
    if stats:
        meta |= {"hypotheses": stats["hypotheses"], "medPct": _r(stats["target_pct_median"]["median"], 3) if stats.get("target_pct_median") else None,
                 "allAboveMedian": stats["all_targets_above_median_gene"], "withTargetPapers": stats["hypotheses_with_target_papers"]}
    return {"cols": [NOVELTY_COLS[c] for c in src], "rows": rows, "meta": meta}


def hypotheses_novelty() -> int:
    """Write v3/hypotheses_novelty.json.gz; 0 if `python -m dig.v3.novelty` has not been run."""
    if not NOVELTY_SRC.exists():
        return 0
    from .v2.common import V2
    names = dict(pl.read_parquet(V2 / "gene_attention.parquet", columns=["id", "name"]).drop_nulls().iter_rows())
    sp = REPORTS / "v3" / "novelty.json"
    return _w(V3OUT / "hypotheses_novelty.json.gz",
              novelty_payload(pl.read_parquet(NOVELTY_SRC), names, json.loads(sp.read_text()) if sp.exists() else None))


def benchmark_payload(bench: dict, describe: dict[str, str] | None = None) -> dict:
    """Leaderboards for the Methods page. `verdict` per row: beats | worse | same | baseline (paired 95% CI)."""
    from .eval.report import SHORT
    describe = describe or {}
    splits = []
    for k, s in bench["splits"].items():
        rows = []
        nov = s.get("novelty") or {}
        few = ((s.get("studied") or {}).get("scorers")) or {}
        for r in s["leaderboard"]:
            ci = r.get("delta_vs_popularity_ci")
            verdict = "baseline" if ci is None else "beats" if ci[0] > 0 else "worse" if ci[1] < 0 else "same"
            rows.append({"scorer": r["scorer"], "kind": r["kind"], "leaky": r["leaky"], "median": _r(r["median_auroc"], 3),
                         "ci": [_r(x, 3) for x in r["median_auroc_ci"]],
                         "delta": _r(r.get("delta_vs_popularity_mean"), 3), "dci": [_r(x, 3) for x in ci] if ci else None,
                         "share": _r(r.get("beats_popularity_share"), 2), "coverage": _r(r.get("mean_coverage", 1), 2),
                         "auprc": _r(r["mean_auprc"], 3), "hits": _r(r["mean_hits_k"], 3), "verdict": verdict,
                         "about": describe.get(r["scorer"].split("@")[0])})
            n = (nov.get(r["scorer"]) or {}).get("new") or {}
            if n.get("diseases"):       # roadmap R1: candidates with no training label, where popularity is at chance
                rows[-1]["new"] = [n["diseases"], _r(n["median_auroc"], 3), _r(n["ci"][0], 3), _r(n["ci"][1], 3),
                                   "too_few" if nov[r["scorer"]].get("too_few_diseases_on_new")
                                   else "above" if nov[r["scorer"]].get("above_chance_on_new") else "not_above"]
            v = ((few.get(r["scorer"]) or {}).get("few") or {}).get("vs_reference")
            if v:                       # roadmap R1 item 3: paired difference against popularity among little-studied candidates
                rows[-1]["few"] = [v["diseases"], _r(v["median_diff"], 3), _r(v["ci"][0], 3), _r(v["ci"][1], 3),
                                   "too_few" if v.get("too_few_diseases") else "ahead" if v["ahead"] else "not_ahead"]
        split = {"key": k, "title": SHORT.get(k, k), "task": s["task"], "k": s["k"], "diseases": s["diseases"],
                 "candidates": s["candidates"], "positives": s["positives"], "rows": rows}
        c = s.get("connectivity") or {}
        if c.get("sets"):               # roadmap R1 item 5
            split["connectivity"] = {"sets": c["sets"], "mostly": c["mostly_connected"], "fully": c["fully_connected"]}
        if (s.get("studied") or {}).get("min_diseases_ahead"):
            split["minAhead"] = s["studied"]["min_diseases_ahead"]
        splits.append(split)
    return {"splits": splits}


def benchmark() -> int:
    p = REPORTS / "v3" / "benchmark.json"
    if not p.exists():
        return 0
    try:
        from .eval.registry import REGISTRY
        describe = {k: v.description for k, v in REGISTRY.items()}
    except ImportError:  # registry import needs optional extras; descriptions are optional
        describe = {}
    return _w(V3OUT / "benchmark.json.gz", benchmark_payload(json.loads(p.read_text()), describe))


LIFECOURSE_SRC = REPORTS / "v3" / "trajectory_communities.parquet"


def _longest_run(present: list[bool]) -> int:
    best = cur = 0
    for x in present:
        cur = cur + 1 if x else 0
        best = max(best, cur)
    return best


def replication_block(rep: dict) -> dict:
    """Roadmap R7 for the life-course page: the second-country check, copied from comorbidity_replication.json.
    Nothing is recomputed. by_community: community id -> [pairs listed in Denmark, of those reproduced, status,
    passes the stricter test]; status is "reproduced", "not_reproduced" or "not_testable" (too few listed pairs)."""
    w, c = rep["pairs"]["westergaard"], rep["communities"]
    a, o = w["all_significant"], w["danish_pairs_not_austrian"]
    by = {}
    for r in c["rows"]:
        status = "not_testable" if not r.get("testable") else "reproduced" if r.get("is_reproduced") else "not_reproduced"
        strict = bool(r.get("testable") and r.get("strict") and r["strict"].get("q") is not None and r["strict"]["q"] < c["q_max"])
        by[str(r["community"])] = [r["listed"], r["reproduced"], status, strict]
    return {"country": "Denmark", "source": rep["sources"]["westergaard"],
            "pairs": {"austrian": a["pairs"], "listed": a["listed"], "reproduced": a["reproduced"],
                      "share": _r(a["reproduced_share_of_listed"], 3), "not_listed_share": _r(a["not_listed"] / a["pairs"], 3),
                      "comparison_share": _r(o["reproduced_share_of_listed"], 3), "odds_ratio": _r(w["austrian_vs_not"]["odds_ratio"], 2),
                      "size_rank_correlation": _r(w["size_rank_correlation"]["spearman"], 2)},
            "communities": {"all": c["communities"], "testable": c["testable"], "reproduced": c["reproduced"],
                            "reproduced_strict": c["reproduced_strict"], "min_listed": c["min_listed"]},
            "by_community": by, "not_done": list(rep.get("not_done", []))}


def lifecourse_payload(comm: pl.DataFrame, stats: dict, names: dict[str, str] | None = None,
                       mondo: dict[str, str] | None = None, replication: dict | None = None) -> dict:
    """Life-course view. `comm` has one row per (icd, age, community) state node; `stats` is trajectories.json.
    codes: [icd, label, MONDO id of an exact cross-reference or null, community per age layer (-1 = the code has no
    comorbidity link in that layer)]. communities: those with >= min_codes distinct codes, largest first, with the
    number of codes per age layer and the longest run of consecutive layers; `trajectory` = that run >= min_span,
    the definition used in dig/v3/trajectories.py. Every headline number is copied from `stats`."""
    names, mondo = names or {}, mondo or {}
    ages = list(stats["ages"])
    pos = {a: i for i, a in enumerate(ages)}
    by_code: dict[str, list[int]] = {}
    for icd, age, c in comm.select("icd", "age", "community").iter_rows():
        by_code.setdefault(icd, [-1] * len(ages))[pos[age]] = int(c)
    members: dict[int, set[str]] = {}
    per_age: dict[int, list[int]] = {}
    for icd, v in by_code.items():
        for i, c in enumerate(v):
            if c >= 0:
                members.setdefault(c, set()).add(icd)
                per_age.setdefault(c, [0] * len(ages))[i] += 1
    min_codes, min_span = int(stats["min_codes"]), int(stats["min_span"])
    comms = []
    for c in sorted(members, key=lambda c: (-len(members[c]), c)):
        if len(members[c]) < min_codes:
            continue
        run = _longest_run([n > 0 for n in per_age[c]])
        comms.append({"id": c, "codes": len(members[c]), "per_age": per_age[c], "run": run, "trajectory": run >= min_span})
    ml = stats["multilayer"]
    extra = {"replication": replication_block(replication)} if replication else {}
    return {**extra, "source": stats["source"], "ages": ages, "omega": stats["omega"], "min_codes": min_codes, "min_span": min_span,
            "stats": {"codes": ml["codes"], "state_nodes": ml["state_nodes"], "communities": ml["communities"],
                      "reported": ml["communities_reported"], "trajectories": ml["trajectories"],
                      "changing": _r(ml["codes_in_more_than_one_community"], 3), "seed_ari": _r(ml["seed_ari_mean"], 2),
                      "seed_ari_min": _r(ml["seed_ari_min"], 2), "seeds": stats["seeds"],
                      "pairs_per_age": ml["intra_edges_per_age"]},
            "not_run": {k: stats[k]["reason"] for k in ("sex_specific", "genetic")
                        if isinstance(stats.get(k), dict) and stats[k].get("run") is False},
            "communities": comms,
            "codes": [[icd, names.get(icd, icd), mondo.get(icd), v] for icd, v in sorted(by_code.items())]}


def lifecourse() -> int:
    sp = REPORTS / "v3" / "trajectories.json"
    if not (LIFECOURSE_SRC.exists() and sp.exists()):
        return 0
    from .v3.trajectories import code_names
    comm = pl.read_parquet(LIFECOURSE_SRC)
    mondo: dict[str, str] = {}
    mp = REPORTS / "v2" / "icd10_mondo_map.parquet"
    if mp.exists():
        for icd, m in pl.read_parquet(mp).filter(pl.col("match") == "exact").sort("icd", "mondo").select("icd", "mondo").iter_rows():
            mondo.setdefault(icd, m)
    rp = REPORTS / "v3" / "comorbidity_replication.json"
    rep = json.loads(rp.read_text()) if rp.exists() else None
    return _w(V3OUT / "lifecourse.json.gz",
              lifecourse_payload(comm, json.loads(sp.read_text()), code_names(comm["icd"].unique().to_list()), mondo, rep))


ENRICH_TOP = 40                       # pathways drawn per disease; the file says how many there are in all


def _q(q: float, q_max: float | None = None) -> float:
    """q rounded to two significant digits. Rounding to nearest is kept except where it would show a kept q as
    equal to (or above) the threshold it passed: then the q is exported unrounded. A q that underflows to 0 is
    exported as the smallest positive float, never as 0."""
    if q <= 0:
        return 5e-324
    r = float(f"{q:.2g}")
    return q if q_max is not None and q < q_max <= r else r


def enrichment_payload(rows: list[dict], links: list[dict], per: dict, rules: dict, top: int = ENRICH_TOP) -> dict:
    """One disease's enrichment map (roadmap R9 item 2). rows: that disease's rows of enrichment_map.parquet,
    strongest first; links: its rows of enrichment_map_edges.parquet. nodes: [pathway id, name, genes in the
    pathway, disease genes in it, expected by chance, q, group, disease gene names]. links: [node index, node index,
    overlap coefficient] among the nodes shown. Nothing is recomputed."""
    rows = sorted(rows, key=lambda r: (r["q"], -r["overlap"], r["pathway"]))
    shown = rows[:top]
    pos = {r["pathway"]: i for i, r in enumerate(shown)}
    return {"rules": rules, "genes": per.get("genes_in_universe"), "pathways": len(rows), "groups": per.get("clusters"),
            "nodes": [[r["pathway"], r.get("name") or r["pathway"], r["size"], r["overlap"], _r(r["expected"], 2), _q(r["q"], rules.get("q_max")),
                       r["cluster"], list(r.get("gene_names") or r["genes"])] for r in shown],
            "links": [[pos[x["a"]], pos[x["b"]], _r(x["coef"], 2)] for x in links if x["a"] in pos and x["b"] in pos]}


def enrichment() -> tuple[int, int]:
    """v3/enrichment/<disease>.json.gz for every tested disease, including those with no enriched pathway (an empty
    node list is the finding "tested, nothing enriched"; no file means "not tested"). Returns (files, bytes)."""
    rp, lp, sp = (REPORTS / "v3" / n for n in ("enrichment_map.parquet", "enrichment_map_edges.parquet", "enrichment_map.json"))
    if not (rp.exists() and lp.exists() and sp.exists()):
        return 0, 0
    s = json.loads(sp.read_text())
    links: dict[str, list[dict]] = {}
    for x in pl.read_parquet(lp).iter_rows(named=True):
        links.setdefault(x["disease"], []).append(x)
    rows: dict[str, list[dict]] = {}
    df = pl.read_parquet(rp)
    if "disease" in df.columns:
        for x in df.iter_rows(named=True):
            rows.setdefault(x["disease"], []).append(x)
    files = size = 0
    for d in sorted(set(s["per_disease"]) | set(rows)):
        size += _w(V3OUT / "enrichment" / f"{fname(d)}.json.gz",
                   enrichment_payload(rows.get(d, []), links.get(d, []), s["per_disease"].get(d, {}), s["rules"]))
        files += 1
    return files, size


MODULE_NETWORKS = ("string", "huri", "bioplex", "consensus")
MODULE_NULLS = ("degree", "degree+literature")


def module_rows(df: pl.DataFrame) -> dict[str, list[list]]:
    """Per disease, the module test on each network (v3 Phase 1, reports/v3/modules_by_network.parquet), copied
    without recomputing: [network, null, genes in the network, largest connected group, z, FDR], in the fixed order
    of MODULE_NETWORKS and MODULE_NULLS. A network on which the disease was not tested has no row. The FDR is kept
    to three significant digits, never rounded to 0, and left unrounded if rounding would move it across 0.05 (the
    report's threshold, which the app applies to this value)."""
    order = {(n, u): i for i, (n, u) in enumerate((n, u) for n in MODULE_NETWORKS for u in MODULE_NULLS)}
    out: dict[str, list[list]] = {}
    for r in df.iter_rows(named=True):
        if (r["network"], r["null"]) in order:
            raw = max(r["fdr"], 5e-324)
            fdr = float(f"{raw:.3g}")
            if (fdr < 0.05) != (raw < 0.05):
                fdr = raw
            out.setdefault(r["disease"], []).append([r["network"], r["null"], int(r["n_genes"]), int(r["lcc"]), _r(r["z"], 2), fdr])
    for rows in out.values():
        rows.sort(key=lambda x: order[(x[0], x[1])])
    return out


def run() -> dict:
    t0 = time.time()
    names = dict(pl.read_parquet(RAW / "open_targets" / "biosample" / "*.parquet", columns=["biosampleId", "biosampleName"]).iter_rows())
    sym = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).drop_nulls().iter_rows())
    rec: dict[str, dict] = {}
    if CG.OUT.exists():
        ct = pl.read_parquet(CG.OUT).sort("z", descending=True)
        for (d,), x in ct.group_by("disease"):
            top = x.sort("z", descending=True).head(TOP_CELLS)
            rec.setdefault(d, {})["cells"] = [[c, _r(z, 2), _r(q, 4)] for c, z, q in top.select("cell_type", "z", "q").iter_rows()]
            rec[d]["cellGenes"] = int(x["n_genes"][0])
    enr_p = RG.OUT / "disease_biosample_enrichment.parquet"
    if enr_p.exists():
        enr = pl.read_parquet(enr_p)
        for (d,), x in enr.group_by("disease"):
            top = x.sort("z", descending=True).head(TOP_BIOSAMPLES)
            rec.setdefault(d, {})["biosamples"] = [[n or b, _r(z, 1), _r(e, 2)] for b, n, z, e in
                                                   top.select("biosampleId", "biosampleName", "z", "enrichment").iter_rows()]
            rec[d]["loci"] = int(x["n_loci"][0])
    if (RG.OUT / "locus_gene.parquet").exists():
        gl = gene_links()
        for (d,), x in gl.group_by("disease"):
            top = x.sort("support", descending=True).head(TOP_GENES)
            rec.setdefault(d, {})["genes"] = [[g, sym.get(g, g), _r(s, 3), names.get(b, b)] for g, s, b in
                                              top.select("gene", "support", "biosample").iter_rows()]
    if MO.OUT.exists():
        f = (pl.read_parquet(MO.OUT).with_columns(((pl.col("z") - pl.col("z").mean().over("factor")) / pl.col("z").std().over("factor")).alias("zs"))
               .filter(pl.col("zs").abs() >= 1))
        for (d,), x in f.group_by("disease"):
            top = x.sort(pl.col("zs").abs(), descending=True).head(TOP_FACTORS)
            rec.setdefault(d, {})["factors"] = [[int(k), _r(z, 2)] for k, z in top.select("factor", "zs").iter_rows()]
    mp = REPORTS / "v3" / "modules_by_network.parquet"
    if mp.exists():
        for d, rows in module_rows(pl.read_parquet(mp)).items():
            rec.setdefault(d, {})["modules"] = rows
    size = 0
    oi = REPORTS / "v3" / "omics_integration.json"
    if oi.exists():
        s = json.loads(oi.read_text())
        fac = [{"factor": x["factor"], "r2": _r(x["r2_total"], 1), "eta2": _r(x["eta2_category"], 2),
                "views": {v: _r(r, 1) for v, r in x["r2_per_view"].items() if r >= 0.5},
                "features": {v: [t[0] for t in ts[:4]] for v, ts in sorted(x["top_features"].items(), key=lambda kv: -x["r2_per_view"][kv[0]])[:3]},
                "high": x["top_diseases"][:4], "low": x["bottom_diseases"][:4]} for x in s["factors"]]
        size += _w(V3OUT / "factors.json.gz", {"diseases": s["diseases"], "factors": fac})
    for d, r in rec.items():
        size += _w(V3OUT / "disease" / f"{fname(d)}.json.gz", r)
    out = {"v3_disease_files": len(rec), "v3_disease_bytes": size, "v3_hypotheses_ensemble_bytes": hypotheses_ensemble(),
           "v3_benchmark_bytes": benchmark(), "v3_lifecourse_bytes": lifecourse(),
           "v3_hypotheses_novelty_bytes": hypotheses_novelty(),
           "v3_enrichment": dict(zip(("files", "bytes"), enrichment(), strict=True)),
           "seconds": round(time.time() - t0, 1)}
    print(json.dumps(out))
    return out


if __name__ == "__main__":
    run()
