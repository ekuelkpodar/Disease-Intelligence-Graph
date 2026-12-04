"""Final Phase 2 step: merge multi-source layers, build shared node tables, write the ingest
summary and the coverage heatmap.

* HAS_DIAGNOSTIC_SIGNAL = HPO lab-measurable phenotypes + OT cancer biomarkers + HMDB abnormal
  concentrations (when HMDB is present).
* ION_ASSOCIATED        = HPO ion-level phenotypes (-> ChEBI ions) + HMDB inorganic compounds.
* nodes_gene            = every ENSG referenced by any edge; names from OT target, then HGNC, then GTEx.
* nodes_metabolite      = ChEBI ions + the open metabolite layer's ChEBI nodes (only after `make r4-graph`) + HMDB
  metabolites (ChEBI ids where HMDB gives a current one). One node per id; the first table that has it names it.
* reports/ingest_summary.json and reports/figures/coverage_heatmap.png (+ .csv table view).
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import polars as pl
from matplotlib.colors import LinearSegmentedColormap

from ..config import FIGURES, PROCESSED, RAW, REPORTS, sources
from ..download import get
from ..schema import EDGE_SCHEMA, LAYER_OF, node_type
from .common import write_edges, write_nodes

# Coverage-heatmap columns: (label, predicate, optional evidence filter)
COVERAGE_LAYERS = [
    ("Causal genes\n(curated)", "CAUSED_BY_GENE", None),
    ("Gene assoc.\n(statistical)", "ASSOCIATED_WITH_GENE", "statistical"),
    ("GWAS loci", "GWAS_LOCUS", None),
    ("Phenotypes\n(HPO)", "HAS_PHENOTYPE", None),
    ("Diagnostic\nsignals", "HAS_DIAGNOSTIC_SIGNAL", None),
    ("Approved\ndrugs", "TREATED_BY", None),
    ("Trial\ndrugs", "INVESTIGATED_FOR", None),
    ("Contra-\nindications", "CONTRAINDICATED_FOR", None),
    ("Pathogen", "HAS_INFECTIOUS_AGENT", None),
    ("Anatomy", "LOCATED_IN", None),
    ("Metabolites", "METABOLITE_ASSOCIATED", None),
    ("Lipids", "LIPID_ASSOCIATED", None),
    ("Ions", "ION_ASSOCIATED", None),
    ("CpG sites\n(EWAS)", "CPG_ASSOCIATED", None),
]
DISEASE_END = {"INVESTIGATED_FOR": "object", "CONTRAINDICATED_FOR": "object", "OFF_LABEL": "object"}

# validated default sequential ramp (dataviz skill, references/palette.md), steps 100 -> 700
SEQ = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0", "#2370cd",
       "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]
TEXT_PRIMARY, TEXT_SECONDARY, SURFACE, EMPTY = "#191919", "#666666", "#ffffff", "#efefef"


def _concat(paths: list[Path]) -> pl.DataFrame:
    frames = [pl.read_parquet(p) for p in paths if p.exists()]
    return pl.concat([f.select(list(EDGE_SCHEMA)) for f in frames]) if frames else pl.DataFrame(schema=EDGE_SCHEMA)


def merge_layers() -> dict:
    diag = write_edges(_concat([PROCESSED / f"_diag_{s}.parquet" for s in ("hpo", "ot", "hmdb")]),
                       "has_diagnostic_signal")
    ions = write_edges(_concat([PROCESSED / f"_ion_{s}.parquet" for s in ("hpo", "hmdb")]), "ion_associated")
    for rel in ("metabolite_associated", "lipid_associated"):  # empty layer files when HMDB is absent
        if not (PROCESSED / f"edges_{rel}.parquet").exists():
            write_edges(pl.DataFrame(schema=EDGE_SCHEMA), rel)
    mets = [pl.read_parquet(p) for p in (PROCESSED / "_nodes_ion_hpo.parquet", PROCESSED / "_nodes_metabolite_r4.parquet",
                                          PROCESSED / "_nodes_metabolite_hmdb.parquet") if p.exists()]
    cols = ["id", "name", "category", "source", "source_version"]
    met_nodes = write_nodes(pl.concat([m.select(cols) for m in mets]).unique("id", keep="first", maintain_order=True), "metabolite")
    return {"nodes_metabolite": {"nodes": met_nodes.height, "by_source": dict(met_nodes.group_by("source").len().sort("source").iter_rows())},
            "HAS_DIAGNOSTIC_SIGNAL": {"edges": diag.height, "diseases": diag["subject"].n_unique(),
                                      "by_source": dict(diag.group_by("source").len().sort("source").iter_rows())},
            "ION_ASSOCIATED": {"edges": ions.height, "diseases": ions["subject"].n_unique(),
                               "by_source": dict(ions.group_by("source").len().sort("source").iter_rows())}}


def gene_nodes() -> dict:
    used: set[str] = set()
    for p in glob.glob(str(PROCESSED / "edges_*.parquet")):
        e = pl.read_parquet(p, columns=["subject", "object"])
        for c in ("subject", "object"):
            used |= {x for x in e[c].unique().to_list() if x and x.startswith("ENSG")}
    ot = pl.read_parquet(str(RAW / "open_targets/target/*.parquet"),
                         columns=["id", "approvedSymbol", "approvedName", "biotype"])
    h = pl.read_csv(get("monarch_kg", "hgnc_gene_nodes.tsv"), separator="\t", quote_char=None, infer_schema_length=0)
    h = (h.with_columns(pl.col("xref").fill_null("").str.extract(r"ENSEMBL:(ENSG\d+)", 1).alias("ensg"))
         .drop_nulls("ensg").unique("ensg").select(pl.col("ensg").alias("id"), pl.col("id").alias("hgnc_id"),
                                                    pl.col("symbol").alias("hgnc_symbol"), "full_name"))
    gt = (pl.read_csv(get("gtex", "GTEx_Analysis_v10_RNASeQCv2.4.2_gene_median_tpm.gct.gz"), separator="\t",
                      skip_rows=2, columns=["Name", "Description"])
          .with_columns(pl.col("Name").str.replace(r"\.\d+(_PAR_Y)?$", "").alias("id")).unique("id")
          .select("id", pl.col("Description").alias("gtex_symbol")))
    tau = pl.read_parquet(PROCESSED / "gtex_tau.parquet").rename({"gene": "id"})
    n = (pl.DataFrame({"id": sorted(used)}).join(ot.rename({"id": "id"}), on="id", how="left")
         .join(h, on="id", how="left").join(gt, on="id", how="left").join(tau, on="id", how="left"))
    n = n.with_columns(pl.coalesce("approvedSymbol", "hgnc_symbol", "gtex_symbol", "id").alias("name"),
                       pl.coalesce("approvedName", "full_name").alias("full_name"),
                       pl.lit("biolink:Gene").alias("category"),
                       pl.when(pl.col("approvedSymbol").is_not_null()).then(pl.lit("Open Targets target"))
                       .when(pl.col("hgnc_symbol").is_not_null()).then(pl.lit("HGNC (Monarch)"))
                       .otherwise(pl.lit("GTEx")).alias("source"))
    n = n.with_columns(pl.col("source").replace_strict({
        "Open Targets target": sources()["open_targets"]["version"], "HGNC (Monarch)": sources()["monarch_kg"]["version"],
        "GTEx": sources()["gtex"]["version"]}).alias("source_version"))
    n = n.select("id", "name", "full_name", "biotype", "hgnc_id", "tau", "max_tissue", "category", "source",
                 "source_version")
    write_nodes(n, "gene")
    return {"genes": n.height, "by_name_source": dict(n.group_by("source").len().iter_rows()),
            "protein_coding": int((n["biotype"] == "protein_coding").sum())}


def _all_edges() -> pl.DataFrame:
    files = [p for p in glob.glob(str(PROCESSED / "edges_*.parquet"))]
    return pl.concat([pl.read_parquet(p, columns=["subject", "predicate", "object", "source", "evidence_type"])
                      for p in files])


def coverage(edges: pl.DataFrame) -> tuple[pl.DataFrame, dict]:
    nodes = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "top_category", "rare", "tier"])
    cols = {}
    for label, pred, ev in COVERAGE_LAYERS:
        e = edges.filter(pl.col("predicate") == pred)
        if ev:
            e = e.filter(pl.col("evidence_type") == ev)
        cols[label] = set(e[DISEASE_END.get(pred, "subject")].unique().to_list())
    rows = []
    groups = [(c, nodes.filter(pl.col("top_category") == c)) for c in
              nodes.group_by("top_category").len().sort("len", descending=True)["top_category"]]
    groups += [("All rare diseases", nodes.filter(pl.col("rare"))),
               ("All non-rare diseases", nodes.filter(~pl.col("rare")))]
    for g, sub in groups:
        ids = set(sub["id"])
        r = {"group": g, "n_diseases": len(ids)}
        for label, *_ in COVERAGE_LAYERS:
            r[label.replace("\n", " ")] = round(100 * len(ids & cols[label]) / len(ids), 2) if ids else 0.0
        rows.append(r)
    return pl.DataFrame(rows), {k.replace("\n", " "): len(v) for k, v in cols.items()}


def heatmap(cov: pl.DataFrame) -> Path:
    labels = [lab for lab, *_ in COVERAGE_LAYERS]
    keys = [lab.replace("\n", " ") for lab in labels]
    M = cov.select(keys).to_numpy()
    groups = [f"{g.replace('_', ' ')}  (n={n:,})" for g, n in zip(cov["group"], cov["n_diseases"])]
    cmap = LinearSegmentedColormap.from_list("seq_blue", SEQ)
    fig, ax = plt.subplots(figsize=(13.5, 0.36 * len(groups) + 2.4), dpi=200)
    fig.patch.set_facecolor(SURFACE)
    vmax = 100.0
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            v = M[i, j]
            # 2px surface gap between cells: draw slightly inset rectangles
            fill = EMPTY if v == 0 else cmap(min(v, vmax) / vmax)  # no data = neutral, not "a little blue"
            ax.add_patch(plt.Rectangle((j + 0.04, i + 0.06), 0.92, 0.88, facecolor=fill,
                                       edgecolor="none"))
            txt = "–" if v == 0 else (f"{v:.0f}" if v >= 1 else "<1")
            dark_cell = (min(v, vmax) / vmax) > 0.55
            ax.text(j + 0.5, i + 0.5, txt, ha="center", va="center", fontsize=7.5,
                    color=SURFACE if dark_cell else TEXT_PRIMARY)
    n_cat = len(groups) - 2
    ax.axhline(n_cat + 0.03, color=TEXT_SECONDARY, lw=0.8)
    ax.set_xlim(0, M.shape[1])
    ax.set_ylim(M.shape[0], 0)
    ax.set_xticks(np.arange(M.shape[1]) + 0.5, labels, fontsize=8, color=TEXT_PRIMARY)
    ax.xaxis.tick_top()
    ax.set_yticks(np.arange(M.shape[0]) + 0.5, groups, fontsize=8, color=TEXT_PRIMARY)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title("Share of MONDO diseases (%) with at least one edge in each evidence layer",
                 loc="left", fontsize=11, color=TEXT_PRIMARY, pad=48)
    fig.text(0.01, 0.01, "Rows: top-level MONDO category (priority rule in dig/backbone.py), full tier. "
             "Source: reports/coverage_heatmap.csv", fontsize=7, color=TEXT_SECONDARY)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(0, vmax))
    cb = fig.colorbar(sm, ax=ax, fraction=0.015, pad=0.01)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=7, colors=TEXT_SECONDARY, length=0)
    cb.set_label("% of diseases in row", fontsize=7, color=TEXT_SECONDARY)
    fig.tight_layout()
    out = FIGURES / "coverage_heatmap.png"
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    return out


def summary(edges: pl.DataFrame) -> dict:
    per_pred = (edges.group_by("predicate").agg(
        pl.len().alias("edges"), pl.col("source").n_unique().alias("sources"),
        pl.struct("subject", "object").n_unique().alias("distinct_pairs")).sort("predicate"))
    per_src = edges.group_by("predicate", "source", "evidence_type").len().sort("predicate", "source")
    diseases_per_layer = {}
    for pred, layer in LAYER_OF.items():
        e = edges.filter(pl.col("predicate") == pred)
        if e.height:
            diseases_per_layer.setdefault(layer, set()).update(e[DISEASE_END.get(pred, "subject")].unique().to_list())
    node_counts = {Path(p).stem.removeprefix("nodes_"): pl.read_parquet(p, columns=["id"]).height
                   for p in sorted(glob.glob(str(PROCESSED / "nodes_*.parquet")))}
    module_reports = {Path(p).stem: json.loads(Path(p).read_text())
                      for p in sorted(glob.glob(str(REPORTS / "ingest" / "*.json")))}
    return {
        "edges_total": edges.height,
        "nodes": node_counts,
        "edges_by_predicate": {r["predicate"]: {"edges": r["edges"], "distinct_pairs": r["distinct_pairs"],
                                                "sources": r["sources"]} for r in per_pred.iter_rows(named=True)},
        "edges_by_predicate_source_evidence": [
            {"predicate": a, "source": b, "evidence_type": c, "edges": d} for a, b, c, d in per_src.iter_rows()],
        "diseases_covered_per_layer": {k: len(v) for k, v in sorted(diseases_per_layer.items())},
        "modules": module_reports,
    }


def run() -> dict:
    out = {"merge": merge_layers(), "gene_nodes": gene_nodes()}
    edges = _all_edges()
    bad_types = edges.filter(pl.col("subject").map_elements(node_type, return_dtype=pl.Utf8).is_null()).height
    cov, layer_totals = coverage(edges)
    cov.write_csv(REPORTS / "coverage_heatmap.csv")
    fig = heatmap(cov)
    s = summary(edges)
    s.update(out)
    s["coverage_heatmap"] = {"figure": str(fig.relative_to(REPORTS.parent)), "table": "reports/coverage_heatmap.csv",
                             "diseases_with_any_edge_by_layer": layer_totals}
    s["edges_with_untyped_subject"] = bad_types
    (REPORTS / "ingest_summary.json").write_text(json.dumps(s, indent=2, default=str))
    return s


if __name__ == "__main__":
    r = run()
    print(json.dumps({k: r[k] for k in ("edges_total", "nodes", "diseases_covered_per_layer", "merge", "gene_nodes")},
                     indent=2))
