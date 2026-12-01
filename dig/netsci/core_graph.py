"""The 'core biological graph' used for centrality, robustness and embeddings.

Kept: CAUSED_BY_GENE, GWAS_LOCUS (L2G >= 0.5), HAS_PHENOTYPE (curated), TREATED_BY,
DRUG_TARGETS, INTERACTS_WITH, PARTICIPATES_IN, HAS_INFECTIOUS_AGENT, LOCATED_IN.
Left out, with reasons:
  * IS_A / PHENOTYPE_IS_A / SUBPATHWAY_OF: ontology structure, not biology; would hand MONDO
    categories straight to the embedding and make class nodes the top 'hubs'.
  * CPG_ASSOCIATED: 134k leaf CpG nodes attached to 64 diseases.
  * GENE_EXPRESSED_IN / PROTEIN_IN: ~130 tissue nodes become trivial super-hubs.
  * ASSOCIATED_WITH_GENE: mostly text-mined / mouse-model / literature; genetics enters via
    CAUSED_BY_GENE and GWAS_LOCUS.
  * INVESTIGATED_FOR, CONTRAINDICATED_FOR, OFF_LABEL, HAS_DIAGNOSTIC_SIGNAL, ION_ASSOCIATED,
    NOT_HAS_PHENOTYPE: either not 'disease biology' edges or redundant with phenotypes.
Undirected, simple (multi-edges merged).
"""
from __future__ import annotations

from functools import lru_cache

import igraph as ig
import polars as pl

from . import common as c

KEEP = ["CAUSED_BY_GENE", "GWAS_LOCUS", "HAS_PHENOTYPE", "TREATED_BY", "DRUG_TARGETS", "INTERACTS_WITH",
        "PARTICIPATES_IN", "HAS_INFECTIOUS_AGENT", "LOCATED_IN"]


def core_edges() -> pl.DataFrame:
    e = c.edges().filter(pl.col("predicate").is_in(KEEP))
    e = e.filter(~((pl.col("predicate") == "GWAS_LOCUS") & (pl.col("score") < c.L2G_MIN)))
    e = e.filter(~((pl.col("predicate") == "HAS_PHENOTYPE") & (pl.col("evidence_type") != "curated")))
    return e.select("subject", "predicate", "object").unique(["subject", "object"])


@lru_cache(maxsize=1)
def core_graph() -> ig.Graph:
    e = core_edges()
    g = ig.Graph.TupleList(e.select("subject", "object").iter_rows(), directed=False)
    g.simplify()
    types = dict(zip(c.nodes()["id"], c.nodes()["node_type"]))
    g.vs["type"] = [types.get(n, "unknown") for n in g.vs["name"]]
    return g
