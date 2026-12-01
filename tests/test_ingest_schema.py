"""Edge-schema tests over whatever Phase 2 outputs exist."""
import glob

import polars as pl
import pytest

from dig.config import PROCESSED
from dig.schema import EDGE_SCHEMA, EVIDENCE_TYPES, PREDICATES, conform, node_type

EDGE_FILES = sorted(glob.glob(str(PROCESSED / "edges_*.parquet")))


def test_conform_rejects_unknown_evidence_type():
    df = pl.DataFrame({"subject": ["MONDO:1"], "predicate": ["IS_A"], "object": ["MONDO:2"], "source": ["x"],
                       "source_version": ["1"], "evidence_type": ["vibes"]})
    with pytest.raises(ValueError):
        conform(df)


def test_node_type_prefixes():
    assert node_type("MONDO:0005148") == "disease"
    assert node_type("ENSG00000141510") == "gene"
    assert node_type("CHEMBL25") == "drug"
    assert node_type("HMDB:HMDB0000122") == "metabolite"
    assert node_type("CPG:cg00000029") == "cpg"


@pytest.mark.skipif(not EDGE_FILES, reason="Phase 2 not run")
@pytest.mark.parametrize("path", EDGE_FILES, ids=lambda p: p.split("/")[-1])
def test_edge_file_schema_and_domain_range(path):
    e = pl.read_parquet(path)
    assert e.columns == list(EDGE_SCHEMA)
    if e.height == 0:
        return
    for c in ("subject", "predicate", "object", "source", "source_version", "evidence_type"):
        assert e[c].null_count() == 0, c
    assert set(e["evidence_type"].unique()) <= EVIDENCE_TYPES
    for pred, sub in e.group_by("predicate"):
        dom, rng, _, evs = PREDICATES[pred[0]]
        assert set(sub["evidence_type"].unique()) <= evs, pred
        st = {node_type(x) for x in sub["subject"].unique().to_list()}
        ot = {node_type(x) for x in sub["object"].unique().to_list()}
        assert st <= dom, (pred, st - dom)
        assert ot <= rng, (pred, ot - rng)


CAUSAL = PROCESSED / "edges_caused_by_gene.parquet"


@pytest.mark.skipif(not CAUSAL.exists(), reason="Phase 2 not run")
def test_cystic_fibrosis_causal_gene_is_only_cftr():
    """Regression: GenCC 'Supportive' (untyped Orphanet) once made 18 CF modifier genes 'causal'."""
    e = pl.read_parquet(CAUSAL).filter(pl.col("subject") == "MONDO:0009061")
    assert set(e["object"]) == {"ENSG00000001626"}  # CFTR
