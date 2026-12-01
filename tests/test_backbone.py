"""Phase 1 tests: OBO parsing, tier selection, xref index, IS_A acyclicity, ID normalisation."""
from __future__ import annotations

import textwrap
from pathlib import Path

import networkx as nx
import polars as pl
import pytest

from dig.backbone import _xref_index, select
from dig.config import PROCESSED
from dig.idmap import normalise_curie
from dig.obo import parse

TOY = textwrap.dedent('''\
    format-version: 1.2
    data-version: releases/2026-11-03

    [Term]
    id: MONDO:0700096
    name: human disease

    [Term]
    id: MONDO:0000001
    name: group A
    is_a: MONDO:0700096

    [Term]
    id: MONDO:0000002
    name: candidate (dropped)
    subset: obsoletion_candidate
    is_a: MONDO:0000001

    [Term]
    id: MONDO:0000003
    name: leaf under candidate
    def: "A leaf disease." [PMID:1]
    xref: OMIM:100100 {source="MONDO:equivalentTo"}
    xref: Orphanet:9 {source="MONDO:relatedTo"}
    is_a: MONDO:0000002

    [Term]
    id: MONDO:0000004
    name: leaf without definition
    xref: OMIM:100200 {source="MONDO:equivalentTo"}
    xref: OMIM:100201 {source="MONDO:equivalentTo"}
    is_a: MONDO:0000001
    relationship: disease_has_infectious_agent NCBITaxon:1773 ! M. tuberculosis
    intersection_of: MONDO:0005550
    intersection_of: disease_has_location UBERON:0002048

    [Term]
    id: MONDO:0000005
    name: obsolete thing
    is_obsolete: true
    replaced_by: MONDO:0000003
    ''')


@pytest.fixture()
def toy(tmp_path: Path):
    p = tmp_path / "toy.obo"
    p.write_text(TOY)
    return parse(p)


def test_parse_axioms_and_qualifiers(toy):
    t = toy.terms["MONDO:0000004"]
    assert toy.version == "2026-11-03"
    assert ("disease_has_infectious_agent", "NCBITaxon:1773") in t.relationships
    assert (None, "MONDO:0005550") in t.intersection_of
    assert ("disease_has_location", "UBERON:0002048") in t.intersection_of
    assert toy.terms["MONDO:0000003"].xrefs[0] == ("OMIM:100100", ["MONDO:equivalentTo"])
    assert toy.terms["MONDO:0000005"].is_obsolete


def test_selection_reparents_and_tiers(toy):
    s = select(toy)
    assert "MONDO:0000002" in s["dropped"] and "MONDO:0000002" not in s["human"]
    assert "MONDO:0000005" not in s["human"]
    # leaf under the dropped candidate is re-parented to the candidate's parent
    assert s["parents"]["MONDO:0000003"] == ["MONDO:0000001"]
    # core: 0003 has def + major xref; 0004 has no def; 0001 pulled in as ancestor
    assert s["core"] == {"MONDO:0000003", "MONDO:0000001"}


def test_xref_index_one_to_one(toy):
    s = select(toy)
    idx, rep = _xref_index(s["T"], s["human"])
    m = dict(zip(idx["xref"], idx["mondo_id"]))
    assert m == {"OMIM:100100": "MONDO:0000003"}  # relatedTo excluded; 0004 is many-to-one -> dropped
    assert rep["OMIM"]["many_to_one_dropped"] == 2
    assert rep["ORPHA"]["equivalence_xrefs"] == 0


def test_normalise_curie():
    df = pl.DataFrame({"x": ["MONDO_0005148", "Orphanet:558", "ORPHA:558", "MeSH:D003920", "EFO_0000400",
                             "OMIM:219700", "not-a-curie"]})
    got = df.select(normalise_curie(pl.col("x")).alias("y"))["y"].to_list()
    assert got == ["MONDO:0005148", "ORPHA:558", "ORPHA:558", "MESH:D003920", "EFO:0000400",
                   "OMIM:219700", None]


BUILT = PROCESSED / "edges_isa.parquet"


@pytest.mark.skipif(not BUILT.exists(), reason="backbone not built (run `make backbone`)")
def test_built_isa_is_acyclic_and_closed():
    e = pl.read_parquet(BUILT)
    n = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "tier"])
    assert e.filter(pl.col("subject") == pl.col("object")).height == 0
    g = nx.DiGraph(e.select("subject", "object").iter_rows())
    assert nx.is_directed_acyclic_graph(g)
    ids = set(n["id"])
    assert set(e["subject"]) <= ids and set(e["object"]) <= ids
    # core tier is closed under IS_A: every parent of a core node is core
    core = set(n.filter(pl.col("tier") == "core")["id"])
    bad = e.filter(pl.col("subject").is_in(list(core)) & ~pl.col("object").is_in(list(core)))
    assert bad.height == 0
    for col in ("source", "source_version", "evidence_type"):
        assert e[col].null_count() == 0


@pytest.mark.skipif(not BUILT.exists(), reason="backbone not built (run `make backbone`)")
def test_built_top_category_priority():
    n = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "top_category"])
    m = dict(zip(n["id"], n["top_category"]))
    assert m["MONDO:0005090"] == "psychiatric"       # schizophrenia (also under nervous system)
    assert m["MONDO:0004975"] == "nervous_system"    # Alzheimer disease (neurodegenerative beats dementia)
    assert m["MONDO:0005148"] == "endocrine"         # type 2 diabetes (not 'pancreas disorder' -> digestive)
    assert m["MONDO:0018874"] == "cancer_or_benign_tumor"  # AML
