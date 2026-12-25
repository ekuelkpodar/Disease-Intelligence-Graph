"""dig-comparison/2: the pair data contract, the versioned fusion and what may be said about a pair, on known answers.
The cases in tests/fixtures/comparison_cases.json are also run against the browser implementation."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

from dig.digest import ordering_digest
from dig.multiplex import comparison as C
from dig.multiplex.concordance import concordance_pairs, quadrant, summary
from dig.multiplex.fusion import fuse_pair
from dig.multiplex.layers import ELIGIBLE, MEASUREMENTS, evidence_class, from_edges, from_sets, from_vectors

CASES = json.loads((Path(__file__).parent / "fixtures" / "comparison_cases.json").read_text())
IDS = ["d0", "d1", "d2", "d3", "d4", "d5"]


@pytest.mark.parametrize("case", CASES["fuse"], ids=lambda c: c["name"])
def test_shared_fusion_cases(case):
    f = C.fuse_measured(case["parts"], case["weights"], case["classes"])
    assert f["score"] == (None if case["score"] is None else pytest.approx(case["score"]))
    assert (f["coverage"] or 0) == pytest.approx(case["coverage"])
    assert [k for k, v in f["contributions"].items() if v is not None] == case["included"]
    assert [e["layer"] for e in f["exclusions"]] == case["excluded"]


def test_the_required_known_answer():
    parts = {"x": {"measurement": "exact", "score": 0.8}, "y": {"measurement": "exact", "score": 0.0},
             "z": {"measurement": "absent_input", "score": None}}
    f = C.fuse_measured(parts, {"x": 2, "y": 1, "z": 1})
    assert f["score"] == pytest.approx(1.6 / 3) and f["coverage"] == pytest.approx(0.75)
    assert f["included_weight"] == 3 and f["requested_weight"] == 4
    none = C.fuse_measured({"z": parts["z"]}, {})
    assert none["score"] is None and none["coverage"] == 0 and none["layers_included"] == 0


@pytest.mark.parametrize("w", [-1, float("nan"), float("inf"), "2", None, True])
def test_invalid_weights_are_refused(w):
    with pytest.raises(ValueError):
        C.fuse_measured({"x": {"measurement": "exact", "score": 0.5}}, {"x": w})


@pytest.mark.parametrize("case", CASES["statements"], ids=lambda c: c["name"])
def test_shared_statement_cases(case):
    s = C.statements(C.fuse_measured(case["parts"], {}, case["classes"]))
    assert s["biological"] == case["biological"]
    assert (s["disagreement"] is not None) == case["disagreement"]
    assert "Research use only" in s["research_only"]


def test_evidence_classes():
    assert [evidence_class(e) for e in ("semantic_similarity", "ontology", "curated", "statistical", "mixed")] == [
        "text", "ontology", "biological", "biological", "biological"]
    assert set(ELIGIBLE) <= set(MEASUREMENTS)


def _sets(k=1):
    #  d0 {a,b}  d1 {a,b,c}  d2 {c,b}  d3 {} (no input)  d4 {z}
    return from_sets("genes", "Shared genes", IDS, {"d0": {"a", "b"}, "d1": {"a", "b", "c"}, "d2": {"c", "b"}, "d4": {"z"}}, k=k)


def test_set_layer_exact_beyond_top_k_and_absent_input():
    la = _sets(k=1)
    assert la.measure(0, 1) == {"coverage_a": "present", "coverage_b": "present", "measurement": "exact",
                                "raw": pytest.approx(2 / 3), "score": 1.0, "retained": True, "bound": None, "reason": None}
    m = la.measure(0, 2)                        # d0-d2 share b: Jaccard 1/3, in neither top-1 list, recomputed
    assert m["measurement"] == "exact" and not m["retained"] and m["raw"] == pytest.approx(1 / 3)
    assert m["score"] == pytest.approx(float(la.normalise(np.array([1 / 3]))[0])) and "recomputed" in m["reason"]
    z = la.measure(0, 4)                        # both have genes, share none: a measured zero, not a gap
    assert z["measurement"] == "exact" and z["raw"] == 0.0 and z["score"] == 0.0
    a = la.measure(0, 3)                        # d3 has no genes
    assert a["measurement"] == "absent_input" and a["score"] is None and a["raw"] is None and a["coverage_b"] == "absent"
    assert la.pair(0, 2)["below_top_k"] and la.pair(0, 3)["available"] is False      # the legacy reading is unchanged


def test_measure_is_symmetric():
    for la in (_sets(k=1), _edge_layers()[0], _edge_layers()[1]):
        for i in range(len(IDS)):
            for j in range(len(IDS)):
                if i != j:
                    assert la.measure(i, j) | {"coverage_a": 0, "coverage_b": 0} == la.measure(j, i) | {"coverage_a": 0, "coverage_b": 0}


def _edge_layers(k=1):
    count = from_edges("genes", "Shared genes", IDS, [("d0", "d1", 3.0), ("d0", "d2", 1.0), ("d2", "d4", 2.0)], k, "curated",
                       outside_table="zero", cutoff=1.0)
    cos = from_edges("pathways", "Shared pathways", IDS, [("d0", "d1", 0.9), ("d0", "d2", 0.4), ("d2", "d4", 0.6)], k, "curated",
                     outside_table="below_cutoff", cutoff=0.3)
    legacy = from_edges("old", "Old projection", IDS, [("d0", "d1", 0.9), ("d0", "d2", 0.4), ("d2", "d4", 0.6)], k, "curated")
    legacy.table = None                               # a layer loaded from a file written before the pair contract
    return count, cos, legacy


def test_projection_tables_zero_cutoff_and_unknown():
    count, cos, legacy = _edge_layers()
    # d0-d2 is in the table but in neither top-1 list (d0 keeps d1, d2 keeps d4): read from the full table
    m = count.measure(0, 2)
    assert m["measurement"] == "exact" and m["raw"] == 1.0 and not m["retained"] and "full pair table" in m["reason"]
    assert count.measure(1, 4) | {"reason": 0} == {"coverage_a": "present", "coverage_b": "present", "measurement": "exact",
                                                  "raw": 0.0, "score": 0.0, "retained": False, "bound": None, "reason": 0}
    b = cos.measure(1, 4)                              # both in the table, pair not: computed and below 0.3
    assert b["measurement"] == "below_cutoff" and b["raw"] is None and b["score"] == 0.0 and b["bound"] == 0.3
    u = count.measure(0, 3)                            # d3 is not in the table: no input, or nothing above the cut?
    assert u["measurement"] == "unknown" and u["coverage_b"] == "unknown" and u["score"] is None
    n = legacy.measure(1, 4)                           # truncated projection, nothing to recompute with
    assert n["measurement"] == "not_computed" and n["score"] is None and n["bound"] == pytest.approx(0.6)
    assert legacy.pair(1, 4) == {"score": 0.0, "available": True, "below_top_k": True}        # what dig-fusion/1 did with it


def test_vector_layer_exact_and_truncated():
    ang = np.deg2rad([0, 10, 80, 170])
    V = np.c_[np.cos(ang), np.sin(ang)].astype(np.float32)
    la = from_vectors("semantic_x", "Semantic", IDS, ["d0", "d1", "d2", "d4"], V, k=1)
    m = la.measure(0, 2)
    assert m["measurement"] == "exact" and m["raw"] == pytest.approx(math.cos(math.radians(80)), abs=1e-6)
    la.exact = None                                    # as shipped to the browser: the vectors are not there
    t = la.measure(0, 2)
    assert t["measurement"] == "not_computed" and t["score"] is None and t["bound"] == pytest.approx(math.cos(math.radians(70)), abs=1e-6)
    assert la.measure(0, 3)["measurement"] == "absent_input"


def test_compare_pair_record_and_sensitivity():
    count, cos, legacy = _edge_layers()
    sets = from_sets("ontology", "Ancestry", IDS, {d: {d, "root", "g" + d[1:] if d in ("d0", "d1") else "h"} for d in IDS}, 1, "ontology")
    r = C.compare_pair([sets, count, cos, legacy], 1, 4, {"genes": 2})
    assert r["schema"] == C.EXPORT_SCHEMA and r["method"] == C.METHOD and r["a"]["id"] == "d1" and r["b"]["id"] == "d4"
    by = {x["key"]: x for x in r["layers"]}
    assert by["genes"]["measurement"] == "exact" and by["genes"]["raw"] == 0.0 and by["genes"]["included"]
    assert by["pathways"]["measurement"] == "below_cutoff" and by["pathways"]["raw"] is None and by["pathways"]["included"]
    assert by["old"]["measurement"] == "not_computed" and not by["old"]["included"] and by["old"]["contribution"] is None
    assert by["genes"]["class"] == "biological" and by["ontology"]["class"] == "ontology" and by["genes"]["top_k"] == 1
    assert [e["layer"] for e in r["result"]["exclusions"]] == ["old"]
    assert r["result"]["coverage"] == pytest.approx(4 / 5)                  # weights 1 + 2 + 1 included of 1 + 2 + 1 + 1
    assert r["sensitivity"]["legacy_coverage"] == pytest.approx(1.0)        # dig-fusion/1 counted the unknown value as 0
    assert r["sensitivity"]["legacy_method"] == "dig-fusion/1" and r["weights_are"].startswith("exploratory")
    assert "not a probability" in r["scale_note"]
    json.dumps(r)                                                           # the record is plain JSON


def test_compare_pair_refuses_layers_on_different_disease_orders():
    a = _sets()
    b = from_sets("other", "Other", list(reversed(IDS)), {"d0": {"a"}, "d1": {"a"}}, k=1)
    with pytest.raises(ValueError, match="different disease order"):
        C.compare_pair([a, b], 0, 1)


def test_legacy_fusion_is_unchanged():
    parts = {"x": {"score": 0.8, "available": True}, "y": {"score": 0.0, "available": True}, "z": {"score": None, "available": False}}
    f = fuse_pair(parts, {"x": 2, "y": 1, "z": 1})
    assert f["score"] == pytest.approx(1.6 / 3) and f["coverage"] == pytest.approx(0.75)


def test_unresolved_pairs_get_no_quadrant():
    assert quadrant(0.9, float("nan")) == "U" and quadrant(float("nan"), 0.1) == "U" and quadrant(0.9, 0.1) == "B"
    ang = np.deg2rad([0, 5, 10, 15, 20, 25])
    sem = from_vectors("semantic_x", "Semantic", IDS, IDS, np.c_[np.cos(ang), np.sin(ang)].astype(np.float32), k=5)
    count, _cos, legacy = _edge_layers()
    full = concordance_pairs(sem, count, background=0)
    assert (full["quadrant"] != "U").all() and not full["approx"].any()               # the table resolves every pair
    old = concordance_pairs(sem, legacy, background=0)
    un = old.filter(old["quadrant"] == "U")
    assert un.height > 0 and un["approx"].all() and un["network"].is_null().all()      # not 0, and no quadrant
    s = summary(old, sem, legacy)
    assert s["unresolved_pairs"] == un.height and sum(s["by_quadrant"].values()) + un.height == old.height


def test_layers_round_trip_with_table_and_refuse_another_order(tmp_path, monkeypatch):
    from dig.v4 import similarity as sim
    count, cos, _ = _edge_layers()
    for la in (count, cos):
        sim.save(la, tmp_path)
    back = sim.load(IDS, "genes", tmp_path)
    assert back.table == count.table and back.outside_table == "zero" and back.absent_means == "unknown" and back.cutoff == 1.0
    assert back.measure(1, 4) == count.measure(1, 4) and back.measure(0, 2) == count.measure(0, 2)
    assert json.loads((tmp_path / "genes.json").read_text())["ids_digest"] == ordering_digest(IDS)
    with pytest.raises(ValueError, match="different disease order"):
        sim.load(list(reversed(IDS)), "genes", tmp_path)
    # a file written before the contract: no digest, no table, no coverage meaning -> loads, with the legacy reading
    s = json.loads((tmp_path / "pathways.json").read_text())
    for k in ("ids_digest", "absent_means", "outside_table", "cutoff", "table_pairs"):
        s.pop(k)
    (tmp_path / "pathways.json").write_text(json.dumps(s))
    z = dict(np.load(tmp_path / "pathways.npz"))
    np.savez_compressed(tmp_path / "pathways.npz", nbr=z["nbr"], raw=z["raw"], has=z["has"])
    old = sim.load(IDS, "pathways", tmp_path)
    assert old.table is None and old.absent_means == "unknown" and old.measure(1, 4)["measurement"] == "not_computed"


def test_projection_cutoff_matches_the_v1_code():
    from dig.netsci import diseasome
    from dig.v4 import similarity as sim
    assert sim.PROJECTION_CUTOFF == diseasome.COS_MIN and set(sim.SHARE_LAYERS) <= set(diseasome.SHARE_LAYERS)


def test_pair_files_are_sparse_and_carry_the_digest():
    from dig import web_v4
    count, _cos, legacy = _edge_layers()
    p = web_v4.pairs_payload(count)
    assert p["schema"] == "dig-pairs/1" and p["kind"] == "table" and p["ids_digest"] == ordering_digest(IDS) and p["outside_table"] == "zero"
    assert p["indptr"] == [0, 2, 2, 3, 3, 3, 3] and p["nbr"] == [1, 2, 4] and p["w"] == [3.0, 1.0, 2.0]
    s = web_v4.pairs_payload(_sets())
    assert s["kind"] == "sets" and len(s["indptr"]) == len(IDS) + 1 and s["indptr"][-1] == len(s["items"]) == 8
    assert not web_v4.has_pairs_file(legacy)
    with pytest.raises(ValueError):
        web_v4.pairs_payload(legacy)
    lp = web_v4.layer_payload(count)
    assert lp["schema"] == "dig-layer/2" and lp["ids_digest"] == p["ids_digest"] and lp["pairs"] == "v4/pairs/genes.json.gz"
    assert lp["absent_means"] == "unknown" and lp["class"] == "biological"
    assert web_v4.layer_payload(legacy)["pairs"] is None
