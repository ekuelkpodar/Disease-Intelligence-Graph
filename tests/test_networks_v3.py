"""Known-answer tests for v3 interactome ingestion (dig/ingest/networks_v3.py). No project data needed."""
import json

import polars as pl

from dig.ingest.networks_v3 import _edges, consensus


def test_edges_undirected_dedup_and_self_loops():
    pairs = pl.DataFrame({"a": ["G2", "G1", "G3", "G1"], "b": ["G1", "G2", "G3", "G3"], "s": [0.2, 0.9, 1.0, 0.5]})
    e = _edges(pairs, "X", "1", "APMS", "x", "statistical", score="s")
    assert e.select("subject", "object").rows() == [("G1", "G2"), ("G1", "G3")]   # G3-G3 dropped, G1-G2 merged
    assert e["score"].to_list() == [0.9, 0.5]                                   # max over duplicates
    assert json.loads(e["qualifiers"][0]) == {"network": "x", "method_class": "APMS"}


def test_consensus_needs_two_method_classes():
    def net(rows):
        return pl.DataFrame(rows, schema=["subject", "object"], orient="row")
    nets = {"string": net([("A", "B"), ("A", "C")]), "huri": net([("A", "B")]), "bioplex": net([("C", "D")])}
    c = consensus(nets)
    assert c.select("subject", "object").rows() == [("A", "B")]
    assert json.loads(c["qualifiers"][0])["classes"] == "binary_Y2H+integrated_literature"
