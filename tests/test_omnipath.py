"""OmniPath per-edge licence tier and signed edges on a synthetic table (no project data needed)."""
import polars as pl
import pytest

from dig.ingest import omnipath as O

RES = {"Open": {"license": {"purpose": "commercial", "sharing": "free"}},
       "Alike": {"license": {"purpose": "commercial", "sharing": "alike"}},
       "Acad": {"license": {"purpose": "academic", "sharing": "free"}},
       "NoDeriv": {"license": {"purpose": "commercial", "sharing": "noderiv"}},
       "Mix": {"license": {"purpose": "composite", "sharing": "composite"}},
       "Open_Named": {"license": {"purpose": "commercial", "sharing": "free"}},
       "Blank": {}}
T = O.resource_tiers(RES)


def test_resource_and_edge_tiers():
    assert T == {"Open": "free", "Alike": "alike", "Acad": "restricted", "NoDeriv": "restricted", "Mix": "restricted",
                 "Open_Named": "free", "Blank": "unknown"}
    assert O.edge_tier("Open", T) == "free" and O.edge_tier("Open;Alike", T) == "alike"
    assert O.edge_tier("Open;Alike;Acad", T) == "restricted" and O.best_tier("Open;Alike;Acad", T) == "free"
    assert O.edge_tier("Open_Alike", T) == "alike"            # Open as obtained through Alike: both must qualify
    assert O.edge_tier("Open_Acad", T) == "restricted"
    assert O.edge_tier("Open_Named", T) == "free"             # a resource whose own name has an underscore
    assert O.edge_tier("Open;Nobody", T) == "unknown" and O.edge_tier("", T) == "unknown"
    assert O.edge_tier("Acad;Nobody", T) == "unknown"         # unknown is treated as the most restrictive


def _rows(rows):
    cols = ["source", "target", "is_directed", "consensus_direction", "consensus_stimulation", "consensus_inhibition", "sources"]
    return pl.DataFrame(rows, schema=cols, orient="row")


def test_signed_edges_known_answer():
    acc = {"P1": "G1", "P1b": "G1", "P2": "G2", "P3": "G3", "P4": "G4"}
    raw = _rows([("P1", "P2", "True", "True", "True", "False", "Open"),
                 ("P1b", "P2", "True", "True", "True", "False", "Alike"),        # same gene pair through another protein
                 ("P2", "P3", "True", "True", "False", "True", "Open;Acad"),
                 ("P3", "P4", "True", "True", "True", "False", "Open"),
                 ("P3", "P4", "True", "True", "False", "True", "Open"),          # disagrees on the sign: pair dropped
                 ("P1", "P3", "True", "True", "True", "True", "Open"),           # both signs: not signed
                 ("P1", "P4", "False", "False", "True", "False", "Open"),        # not directed
                 ("P1", "COMPLEX:X", "True", "True", "True", "False", "Open"),   # complex: no gene
                 ("P1", "P1b", "True", "True", "True", "False", "Open")])        # self-loop after mapping
    out, st = O.signed_edges(raw, acc, T)
    assert out.select("source", "target", "sign", "n_resources", "tier").rows() == [("G1", "G2", 1, 2, "alike"),
                                                                                  ("G2", "G3", -1, 2, "restricted")]
    assert st["signed_directed_rows_with_a_complex"] == 1
    assert st["signed_directed_rows"] == 7 and st["rows_with_both_genes"] == 5 and st["conflicting_pairs_dropped"] == 1
    assert st["edges_by_tier_all_resources"] == {"free": 0, "alike": 1, "restricted": 1, "unknown": 0}
    assert st["edges_by_tier_best_resource"] == {"free": 2, "alike": 0, "restricted": 0, "unknown": 0}
    with pytest.raises(ValueError, match="consensus_direction"):
        O.signed_edges(pl.DataFrame({"source": ["P1"], "target": ["P2"]}), acc, T)
