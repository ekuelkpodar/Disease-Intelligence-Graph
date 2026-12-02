"""Endophenotype modules (2B): how close each disease module sits to inflammation, thrombosis, fibrosis and
oxidative stress in the interactome.

Loscalzo J, Kohane I, Barabasi AL. Human disease classification in the postgenomic era. Mol Syst Biol 3:124 (2007).
Ghiassian SD, Menche J, Chasman DI, et al. Endophenotype network models: common core of complex diseases.
Sci Rep 6:27414 (2016).

Endophenotype gene sets come from GO biological-process annotations (GOA human), true-path propagated over is_a
and part_of, keeping only experimental and curator evidence codes (no IEA, no sequence-similarity codes):
  inflammation      GO:0006954 inflammatory response
  thrombosis        GO:0007596 blood coagulation, GO:0030168 platelet activation
  fibrosis          GO:0030198 extracellular matrix organization, GO:0030199 collagen fibril organization
  oxidative stress  GO:0006979 response to oxidative stress
Proximity: Guney closest distance d_c from disease genes to the endophenotype module, z against N_PERM pairs of
degree-matched random disease-gene sets and random endophenotype sets. Diseases: 10-1000 interactome genes.
Overlap is reported separately: a disease that shares genes with a module is close by construction.
"""
from __future__ import annotations

import time
from collections import defaultdict

import numpy as np
import polars as pl
from sklearn.metrics import roc_auc_score

from ..config import FIGURES, PROCESSED, RAW
from ..netsci import common as nc
from ..netsci.plotstyle import CATEGORICAL, TEXT, TEXT2, finish, new_fig
from ..obo import parse
from . import common as c

ENDO = {
    "inflammation": ("Inflammation", ["GO:0006954"]),
    "thrombosis": ("Thrombosis", ["GO:0007596", "GO:0030168"]),
    "fibrosis": ("Fibrosis", ["GO:0030198", "GO:0030199"]),
    "oxidative": ("Oxidative stress", ["GO:0006979"]),
}
EVIDENCE = {"EXP", "IDA", "IPI", "IMP", "IGI", "IEP", "HTP", "HDA", "HMP", "HGI", "HEP", "TAS", "IC"}
N_PERM = 1000
LO, HI = 10, 1000
PROXIMAL_Z = -2.0
# sanity check: diseases whose names say they belong to an endophenotype should sit closer to it
KEYWORDS = {"inflammation": r"inflammat|itis\b", "thrombosis": r"thromb|coagul|hemophilia|bleeding|platelet",
            "fibrosis": r"fibros", "oxidative": r"oxidative|glutathione|mitochondrial"}


def gene_sets() -> tuple[dict[str, set[str]], dict]:
    go = parse(RAW / "gene_ontology" / "go-basic.obo")
    kids: dict[str, list[str]] = defaultdict(list)
    for t in go.terms.values():
        if t.is_obsolete:
            continue
        for p in t.is_a:
            kids[p].append(t.id)
        for rel, tgt in t.relationships:
            if rel == "part_of":
                kids[tgt].append(t.id)

    def desc(root):
        out, stack = set(), [root]
        while stack:
            x = stack.pop()
            if x not in out:
                out.add(x)
                stack += kids.get(x, [])
        return out
    import gzip
    rows = []
    with gzip.open(RAW / "gene_ontology" / "goa_human.gaf.gz", "rt") as fh:
        for line in fh:
            if line.startswith("!"):
                continue
            f = line.split("\t")
            if f[6] in EVIDENCE and not f[3].startswith("NOT"):
                rows.append((f[2], f[4]))
    gaf = pl.DataFrame(rows, schema=["symbol", "go"], orient="row")
    sym2id = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).select("name", "id").iter_rows())
    out, meta = {}, {}
    for k, (label, roots) in ENDO.items():
        terms = set().union(*(desc(r) for r in roots))
        syms = set(gaf.filter(pl.col("go").is_in(terms))["symbol"])
        out[k] = {sym2id[s] for s in syms if s in sym2id}
        meta[k] = {"label": label, "go_roots": roots, "go_terms": len(terms), "genes": len(out[k])}
    return out, {"go_version": go.version, "sets": meta, "evidence_codes": sorted(EVIDENCE)}


def run(n_perm: int = N_PERM) -> dict:
    t0 = time.time()
    rng = np.random.default_rng(c.SEED + 1)
    I = nc.interactome()
    sets, meta = gene_sets()
    keys = list(ENDO)
    M = [np.array(sorted(I.index[g] for g in sets[k] if g in I.index)) for k in keys]
    for k, m in zip(keys, M):
        meta["sets"][k]["in_interactome"] = len(m)
        lcc = nc.lcc_size(m)
        rl = np.array([nc.lcc_size(r) for r in nc.random_sets(m, 200, rng)])
        meta["sets"][k] |= {"lcc": lcc, "lcc_z": float((lcc - rl.mean()) / rl.std(ddof=1))}
    D_obs = nc.bfs_to_sets(M).astype(np.float32)  # 4 x N
    D_rand = [nc.bfs_to_sets(list(nc.random_sets(m, n_perm, rng))) for m in M]  # 4 x (n_perm x N) int8
    G = nc.disease_genes()
    diseases = nc.analysis_diseases(LO, HI)
    rows = []
    for d in diseases:
        S = np.array(sorted(G[d]))
        RS = nc.random_sets(S, n_perm, rng)
        for k, m, dobs, drand in zip(keys, M, D_obs, D_rand):
            dc = float(dobs[S].mean())
            r = np.take_along_axis(drand, RS, axis=1).mean(axis=1)
            sd = r.std(ddof=1)
            ov = len(set(S.tolist()) & set(m.tolist()))
            rows.append((d, k, len(S), dc, float((dc - r.mean()) / sd) if sd > 0 else 0.0, ov, ov / len(S)))
    df = pl.DataFrame(rows, schema=["disease", "endo", "n_genes", "d_c", "z", "overlap", "overlap_frac"], orient="row")
    df = df.with_columns(pl.lit("predicted").alias("evidence_type"),
                         pl.lit("network proximity to GO endophenotype module").alias("method"))
    df.write_parquet(c.V2 / "endophenotypes.parquet")
    # gene lists for the web (sandbox + module overlays)
    import json
    (c.CACHE / "endophenotype_sets.json").write_text(json.dumps(
        {k: {"label": ENDO[k][0], "genes": sorted(I.names[i] for i in m)} for k, m in zip(keys, M)}))

    name = nc.name_of()
    res = {}
    for k in keys:
        sub = df.filter(pl.col("endo") == k)
        z = sub["z"].to_numpy()
        lab = sub["disease"].map_elements(lambda d: name.get(d, ""), return_dtype=pl.Utf8).str.to_lowercase() \
            .str.contains(KEYWORDS[k]).to_numpy()
        no_ov = sub["overlap"].to_numpy() == 0
        auc = float(roc_auc_score(lab, -z)) if 0 < lab.sum() < len(lab) else None
        auc_no = float(roc_auc_score(lab[no_ov], -z[no_ov])) if 0 < lab[no_ov].sum() < no_ov.sum() else None
        top = sub.sort("z").head(10).with_columns(pl.col("disease").replace_strict(name, default=None).alias("name"))
        res[k] = {"label": ENDO[k][0], "diseases": sub.height, "fraction_proximal": float((z <= PROXIMAL_Z).mean()),
                  "fraction_proximal_no_overlap": float((z[no_ov] <= PROXIMAL_Z).mean()) if no_ov.any() else None,
                  "median_z": float(np.median(z)), "keyword_regex": KEYWORDS[k], "keyword_diseases": int(lab.sum()),
                  "keyword_auroc": auc, "keyword_auroc_no_overlap": auc_no,
                  "most_proximal": top.select("name", "z", "overlap").to_dicts()}
    # how many diseases are proximal to >= 1, >= 3 endophenotypes
    piv = df.group_by("disease").agg((pl.col("z") <= PROXIMAL_Z).sum().alias("k"))
    stats = {"method": "Guney 2016 closest distance to GO endophenotype modules", "n_permutations": n_perm,
             "seed": c.SEED + 1, "disease_gene_range": [LO, HI], "diseases": len(diseases), "proximal_z": PROXIMAL_Z,
             **meta, "results": res,
             "diseases_proximal_to_any": int((piv["k"] >= 1).sum()), "diseases_proximal_to_all": int((piv["k"] == len(keys)).sum()),
             "seconds": round(time.time() - t0, 1)}
    c.write_json("endophenotypes", stats)
    figure(df, stats)
    report(stats)
    return stats


def figure(df: pl.DataFrame, s: dict) -> None:
    fig, ax = new_fig(1, 1, (7.5, 4))
    bins = np.linspace(-12, 6, 61)
    for i, k in enumerate(ENDO):
        z = df.filter(pl.col("endo") == k)["z"].to_numpy()
        ax.hist(z, bins=bins, histtype="step", lw=2, color=CATEGORICAL[i], label=f"{ENDO[k][0]} ({s['sets'][k]['in_interactome']} genes)")
    ax.axvline(PROXIMAL_Z, color=TEXT2, ls="--", lw=1)
    ax.set_xlabel("proximity z of the disease module to the endophenotype module (lower = closer)")
    ax.set_ylabel("diseases")
    ax.set_title("Many disease modules sit close to shared endophenotypes", loc="left", fontsize=10, color=TEXT)
    ax.legend(frameon=False, fontsize=8)
    finish(fig, FIGURES / "endophenotypes.png", f"{s['diseases']:,} diseases. Source: reports/v2/endophenotypes.json")


def report(s: dict) -> None:
    def f2(x):
        return "n/a" if x is None else f"{x:.2f}"
    rows = "\n".join(
        f"| {r['label']} | {s['sets'][k]['in_interactome']} | {s['sets'][k]['lcc_z']:.1f} | {100 * r['fraction_proximal']:.0f}% | "
        f"{100 * (r['fraction_proximal_no_overlap'] or 0):.0f}% | {r['keyword_diseases']} | {f2(r['keyword_auroc'])} | "
        f"{f2(r['keyword_auroc_no_overlap'])} |" for k, r in s["results"].items())
    c.write_md("endophenotypes", f"""
# Endophenotype modules

**Finding.** Of {s['diseases']:,} diseases with {s['disease_gene_range'][0]}-{s['disease_gene_range'][1]} interactome
genes, {s['diseases_proximal_to_any']:,} ({100 * s['diseases_proximal_to_any'] / s['diseases']:.0f}%) sit closer than chance
(z <= {s['proximal_z']:g}) to at least one of the four endophenotype modules and {s['diseases_proximal_to_all']:,} to all
four. Most of that proximity comes from shared genes: without them, at most
{100 * max(r['fraction_proximal_no_overlap'] or 0 for r in s['results'].values()):.0f}% of diseases are proximal to any one
module. This is weaker than the "common core" picture of Ghiassian et al. (2016), who used hand-curated modules
and a smaller set of complex diseases. Keyword sanity check (AUROC without shared genes >= 0.7):
passed by {', '.join(r['label'] for r in s['results'].values() if (r['keyword_auroc_no_overlap'] or 0) >= 0.7) or 'none'};
worse than random for {', '.join(r['label'] for r in s['results'].values() if (r['keyword_auroc_no_overlap'] or 1) < 0.5) or 'none'}.
Too few keyword diseases (< 5) for the check to mean much: {', '.join(r['label'] for r in s['results'].values() if r['keyword_diseases'] < 5) or 'none'}.

| Endophenotype | genes in interactome | module LCC z | diseases proximal | proximal, no shared gene | keyword diseases | keyword AUROC | AUROC, no shared gene |
|---|---|---|---|---|---|---|---|
{rows}

"Keyword AUROC" is a sanity check: do diseases whose names match the endophenotype (e.g. "thromb|coagul|hemophilia")
rank as more proximal? The no-shared-gene column repeats it after removing diseases that share any gene with the
module, because shared genes make proximity trivial.

**Method.** GO {s['go_version']}, GOA human, evidence codes {', '.join(s['evidence_codes'])}; true-path propagation
over is_a and part_of. Guney closest distance; {s['n_permutations']:,} degree-matched random disease and module sets.

**Caveats.** GO process annotations follow research attention, so well-studied genes are over-represented in every
module. The modules are large and hub-rich, which makes many diseases "proximal". Proximity says nothing about
direction (a disease may suppress inflammation rather than drive it). These are predictions (`evidence_type:
predicted`) and are stored outside the curated graph.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2, default=str)[:3000])
