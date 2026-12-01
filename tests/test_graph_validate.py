"""Phase 3 validation must catch each class of hard error on a toy graph."""
import polars as pl

from dig.graph.assemble import collapse, validate
from dig.schema import EDGE_SCHEMA


def _nodes(rows):
    return pl.DataFrame([{"id": i, "name": i, "category": c, "node_type": t, "source": "t", "source_version": "1",
                          "attributes": "{}"} for i, c, t in rows])


NODES = _nodes([("MONDO:0000001", "biolink:Disease", "disease"), ("MONDO:0000002", "biolink:Disease", "disease"),
                ("ENSG00000000001", "biolink:Gene", "gene"), ("HP:0000001", "biolink:PhenotypicFeature", "phenotype")])


def _edges(rows):
    return pl.DataFrame([dict(zip(["subject", "predicate", "object", "source", "source_version", "evidence_type",
                                   "score"], r)) | {"qualifiers": None} for r in rows], schema=EDGE_SCHEMA)


def _run(rows):
    raw = _edges(rows)
    return validate(NODES, raw, collapse(raw))


def test_clean_graph_passes():
    v = _run([("MONDO:0000002", "IS_A", "MONDO:0000001", "MONDO", "1", "curated", None),
              ("MONDO:0000002", "CAUSED_BY_GENE", "ENSG00000000001", "GenCC", "1", "curated", 1.0),
              ("MONDO:0000002", "HAS_PHENOTYPE", "HP:0000001", "HPO", "1", "curated", 0.5)])
    assert v["ok"], v["hard_errors"]


def test_dangling_edge_fails():
    v = _run([("MONDO:0000002", "CAUSED_BY_GENE", "ENSG99999999999", "GenCC", "1", "curated", 1.0)])
    assert not v["ok"] and v["checks"]["dangling_edges"] == 1


def test_isa_cycle_and_self_loop_fail():
    v = _run([("MONDO:0000002", "IS_A", "MONDO:0000001", "MONDO", "1", "curated", None),
              ("MONDO:0000001", "IS_A", "MONDO:0000002", "MONDO", "1", "curated", None),
              ("MONDO:0000001", "IS_A", "MONDO:0000001", "MONDO", "1", "curated", None)])
    h = v["checks"]["hierarchies"]["IS_A"]
    assert not v["ok"] and not h["acyclic"] and h["self_loops"] == 1


def test_domain_range_and_evidence_type_fail():
    v = _run([("MONDO:0000002", "HAS_PHENOTYPE", "ENSG00000000001", "HPO", "1", "curated", None),     # bad range
              ("MONDO:0000002", "CAUSED_BY_GENE", "ENSG00000000001", "OT", "1", "statistical", 0.2)])  # bad evidence
    dr = v["checks"]["domain_range"]
    assert not v["ok"]
    assert dr["HAS_PHENOTYPE"]["bad_range"] == 1
    assert dr["CAUSED_BY_GENE"]["bad_evidence_type"] == 1


def test_missing_provenance_fails():
    v = _run([("MONDO:0000002", "CAUSED_BY_GENE", "ENSG00000000001", "GenCC", None, "curated", 1.0)])
    assert not v["ok"] and v["checks"]["edges_missing_provenance"] == 1


def test_collapse_keeps_max_score_and_sources_but_not_evidence_types():
    raw = _edges([("MONDO:0000002", "ASSOCIATED_WITH_GENE", "ENSG00000000001", "OT:a", "1", "statistical", 0.2),
                  ("MONDO:0000002", "ASSOCIATED_WITH_GENE", "ENSG00000000001", "OT:b", "1", "statistical", 0.7),
                  ("MONDO:0000002", "ASSOCIATED_WITH_GENE", "ENSG00000000001", "OT:c", "1", "text_mined", 0.9)])
    c = collapse(raw).sort("evidence_type")
    assert c.height == 2
    stat = c.row(0, named=True)
    assert stat["score"] == 0.7 and stat["sources"] == ["OT:a", "OT:b"] and stat["n_sources"] == 2
    assert stat["qualifiers"] == '{"OT:a": null, "OT:b": null}'


def test_malformed_joined_drug_id_fails():
    nodes = pl.concat([NODES, _nodes([("CHEMBL1,CHEMBL2", "biolink:Drug", "drug")])])
    raw = _edges([("MONDO:0000002", "TREATED_BY", "CHEMBL1,CHEMBL2", "MeDIC", "1", "text_mined", 0.5)])
    v = validate(nodes, raw, collapse(raw))
    assert not v["ok"] and "drug" in v["checks"]["malformed_node_ids"]
