"""Phase 2 (v2 science) additions to the web bundle, written under web/public/data/v2/.

  v2/disease/<ID>.json.gz   endophenotype proximity, comorbidity (ICD-10 partners, age profile), cell types,
                            research attention, proximal food compounds -- only for diseases with any of these
  v2/drug/<ID>.json.gz      measured off-targets, proximity with full targets, safety record by evidence type
  v2/gwas/<ID>.json.gz      GWAS loci (lead p, L2G gene, nearest gene) for the module builder
  v2/netlab.json.gz         endophenotype gene sets and analysis-disease gene sets (interactome indices) for the
                            in-browser sandbox and builder
  v2/hypotheses_full.json.gz  repurposing hypotheses with full target sets, with safety flags
  v2/foodome.json.gz, v2/attention.json.gz, v2/comorbidity.json.gz  tool pages
  v2/summary.json           headline numbers from reports/v2/*.json for the Methods page
Non-commercial sources: FooDB food names are added only when DIG_NONCOMMERCIAL=1 (local builds); CTD labels never.
Run on its own with `python -m dig.web_v2` (no full re-export needed).
"""
from __future__ import annotations

import gzip
import json
import os
import time
from collections import Counter, defaultdict

import numpy as np
import polars as pl

from .config import PREDICTIONS
from .netsci import common as nc
from .v2 import common as v2
from .web_entities import OUT, _r, _w, fname

V2OUT = OUT / "v2"
NONCOMMERCIAL = os.environ.get("DIG_NONCOMMERCIAL") == "1"


def _load(name: str) -> dict:
    p = v2.CACHE / name
    return json.loads(p.read_text()) if p.exists() else {}


def _safety_flags(s: dict) -> list[int]:
    return [len(s.get("warnings", [])), s.get("targetLiabilitiesTotal", 0), (s.get("labelEffects") or {}).get("total", 0),
            len(s.get("aeProximity", []))]


def diseases(name: dict[str, str]) -> dict:
    rec: dict[str, dict] = defaultdict(dict)
    # endophenotypes
    p = v2.V2 / "endophenotypes.parquet"
    if p.exists():
        for d, k, z, ov, dc in pl.read_parquet(p).select("disease", "endo", "z", "overlap", "d_c").iter_rows():
            rec[d].setdefault("endo", {})[k] = [_r(z, 2), ov, _r(dc, 3)]
    # comorbidity
    cm = _load("comorbidity_by_code.json")
    if cm:
        mp = pl.read_parquet(v2.V2 / "icd10_mondo_map.parquet")
        icd2mondo = defaultdict(list)
        for icd, m, match in mp.iter_rows():
            icd2mondo[icd].append([m, match])
        codes = cm["codes"]
        for icd, ms in icd2mondo.items():
            partners = sorted(cm["partners"].get(icd, []), key=lambda r: -r["or"])[:40]
            me = codes[icd]["meanAge"]
            prow = [[q["icd"], codes[q["icd"]]["name"], _r(q["or"], 2), _r(q["lo"], 2), _r(q["hi"], 2), q["q"], q["both"],
                     [None if x is None or (isinstance(x, float) and np.isnan(x)) else _r(x, 2) for x in q["ageOr"]],
                     q["ageSig"], q["shared"], _r(q["sab"], 2), _r(codes[q["icd"]]["meanAge"] - me, 2),
                     [m for m, _ in icd2mondo.get(q["icd"], [])][:3]] for q in partners]
            for m, match in ms:
                rec[m].setdefault("comorb", []).append({"icd": icd, "name": codes[icd]["name"], "match": match,
                                                        "meanAge": me, "prev": codes[icd]["prev"],
                                                        "nPartners": len(cm["partners"].get(icd, [])), "partners": prow})
    # cell types
    ct = _load("celltype_by_disease.json")
    for d, rows in ct.get("diseases", {}).items():
        rec[d]["cells"] = [[r["cell"], r["k"], r["n"], r["fold"], r["q"]] for r in rows]
    # attention
    p = v2.V2 / "attention.parquet"
    if p.exists():
        a = pl.read_parquet(p)
        for r in a.filter(pl.col("papers") > 0).iter_rows(named=True):
            rec[r["id"]]["attention"] = {"papers": r["papers"], "genes": r["genes"], "residual": _r(r["residual"], 2),
                                         "pct": _r(r["residual_pct"], 3), "concept": r["concept"],
                                         "shared": r["concept_shared"], "prev": _r(r.get("hospital_prev"), 6)}
    # food compounds (compound level; foods only in local non-commercial builds)
    fw = _load("foodome_web.json")
    for d, rows in fw.get("byDisease", {}).items():
        rec[d]["foods"] = [[cm_, fw["compounds"][cm_]["name"], z, n] for cm_, z, n in rows]
    # repurposing hypotheses with full target sets (mechanism + measured off-targets), with safety flags
    hp = PREDICTIONS / "drug_repurposing_hypotheses_fulltargets.parquet"
    if hp.exists():
        safety = _load("safety_by_drug.json")
        for (d,), sub in pl.read_parquet(hp).sort("z_full").group_by("disease", maintain_order=True):
            rec[d]["hypsFull"] = [[r["drug"], r["drug_name"], _r(r["z_moa"], 2), _r(r["z_full"], 2), r["n_targets_moa"],
                                   r["n_targets_full"], r["in_trials"], _safety_flags(safety.get(r["drug"], {}))]
                                  for r in sub.head(40).iter_rows(named=True)]
    # GWAS loci for the builder
    loci = pl.read_parquet(nc.NETSCI / "locus_to_gene_loci.parquet")
    n_gwas = 0
    for (d,), sub in loci.group_by("disease"):
        sub = sub.sort("neg_log10_p", descending=True)
        _w(V2OUT / "gwas" / f"{fname(d)}.json.gz", {
            "cols": ["variant", "p", "l2gGene", "l2gSym", "l2g", "nearestGene", "nearestSym", "inBody"],
            "rows": [[r["variant"], _r(r["neg_log10_p"], 2), r["l2g_gene"], r["l2g_symbol"], _r(r["l2g_score"], 3),
                      r["nearest_gene"], r["nearest_symbol"], r["in_gene_body"]] for r in sub.iter_rows(named=True)]})
        rec[d]["gwasLoci"] = sub.height
        n_gwas += 1
    size = 0
    for d, r in rec.items():
        size += _w(V2OUT / "disease" / f"{fname(d)}.json.gz", _clean(r))
    return {"v2_disease_files": len(rec), "v2_disease_bytes": size, "v2_gwas_files": n_gwas}


def drugs(name: dict[str, str]) -> dict:
    ft = pl.read_parquet(v2.V2 / "drug_targets_full.parquet")
    prox = pl.read_parquet(v2.V2 / "drug_proximity_full.parquet")
    safety = _load("safety_by_drug.json")
    rec: dict[str, dict] = defaultdict(dict)
    for (d,), sub in ft.group_by("drug"):
        rows = sub.sort(["source", "act"], descending=[False, True], nulls_last=True)
        rec[d]["targetsFull"] = [[g, name.get(g, g), s, _r(a, 2)] for g, s, a in rows.select("gene", "source", "act").iter_rows()]
    for (d,), sub in prox.group_by("drug"):
        top = sub.sort("z_full").head(30)
        rec[d]["proxFull"] = [[r["disease"], name.get(r["disease"], r["disease"]), _r(r["z_moa"], 2), _r(r["z_full"], 2),
                               r["approved"], r["in_trials"]] for r in top.iter_rows(named=True)]
        rec[d]["nTargets"] = [int(sub["n_targets_moa"][0]), int(sub["n_targets_full"][0])]
    for d, s in safety.items():
        rec[d]["safety"] = s
    size = 0
    for d, r in rec.items():
        size += _w(V2OUT / "drug" / f"{fname(d)}.json.gz", _clean(r))
    return {"v2_drug_files": len(rec), "v2_drug_bytes": size}


def hypotheses_full(name: dict[str, str]) -> int:
    h = pl.read_parquet(PREDICTIONS / "drug_repurposing_hypotheses_fulltargets.parquet").sort("z_full")
    safety = _load("safety_by_drug.json")

    def flags(d):
        return _safety_flags(safety.get(d, {}))
    return _w(V2OUT / "hypotheses_full.json.gz", {
        "cols": ["drug", "drugName", "disease", "diseaseName", "zMoa", "zFull", "nMoa", "nFull", "inTrials", "safety"],
        "rows": [[r["drug"], r["drug_name"], r["disease"], r["disease_name"], _r(r["z_moa"], 2), _r(r["z_full"], 2),
                  r["n_targets_moa"], r["n_targets_full"], r["in_trials"], flags(r["drug"])] for r in h.iter_rows(named=True)],
        "safetyCols": ["warnings", "targetLiabilities", "labelEffects", "aeModulesProximal"]})


def netlab() -> int:
    I = nc.interactome()
    G = nc.disease_genes()
    ds = nc.analysis_diseases(10, 1000)
    endo = _load("endophenotype_sets.json")
    names = nc.name_of()
    return _w(V2OUT / "netlab.json.gz", {
        "endo": {k: {"label": v["label"], "genes": [I.index[g] for g in v["genes"] if g in I.index]} for k, v in endo.items()},
        "diseases": {"ids": ds, "names": [names.get(d, d) for d in ds], "genes": [sorted(int(i) for i in G[d]) for d in ds]}})


def tools(name: dict[str, str]) -> dict:
    sizes = {}
    fd = v2.load_json("foodome")
    fw = _load("foodome_web.json")
    if fd and fw:
        foods = _load("foodome_foods_NONCOMMERCIAL.json") if NONCOMMERCIAL else {}
        pp = pl.read_parquet(v2.V2 / "polyphenol_proximity.parquet")
        top = defaultdict(list)
        for r in pp.sort("z").group_by("compound", maintain_order=True).head(15).iter_rows(named=True):
            top[r["compound"]].append([r["disease"], name.get(r["disease"], r["disease"]), _r(r["z"], 2)])
        val = {p["compound"]: [p["positives"], _r(p["auroc"], 3)] for p in fd.get("per_compound", [])}
        sizes["foodome"] = _w(V2OUT / "foodome.json.gz", {
            "compounds": [[m, v["name"], len(v["targets"]), v["targets"][:30], top.get(m, []), val.get(m), foods.get(m)]
                          for m, v in fw["compounds"].items()],
            "summary": {k: fd[k] for k in ("polyphenols_in_foods", "mapped_to_chembl", "scored", "diseases", "median_auroc",
                                           "validated_compounds", "egcg", "pchembl_min", "min_targets")},
            "foodsIncluded": NONCOMMERCIAL})
    at = v2.V2 / "attention.parquet"
    if at.exists():
        a = pl.read_parquet(at).filter(pl.col("residual").is_not_null())
        sizes["attention"] = _w(V2OUT / "attention.json.gz", {
            "cols": ["id", "name", "papers", "genes", "residual", "cat", "rare", "shared"],
            "rows": [[r["id"], r["name"], r["papers"], r["genes"], _r(r["residual"], 2), r["top_category"], r["rare"],
                      r["concept_shared"]] for r in a.iter_rows(named=True)],
            "fit": {k: v2.load_json("attention")[k] for k in ("fit_slope", "fit_intercept", "spearman_papers_genes")}})
    pairs = v2.V2 / "comorbidity_pairs.parquet"
    cm = _load("comorbidity_by_code.json")
    if pairs.exists() and cm:
        bb = pl.read_parquet(pairs).filter(pl.col("backbone"))
        used = sorted(set(bb["i"]) | set(bb["j"]))
        ix = {k: i for i, k in enumerate(used)}
        mp = pl.read_parquet(v2.V2 / "icd10_mondo_map.parquet")
        mm = defaultdict(list)
        for icd, m, match in mp.iter_rows():
            mm[icd].append(m)
        sizes["comorbidity"] = _w(V2OUT / "comorbidity.json.gz", {
            "codes": [[k, cm["codes"][k]["name"], cm["codes"][k]["meanAge"], mm.get(k, [])[:3]] for k in used],
            "edges": [[ix[i], ix[j], _r(o, 2), b] for i, j, o, b in bb.select("i", "j", "or_mh", "both").iter_rows()],
            "ages": cm["ages"]})
    return sizes


PAH = "MONDO:0015924"


def pah_story(name: dict[str, str]) -> dict | None:
    """Story-card facts for pulmonary arterial hypertension, every number read from the graph and reports."""
    from .config import RAW
    mods = pl.read_parquet(nc.NETSCI / "disease_modules.parquet").filter(pl.col("disease") == PAH)
    hp = PREDICTIONS / "drug_repurposing_hypotheses_fulltargets.parquet"
    if mods.is_empty() or not hp.exists():
        return None
    m = mods.to_dicts()[0]
    e = nc.edges()
    gene = next(i for i, n in name.items() if n == "NEDD9" and i.startswith("ENSG"))
    nedd9 = e.filter((pl.col("subject") == PAH) & (pl.col("object") == gene))
    approved = e.filter((pl.col("subject") == PAH) & (pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated"))["object"].n_unique()
    hyp = pl.read_parquet(hp).filter(pl.col("disease") == PAH).sort("z_full")
    w = pl.read_parquet(RAW / "open_targets" / "drug_warning" / "*.parquet").explode("chemblIds")
    wd = w.filter(pl.col("chemblIds").is_in(hyp["drug"].to_list()) & (pl.col("warningType") == "Withdrawn"))
    causes = (wd.filter(pl.col("efoTerm").str.to_lowercase().str.contains("pulmonary arterial hypertension", literal=True))
              .group_by("chemblIds").agg(pl.col("year").min()))
    cause = [{"id": d, "name": name.get(d, d), "year": y,
              "z": _r(hyp.filter(pl.col("drug") == d)["z_full"][0], 2),
              "rank": int(hyp["drug"].to_list().index(d)) + 1} for d, y in causes.iter_rows()]
    endo = pl.read_parquet(v2.V2 / "endophenotypes.parquet").filter(pl.col("disease") == PAH).sort("z")
    return {"key": "pah", "disease": PAH, "title": name.get(PAH, PAH),
            "facts": {"nGenes": m["n_genes"], "lcc": m["lcc"], "z": _r(m["z"], 1), "fdr": _r(m["fdr"], 4),
                      "nedd9": {"id": gene, "edges": [[r["predicate"], r["evidence_type"], _r(r["score"], 2)] for r in nedd9.iter_rows(named=True)]},
                      "approved": approved, "hypotheses": hyp.height,
                      "withdrawn": int(wd["chemblIds"].n_unique()), "causes": cause,
                      "top": [[r["drug"], r["drug_name"], _r(r["z_full"], 2)] for r in hyp.head(3).iter_rows(named=True)],
                      "endoClosest": [endo["endo"][0], _r(endo["z"][0], 2)] if endo.height else None}}


def patch_home(story: dict | None) -> int:
    p = OUT / "home.json"
    if not story or not p.exists():
        return 0
    h = json.loads(p.read_text())
    h["stories"] = [s for s in h["stories"] if s.get("key") != story["key"]] + [story]
    return _w(p, h)


def _clean(o):
    """Recursively replace NaN/inf with None so every file is valid JSON."""
    if isinstance(o, float):
        return o if np.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def summary() -> int:
    out = {}
    for n in ("comorbidity", "endophenotypes", "targets", "safety", "gwas_builder", "celltype", "attention", "foodome", "timesplit",
              "map"):
        j = v2.load_json(n)
        if j:
            out[n] = {k: v for k, v in j.items() if not isinstance(v, (list, dict)) or k in
                      ("results", "mapping", "panel", "sets", "sanity_checks", "egcg", "fraction_diseases_beating_popularity",
                       "t2d_best_in_range", "evaluation", "projection_audit", "sweep_genes_layer", "network_layers",
                       "understudied")}
    return _w(V2OUT / "summary.json", _clean(out))


def map_files(name: dict[str, str]) -> dict:
    """Phase 3 Map: fused-embedding layout with labelled regions, network layers with per-edge alpha, per-disease
    overlays and lasso-summary lists."""
    um = v2.V2 / "map_fused_umap.parquet"
    if not um.exists():
        return {}
    sizes = {}
    u = pl.read_parquet(um)
    regs = _load("map_regions.json")
    sizes["map_embedding"] = _w(V2OUT / "map" / "embedding.json.gz", {
        "ids": u["id"].to_list(), "x": np.round(u["x"].to_numpy(), 3).tolist(), "y": np.round(u["y"].to_numpy(), 3).tolist(),
        "region": u["region"].to_list(), "regions": _clean(regs)})
    nets = _load("map_networks.json")
    for k, v in nets.items():
        sizes[f"map_net_{k}"] = _w(V2OUT / "map" / f"net_{k}.json.gz", _clean(v))
    ids = sorted(set(u["id"]) | {n for v in nets.values() for n in v["nodes"]})
    want = set(ids)
    e = nc.edges()
    ev = dict(pl.concat([e.select(pl.col("subject").alias("d")), e.select(pl.col("object").alias("d"))])
              .filter(pl.col("d").is_in(want)).group_by("d").len().iter_rows())
    endo = defaultdict(dict)
    p = v2.V2 / "endophenotypes.parquet"
    if p.exists():
        for d, k, z in pl.read_parquet(p).select("disease", "endo", "z").iter_rows():
            endo[d][k] = z
    # non-genetic share per disease: comorbidity partners with gene data that share no gene and no module overlap
    cm = _load("comorbidity_by_code.json")
    ng = {}
    if cm:
        mp = pl.read_parquet(v2.V2 / "icd10_mondo_map.parquet")
        for icd, m, _ in mp.iter_rows():
            ps = [q for q in cm["partners"].get(icd, []) if q["shared"] is not None]
            if len(ps) >= 3:
                f = sum(1 for q in ps if q["shared"] == 0 and not (q["sab"] is not None and q["sab"] < 0)) / len(ps)
                ng[m] = max(ng.get(m, 0), f)
    us = _load("understudied_by_disease.json")
    fw = _load("foodome_web.json").get("byDisease", {})
    cols = ["evidence", "nonGenetic", "inflammation", "thrombosis", "fibrosis", "oxidative", "understudied", "foods"]
    rows = [[ev.get(d, 0), _r(ng.get(d), 3), *[_r(endo[d].get(k), 2) for k in ("inflammation", "thrombosis", "fibrosis", "oxidative")],
             len(us[d]) if d in us else None, len(fw.get(d, []))] for d in ids]
    # names and MONDO categories ride along with the overlays, so the Map does not need the 1.5 MB search index
    # (that index loads on the first keystroke in a search box instead)
    sx = json.loads(gzip.decompress((OUT / "search.json.gz").read_bytes()))
    sd = {d: i for i, d in enumerate(sx["d"]["ids"])}
    sizes["map_overlays"] = _w(V2OUT / "map" / "overlays.json.gz", {
        "ids": ids, "cols": cols, "rows": _clean(rows), "categories": sx["categories"],
        "names": [sx["d"]["names"][sd[d]] if d in sd else name.get(d, d) for d in ids],
        "cat": [sx["d"]["cat"][sd[d]] if d in sd else -1 for d in ids]})
    # lasso summaries: top genes, Reactome pathways and approved drugs per disease, as indices into shared vocabularies
    allg = defaultdict(list)
    # curated causal genes first (most-cited sources first), then GWAS genes by locus-to-gene score
    cur = (e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object", pl.lit(0).alias("r"), pl.lit(1.0).alias("s"))
           .group_by("subject", "object", "r").agg(pl.len().cast(pl.Float64).alias("s")))
    gw = (e.filter((pl.col("predicate") == "GWAS_LOCUS") & (pl.col("score") >= nc.L2G_MIN))
          .group_by("subject", "object").agg(pl.col("score").max().alias("s")).with_columns(pl.lit(1).alias("r")).select("subject", "object", "r", "s"))
    for d, g, pr, _ in pl.concat([cur.select("subject", "object", pl.col("r").cast(pl.Int32), "s"), gw.select("subject", "object", pl.col("r").cast(pl.Int32), "s")]) \
            .filter(pl.col("subject").is_in(want)).sort(["r", "s"], descending=[False, True]).iter_rows():
        if g not in allg[d]:
            allg[d].append(g)
    pw = e.filter(pl.col("predicate") == "PARTICIPATES_IN").select("subject", "object")
    psize = dict(pw.group_by("object").len().iter_rows())
    g2p = defaultdict(list)
    for g, pth in pw.iter_rows():
        if 10 <= psize[pth] <= 300:
            g2p[g].append(pth)
    drugs = defaultdict(list)
    for d, x in e.filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated") & pl.col("subject").is_in(want)) \
            .select("subject", "object").unique().iter_rows():
        drugs[d].append(x)
    vg, vp, vd = {}, {}, {}
    ix = lambda v, k: v.setdefault(k, len(v))
    recs = []
    for d in ids:
        gs = allg.get(d, [])
        cnt = Counter(pth for g in gs for pth in g2p.get(g, ()))
        recs.append([[ix(vg, g) for g in gs[:15]], [ix(vp, pth) for pth, _ in cnt.most_common(8)],
                     [ix(vd, x) for x in sorted(drugs.get(d, []))[:8]], len(gs)])
    sizes["map_summary"] = _w(V2OUT / "map" / "summary.json.gz", {
        "ids": ids, "rows": recs,
        "genes": [[g, name.get(g, g)] for g in vg], "pathways": [name.get(p_, p_) for p_ in vp],
        "drugs": [[x, name.get(x, x)] for x in vd]})
    return sizes


def run() -> dict:
    t0 = time.time()
    name = nc.name_of()
    sizes = {}
    sizes.update(diseases(name))
    sizes.update(drugs(name))
    sizes["hypotheses_full"] = hypotheses_full(name)
    sizes["netlab"] = netlab()
    sizes.update(tools(name))
    sizes.update(map_files(name))
    sizes["summary"] = summary()
    sizes["home_pah"] = patch_home(pah_story(name))
    sizes["noncommercial_included"] = NONCOMMERCIAL
    sizes["seconds_v2"] = round(time.time() - t0, 1)
    return sizes


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
