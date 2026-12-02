"""Foodome (2A): food polyphenols in the interactome, and the EGCG test.

Do K, Menche J, Barabasi AL, Loscalzo J. Network medicine framework shows that proximity of polyphenol targets and
disease proteins predicts therapeutic effects of polyphenols. Nat Food 2:143 (2021).

Polyphenols: FooDB 1.0 compounds (CC BY-NC 4.0, local only) classed as flavonoids, isoflavonoids, stilbenes,
lignans, tannins, coumarins or phenolic acids, reported in >= 1 food (unclassified compounds kept by polyphenol-family name). Mapped to ChEMBL by InChIKey.
Targets: ChEMBL 37 human single-protein activities with pChEMBL >= PCHEMBL_MIN (Do et al. used STITCH experimental
interactions). Polyphenols with >= MIN_TARGETS interactome targets are scored.
Proximity: Guney closest distance from polyphenol targets to each disease module (20-500 genes), z vs 1,000
degree-matched random target and disease sets.
Validation: CTD curated "therapeutic" chemical-disease links (local only; CTD's terms do not allow redistribution),
mapped to MONDO by MeSH/OMIM. AUROC of -z per polyphenol, EGCG reported on its own as in the paper.

Licensing: FooDB food lists and CTD labels never enter the public web bundle. The bundle gets compound-level results
(ChEMBL-derived targets and proximity) only; food names are added only in a local build with DIG_NONCOMMERCIAL=1.
"""
from __future__ import annotations

import csv
import gzip
import json
import time
from collections import defaultdict

import numpy as np
import polars as pl
from sklearn.metrics import roc_auc_score

from ..config import CACHE as RAWCACHE
from ..config import FIGURES, PROCESSED, RAW
from ..download import get_json
from ..netsci import common as nc
from ..netsci.plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig
from . import common as c
from .chembl_activity import gene_activities

FOODB = RAW / "foodb" / "foodb_2020_04_07_csv"
CLASSES = {"Flavonoids", "Isoflavonoids", "Stilbenes", "Lignans, neolignans and related compounds", "Tannins",
           "Coumarins and derivatives", "Cinnamic acids and derivatives", "Phenols", "Hydroxycinnamic acids and derivatives"}
# 94% of FooDB compounds have no ClassyFire class, so unclassified compounds are also kept when their name names a
# polyphenol family (list fixed in advance from the Phenol-Explorer families used by Do et al.)
NAME_RX = (r"(?i)catechin|gallate|flavon|querce|kaempfer|resveratrol|anthocyan|cyanidin|delphinidin|malvidin|petunidin|"
           r"peonidin|pelargonidin|genistein|daidzein|glycitein|naringenin|hesperetin|hesperidin|apigenin|luteolin|"
           r"myricetin|isorhamnetin|procyanidin|ellagic|ellagitannin|chlorogenic|caffeic|ferulic|coumaric|curcumin|"
           r"rosmarinic|tannin|secoisolariciresinol|matairesinol|lariciresinol|pinoresinol|enterolactone|phloretin|"
           r"phlorizin|rutin|theaflavin|eriodictyol|chrysin|baicalein|fisetin|morin|silibinin|piceatannol|pterostilbene")
PCHEMBL_MIN = 5.0
MIN_TARGETS = 3
N_PERM = 1000
MIN_POS = 5
EGCG_INCHIKEY = "WMBWREPUVVBILR-WIYYLYMNSA-N"


def polyphenols() -> pl.DataFrame:
    """FooDB polyphenols quantified in foods. Compound.csv's header is out of order; columns are read by position
    (checked by hand: 10 = InChIKey, 13-15 = superclass/class/subclass, 7 = CAS)."""
    csv.field_size_limit(10 ** 9)
    import re
    rx = re.compile(NAME_RX)
    rows = []
    with open(FOODB / "Compound.csv", encoding="utf-8", errors="replace") as fh:
        r = csv.reader(fh)
        next(r)
        for f in r:
            if len(f) < 16:
                continue
            if f[14] in CLASSES or (not f[14] and rx.search(f[2])):
                rows.append((int(f[0]), f[1], f[2], f[10], f[14] or "unclassified (name match)", f[15]))
    comp = pl.DataFrame(rows, schema=["compound_id", "public_id", "name", "inchikey", "class", "subclass"], orient="row")
    content = (pl.scan_csv(FOODB / "Content.csv", infer_schema=False)
               .filter(pl.col("source_type") == "Compound")
               .select(pl.col("source_id").cast(pl.Int64).alias("compound_id"), pl.col("food_id").cast(pl.Int64),
                       pl.col("standard_content").cast(pl.Float64, strict=False), pl.col("orig_unit"))
               .collect())
    foods = pl.read_csv(FOODB / "Food.csv", infer_schema=False).select(pl.col("id").cast(pl.Int64).alias("food_id"),
                                                                        pl.col("name").alias("food"), "food_group")
    qc = content.join(foods, on="food_id")  # presence in a food; amounts where FooDB has them
    per = qc.group_by("compound_id").agg(pl.col("food").n_unique().alias("foods"))
    return comp.join(per, on="compound_id"), qc


def chembl_ids(inchikeys: list[str]) -> tuple[dict[str, str], dict[str, set[str]]]:
    """InChIKey -> ChEMBL id, and ChEMBL id -> preferred name + synonyms (used to match CTD chemical names; ChEMBL's
    preferred names have typos, e.g. EGCG is "EPIGALOCATECHIN GALLATE")."""
    out, pref = {}, {}
    ks = sorted({k for k in inchikeys if k and len(k) == 27})
    for i in range(0, len(ks), 40):
        part = ks[i:i + 40]
        page = get_json("https://www.ebi.ac.uk/chembl/api/data/molecule.json",
                        RAWCACHE / "chembl_activity" / "inchikey3" / f"{i:06d}_{part[0][:8]}.json",
                        params={"molecule_structures__standard_inchi_key__in": ",".join(part), "limit": 1000,
                                "only": "molecule_chembl_id,molecule_structures,pref_name,molecule_synonyms"})
        for m in page["molecules"]:
            k = (m.get("molecule_structures") or {}).get("standard_inchi_key")
            if k:
                cid = m["molecule_chembl_id"]
                out[k] = cid
                pref[cid] = {n for n in [m.get("pref_name")] + [s.get("molecule_synonym") for s in m.get("molecule_synonyms") or []] if n}
    return out, pref


def norm_name(n: str) -> str:
    """Lower-case, drop a leading stereo/optical descriptor such as "(-)-" or "(2R,3R)-", unify separators."""
    import re
    n = re.sub(r"^\([^)]*\)-", "", n.strip().lower())
    return re.sub(r"[\s\-_,]+", " ", n).strip()


def ctd_therapeutic(names: dict[str, set[str]]) -> dict[str, set[str]]:
    """chembl id -> MONDO ids with a curated therapeutic CTD link. CTD chemicals are matched case-insensitively
    against every name we have for the compound (FooDB names and the ChEMBL preferred name)."""
    xr = (pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "xrefs"]).explode("xrefs").drop_nulls()
          .filter(pl.col("xrefs").str.contains(r"^(MESH|OMIM):")))
    to_mondo = defaultdict(set)
    for m, x in xr.iter_rows():
        to_mondo[x].add(m)
    by_name = {norm_name(n): k for k, ns in names.items() for n in ns}
    out = defaultdict(set)
    with gzip.open(RAW / "ctd_chem_disease" / "CTD_chemicals_diseases.tsv.gz", "rt") as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            f = line.rstrip("\n").split("\t")
            if len(f) < 6 or f[5] != "therapeutic":
                continue
            ch = by_name.get(norm_name(f[0]))
            if ch:
                for m in to_mondo.get(f[4], ()):
                    out[ch].add(m)
    return out


def run(n_perm: int = N_PERM) -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 8)
    comp, qc = polyphenols()
    ik2ch, pref = chembl_ids(comp["inchikey"].to_list())
    comp = comp.with_columns(pl.col("inchikey").replace_strict(ik2ch, default=None).alias("chembl"))
    mapped = comp.drop_nulls("chembl")
    acts = gene_activities(sorted(set(mapped["chembl"])), PCHEMBL_MIN)
    I = nc.interactome()
    tg: dict[str, set[int]] = defaultdict(set)
    for m, g in acts.select("molecule", "gene").iter_rows():
        if g in I.index:
            tg[m].add(I.index[g])
    chem = sorted(m for m, s in tg.items() if len(s) >= MIN_TARGETS)
    cname, allnames = {}, defaultdict(set)
    for r in mapped.sort("foods", descending=True).iter_rows(named=True):
        cname.setdefault(r["chembl"], r["name"])
        allnames[r["chembl"]].add(r["name"])
    for m, ns in pref.items():
        allnames[m] |= ns
    G = nc.disease_genes()
    diseases = nc.analysis_diseases()
    cache = c.V2 / "polyphenol_proximity.parquet"
    df = pl.read_parquet(cache) if cache.exists() else None
    if df is None or set(df["compound"].unique()) != set(chem) or df["disease"].n_unique() != len(diseases):
        T = [np.array(sorted(tg[m])) for m in chem]
        RT = [nc.random_sets(t, n_perm, rng) for t in T]
        rows = []
        for dis in diseases:
            S = np.array(sorted(G[dis]))
            obs = nc.bfs_to_sets([S])[0].astype(np.float32)
            rnd = nc.bfs_to_sets(list(nc.random_sets(S, n_perm, rng))).astype(np.float32)
            for m, t, rt in zip(chem, T, RT):
                r = np.take_along_axis(rnd, rt, axis=1).mean(axis=1)
                sd = r.std(ddof=1)
                rows.append((m, dis, len(t), float(obs[t].mean()), float((obs[t].mean() - r.mean()) / sd) if sd > 0 else 0.0))
        df = pl.DataFrame(rows, schema=["compound", "disease", "n_targets", "d_c", "z"], orient="row").with_columns(
            pl.lit("predicted").alias("evidence_type"))
        df.write_parquet(cache)
    # CTD validation (local only)
    ther = ctd_therapeutic(allnames)
    anc = nc.ancestors()
    dset = set(diseases)
    per = []
    for m in chem:
        pos = set()
        for x in ther.get(m, ()):  # a therapeutic link to a disease counts for its ancestors in the tested set too
            pos |= ({x} | anc.get(x, set())) & dset
        sub = df.filter(pl.col("compound") == m)
        y = sub["disease"].is_in(pos).to_numpy()
        if y.sum() >= MIN_POS and y.sum() < len(y):
            per.append({"compound": m, "name": cname.get(m), "targets": len(tg[m]), "positives": int(y.sum()),
                        "auroc": float(roc_auc_score(y, -sub["z"].to_numpy()))})
    egcg = ik2ch.get(EGCG_INCHIKEY)
    egcg_row = next((p for p in per if p["compound"] == egcg), None)
    aucs = np.array([p["auroc"] for p in per])
    # what ships: compound-level proximity (ChEMBL-derived). Food lists stay local.
    top = (df.filter(pl.col("z") <= -2).sort("z").group_by("disease", maintain_order=True)
           .agg(pl.col("compound").head(8), pl.col("z").head(8), pl.col("n_targets").head(8)))
    web = {"compounds": {m: {"name": cname.get(m), "targets": sorted(I.names[i] for i in tg[m])} for m in chem},
           "byDisease": {r["disease"]: [[cm, round(z, 2), n] for cm, z, n in zip(r["compound"], r["z"], r["n_targets"])]
                         for r in top.iter_rows(named=True)}}
    (c.CACHE / "foodome_web.json").write_text(json.dumps(web))
    foods = (qc.join(comp.select("compound_id", "chembl"), on="compound_id").filter(pl.col("chembl").is_in(chem))
             .group_by("chembl", "food").agg(pl.col("standard_content").max()).sort("standard_content", descending=True)
             .group_by("chembl", maintain_order=True).agg(pl.col("food").head(10)))
    (c.CACHE / "foodome_foods_NONCOMMERCIAL.json").write_text(json.dumps(dict(foods.iter_rows())))
    stats = {
        "method": "Guney 2016 proximity of polyphenol targets to disease modules (Do et al. 2021)",
        "sources": {"foods": "FooDB 1.0 (CC BY-NC 4.0, not redistributed)", "targets": "ChEMBL 37 activities",
                    "validation": "CTD curated therapeutic links (local only, not redistributed)"},
        "polyphenols_in_foods": comp.height, "mapped_to_chembl": int(mapped["chembl"].n_unique()),
        "with_targets": len(tg), "scored": len(chem), "min_targets": MIN_TARGETS, "pchembl_min": PCHEMBL_MIN,
        "diseases": len(diseases), "pairs": df.height, "proximal_pairs": int((df["z"] <= -2).sum()),
        "validated_compounds": len(per), "min_positives": MIN_POS,
        "median_auroc": float(np.median(aucs)) if len(aucs) else None,
        "fraction_auroc_above_0_5": float((aucs > 0.5).mean()) if len(aucs) else None,
        "egcg": egcg_row, "egcg_chembl": egcg, "egcg_scored": egcg in chem if egcg else False,
        "per_compound": sorted(per, key=lambda p: -p["auroc"]), "n_permutations": n_perm,
        "seconds": round(time.time() - t0, 1),
    }
    c.write_json("foodome", stats)
    figure(stats)
    report(stats)
    return stats


def figure(s: dict) -> None:
    per = s["per_compound"]
    if not per:
        return
    fig, ax = new_fig(1, 1, (7, 4))
    a = np.array([p["auroc"] for p in per])
    ax.hist(a, bins=np.linspace(0.2, 1, 33), color=GRAY)
    if s["egcg"]:
        ax.axvline(s["egcg"]["auroc"], color=BLUE, lw=2, label=f"EGCG ({s['egcg']['auroc']:.2f})")
    ax.axvline(0.5, color=TEXT2, ls="--", lw=1)
    ax.set_xlabel("AUROC: proximity vs curated therapeutic links (CTD), per polyphenol")
    ax.set_ylabel("polyphenols")
    ax.set_title("Do polyphenol targets sit near the diseases they are reported to help?", loc="left", fontsize=10, color=TEXT)
    ax.legend(frameon=False, fontsize=8)
    finish(fig, FIGURES / "foodome_validation.png", f"{len(per)} polyphenols with >= {s['min_positives']} CTD therapeutic diseases. Source: reports/v2/foodome.json")


def report(s: dict) -> None:
    e = s["egcg"]
    eg = (f"EGCG: AUROC {e['auroc']:.2f} over {e['positives']} CTD therapeutic diseases ({e['targets']} targets)."
          if e else f"EGCG was not scored ({'no ChEMBL match' if not s['egcg_chembl'] else 'too few targets or CTD links'}).")
    med = "n/a" if s["median_auroc"] is None else f"{s['median_auroc']:.2f}"
    frac = "n/a" if s["fraction_auroc_above_0_5"] is None else f"{100 * s['fraction_auroc_above_0_5']:.0f}%"
    top = "\n".join(f"| {p['name']} | {p['targets']} | {p['positives']} | {p['auroc']:.2f} |" for p in s["per_compound"][:12])
    c.write_md("foodome", f"""
# Foodome: polyphenol targets and disease modules

**Finding.** {eg} Across {s['validated_compounds']} polyphenols with >= {s['min_positives']} curated therapeutic
diseases, the median AUROC is {med} and {frac} are above 0.5. Do et al. (2021) reported the same direction with
STITCH targets; the effect here is a test of whether it holds with ChEMBL targets and the current graph.

| Polyphenol | targets | CTD therapeutic diseases | AUROC |
|---|---|---|---|
{top}

**Coverage.** {s['polyphenols_in_foods']:,} FooDB polyphenols are reported in foods; {s['mapped_to_chembl']:,} map to ChEMBL
by InChIKey; {s['with_targets']:,} have human targets at pChEMBL >= {s['pchembl_min']:g}; {s['scored']} have >= {s['min_targets']}
interactome targets and are scored against {s['diseases']:,} diseases ({s['proximal_pairs']:,} proximal pairs, z <= -2).

**Licensing.** FooDB is CC BY-NC 4.0 and CTD forbids redistribution: food names and CTD labels stay on this machine.
The public app shows compound-level proximity only.

**Caveats.** Most polyphenols have few measured targets, and the measured ones are biased to screening panels (kinases,
CYPs). CTD "therapeutic" links come from literature curation and include animal and cell studies. Bioavailability of
dietary polyphenols is low, so target engagement in people is uncertain. Nothing here is dietary advice.
""")


if __name__ == "__main__":
    print(json.dumps({k: v for k, v in run().items() if k != "per_compound"}, indent=2, default=str))
