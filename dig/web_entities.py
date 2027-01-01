"""v2 web bundle: one small JSON file per entity, plus search, distributions, hypotheses and home stories.

Layout under web/public/data/ (written by `python -m dig.web_export`, which calls run() here):
  search.json               lazy search index: diseases (same order as the diseasome/umap node indices),
                            genes, drugs, phenotypes, pathways
  xrefs.json                disease cross-references (OMIM:125853 -> index), loaded only for CURIE queries
  e/disease/<ID>.json.gz    disease page: header, evidence fingerprint, genes, module, phenotypes,
                            treatments, hypotheses, related diseases, tissue profile
  e/disease/<ID>.ev.json    raw edge table for the Evidence tab (capped at EV_CAP rows; full list in KGX)
  e/gene/<ID>.json, e/drug/<ID>.json, e/phenotype/<ID>.json, e/pathway/<ID>.json
  hypotheses.json           every prediction: repurposing, link prediction, DIAMOnD candidates
  dist.json                 metric distributions for the "where does this value sit" histograms
  home.json                 graph counts and story-card facts, all read from reports/
  vocab.json                shared vocabularies (tissues, HPO organ systems, categories)
<ID> is the CURIE with ":" replaced by "_". Entity files, search, xrefs and hypotheses are gzip-compressed
(.json.gz); the app decompresses them in the browser. Every number shown in the app comes from these files, which come
from data/graph/, reports/ and predictions/.
"""
from __future__ import annotations

import gzip
import json
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import polars as pl

from .config import DATA, PROCESSED, REPORTS, ROOT
from .netsci import common as c
from .netsci.diamond import SHOWCASE
from .trial_lineage import related_trial, trials_in_lineage

OUT = ROOT / "web" / "public" / "data"
EV_CAP = 1000          # raw edges per disease in the Evidence tab (full list: KGX export)
TOP_ROWS = 300         # genes per disease on disease pages
GENE_ROWS = 150        # diseases per gene on gene pages
EV_RANK = {"curated": 3, "statistical": 2, "text_mined": 1, "predicted": 0}
GENE_PRED_RANK = {"CAUSED_BY_GENE": 3, "GWAS_LOCUS": 2, "ASSOCIATED_WITH_GENE": 1}
DRUG_PREDS = ["TREATED_BY", "INVESTIGATED_FOR", "CONTRAINDICATED_FOR", "OFF_LABEL"]
# evidence fingerprint: layer -> predicates; disease end is the subject unless listed in DISEASE_IS_OBJECT
FP_LAYERS = {
    "genes": ["CAUSED_BY_GENE", "GWAS_LOCUS", "ASSOCIATED_WITH_GENE"],
    "phenotypes": ["HAS_PHENOTYPE"],
    "drugs": DRUG_PREDS,
    "epigenome": ["CPG_ASSOCIATED"],
    "molecules": ["METABOLITE_ASSOCIATED", "LIPID_ASSOCIATED", "ION_ASSOCIATED"],
    "signals": ["HAS_DIAGNOSTIC_SIGNAL"],
    "pathogens": ["HAS_INFECTIOUS_AGENT"],
    "anatomy": ["LOCATED_IN"],
}
DISEASE_IS_OBJECT = {"INVESTIGATED_FOR", "CONTRAINDICATED_FOR", "OFF_LABEL"}
EVIDENCE = ["curated", "statistical", "text_mined", "predicted"]
HPO_ROOT = "HP:0000118"


def fname(curie: str) -> str:
    return curie.replace(":", "_")


def _w(path: Path, obj) -> int:
    """Write compact JSON. Paths ending in .gz are gzip-compressed (the app decompresses them with
    DecompressionStream), which keeps the static site well under GitHub Pages' 1 GB limit. Returns bytes on disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    s = json.dumps(obj, separators=(",", ":"), default=lambda o: o.item() if hasattr(o, "item") else str(o))
    if path.suffix == ".gz":
        b = gzip.compress(s.encode(), compresslevel=6, mtime=0)
        path.write_bytes(b)
        return len(b)
    path.write_text(s)
    return len(s)


def _r(x, d=3):
    """Round for JSON; None, NaN and infinities become null (JSON has no NaN)."""
    if x is None:
        return None
    x = float(x)
    return round(x, d) if np.isfinite(x) else None


def _hist(v: np.ndarray, bins: int = 40, lo: float | None = None, hi: float | None = None) -> dict:
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    lo = float(np.quantile(v, 0.001)) if lo is None else lo
    hi = float(np.quantile(v, 0.999)) if hi is None else hi
    counts, _ = np.histogram(np.clip(v, lo, hi), bins=bins, range=(lo, hi))
    return {"lo": round(lo, 4), "hi": round(hi, 4), "counts": counts.tolist(), "n": int(v.size),
            "median": round(float(np.median(v)), 4)}


def lineage_trials(ctx: Ctx) -> dict[str, set[str]]:
    """disease -> drugs with a trial record on an ancestor or descendant (dig/trial_lineage.py). Read from ctx.E,
    so local-only sources are already removed. Computed once per export."""
    if getattr(ctx, "_lineage_trials", None) is None:
        pairs = ctx.pred("INVESTIGATED_FOR").select("subject", "object").iter_rows()
        ctx._lineage_trials = trials_in_lineage(pairs, c.ancestors())
    return ctx._lineage_trials


def shippable_edges(E: pl.DataFrame) -> tuple[pl.DataFrame, dict]:
    """Remove local-only sources (dig/store.py LOCAL_ONLY_EDGE_SOURCES) from collapsed graph edges before export.

    An edge whose every source is local-only is dropped. An edge with both kinds keeps its shippable sources only:
    the local-only names leave `sources`, `source_versions` and the per-source `qualifiers`, `n_sources` is
    recounted, and the score becomes the best score among the sources that remain (when `source_scores` is
    present). dig/store.py builds `edges_shippable` with the same rule in SQL; a test compares the two. Returns the edges, in their
    original order, and counts for the export report. The bundle is public once deployed; dig/web_audit.py checks
    the result."""
    from .store import is_local_only
    n_in = E.height
    if "sources" not in E.columns or n_in == 0:
        return E, {"edges_in": n_in, "edges_dropped": 0, "edges_stripped": 0, "by_source": {}}
    bad = {s: is_local_only(s) for s in E["sources"].explode().drop_nulls().unique().to_list()}
    flags = E.with_row_index("_i").select("_i", "sources").explode("sources").with_columns(
        pl.col("sources").cast(pl.Utf8).replace_strict(bad, default=False, return_dtype=pl.Boolean).alias("_bad"))
    by_source = dict(flags.filter("_bad").group_by("sources").len().sort("sources").iter_rows())
    per = flags.group_by("_i").agg(pl.col("_bad").sum().alias("_nbad"), pl.len().alias("_n"))
    E = E.with_row_index("_i").join(per, on="_i", how="left").with_columns(pl.col("_nbad").fill_null(0))
    dropped = E.filter((pl.col("_nbad") > 0) & (pl.col("_nbad") == pl.col("_n"))).height
    mixed = E.filter((pl.col("_nbad") > 0) & (pl.col("_nbad") < pl.col("_n")))
    clean = E.filter(pl.col("_nbad") == 0)
    if mixed.height:
        rows = []
        for r in mixed.iter_rows(named=True):
            n = len(r["sources"])
            keep = [j for j, s in enumerate(r["sources"]) if not is_local_only(s)]
            for col in ("source_versions", "source_scores", "sources"):      # parallel lists, one entry per source
                if r.get(col) is not None:
                    # a list that is not parallel to `sources` cannot be trimmed safely: export none of it
                    r[col] = [r[col][j] for j in keep] if len(r[col]) == n else None
            if r.get("n_sources") is not None:
                r["n_sources"] = len(keep)           # a count of 3 beside one name would say two sources were hidden
            if r.get("source_scores") is not None and "score" in r:
                kept = [x for x in r["source_scores"] if x is not None]
                r["score"] = max(kept) if kept else None
            if r.get("qualifiers"):
                try:
                    q = json.loads(r["qualifiers"])
                    r["qualifiers"] = json.dumps({k: v for k, v in q.items() if not is_local_only(k)}) if isinstance(q, dict) else None
                except ValueError:
                    r["qualifiers"] = None          # cannot tell whose detail it is: do not export it
            rows.append(r)
        clean = pl.concat([clean, pl.DataFrame(rows, schema=mixed.schema)]).sort("_i")
    return clean.drop("_i", "_nbad", "_n"), {"edges_in": n_in, "edges_dropped": dropped, "edges_stripped": mixed.height,
                                             "by_source": by_source}


class Ctx:
    """Everything loaded once and shared by the per-entity writers."""

    def __init__(self):
        t = time.time()
        self.E = pl.read_parquet(DATA / "graph" / "edges.parquet",
                                 columns=["subject", "predicate", "object", "evidence_type", "score", "sources",
                                          "qualifiers", "source_versions", "source_scores"])
        # nothing from a local-only source may reach the bundle: every writer below reads self.E
        self.E, self.local_only_filter = shippable_edges(self.E)
        self.E = self.E.drop("source_scores")
        print(f"  local-only filter: dropped {self.local_only_filter['edges_dropped']:,} edges, stripped "
              f"{self.local_only_filter['edges_stripped']:,} of {self.local_only_filter['edges_in']:,}", flush=True)
        N = pl.read_parquet(DATA / "graph" / "nodes.parquet", columns=["id", "name", "node_type", "attributes"])
        self.name = dict(zip(N["id"], N["name"]))
        self.ntype = dict(zip(N["id"], N["node_type"]))
        self.attrs = {i: a for i, a, t in zip(N["id"], N["attributes"], N["node_type"])
                      if t in ("gene", "drug", "phenotype", "pathway")}
        self.nd = pl.read_parquet(PROCESSED / "nodes_disease.parquet")
        self.I = c.interactome()
        self.G = c.disease_genes()
        self.analysis = c.analysis_diseases()
        self.E = self.E.with_columns(
            pl.col("evidence_type").replace_strict(EV_RANK, return_dtype=pl.Int8).alias("_ev"),
            pl.col("predicate").replace_strict(GENE_PRED_RANK, default=0, return_dtype=pl.Int8).alias("_pr"))
        self.by_pred = {p: df for (p,), df in self.E.group_by("predicate")}
        print(f"  loaded graph in {time.time() - t:.0f}s", flush=True)

    def pred(self, *ps: str) -> pl.DataFrame:
        return pl.concat([self.by_pred[p] for p in ps if p in self.by_pred])

    def row(self, other: str, r: dict, detail: str | None = None) -> list:
        """Compact edge row: [id, name, predicate, evidence, score, sources, detail]."""
        return [other, self.name.get(other, other), r["predicate"], r["evidence_type"], _r(r["score"]),
                list(r["sources"]), detail]


def short_q(pred: str, q: str | None) -> str | None:
    from .web_export import short_q as sq
    return sq(pred, q)


def grouped(df: pl.DataFrame, key: str, other: str, n: int | None, sort: list[str], ctx: Ctx) -> dict[str, list]:
    """key -> top-n compact rows (sorted by `sort`, descending)."""
    df = df.sort(sort, descending=[True] * len(sort), nulls_last=True)
    if n:
        df = df.group_by(key, maintain_order=True).head(n)
    out: dict[str, list] = defaultdict(list)
    for r in df.iter_rows(named=True):
        out[r[key]].append(ctx.row(r[other], r, short_q(r["predicate"], r["qualifiers"])))
    return out


def totals(df: pl.DataFrame, key: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for k, ev, n in df.group_by(key, "evidence_type").len().iter_rows():
        out[k][ev] = n
    return out


# ------------------------------------------------------------------ shared vocabularies
def hpo_systems(ctx: Ctx) -> tuple[list[str], dict[str, list[int]]]:
    isa = ctx.pred("PHENOTYPE_IS_A").select("subject", "object")
    par: dict[str, list[str]] = defaultdict(list)
    for s, o in isa.iter_rows():
        par[s].append(o)
    tops = sorted([s for s, o in isa.iter_rows() if o == HPO_ROOT], key=lambda x: ctx.name.get(x, x))
    top_i = {t: i for i, t in enumerate(tops)}
    memo: dict[str, frozenset[int]] = {}

    def sys_of(x: str, depth: int = 0) -> frozenset[int]:
        if x in memo:
            return memo[x]
        if x in top_i:
            memo[x] = frozenset([top_i[x]])
            return memo[x]
        s: set[int] = set()
        if depth < 60:
            for p in par.get(x, ()):
                s |= sys_of(p, depth + 1)
        memo[x] = frozenset(s)
        return memo[x]
    allp = set(par) | {o for v in par.values() for o in v}
    return [ctx.name.get(t, t) for t in tops], {p: sorted(sys_of(p)) for p in allp}


def gtex_z() -> tuple[list[str], dict[str, np.ndarray]]:
    tpm = pl.read_parquet(PROCESSED / "gtex_tpm.parquet").pivot(on="tissue", index="gene", values="tpm")
    tissues = [t for t in tpm.columns if t != "gene"]
    X = np.log2(tpm.drop("gene").to_numpy() + 1)
    Z = (X - X.mean(1, keepdims=True)) / np.maximum(X.std(1, keepdims=True), 1e-9)
    return ([t.removeprefix("GTEX:").replace("_", " ") for t in tissues],
            {g: Z[i] for i, g in enumerate(tpm["gene"])})


def interactome_scores(ctx: Ctx) -> int:
    """uint8 STRING combined score (x255) for every interactome edge, same order as interactome_edges.bin."""
    s = ctx.pred("INTERACTS_WITH").select("subject", "object", "score")
    sc = {(min(a, b), max(a, b)): v for a, b, v in s.iter_rows()}
    names = ctx.I.names
    out = np.array([round(255 * sc.get((min(names[a], names[b]), max(names[a], names[b])), 0.7))
                    for a, b in ctx.I.g.get_edgelist()], dtype=np.uint8)
    (OUT / "interactome_scores.bin").write_bytes(out.tobytes())
    return out.nbytes


# ------------------------------------------------------------------ module subgraphs
def module_payload(ctx: Ctx, d: str, direct_basis: dict[str, tuple[str, float | None]],
                   mod_row: dict | None, diamond: list[tuple[int, int, float]]) -> dict | None:
    genes = sorted(ctx.G.get(d, ()))
    if not genes:
        return None
    if not (c.MIN_GENES <= len(genes) <= c.MAX_GENES):
        return {"tested": False, "nGenes": len(genes),
                "reason": f"{len(genes)} interactome genes; modules are tested for {c.MIN_GENES}-{c.MAX_GENES}"}
    extra = [g for g, _, _ in diamond[:50]]
    nodes = genes + [g for g in extra if g not in set(genes)]
    sub = ctx.I.A[nodes][:, nodes].tocoo()
    edges = [(int(a), int(b)) for a, b in zip(sub.row, sub.col) if a < b]
    # largest connected component among the disease genes only
    from scipy.sparse.csgraph import connected_components
    m = len(genes)
    _, lab = connected_components(ctx.I.A[genes][:, genes], directed=False)
    big = np.bincount(lab).argmax() if m else -1
    deg = np.zeros(len(nodes), dtype=int)
    for a, b in edges:
        deg[a] += 1
        deg[b] += 1
    rows = []
    for i, g in enumerate(nodes):
        ensg = ctx.I.names[g]
        if i < m:
            basis, l2g = direct_basis.get(ensg, ("i", None))
            rows.append([ensg, ctx.name.get(ensg, ensg), int(deg[i]), int(lab[i] == big), basis, _r(l2g, 2)])
        else:
            r = next(x for x in diamond if x[0] == g)
            rows.append([ensg, ctx.name.get(ensg, ensg), int(deg[i]), 0, "D", r[1]])
    # layout precomputed here (Fruchterman-Reingold, fixed seed) so the browser runs no force layout
    import igraph as ig
    g = ig.Graph(n=len(nodes), edges=edges)
    rng = np.random.default_rng(c.SEED)
    xy = np.array(g.layout_fruchterman_reingold(niter=300, seed=rng.uniform(-1, 1, (len(nodes), 2)).tolist()).coords)
    xy = (xy - xy.mean(0)) / (xy.std(0) + 1e-9)
    out = {"tested": True, "nGenes": m, "genes": rows, "edges": [v for e in edges for v in e],
           "xy": np.round(xy, 2).ravel().tolist()}
    if mod_row:
        out.update({"lcc": mod_row["lcc"], "lccRandom": _r(mod_row["lcc_random_mean"], 1), "z": _r(mod_row["z"], 2),
                    "p": _r(mod_row["p"], 4), "fdr": _r(mod_row["fdr"], 4)})
    out["diamondRun"] = bool(diamond)
    return out


# ------------------------------------------------------------------ diseases
def diseases(ctx: Ctx, systems: dict[str, list[int]], tissues: list[str], Z: dict[str, np.ndarray],
             diamond: dict[str, list], dist: dict) -> dict:
    t0 = time.time()
    E = ctx.E
    subj = E.with_columns(pl.col("subject").alias("_d"))
    obj = E.with_columns(pl.col("object").alias("_d"))

    # evidence fingerprint
    fp: dict[str, dict[str, list[int]]] = defaultdict(lambda: {k: [0, 0, 0, 0] for k in FP_LAYERS})
    for layer, preds in FP_LAYERS.items():
        for p in preds:
            if p not in ctx.by_pred:
                continue
            col = "object" if p in DISEASE_IS_OBJECT else "subject"
            for d, ev, n in ctx.by_pred[p].group_by(col, "evidence_type").len().iter_rows():
                fp[d][layer][EVIDENCE.index(ev)] += n

    gsel = subj.filter(pl.col("predicate").is_in(FP_LAYERS["genes"]))
    genes = grouped(gsel, "_d", "object", TOP_ROWS, ["_pr", "_ev", "score"], ctx)
    gtot = totals(gsel, "_d")
    psel = subj.filter(pl.col("predicate").is_in(["HAS_PHENOTYPE", "NOT_HAS_PHENOTYPE"]))
    phen = grouped(psel, "_d", "object", 400, ["_ev", "score"], ctx)
    for rows in phen.values():
        for r in rows:
            r.append(systems.get(r[0], []))
    drugs = {
        "approved": grouped(subj.filter(pl.col("predicate") == "TREATED_BY"), "_d", "object", 150, ["_ev", "score"], ctx),
        "trials": grouped(obj.filter(pl.col("predicate") == "INVESTIGATED_FOR"), "_d", "subject", 150, ["_ev", "score"], ctx),
        "contraindicated": grouped(obj.filter(pl.col("predicate") == "CONTRAINDICATED_FOR"), "_d", "subject", 150,
                                   ["score"], ctx),
        "offLabel": grouped(obj.filter(pl.col("predicate") == "OFF_LABEL"), "_d", "subject", 150, ["_ev"], ctx),
    }
    other = {
        "signals": grouped(subj.filter(pl.col("predicate") == "HAS_DIAGNOSTIC_SIGNAL"), "_d", "object", 100,
                           ["_ev", "score"], ctx),
        "cpg": grouped(subj.filter(pl.col("predicate") == "CPG_ASSOCIATED"), "_d", "object", 50, ["score"], ctx),
        "pathogens": grouped(subj.filter(pl.col("predicate") == "HAS_INFECTIOUS_AGENT"), "_d", "object", 50, ["_ev"], ctx),
        "anatomy": grouped(subj.filter(pl.col("predicate") == "LOCATED_IN"), "_d", "object", 50, ["_ev"], ctx),
        "molecules": grouped(subj.filter(pl.col("predicate").is_in(FP_LAYERS["molecules"])), "_d", "object", 100,
                             ["_ev", "score"], ctx),
    }
    # exact per-disease counts for the overview sentence (the row lists above are capped)
    counts: dict[str, dict[str, int]] = defaultdict(dict)

    def count(name: str, df: pl.DataFrame, col: str, unique_col: str):
        for d, n in df.group_by(col).agg(pl.col(unique_col).n_unique()).iter_rows():
            counts[d][name] = n
    count("causal", ctx.pred("CAUSED_BY_GENE"), "subject", "object")
    gw = ctx.pred("GWAS_LOCUS")
    count("gwas", gw, "subject", "object")
    count("gwasConf", gw.filter(pl.col("score") >= c.L2G_MIN), "subject", "object")
    count("assoc", ctx.pred("ASSOCIATED_WITH_GENE"), "subject", "object")
    count("approved", ctx.pred("TREATED_BY"), "subject", "object")
    count("trials", ctx.pred("INVESTIGATED_FOR"), "object", "subject")
    count("contraindicated", ctx.pred("CONTRAINDICATED_FOR"), "object", "subject")
    count("offLabel", ctx.pred("OFF_LABEL"), "object", "subject")
    count("phenotypes", ctx.pred("HAS_PHENOTYPE"), "subject", "object")
    print(f"  disease edge groups {time.time() - t0:.0f}s", flush=True)

    # hierarchy
    isa = ctx.pred("IS_A").select("subject", "object")
    par, kids = defaultdict(list), defaultdict(list)
    for s, o in isa.iter_rows():
        par[s].append(o)
        kids[o].append(s)

    def lineage(d):
        path, cur, seen = [], d, set()
        while par.get(cur) and cur not in seen:
            seen.add(cur)
            cur = par[cur][0]
            path.append(cur)
        return path[::-1]

    # analysis results
    mods = {r["disease"]: r for r in pl.read_parquet(c.NETSCI / "disease_modules.parquet").iter_rows(named=True)}
    zs = np.array([m["z"] for m in mods.values()])
    sep = pl.read_parquet(c.NETSCI / "separation_pairs.parquet", columns=["a", "b", "s_ab", "gwas_frac_a"])
    both = pl.concat([sep.select(pl.col("a").alias("d"), pl.col("b").alias("o"), "s_ab"),
                      sep.select(pl.col("b").alias("d"), pl.col("a").alias("o"), "s_ab")])
    sab_near = defaultdict(list)
    for d, o, s in both.sort("s_ab").group_by("d", maintain_order=True).head(10).iter_rows():
        sab_near[d].append([o, ctx.name.get(o, o), round(s, 3)])
    gwas_frac = dict(sep.select("a", "gwas_frac_a").unique("a").iter_rows())
    proj_near = {}
    for layer in ("genes", "symptoms"):
        p = pl.read_parquet(c.NETSCI / f"projection_{layer}.parquet")
        pb = pl.concat([p.select(pl.col("a").alias("d"), pl.col("b").alias("o"), "weight"),
                        p.select(pl.col("b").alias("d"), pl.col("a").alias("o"), "weight")])
        nn = defaultdict(list)
        for d, o, w in pb.sort("weight", descending=True).group_by("d", maintain_order=True).head(10).iter_rows():
            nn[d].append([o, ctx.name.get(o, o), round(w, 3)])
        proj_near[layer] = nn
    un = pl.read_parquet(c.NETSCI / "diseasome_unrelated_pairs.parquet")
    surprising = defaultdict(list)
    for r in un.iter_rows(named=True):
        for a, b in ((r["a"], r["b"]), (r["b"], r["a"])):
            surprising[a].append([b, ctx.name.get(b, b), r["n_layers"], list(r["layers"]), r["shared_genes"]])

    # hypotheses + drug targets (interactome-present) for the path explainer
    tg = defaultdict(list)
    for dr, g, q in ctx.pred("DRUG_TARGETS").select("subject", "object", "qualifiers").iter_rows():
        tg[dr].append(g)
    hyp = pl.read_parquet(ROOT / "predictions" / "drug_repurposing_hypotheses.parquet")
    hyps = defaultdict(list)
    lt = lineage_trials(ctx)
    for r in hyp.sort("z").iter_rows(named=True):
        hyps[r["disease"]].append({"drug": r["drug"], "name": r["drug_name"], "z": _r(r["z"], 2), "dc": _r(r["d_c"], 3),
                                   "nTargets": r["n_targets"], "inTrials": r["in_trials"],
                                   "approvedInLineage": r["approved_in_lineage"],
                                   "trialsInLineage": related_trial(lt, r["drug"], r["disease"], r["in_trials"]),
                                   "targets": [g for g in tg[r["drug"]] if g in ctx.I.index]})

    # direct gene basis for module members: curated beats GWAS
    direct = defaultdict(dict)
    for d, g, p, s in ctx.pred("GWAS_LOCUS", "CAUSED_BY_GENE").select("subject", "object", "predicate",
                                                                      "score").iter_rows():
        if p == "CAUSED_BY_GENE":
            direct[d][g] = ("c", None)
        elif s is not None and s >= c.L2G_MIN and direct[d].get(g, ("", None))[0] != "c":
            direct[d][g] = ("g", s)

    # raw evidence rows
    evsel = E.filter(~pl.col("predicate").is_in(["IS_A"]))
    ev_subj = evsel.filter(pl.col("subject").str.starts_with("MONDO:")).with_columns(pl.col("subject").alias("_d"),
                                                                                    pl.col("object").alias("_o"))
    ev_obj = evsel.filter(pl.col("object").str.starts_with("MONDO:")).with_columns(pl.col("object").alias("_d"),
                                                                                  pl.col("subject").alias("_o"))
    ev = pl.concat([ev_subj, ev_obj]).sort(["_ev", "score"], descending=[True, True], nulls_last=True)
    ev_tot = dict(ev.group_by("_d").len().iter_rows())
    ev = ev.group_by("_d", maintain_order=True).head(EV_CAP)
    ev_rows = defaultdict(list)
    for r in ev.select("_d", "_o", "predicate", "evidence_type", "score", "sources").iter_rows():
        d, o, p, e, s, src = r
        ev_rows[d].append([o, ctx.name.get(o, o), p, e, _r(s), list(src)])
    print(f"  disease analysis joins {time.time() - t0:.0f}s", flush=True)

    sizes = {"disease": 0, "disease_ev": 0, "n": 0, "tissue_profiles": 0}
    tissue_vals = []
    for r in ctx.nd.iter_rows(named=True):
        d = r["id"]
        mod_row = mods.get(d)
        rec = {
            "id": d, "name": r["name"], "def": r["definition"], "syn": r["synonyms"], "xrefs": r["xrefs"],
            "cat": r["top_category"], "cats": r["categories"], "rare": r["rare"], "tier": r["tier"],
            "lineage": [[a, ctx.name.get(a, a)] for a in lineage(d)],
            "children": [[k, ctx.name.get(k, k)] for k in sorted(kids.get(d, []), key=lambda x: ctx.name.get(x, x))[:60]],
            "nChildren": len(kids.get(d, [])),
            "fp": fp.get(d, {k: [0, 0, 0, 0] for k in FP_LAYERS}),
            "genes": genes.get(d, []), "geneTotals": gtot.get(d, {}),
            "phenotypes": phen.get(d, []),
            "drugs": {k: v.get(d, []) for k, v in drugs.items()},
            **{k: v.get(d, []) for k, v in other.items()},
            "hyps": hyps.get(d, []),
            "related": {"sab": sab_near.get(d, []), "sharedGenes": proj_near["genes"].get(d, []),
                        "sharedSymptoms": proj_near["symptoms"].get(d, []), "surprising": surprising.get(d, [])},
            "counts": counts.get(d, {}),
            "gwasFrac": _r(gwas_frac.get(d), 2),
            "evTotal": ev_tot.get(d, 0),
        }
        mod = module_payload(ctx, d, direct.get(d, {}), mod_row, diamond.get(d, []))
        if mod_row:
            mod["zPct"] = round(float((zs >= mod_row["z"]).mean()), 4)  # share of tested diseases with z >= this
        rec["module"] = mod
        # tissue profile from the disease's genes (module genes if tested, else direct curated + GWAS genes)
        gset = [ctx.I.names[g] for g in ctx.G.get(d, ())] or list(direct.get(d, {}))
        gz = [Z[g] for g in gset if g in Z]
        if len(gz) >= 3:
            M = np.stack(gz)
            mean = M.mean(0)
            top = np.argsort(-mean)[:3]
            rec["tissue"] = {"n": len(gz), "z": np.round(mean, 3).tolist(),
                             "top": [[int(t), [[ctx.name.get(g, g), round(float(Z[g][t]), 2)] for g in
                                               sorted((g for g in gset if g in Z), key=lambda g: -Z[g][t])[:8]]]
                                     for t in top]}
            tissue_vals.append(mean)
            sizes["tissue_profiles"] += 1
        sizes["disease"] += _w(OUT / "e" / "disease" / f"{fname(d)}.json.gz", rec)
        sizes["disease_ev"] += _w(OUT / "e" / "disease" / f"{fname(d)}.ev.json.gz",
                                  {"total": ev_tot.get(d, 0), "cap": EV_CAP, "rows": ev_rows.get(d, [])})
        sizes["n"] += 1
    dist["moduleZ"] = _hist(zs)
    dist["lcc"] = _hist(np.array([m["lcc"] for m in mods.values()]), lo=0)
    dist["sab"] = _hist(sep["s_ab"].to_numpy())
    dist["tissueMeanZ"] = _hist(np.concatenate(tissue_vals) if tissue_vals else np.zeros(1))
    print(f"  wrote {sizes['n']:,} disease files in {time.time() - t0:.0f}s", flush=True)
    return sizes


# ------------------------------------------------------------------ genes
def canonical_uniprot(pairs) -> dict[str, str]:
    """gene -> its reviewed (Swiss-Prot) UniProt accession, from (gene, accession) pairs. Kept only when the mapping
    is one-to-one: a gene with two reviewed accessions, or an accession shared by two genes, gets none. The app
    uses the accession to look up protein structures, so an ambiguous mapping would show the wrong protein."""
    by_gene, by_acc = defaultdict(set), defaultdict(set)
    for g, acc in pairs:
        by_gene[g].add(acc)
        by_acc[acc].add(g)
    return {g: next(iter(a)) for g, a in by_gene.items() if len(a) == 1 and len(by_acc[next(iter(a))]) == 1}


def _uniprot() -> dict[str, str]:
    """Open Targets target table (already a local source; UniProt identifiers are CC BY 4.0). {} if it is absent."""
    files = sorted((DATA / "raw" / "open_targets" / "target").glob("*.parquet"))
    if not files:
        return {}
    t = pl.read_parquet(files, columns=["id", "proteinIds"]).explode("proteinIds").drop_nulls("proteinIds")
    t = t.select(pl.col("id").alias("gene"), pl.col("proteinIds").struct.field("id").alias("acc"),
                 pl.col("proteinIds").struct.field("source").alias("source")).filter(pl.col("source") == "uniprot_swissprot")
    return canonical_uniprot(t.select("gene", "acc").iter_rows())


def genes(ctx: Ctx, Z: dict[str, np.ndarray], diamond: dict[str, list], l2g: dict[str, list]) -> tuple[dict, list[str]]:
    t0 = time.time()
    E = ctx.E
    dsel = E.filter(pl.col("predicate").is_in(FP_LAYERS["genes"] + ["HAS_DIAGNOSTIC_SIGNAL"]))
    dis = grouped(dsel, "object", "subject", GENE_ROWS, ["_pr", "_ev", "score"], ctx)
    dtot = totals(dsel, "object")
    drugs = grouped(ctx.pred("DRUG_TARGETS"), "object", "subject", 200, ["_ev"], ctx)
    for g, rows in drugs.items():
        for r in rows:
            r[6] = _moa(ctx, r[0], g)
    ppi = ctx.pred("INTERACTS_WITH")
    pb = pl.concat([ppi, ppi.with_columns(subject=pl.col("object"), object=pl.col("subject"))])
    inter = grouped(pb, "subject", "object", 40, ["score"], ctx)
    inter_n = dict(pb.group_by("subject").len().iter_rows())
    paths = grouped(ctx.pred("PARTICIPATES_IN"), "subject", "object", None, ["_ev"], ctx)
    member = defaultdict(list)  # gene -> analysis diseases whose module includes it
    mods = {r["disease"]: r for r in pl.read_parquet(c.NETSCI / "disease_modules.parquet").iter_rows(named=True)}
    for d in ctx.analysis:
        for g in ctx.G[d]:
            m = mods.get(d)
            member[ctx.I.names[g]].append([d, ctx.name.get(d, d), _r(m["z"], 2) if m else None,
                                           _r(m["fdr"], 4) if m else None])
    dia_for = defaultdict(list)
    for d, rows in diamond.items():
        for g, rank, p in rows:
            dia_for[ctx.I.names[g]].append([d, ctx.name.get(d, d), rank, p])
    lp = pl.read_parquet(ROOT / "predictions" / "gene_disease_link_predictions.parquet")
    lpred = defaultdict(list)
    for r in lp.sort("score", descending=True).iter_rows(named=True):
        lpred[r["gene"]].append([r["disease"], r["disease_name"], _r(r["score"], 3), r["rank"]])
    ids = sorted({g for g in ctx.ntype if ctx.ntype[g] == "gene"} &
                 (set(dis) | set(drugs) | set(inter) | set(paths)))
    size = 0
    uniprot = _uniprot()
    for g in ids:
        a = json.loads(ctx.attrs.get(g) or "{}")
        rec = {"id": g, "symbol": ctx.name.get(g, g), "name": a.get("full_name"), "biotype": a.get("biotype"),
               "hgnc": a.get("hgnc_id"), "uniprot": uniprot.get(g), "tau": _r(a.get("tau"), 2),
               "maxTissue": (a.get("max_tissue") or "").removeprefix("GTEX:").replace("_", " ") or None,
               "diseases": dis.get(g, []), "diseaseTotals": dtot.get(g, {}), "drugs": drugs.get(g, []),
               "interactors": inter.get(g, []), "nInteractors": inter_n.get(g, 0), "inInteractome": g in ctx.I.index,
               "pathways": paths.get(g, []), "modules": sorted(member.get(g, []), key=lambda x: -(x[2] or 0)),
               "diamond": dia_for.get(g, []), "linkPred": lpred.get(g, [])[:50], "gwas": l2g.get(g, [])[:60]}
        if g in Z:
            rec["expr"] = np.round(Z[g], 2).tolist()
        size += _w(OUT / "e" / "gene" / f"{fname(g)}.json.gz", rec)
    print(f"  wrote {len(ids):,} gene files in {time.time() - t0:.0f}s", flush=True)
    return {"gene": size, "n_gene": len(ids)}, ids


_MOA: dict[tuple[str, str], str] = {}


def _moa(ctx: Ctx, drug: str, gene: str) -> str | None:
    if not _MOA:
        for d, g, q in ctx.pred("DRUG_TARGETS").select("subject", "object", "qualifiers").iter_rows():
            try:
                v = next(iter(json.loads(q).values()))
                _MOA[(d, g)] = "; ".join((v.get("mechanism") or v.get("action_type") or [])[:2])
            except (ValueError, StopIteration, AttributeError, TypeError):
                pass
    return _MOA.get((drug, gene))


# ------------------------------------------------------------------ drugs, phenotypes, pathways
def drugs(ctx: Ctx, dist: dict) -> dict:
    t0 = time.time()
    E = ctx.E
    tg = grouped(ctx.pred("DRUG_TARGETS"), "subject", "object", None, ["_ev"], ctx)
    for d, rows in tg.items():
        for r in rows:
            r[6] = _moa(ctx, d, r[0])
            r.append(r[0] in ctx.I.index)
    ind = {
        "approved": grouped(E.filter(pl.col("predicate") == "TREATED_BY"), "object", "subject", 200, ["_ev"], ctx),
        "trials": grouped(E.filter(pl.col("predicate") == "INVESTIGATED_FOR"), "subject", "object", 200, ["_ev"], ctx),
        "contraindicated": grouped(E.filter(pl.col("predicate") == "CONTRAINDICATED_FOR"), "subject", "object", 200,
                                   ["score"], ctx),
        "offLabel": grouped(E.filter(pl.col("predicate") == "OFF_LABEL"), "subject", "object", 200, ["_ev"], ctx),
    }
    prox = pl.read_parquet(c.NETSCI / "drug_proximity.parquet")
    dist["proxZ"] = _hist(prox["z"].to_numpy())
    dist["proxDc"] = _hist(prox["d_c"].to_numpy(), lo=0)
    near = defaultdict(list)
    for r in prox.sort("z").group_by("drug", maintain_order=True).head(40).iter_rows(named=True):
        near[r["drug"]].append([r["disease"], ctx.name.get(r["disease"], r["disease"]), _r(r["z"], 2), _r(r["d_c"], 3),
                                r["approved"], r["in_trials"]])
    n_scored = dict(prox.group_by("drug").len().iter_rows())
    hyp = pl.read_parquet(ROOT / "predictions" / "drug_repurposing_hypotheses.parquet")
    hyp_by = defaultdict(list)
    for r in hyp.sort("z").iter_rows(named=True):
        hyp_by[r["drug"]].append([r["disease"], r["disease_name"], _r(r["z"], 2), r["in_trials"]])
    ids = [i for i, t in ctx.ntype.items() if t == "drug"]
    size = 0
    for d in ids:
        a = json.loads(ctx.attrs.get(d) or "{}")
        rec = {"id": d, "name": ctx.name.get(d, d), "type": a.get("drugType"), "stage": a.get("maximumClinicalStage"),
               "targets": tg.get(d, []), "indications": {k: v.get(d, []) for k, v in ind.items()},
               "proximity": near.get(d, []), "nScored": n_scored.get(d, 0), "hyps": hyp_by.get(d, [])}
        size += _w(OUT / "e" / "drug" / f"{fname(d)}.json.gz", rec)
    print(f"  wrote {len(ids):,} drug files in {time.time() - t0:.0f}s", flush=True)
    return {"drug": size, "n_drug": len(ids)}


def phenotypes(ctx: Ctx, systems: dict[str, list[int]]) -> dict:
    t0 = time.time()
    E = ctx.E
    sel = E.filter(pl.col("predicate").is_in(["HAS_PHENOTYPE", "NOT_HAS_PHENOTYPE"]))
    dis = grouped(sel, "object", "subject", 200, ["_ev", "score"], ctx)
    tot = dict(sel.group_by("object").len().iter_rows())
    isa = ctx.pred("PHENOTYPE_IS_A").select("subject", "object")
    par, kids = defaultdict(list), defaultdict(list)
    for s, o in isa.iter_rows():
        par[s].append(o)
        kids[o].append(s)
    ids = [i for i, t in ctx.ntype.items() if t == "phenotype"]
    size = 0
    for p in ids:
        a = json.loads(ctx.attrs.get(p) or "{}")
        rec = {"id": p, "name": ctx.name.get(p, p), "def": a.get("definition"), "systems": systems.get(p, []),
               "parents": [[x, ctx.name.get(x, x)] for x in par.get(p, [])],
               "children": [[x, ctx.name.get(x, x)] for x in kids.get(p, [])][:80], "nChildren": len(kids.get(p, [])),
               "diseases": dis.get(p, []), "nDiseases": tot.get(p, 0),
               "loinc": []}        # LOINC codes are licence-restricted (dig/store.py): never exported; the key stays for the app
        size += _w(OUT / "e" / "phenotype" / f"{fname(p)}.json.gz", rec)
    print(f"  wrote {len(ids):,} phenotype files in {time.time() - t0:.0f}s", flush=True)
    return {"phenotype": size, "n_phenotype": len(ids)}


def pathways(ctx: Ctx) -> dict:
    t0 = time.time()
    sub = ctx.pred("SUBPATHWAY_OF").select("subject", "object")
    par, kids = defaultdict(list), defaultdict(list)
    for s, o in sub.iter_rows():
        par[s].append(o)
        kids[o].append(s)
    direct = defaultdict(set)
    for g, p in ctx.pred("PARTICIPATES_IN").select("subject", "object").iter_rows():
        direct[p].add(g)
    memo: dict[str, set] = {}

    def allg(p, depth=0):
        if p not in memo:
            s = set(direct.get(p, ()))
            if depth < 40:
                for k in kids.get(p, ()):
                    s |= allg(k, depth + 1)
            memo[p] = s
        return memo[p]
    dg = defaultdict(set)  # direct curated + GWAS (L2G >= 0.5) genes per disease
    for d, g, p, s in ctx.pred("CAUSED_BY_GENE", "GWAS_LOCUS").select("subject", "object", "predicate",
                                                                      "score").iter_rows():
        if p == "CAUSED_BY_GENE" or (s is not None and s >= c.L2G_MIN):
            dg[d].add(g)
    gene_d = defaultdict(set)
    for d, gs in dg.items():
        for g in gs:
            gene_d[g].add(d)
    ids = [i for i, t in ctx.ntype.items() if t == "pathway"]
    size = 0
    for p in ids:
        gs = allg(p)
        cnt: dict[str, int] = defaultdict(int)
        for g in gs:
            for d in gene_d.get(g, ()):
                cnt[d] += 1
        top = sorted(cnt.items(), key=lambda x: (-x[1], -len(dg[x[0]])))[:40]
        rec = {"id": p, "name": ctx.name.get(p, p),
               "parents": [[x, ctx.name.get(x, x)] for x in par.get(p, [])],
               "children": [[x, ctx.name.get(x, x)] for x in kids.get(p, [])],
               "genes": sorted([[g, ctx.name.get(g, g)] for g in gs], key=lambda x: x[1])[:600], "nGenes": len(gs),
               "diseases": [[d, ctx.name.get(d, d), n, len(dg[d])] for d, n in top]}
        size += _w(OUT / "e" / "pathway" / f"{fname(p)}.json.gz", rec)
    print(f"  wrote {len(ids):,} pathway files in {time.time() - t0:.0f}s", flush=True)
    return {"pathway": size, "n_pathway": len(ids)}


# ------------------------------------------------------------------ search, hypotheses, home
def search(ctx: Ctx, gene_ids: list[str]) -> dict:
    nd = ctx.nd
    cats = sorted(nd["top_category"].unique().to_list())
    ci = {k: i for i, k in enumerate(cats)}
    idx = {
        "d": {"ids": nd["id"].to_list(), "names": nd["name"].to_list(),
              "syn": [list(s[:5]) for s in nd["synonyms"]], "cat": [ci[x] for x in nd["top_category"]],
              "rare": [int(x) for x in nd["rare"]], "core": [int(t == "core") for t in nd["tier"]]},
        "categories": cats,
        "g": {"ids": gene_ids, "sym": [ctx.name.get(g, g) for g in gene_ids],
              "name": [json.loads(ctx.attrs.get(g) or "{}").get("full_name") or "" for g in gene_ids]},
    }
    for key, t in (("c", "drug"), ("p", "phenotype"), ("w", "pathway")):
        ids = sorted(i for i, tt in ctx.ntype.items() if tt == t)
        idx[key] = {"ids": ids, "names": [ctx.name.get(i, i) for i in ids]}
    xr = {}
    for i, xs in enumerate(nd["xrefs"]):
        for x in xs:
            xr.setdefault(x.upper(), i)
    return {"search": _w(OUT / "search.json.gz", idx), "xrefs": _w(OUT / "xrefs.json.gz", xr)}


def hypotheses(ctx: Ctx, diamond: dict[str, list], dist: dict) -> int:
    h = pl.read_parquet(ROOT / "predictions" / "drug_repurposing_hypotheses.parquet").sort("z")
    lp = pl.read_parquet(ROOT / "predictions" / "gene_disease_link_predictions.parquet").sort("score", descending=True)
    dist["linkScore"] = _hist(lp["score"].to_numpy())
    dia = [[d, ctx.name.get(d, d), ctx.I.names[g], ctx.name.get(ctx.I.names[g], ""), rank, p]
           for d, rows in diamond.items() for g, rank, p in rows]
    s = json.loads((c.NETSCI / "drug_proximity.json").read_text())
    sg, signed = _signed_hypotheses()
    lt = lineage_trials(ctx)
    dj = json.loads((c.NETSCI / "diamond.json").read_text())
    ej = json.loads((c.NETSCI / "embeddings.json").read_text())
    return _w(OUT / "hypotheses.json.gz", {
        "repurposing": {"cols": ["drug", "drugName", "disease", "diseaseName", "z", "dc", "nTargets", "inTrials",
                                 "approvedInLineage", "direction", "signedConsistency", "nNetworks",
                                 "trialsInLineage"],
                        "rows": [[r["drug"], r["drug_name"], r["disease"], r["disease_name"], _r(r["z"], 2),
                                  _r(r["d_c"], 3), r["n_targets"], r["in_trials"], r["approved_in_lineage"],
                                  *sg.get((r["drug"], r["disease"]), ("direction_unknown", None, None)),
                                  related_trial(lt, r["drug"], r["disease"], r["in_trials"])]
                                 for r in h.iter_rows(named=True)],
                        "signed": signed, "signedValidated": _signed_validated(),
                        "auroc": s["auroc_neg_z"], "pairs": s["pairs"], "threshold": -2.0},
        "linkPred": {"cols": ["disease", "diseaseName", "gene", "symbol", "score", "rank"],
                     "rows": [[r["disease"], r["disease_name"], r["gene"], r["gene_name"], _r(r["score"], 3), r["rank"]]
                              for r in lp.iter_rows(named=True)],
                     "eval": ej.get("results")},
        "diamond": {"cols": ["disease", "diseaseName", "gene", "symbol", "rank", "p"], "rows": dia,
                    "eval": {k: v for k, v in dj.items() if not isinstance(v, (list, dict)) or k == "per_disease"}},
    })


def _signed_validated() -> bool | None:
    """True when the direction labels predicted at least one held-out outcome (reports/v3/signed.json)."""
    p = REPORTS / "v3" / "signed.json"
    if not p.exists():
        return None
    val = json.loads(p.read_text())["validation"]
    return any(v["ci"][0] > 1 for k, v in val.items() if k != "approved_indication")


def _signed_hypotheses() -> tuple[dict, dict]:
    """v3 Phase 2: (drug, disease) -> (direction label, consistency, n networks supporting), and the signed SIGNOR
    evidence chain per labelled pair keyed "drug|disease": [{gene, symbol, risk, path: [[id, symbol, sign], ...]}]."""
    p = ROOT / "predictions" / "drug_repurposing_hypotheses_v3_signed.parquet"
    if not p.exists():
        return {}, {}
    s = pl.read_parquet(p, columns=["drug", "disease", "direction_label", "signed_consistency", "n_networks_supporting",
                                    "signed_evidence"])
    sg, chains = {}, {}
    for drug, dis, lab, sc, nn, ev in s.iter_rows():
        sg[(drug, dis)] = (lab or "direction_unknown", _r(sc, 2), nn)
        if lab in ("likely_therapeutic", "likely_harmful") and ev:
            chains[f"{drug}|{dis}"] = [{"gene": x["gene"], "symbol": x["symbol"], "risk": x["risk_direction"],
                                        "path": [[y["gene"], y["symbol"], y["sign"]] for y in x["path"]]}
                                       for x in json.loads(ev)]
    return sg, chains


def home(ctx: Ctx, stories: list[dict]) -> int:
    gs = json.loads((REPORTS / "graph_stats.json").read_text())
    from .config import sources
    src = sources()
    return _w(OUT / "home.json", {
        "built": time.strftime("%Y-%m-%d"), "nodes": gs["nodes"], "edges": gs["edges"],
        "nodesByType": gs["nodes_by_type"], "edgesByEvidence": gs["edges_by_evidence_type"],
        "sources": sorted({v["name"] for v in src.values() if isinstance(v, dict) and v.get("status") in ("ok", "optional")}),
        "stories": stories})


def alzheimer_story(ctx: Ctx) -> dict:
    """Story-card facts for Alzheimer disease, every number read from the graph and reports."""
    d = "MONDO:0004975"
    m = pl.read_parquet(c.NETSCI / "disease_modules.parquet").filter(pl.col("disease") == d).to_dicts()[0]
    zs = pl.read_parquet(c.NETSCI / "disease_modules.parquet")["z"].to_numpy()
    e = ctx.E.filter(pl.col("subject") == d)
    sym = {v: k for k, v in ctx.name.items() if k.startswith("ENSG")}
    genes = []
    for s in ("APOE", "TREM2"):
        r = e.filter(pl.col("object") == sym[s]).sort(["_pr", "_ev"], descending=True).head(2)
        genes.append({"id": sym[s], "symbol": s, "edges": [[x["predicate"], x["evidence_type"], _r(x["score"], 2)]
                                                          for x in r.iter_rows(named=True)]})
    return {"key": "alzheimer", "disease": d, "title": "Alzheimer disease",
            "facts": {"nGenes": m["n_genes"], "lcc": m["lcc"], "lccRandom": round(m["lcc_random_mean"], 1),
                      "z": round(m["z"], 2), "fdr": round(m["fdr"], 4), "zPct": round(float((zs >= m["z"]).mean()), 3),
                      "genes": genes}}


def obesity_story() -> dict | None:
    p = c.NETSCI / "locus_to_gene.json"
    if not p.exists():
        return None
    j = json.loads(p.read_text())
    return {"key": "l2g", **j.get("story", {}), "facts": {k: j[k] for k in ("loci", "loci_l2g_ne_nearest",
                                                                           "fraction_l2g_ne_nearest") if k in j}}


def l2g_by_gene() -> dict[str, list]:
    p = c.NETSCI / "locus_to_gene_loci.parquet"
    if not p.exists():
        return {}
    df = pl.read_parquet(p)
    out = defaultdict(list)
    for r in df.sort("neg_log10_p", descending=True).iter_rows(named=True):
        row = [r["disease"], r["disease_name"], r["variant"], _r(r["neg_log10_p"], 1), r["l2g_gene"], r["l2g_symbol"],
               _r(r["l2g_score"], 2), r["nearest_gene"], r["nearest_symbol"], r["nearest_tss_kb"]]
        for g in {r["l2g_gene"], r["nearest_gene"]}:
            if g:
                out[g].append(row)
    return out


def run(dist: dict | None = None) -> dict:
    t0 = time.time()
    dist = {} if dist is None else dist
    ctx = Ctx()
    names, systems = hpo_systems(ctx)
    tissues, Z = gtex_z()
    I = ctx.I
    dmod = pl.read_parquet(c.NETSCI / "diamond_modules.parquet")
    diamond = {d: [(I.index[g], int(r), _r(p, 6)) for g, r, p in
                   sub.filter(~pl.col("is_seed")).sort("rank").select("gene", "rank", "p").iter_rows()]
               for (d,), sub in dmod.group_by("disease")}
    _w(OUT / "vocab.json", {"tissues": tissues, "hpoSystems": names, "evidence": EVIDENCE,
                            "fpLayers": list(FP_LAYERS), "showcase": [d for d, _ in SHOWCASE],
                            "moduleRange": [c.MIN_GENES, c.MAX_GENES], "l2gMin": c.L2G_MIN})
    sizes = {"interactome_scores": interactome_scores(ctx), "local_only_filter": ctx.local_only_filter}
    sizes.update(diseases(ctx, systems, tissues, Z, diamond, dist))
    gsz, gene_ids = genes(ctx, Z, diamond, l2g_by_gene())
    sizes.update(gsz)
    sizes.update(drugs(ctx, dist))
    sizes.update(phenotypes(ctx, systems))
    sizes.update(pathways(ctx))
    sizes.update(search(ctx, gene_ids))
    gw = ctx.pred("GWAS_LOCUS")["score"].drop_nulls().to_numpy()
    dist["l2g"] = _hist(gw, lo=0, hi=1)
    dist["string"] = _hist(ctx.pred("INTERACTS_WITH")["score"].to_numpy(), lo=0.7, hi=1)
    sizes["hypotheses"] = hypotheses(ctx, diamond, dist)
    stories = [s for s in (obesity_story(), alzheimer_story(ctx)) if s]
    sizes["home"] = home(ctx, stories)
    sizes["dist"] = _w(OUT / "dist.json", dist)
    sizes["seconds_entities"] = round(time.time() - t0, 1)
    return sizes
