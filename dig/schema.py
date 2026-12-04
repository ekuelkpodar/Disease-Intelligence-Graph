"""Graph schema: node categories, predicates (with domain/range) and the shared edge columns.

Every `edges_<relation>.parquet` has exactly EDGE_COLUMNS. Every `nodes_<type>.parquet` has at
least NODE_COLUMNS. Phase 3 validation checks both against this file.
"""
from __future__ import annotations

import polars as pl

EDGE_COLUMNS = ["subject", "predicate", "object", "source", "source_version", "evidence_type", "score",
                "qualifiers"]
EDGE_SCHEMA = {
    "subject": pl.Utf8, "predicate": pl.Utf8, "object": pl.Utf8, "source": pl.Utf8,
    "source_version": pl.Utf8, "evidence_type": pl.Utf8, "score": pl.Float64, "qualifiers": pl.Utf8,
}
EVIDENCE_TYPES = {"curated", "statistical", "text_mined", "predicted"}

NODE_COLUMNS = ["id", "name", "category", "source", "source_version"]

# node type -> biolink category; the id prefix rules decide which type an id belongs to
NODE_TYPES = {
    "disease": "biolink:Disease",
    "gene": "biolink:Gene",
    "phenotype": "biolink:PhenotypicFeature",
    "drug": "biolink:Drug",
    "organism": "biolink:OrganismTaxon",
    "anatomy": "biolink:AnatomicalEntity",
    "tissue": "biolink:AnatomicalEntity",
    "pathway": "biolink:Pathway",
    "metabolite": "biolink:SmallMolecule",
    "cpg": "biolink:GenomicEntity",
}
ID_PREFIX_TYPE = {
    "MONDO": "disease", "ENSG": "gene", "HP": "phenotype", "CHEMBL": "drug", "NCBITaxon": "organism",
    "UBERON": "anatomy", "GTEX": "tissue", "HPA": "tissue", "REACT": "pathway", "HMDB": "metabolite",
    "CHEBI": "metabolite", "CPG": "cpg",
}


def node_type(curie: str) -> str | None:
    if curie.startswith("ENSG"):
        return "gene"
    if curie.startswith("CHEMBL"):
        return "drug"
    return ID_PREFIX_TYPE.get(curie.split(":", 1)[0])


# predicate -> (domain types, range types, biolink predicate, allowed evidence types)
PREDICATES: dict[str, tuple[set[str], set[str], str, set[str]]] = {
    "IS_A":                  ({"disease"}, {"disease"}, "biolink:subclass_of", {"curated"}),
    "CAUSED_BY_GENE":        ({"disease"}, {"gene"}, "biolink:gene_associated_with_condition", {"curated"}),
    "ASSOCIATED_WITH_GENE":  ({"disease"}, {"gene"}, "biolink:associated_with",
                              {"statistical", "text_mined", "predicted", "curated"}),
    "GWAS_LOCUS":            ({"disease"}, {"gene"}, "biolink:genetic_association", {"statistical"}),
    "HAS_PHENOTYPE":         ({"disease"}, {"phenotype"}, "biolink:has_phenotype", {"curated", "text_mined"}),
    "NOT_HAS_PHENOTYPE":     ({"disease"}, {"phenotype"}, "biolink:has_phenotype", {"curated"}),
    "TREATED_BY":            ({"disease"}, {"drug"}, "biolink:treated_by", {"curated", "text_mined"}),
    "INVESTIGATED_FOR":      ({"drug"}, {"disease"}, "biolink:studied_to_treat", {"curated"}),
    "CONTRAINDICATED_FOR":   ({"drug"}, {"disease"}, "biolink:contraindicated_in", {"curated", "text_mined"}),
    "OFF_LABEL":             ({"drug"}, {"disease"}, "biolink:applied_to_treat", {"curated", "text_mined"}),
    "DRUG_TARGETS":          ({"drug"}, {"gene"}, "biolink:affects", {"curated"}),
    "HAS_INFECTIOUS_AGENT":  ({"disease"}, {"organism"}, "biolink:caused_by", {"curated"}),
    "LOCATED_IN":            ({"disease"}, {"anatomy"}, "biolink:disease_has_location", {"curated"}),
    "HAS_DIAGNOSTIC_SIGNAL": ({"disease"}, {"phenotype", "gene", "metabolite"}, "biolink:has_biomarker",
                              {"curated", "statistical"}),
    "GENE_EXPRESSED_IN":     ({"gene"}, {"tissue"}, "biolink:expressed_in", {"statistical"}),
    "PROTEIN_IN":            ({"gene"}, {"tissue"}, "biolink:expressed_in", {"curated", "statistical"}),
    "INTERACTS_WITH":        ({"gene"}, {"gene"}, "biolink:physically_interacts_with",
                              {"curated", "statistical", "predicted"}),
    "PARTICIPATES_IN":       ({"gene"}, {"pathway"}, "biolink:participates_in", {"curated"}),
    "SUBPATHWAY_OF":         ({"pathway"}, {"pathway"}, "biolink:part_of", {"curated"}),
    "METABOLITE_ASSOCIATED": ({"disease"}, {"metabolite"}, "biolink:associated_with", {"curated", "statistical"}),
    "LIPID_ASSOCIATED":      ({"disease"}, {"metabolite"}, "biolink:associated_with", {"curated", "statistical"}),
    "ION_ASSOCIATED":        ({"disease"}, {"metabolite"}, "biolink:associated_with", {"curated", "statistical"}),
    "CPG_ASSOCIATED":        ({"disease"}, {"cpg"}, "biolink:associated_with", {"statistical"}),
    "PHENOTYPE_IS_A":        ({"phenotype"}, {"phenotype"}, "biolink:subclass_of", {"curated"}),
    # v3 Phase 4a: plasma protein level and disease share a causal variant (cis-pQTL x GWAS colocalisation)
    "PROTEIN_BIOMARKER_OF":  ({"gene"}, {"disease"}, "biolink:biomarker_for", {"statistical"}),
    # roadmap R4 (approved 2026-12-04; dig/ingest/metabolites_r4.py). No edge file reaches the graph yet.
    # the gene's product catalyses or transports a reaction the metabolite takes part in, as substrate or product
    "ACTS_ON_METABOLITE":    ({"gene"}, {"metabolite"}, "biolink:has_substrate", {"curated"}),
    # the two metabolites are on opposite sides of a reaction; undirected, subject < object
    "METABOLITE_REACTION":   ({"metabolite"}, {"metabolite"}, "biolink:related_to_at_instance_level", {"curated"}),
    # the metabolite is annotated to the Reactome pathway (TAS); currency metabolites are not removed here
    "METABOLITE_IN_PATHWAY": ({"metabolite"}, {"pathway"}, "biolink:participates_in", {"curated"}),
}

# Which omics/evidence layer each predicate belongs to (coverage heatmap, multiplex analysis, web hub)
LAYER_OF = {
    "CAUSED_BY_GENE": "genomics", "ASSOCIATED_WITH_GENE": "genomics", "GWAS_LOCUS": "genomics",
    "HAS_PHENOTYPE": "phenomics", "HAS_DIAGNOSTIC_SIGNAL": "diagnostics",
    "TREATED_BY": "pharmacology", "INVESTIGATED_FOR": "pharmacology", "CONTRAINDICATED_FOR": "pharmacology",
    "OFF_LABEL": "pharmacology", "HAS_INFECTIOUS_AGENT": "pathogen", "LOCATED_IN": "anatomy",
    "METABOLITE_ASSOCIATED": "metabolomics", "LIPID_ASSOCIATED": "lipidomics", "ION_ASSOCIATED": "ionomics",
    "CPG_ASSOCIATED": "epigenomics", "PROTEIN_BIOMARKER_OF": "proteomics",
}


def empty_edges() -> pl.DataFrame:
    return pl.DataFrame(schema=EDGE_SCHEMA)


def conform(df: pl.DataFrame) -> pl.DataFrame:
    """Cast/select to the shared edge schema (missing score/qualifiers become null)."""
    for c, t in EDGE_SCHEMA.items():
        if c not in df.columns:
            df = df.with_columns(pl.lit(None, dtype=t).alias(c))
    df = df.select([pl.col(c).cast(t) for c, t in EDGE_SCHEMA.items()])
    bad = set(df["evidence_type"].unique().to_list()) - EVIDENCE_TYPES
    if bad:
        raise ValueError(f"unknown evidence_type {bad}")
    return df
