"""Known answers for the Phase 4a pQTL helpers."""
import json

import polars as pl

from dig.v3.proteomics import edges, known_share, summarise


def test_summarise_direction_is_clpp_weighted():
    p = pl.DataFrame({"disease": ["D"] * 3, "gene": ["G"] * 3, "project": ["A", "B", "A"],
                      "clpp": [0.9, 0.2, 0.1], "vote": [1, -1, -1]})
    s = summarise(p).row(0, named=True)
    assert s["clpp"] == 0.9 and s["n_pairs"] == 3 and s["direction"] == 1 and s["projects"] == "A,B"


def test_known_share_detects_enrichment():
    pairs = pl.DataFrame({"disease": [f"D{i}" for i in range(50)], "gene": [f"G{i}" for i in range(50)]})
    known = {(f"D{i}", f"G{i}") for i in range(25)}
    r = known_share(pairs, known, n_perm=200)
    assert r["share_known"] == 0.5 and r["null_mean"] < 0.05 and r["p_perm"] < 0.01


def test_edges_conform_to_schema():
    pq_ = pl.DataFrame({"disease": ["MONDO:1"], "gene": ["ENSG1"], "clpp": [0.5], "n_pairs": [2], "direction": [-1],
                        "projects": ["UKB_PPP_EUR"]}).with_columns(pl.col("direction").cast(pl.Int8))
    e = edges(pq_).row(0, named=True)
    assert (e["subject"], e["predicate"], e["object"], e["evidence_type"]) == ("ENSG1", "PROTEIN_BIOMARKER_OF", "MONDO:1", "statistical")
    assert json.loads(e["qualifiers"])["direction"] == -1
