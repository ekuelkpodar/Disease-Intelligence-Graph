"""Phase 5e -> web bundle: the export is an allow-list, so local-only (ClinicalTrials.gov) columns cannot ship."""
import json

import polars as pl

from dig import web_v3 as W


def frame():
    paths = json.dumps([{"score": 0.123456, "nodes": ["MONDO:1", "ENSG1", "CHEMBL1"], "relations": ["disease_gene", "drug_gene^-1"]}])
    return pl.DataFrame({
        "drug": ["CHEMBL1", "CHEMBL2"], "disease": ["MONDO:1", "MONDO:1"], "z": [-3.0, -2.5],
        "ensemble_probability": [0.0123456, None], "ensemble_rank": [4, None],
        "in_conformal_80": [True, None], "in_conformal_90": [True, None],
        "components_top10": [["rwr", "pathnet"], None], "n_components_top10": [2, None], "n_components": [11, 11],
        "contraindicated_in_lineage": [False, True], "contraindications": [[], ["MONDO:2"]],
        "target_safety_events": [3, 0], "target_safety_examples": [["QT prolongation"], []],
        "paths_json": [paths, "[]"],
        # columns that must never be exported, even if someone joins them into the parquet
        "trials_failed_efficacy": [1, 0], "trial_ids": [["NCT00000001"], []],
    })


def test_only_allow_listed_columns_ship():
    out = W.ensemble_payload(frame(), {"MONDO:1": "asthma", "MONDO:2": "COPD", "ENSG1": "IL5", "CHEMBL1": "drug one"})
    assert out["cols"] == ["drug", "disease", "p", "rank", "in80", "in90", "nAgree", "agree", "contra", "contraNames",
                           "safetyEvents", "safetyExamples", "paths"]
    blob = json.dumps(out)
    assert "NCT0" not in blob and "trial" not in blob.lower()
    assert all(len(r) == len(out["cols"]) for r in out["rows"])


def test_values_and_names():
    out = W.ensemble_payload(frame(), {"MONDO:1": "asthma", "MONDO:2": "COPD", "ENSG1": "IL5"})
    col = {c: i for i, c in enumerate(out["cols"])}
    a, b = out["rows"]
    assert a[col["p"]] == 0.01235 and a[col["rank"]] == 4 and a[col["agree"]] == ["rwr", "pathnet"]
    assert a[col["paths"]][0]["nodes"] == [["MONDO:1", "asthma"], ["ENSG1", "IL5"], ["CHEMBL1", "CHEMBL1"]]
    assert b[col["p"]] is None and b[col["contra"]] is True and b[col["contraNames"]] == [["MONDO:2", "COPD"]]
    assert out["nComponents"] == 11


def test_meta_says_whether_the_stacker_beat_popularity():
    bench = {"splits": {"zero_shot_disease": {
        "leaderboard": [{"scorer": "ensemble_stacker", "delta_vs_popularity_mean": 0.01, "delta_vs_popularity_ci": [-0.02, 0.04]}],
        "phase5": {"stacker": {"ece": 0.0031, "base_rate": 0.004,
                               "conformal": {"0.1": {"target_coverage": 0.9, "coverage": 0.88, "median_set_share": 0.4}}}}}}}
    m = W.ensemble_meta(bench, {"components": ["rwr"], "conformal_thresholds": {"0.1": 0.001}})
    assert m["validated"] is False and m["deltaVsPopularity"] == [0.01, -0.02, 0.04]
    assert m["ece"] == 0.0031 and m["coverage"]["0.1"] == [0.9, 0.88, 0.4] and m["components"] == ["rwr"]
    assert W.ensemble_meta(None, None) == {"split": "zero_shot_disease", "validated": None}


def test_benchmark_payload_verdicts():
    row = {"kind": "x", "leaky": False, "median_auroc": 0.61234, "median_auroc_ci": [0.6, 0.63], "mean_auprc": 0.1, "mean_hits_k": 0.2}
    bench = {"splits": {"zero_shot_disease": {"task": "drug", "k": 25, "diseases": 3, "candidates": 9, "positives": 5, "leaderboard": [
        {**row, "scorer": "popularity"},
        {**row, "scorer": "a", "delta_vs_popularity_mean": 0.05, "delta_vs_popularity_ci": [0.01, 0.09], "beats_popularity_share": 0.7},
        {**row, "scorer": "b@huri", "delta_vs_popularity_mean": -0.05, "delta_vs_popularity_ci": [-0.09, -0.01], "mean_coverage": 0.4},
        {**row, "scorer": "c", "delta_vs_popularity_mean": 0.0, "delta_vs_popularity_ci": [-0.01, 0.01]}]}}}
    out = W.benchmark_payload(bench, {"b": "about b"})["splits"][0]
    assert out["title"] == "Zero-shot diseases"
    assert [r["verdict"] for r in out["rows"]] == ["baseline", "beats", "worse", "same"]
    assert out["rows"][2]["about"] == "about b" and out["rows"][2]["coverage"] == 0.4 and out["rows"][0]["median"] == 0.612


def test_canonical_uniprot_keeps_only_one_to_one():
    """Known answer: a gene with two reviewed accessions, and two genes sharing one, are both left out."""
    from dig.web_entities import canonical_uniprot

    pairs = [("G1", "P1"), ("G1", "P1"),          # duplicate row, still one-to-one
             ("G2", "P2"), ("G2", "P3"),          # one gene, two accessions
             ("G3", "P4"), ("G4", "P4"),          # two genes, one accession
             ("G5", "P5")]
    assert canonical_uniprot(pairs) == {"G1": "P1", "G5": "P5"}
    assert canonical_uniprot([]) == {}


def _edges(rows):
    cols = ["subject", "predicate", "object", "evidence_type", "score", "sources", "qualifiers", "source_versions", "source_scores"]
    return pl.DataFrame([dict(zip(cols, r, strict=True)) for r in rows],
                        schema={"subject": pl.Utf8, "predicate": pl.Utf8, "object": pl.Utf8, "evidence_type": pl.Utf8, "score": pl.Float64,
                                "sources": pl.List(pl.Utf8), "qualifiers": pl.Utf8, "source_versions": pl.List(pl.Utf8),
                                "source_scores": pl.List(pl.Float64)})


def test_shippable_edges_drops_and_strips_local_only_sources():
    """Known answer: one clean edge is untouched, one all-local edge is dropped, one mixed edge keeps only its
    shippable source, with that source's version, score and qualifiers."""
    from dig import web_audit
    from dig.web_entities import shippable_edges

    E = _edges([
        ["D1", "CAUSED_BY_GENE", "G1", "curated", 1.0, ["GenCC"], '{"GenCC": {"classifications": ["Definitive"]}}', ["v1"], [1.0]],
        ["D1", "METABOLITE_ASSOCIATED", "M1", "statistical", 0.9, ["HMDB"], '{"HMDB": {"x": 1}}', ["5.0"], [0.9]],
        ["D1", "HAS_DIAGNOSTIC_SIGNAL", "P1", "curated", 0.8, ["HPO", "LOINC:2.76"], '{"HPO": {"signal_class": "lab"}, "LOINC:2.76": {"code": "1-2"}}',
         ["2026", "2.76"], [0.4, 0.8]],
        ["D2", "GWAS_LOCUS", "G2", "statistical", 0.7, ["OpenTargets:gwas_credible_sets", "ctd"], "not json", ["26.03", "x"], [0.7, None]],
    ])
    out, stats = shippable_edges(E)
    assert stats == {"edges_in": 4, "edges_dropped": 1, "edges_stripped": 2, "by_source": {"HMDB": 1, "LOINC:2.76": 1, "ctd": 1}}
    assert out.columns == E.columns and out["object"].to_list() == ["G1", "P1", "G2"]          # order kept
    assert out.row(0) == E.row(0)
    p1 = out.row(1, named=True)
    assert p1["sources"] == ["HPO"] and p1["source_versions"] == ["2026"] and p1["source_scores"] == [0.4] and p1["score"] == 0.4
    assert json.loads(p1["qualifiers"]) == {"HPO": {"signal_class": "lab"}}
    g2 = out.row(2, named=True)
    assert g2["sources"] == ["OpenTargets:gwas_credible_sets"] and g2["score"] == 0.7 and g2["qualifiers"] is None
    # what is left passes the bundle audit's source rule
    m = web_audit.Matcher(web_audit.local_only())
    assert not any(m.source(s) for srcs in out["sources"] for s in srcs)
    # nothing to do: same frame back
    same, st = shippable_edges(out)
    assert same.equals(out) and st["edges_dropped"] == 0 and st["edges_stripped"] == 0 and st["by_source"] == {}
