"""Gene-centric omics layers: interactome (STRING), pathways (Reactome), transcriptome (GTEx),
proteome (Human Protein Atlas). All are keyed on unversioned Ensembl gene ids (ENSG...).

STRING 12.5  -> INTERACTS_WITH  human *physical* subnetwork, combined score >= 700, ENSP -> ENSG.
                One undirected edge per gene pair (subject < object); score = combined_score / 1000.
                evidence_type 'statistical': the combined score integrates experiments, curated
                databases and text mining into one probability-like value.
Reactome     -> PARTICIPATES_IN (gene -> lowest-level human pathway) and SUBPATHWAY_OF.
GTEx v10     -> gtex_tpm.parquet (full gene x tissue median TPM, for the tissue lens and s_AB
                co-expression) and GENE_EXPRESSED_IN for *tissue-enhanced* genes: TPM >= 1 and
                >= 4x the mean of the other tissues (the HPA 'tissue enhanced' rule). tau
                (Yanai et al., Bioinformatics 2005) is computed per gene on log2(TPM + 1).
HPA 26.0     -> PROTEIN_IN from immunohistochemistry (level High/Medium, reliability not
                'Uncertain'; aggregated over cell types) and from blood mass-spec concentrations.
"""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import polars as pl

from ..config import PROCESSED, source
from ..download import get
from .common import save_report, write_edges, write_nodes

STRING_MIN = 700
ENHANCED_FOLD = 4.0
ENHANCED_MIN_TPM = 1.0


def _zip_tsv(path) -> pl.DataFrame:
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.endswith(".tsv"))
        return pl.read_csv(io.BytesIO(z.read(name)), separator="\t", infer_schema_length=0)


def string_layer() -> dict:
    v = source("string")["version"]
    alias = pl.read_csv(get("string", "9606.protein.aliases.v12.5.txt.gz"), separator="\t",
                        new_columns=["protein", "alias", "src"], quote_char=None)
    ensg = (alias.filter((pl.col("src") == "Ensembl_gene") & pl.col("alias").str.starts_with("ENSG"))
            .group_by("protein").agg(pl.col("alias").first()))
    p2g = dict(zip(ensg["protein"], ensg["alias"]))
    links = pl.read_csv(get("string", "9606.protein.physical.links.v12.5.txt.gz"), separator=" ")
    n_all = links.height
    links = links.filter(pl.col("combined_score") >= STRING_MIN)
    n_thr = links.height
    links = links.with_columns(
        pl.col("protein1").replace_strict(p2g, default=None).alias("g1"),
        pl.col("protein2").replace_strict(p2g, default=None).alias("g2"),
    )
    unmapped = links.filter(pl.col("g1").is_null() | pl.col("g2").is_null()).height
    links = links.drop_nulls(["g1", "g2"]).filter(pl.col("g1") != pl.col("g2"))
    links = links.with_columns(pl.min_horizontal("g1", "g2").alias("subject"),
                               pl.max_horizontal("g1", "g2").alias("object"))
    links = links.group_by("subject", "object").agg(pl.col("combined_score").max())
    edges = links.select(
        "subject", pl.lit("INTERACTS_WITH").alias("predicate"), "object",
        pl.lit("STRING").alias("source"), pl.lit(v).alias("source_version"),
        pl.lit("statistical").alias("evidence_type"), (pl.col("combined_score") / 1000).alias("score"),
        pl.lit(json.dumps({"network": "physical", "min_combined_score": STRING_MIN})).alias("qualifiers"),
    )
    edges = write_edges(edges, "interacts_with")
    genes = set(edges["subject"]) | set(edges["object"])
    return {"version": v, "physical_links_rows": n_all, f"rows_score_ge_{STRING_MIN}": n_thr,
            "rows_dropped_unmapped_ensp": unmapped, "edges": edges.height, "genes": len(genes)}


def reactome_layer() -> dict:
    v = source("reactome")["version"]
    m = pl.read_csv(get("reactome", "Ensembl2Reactome.txt"), separator="\t", has_header=False,
                    new_columns=["gene", "pathway", "url", "name", "evidence", "species"], quote_char=None)
    m = m.filter((pl.col("species") == "Homo sapiens") & pl.col("gene").str.starts_with("ENSG"))
    m = m.with_columns(pl.col("gene").str.replace(r"\.\d+$", ""))
    agg = m.group_by("gene", "pathway").agg(pl.col("evidence").unique().sort())
    edges = agg.select(
        pl.col("gene").alias("subject"), pl.lit("PARTICIPATES_IN").alias("predicate"),
        ("REACT:" + pl.col("pathway")).alias("object"), pl.lit("Reactome").alias("source"),
        pl.lit(v).alias("source_version"), pl.lit("curated").alias("evidence_type"),
        pl.col("evidence").map_elements(lambda e: json.dumps({"evidence_codes": list(e)}),
                                        return_dtype=pl.Utf8).alias("qualifiers"),
    )
    edges = write_edges(edges, "participates_in")
    pw = pl.read_csv(get("reactome", "ReactomePathways.txt"), separator="\t", has_header=False,
                     new_columns=["id", "name", "species"], quote_char=None)
    pw = pw.filter(pl.col("species") == "Homo sapiens")
    rel = pl.read_csv(get("reactome", "ReactomePathwaysRelation.txt"), separator="\t", has_header=False,
                      new_columns=["parent", "child"])
    rel = rel.filter(pl.col("parent").str.starts_with("R-HSA") & pl.col("child").str.starts_with("R-HSA"))
    hier = rel.select(("REACT:" + pl.col("child")).alias("subject"), pl.lit("SUBPATHWAY_OF").alias("predicate"),
                      ("REACT:" + pl.col("parent")).alias("object"), pl.lit("Reactome").alias("source"),
                      pl.lit(v).alias("source_version"), pl.lit("curated").alias("evidence_type"))
    hier = write_edges(hier, "subpathway_of")
    children = set(rel["child"])
    write_nodes(pw.select(("REACT:" + pl.col("id")).alias("id"), "name",
                          pl.lit("biolink:Pathway").alias("category"),
                          (~pl.col("id").is_in(list(children))).alias("is_top_level"),
                          pl.lit("Reactome").alias("source"), pl.lit(v).alias("source_version")), "pathway")
    return {"version": v, "edges": edges.height, "genes": edges["subject"].n_unique(),
            "pathways_with_genes": edges["object"].n_unique(), "human_pathways": pw.height,
            "hierarchy_edges": hier.height}


def tau(log_expr: np.ndarray) -> np.ndarray:
    """Tissue-specificity index tau (Yanai 2005) per row; 0 = ubiquitous, 1 = one tissue."""
    mx = log_expr.max(axis=1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        x = np.where(mx > 0, log_expr / mx, 0.0)
    n = log_expr.shape[1]
    t = (1 - x).sum(axis=1) / (n - 1)
    return np.where(mx[:, 0] > 0, t, np.nan)


def gtex_layer() -> dict:
    v = source("gtex")["version"]
    path = get("gtex", "GTEx_Analysis_v10_RNASeQCv2.4.2_gene_median_tpm.gct.gz")
    df = pl.read_csv(path, separator="\t", skip_rows=2)
    df = df.with_columns(pl.col("Name").str.replace(r"\.\d+(_PAR_Y)?$", "").alias("gene"))
    df = df.filter(~pl.col("Name").str.ends_with("_PAR_Y")).unique("gene", keep="first")
    tissues = [c for c in df.columns if c not in ("Name", "Description", "gene")]
    X = df.select(tissues).to_numpy().astype(float)
    t = tau(np.log2(X + 1))
    genes = df["gene"].to_list()

    long = (df.select("gene", *tissues).unpivot(index="gene", variable_name="tissue", value_name="tpm")
            .with_columns(("GTEX:" + pl.col("tissue")).alias("tissue")))
    long.write_parquet(PROCESSED / "gtex_tpm.parquet")
    pl.DataFrame({"gene": genes, "tau": t, "max_tpm": X.max(axis=1),
                  "max_tissue": [f"GTEX:{tissues[i]}" for i in X.argmax(axis=1)]}) \
        .write_parquet(PROCESSED / "gtex_tau.parquet")

    n = len(tissues)
    other_mean = (X.sum(axis=1, keepdims=True) - X) / (n - 1)
    enh = (X >= ENHANCED_MIN_TPM) & (X >= ENHANCED_FOLD * np.maximum(other_mean, 1e-9))
    gi, ti = np.nonzero(enh)
    edges = pl.DataFrame({
        "subject": [genes[i] for i in gi],
        "object": [f"GTEX:{tissues[j]}" for j in ti],
        "tpm": X[gi, ti], "fold": X[gi, ti] / np.maximum(other_mean[gi, ti], 1e-9), "tau": t[gi],
    })
    edges = edges.select(
        "subject", pl.lit("GENE_EXPRESSED_IN").alias("predicate"), "object",
        pl.lit("GTEx").alias("source"), pl.lit(v).alias("source_version"),
        pl.lit("statistical").alias("evidence_type"), pl.col("tpm").alias("score"),
        pl.struct("tpm", "fold", "tau").map_elements(
            lambda r: json.dumps({"tpm": round(r["tpm"], 3), "fold_vs_other_tissues": round(r["fold"], 2),
                                  "tau": None if r["tau"] != r["tau"] else round(r["tau"], 4),
                                  "rule": f"TPM>={ENHANCED_MIN_TPM} and >={ENHANCED_FOLD}x mean of other tissues"}),
            return_dtype=pl.Utf8).alias("qualifiers"))
    edges = write_edges(edges, "gene_expressed_in")
    return {"version": v, "genes_in_matrix": len(genes), "tissues": n, "edges_tissue_enhanced": edges.height,
            "genes_with_enhanced_tissue": edges["subject"].n_unique(),
            "genes_tau_ge_0.8": int(np.nansum(t >= 0.8))}, tissues


def hpa_layer() -> dict:
    v = source("hpa")["version"]
    ihc = _zip_tsv(get("hpa", "normal_ihc_data.tsv.zip"))
    n_all = ihc.height
    ihc = ihc.filter(pl.col("Level").is_in(["High", "Medium"]) & (pl.col("Reliability") != "Uncertain"))
    rank = {"High": 2, "Medium": 1}
    agg = ihc.group_by("Gene", "Tissue").agg(
        pl.col("Level").replace_strict(rank, return_dtype=pl.Int8).max().alias("lvl"),
        pl.col("Cell type").unique().sort().alias("cell_types"),
        pl.col("Reliability").unique().sort().alias("reliability"),
    )
    ihc_e = agg.select(
        pl.col("Gene").alias("subject"), pl.lit("PROTEIN_IN").alias("predicate"),
        ("HPA:" + pl.col("Tissue").str.replace_all(" ", "_")).alias("object"),
        pl.lit("HPA").alias("source"), pl.lit(v).alias("source_version"),
        pl.lit("curated").alias("evidence_type"), (pl.col("lvl") / 2).cast(pl.Float64).alias("score"),
        pl.struct("lvl", "cell_types", "reliability").map_elements(
            lambda r: json.dumps({"assay": "IHC", "max_level": {2: "High", 1: "Medium"}[r["lvl"]],
                                  "cell_types": list(r["cell_types"]), "reliability": list(r["reliability"])}),
            return_dtype=pl.Utf8).alias("qualifiers"))
    blood = _zip_tsv(get("hpa", "blood_ms_concentration.tsv.zip"))
    blood = blood.with_columns(pl.col("Conc [pg/L]").cast(pl.Float64).alias("conc"))
    blood_e = blood.select(
        pl.col("ENSG ID").alias("subject"), pl.lit("PROTEIN_IN").alias("predicate"),
        pl.lit("HPA:blood_plasma").alias("object"), pl.lit("HPA").alias("source"),
        pl.lit(v).alias("source_version"), pl.lit("statistical").alias("evidence_type"),
        pl.col("conc").log10().alias("score"),
        pl.col("conc").map_elements(lambda c: json.dumps({"assay": "blood mass spectrometry",
                                                          "concentration_pg_per_L": c,
                                                          "score": "log10(pg/L)"}),
                                    return_dtype=pl.Utf8).alias("qualifiers"))
    edges = write_edges(pl.concat([ihc_e, blood_e]), "protein_in")
    return {"version": v, "ihc_rows": n_all, "ihc_edges_high_medium": ihc_e.height,
            "ihc_genes": ihc_e["subject"].n_unique(), "ihc_tissues": ihc_e["object"].n_unique(),
            "blood_ms_proteins": blood_e.height, "edges": edges.height}, \
        sorted(set(ihc_e["object"])) + ["HPA:blood_plasma"]


def run() -> dict:
    stats = {"STRING": string_layer(), "Reactome": reactome_layer()}
    stats["GTEx"], gtex_tissues = gtex_layer()
    stats["HPA"], hpa_tissues = hpa_layer()
    tissue_nodes = pl.DataFrame(
        [{"id": f"GTEX:{t}", "name": t.replace("_", " "), "category": "biolink:AnatomicalEntity",
          "source": "GTEx", "source_version": source("gtex")["version"]} for t in gtex_tissues]
        + [{"id": t, "name": t.removeprefix("HPA:").replace("_", " "), "category": "biolink:AnatomicalEntity",
            "source": "HPA", "source_version": source("hpa")["version"]} for t in hpa_tissues])
    write_nodes(tissue_nodes, "tissue")
    save_report("omics_gene", stats)
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
