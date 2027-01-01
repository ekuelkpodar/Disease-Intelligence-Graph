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
    assert all("new" not in r and "few" not in r for r in out["rows"]) and "connectivity" not in out      # an older benchmark file
    s = bench["splits"]["zero_shot_disease"]
    s["novelty"] = {"popularity": {"new": {"diseases": 40, "median_auroc": 0.5, "ci": [0.5, 0.5]}, "above_chance_on_new": False},
                    "a": {"new": {"diseases": 38, "median_auroc": 0.61234, "ci": [0.55, 0.66]}, "above_chance_on_new": True},
                    "b@huri": {"new": {"diseases": 3, "median_auroc": 0.9, "ci": [0.8, 1.0]}, "above_chance_on_new": False,
                               "too_few_diseases_on_new": True},
                    "c": {"new": {"diseases": 0}, "above_chance_on_new": False}}
    s["studied"] = {"min_diseases_ahead": 10, "scorers": {
        "a": {"few": {"diseases": 30, "vs_reference": {"diseases": 30, "median_diff": 0.0412, "ci": [0.01, 0.07], "ahead": True, "too_few_diseases": False}}},
        "b@huri": {"few": {"diseases": 4, "vs_reference": {"diseases": 4, "median_diff": 0.2, "ci": [0.1, 0.3], "ahead": False, "too_few_diseases": True}}},
        "c": {"few": {"diseases": 0}}, "popularity": {"few": {"diseases": 30}}}}
    s["connectivity"] = {"sets": 3, "mostly_connected": 2, "fully_connected": 1, "share_mostly_connected": 2 / 3, "share_fully_connected": 1 / 3}
    out = W.benchmark_payload(bench)["splits"][0]
    by = {r["scorer"]: r for r in out["rows"]}
    assert by["a"]["new"] == [38, 0.612, 0.55, 0.66, "above"] and by["popularity"]["new"] == [40, 0.5, 0.5, 0.5, "not_above"]
    assert by["b@huri"]["new"] == [3, 0.9, 0.8, 1.0, "too_few"] and "new" not in by["c"]
    assert by["a"]["few"] == [30, 0.041, 0.01, 0.07, "ahead"] and by["b@huri"]["few"][4] == "too_few"
    assert "few" not in by["c"] and "few" not in by["popularity"]
    assert out["connectivity"] == {"sets": 3, "mostly": 2, "fully": 1} and out["minAhead"] == 10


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


def _lifecourse_inputs():
    """Four age layers, synthetic codes. Community 1: X01, X02, X03 (ages 0-9 to 20-29; X03 joins at 10-19 and
    moves to community 2 at 20-29). Community 2: Y01, Y02 always, plus X03 at 20-29 and 30-39. Community 9: Z01
    alone at 30-39 (below min_codes). Y02 is absent from the 10-19 layer."""
    rows = [("X01", "0-9", 1), ("X02", "0-9", 1), ("X01", "10-19", 1), ("X02", "10-19", 1), ("X03", "10-19", 1),
            ("X01", "20-29", 1), ("X02", "20-29", 1), ("X03", "20-29", 2), ("X03", "30-39", 2),
            ("Y01", "0-9", 2), ("Y02", "0-9", 2), ("Y01", "10-19", 2), ("Y01", "20-29", 2), ("Y02", "20-29", 2),
            ("Y01", "30-39", 2), ("Y02", "30-39", 2), ("Z01", "30-39", 9)]
    comm = pl.DataFrame(rows, schema=["icd", "age", "community"], orient="row")
    stats = {"source": "synthetic", "ages": ["0-9", "10-19", "20-29", "30-39"], "omega": 1.0, "min_span": 3, "min_codes": 3,
             "seeds": 5, "sex_specific": {"run": False, "reason": "no raw tables"}, "genetic": {"run": True},
             "multilayer": {"codes": 6, "state_nodes": 17, "communities": 3, "communities_reported": 2, "trajectories": 2,
                            "codes_in_more_than_one_community": 0.2, "seed_ari_mean": 0.9, "seed_ari_min": 0.8,
                            "intra_edges_per_age": [2, 3, 4, 2]}}
    return comm, stats


def test_lifecourse_payload_known_answer():
    comm, stats = _lifecourse_inputs()
    p = W.lifecourse_payload(comm, stats, {"X01": "synthetic disease one"}, {"X01": "MONDO:9990001"})
    assert p["ages"] == stats["ages"] and p["not_run"] == {"sex_specific": "no raw tables"}
    assert p["codes"][0] == ["X01", "synthetic disease one", "MONDO:9990001", [1, 1, 1, -1]]
    by = {c[0]: c[3] for c in p["codes"]}
    assert by["X03"] == [-1, 1, 2, 2] and by["Y02"] == [2, -1, 2, 2] and by["Z01"] == [-1, -1, -1, 9]
    assert p["codes"][2][1] == "X03" and p["codes"][2][2] is None                   # no label: the code itself
    # communities with >= 3 distinct codes, largest first (tie broken by id); community 9 has one code
    assert p["communities"] == [{"id": 1, "codes": 3, "per_age": [2, 3, 2, 0], "run": 3, "trajectory": True},
                                {"id": 2, "codes": 3, "per_age": [2, 1, 3, 3], "run": 4, "trajectory": True}]
    assert p["stats"]["trajectories"] == 2 and p["stats"]["pairs_per_age"] == [2, 3, 4, 2]   # copied, not recomputed
    assert W._longest_run([True, False, True, True, False]) == 2


def _replication():
    """Synthetic second-country report in the shape of comorbidity_replication.json."""
    counts = lambda rep, lis, pairs: {"reproduced": rep, "listed": lis, "pairs": pairs, "not_listed": pairs - lis,
                                      "reproduced_share_of_listed": rep / lis}
    return {"sources": {"westergaard": "synthetic table"}, "not_done": ["age layers"],
            "pairs": {"westergaard": {"all_significant": counts(30, 40, 100), "danish_pairs_not_austrian": counts(20, 40, 40),
                                      "austrian_vs_not": {"odds_ratio": 3.0}, "size_rank_correlation": {"spearman": 0.456}}},
            "communities": {"communities": 3, "testable": 2, "reproduced": 1, "reproduced_strict": 1, "min_listed": 10, "q_max": 0.05,
                            "rows": [{"community": 1, "listed": 20, "reproduced": 18, "testable": True, "is_reproduced": True,
                                      "strict": {"q": 0.4}},
                                     {"community": 2, "listed": 15, "reproduced": 6, "testable": True, "is_reproduced": False,
                                      "strict": {"q": 0.01}},
                                     {"community": 9, "listed": 0, "reproduced": 0, "testable": False}]}}


def test_lifecourse_replication_block_copies_the_report_and_is_optional():
    comm, stats = _lifecourse_inputs()
    assert "replication" not in W.lifecourse_payload(comm, stats)                   # no report, no block
    r = W.lifecourse_payload(comm, stats, replication=_replication())["replication"]
    assert r["country"] == "Denmark" and r["source"] == "synthetic table" and r["not_done"] == ["age layers"]
    assert r["pairs"] == {"austrian": 100, "listed": 40, "reproduced": 30, "share": 0.75, "not_listed_share": 0.6,
                          "comparison_share": 0.5, "odds_ratio": 3.0, "size_rank_correlation": 0.46}
    assert r["communities"] == {"all": 3, "testable": 2, "reproduced": 1, "reproduced_strict": 1, "min_listed": 10}
    assert sum(v[3] for v in r["by_community"].values()) == r["communities"]["reproduced_strict"]   # flags agree with the count
    assert r["by_community"] == {"1": [20, 18, "reproduced", False], "2": [15, 6, "not_reproduced", True],
                                 "9": [0, 0, "not_testable", False]}


def test_novelty_payload_is_an_allow_list_and_drops_an_empty_level_column():
    df = pl.DataFrame({"drug": ["CHEMBL1", "CHEMBL2"], "disease": ["MONDO:1", "MONDO:2"], "n_targets": [2, 1], "n_targets_with_papers": [2, 0],
                       "target_papers_median": [30.0, None], "target_pct_median": [0.41234, None], "least_studied_target": ["ENSG1", None],
                       "least_studied_papers": [10, None], "least_studied_pct": [0.0, None], "n_targets_understudied": [1, 0],
                       "disease_papers": [100, None], "disease_pct": [0.98765, None], "n_targets_with_tdl": [None, None],
                       "tdl_counts": pl.Series([None, None], dtype=pl.List(pl.Int64)), "trial_failed": [True, False]})
    out = W.novelty_payload(df, {"ENSG1": "IL5"}, {"hypotheses": 2, "target_pct_median": {"median": 0.41234}, "all_targets_above_median_gene": 0,
                                                   "hypotheses_with_target_papers": 1})
    assert out["cols"] == ["drug", "disease", "nT", "medPapers", "medPct", "least", "leastPapers", "leastPct", "nUnder", "disPapers", "disPct"]
    assert out["rows"][0] == ["CHEMBL1", "MONDO:1", 2, 30.0, 0.412, ["ENSG1", "IL5"], 10, 0.0, 1, 100, 0.988]
    assert out["rows"][1] == ["CHEMBL2", "MONDO:2", 0, None, None, None, None, None, 0, None, None]
    assert out["meta"] == {"hasTdl": False, "hypotheses": 2, "medPct": 0.412, "allAboveMedian": 0, "withTargetPapers": 1}
    with_tdl = W.novelty_payload(df.with_columns(pl.Series("tdl_counts", [[0, 0, 0, 2], None], dtype=pl.List(pl.Int64))), {})
    assert with_tdl["cols"][-1] == "tdl" and with_tdl["rows"][0][-1] == [0, 0, 0, 2] and with_tdl["meta"] == {"hasTdl": True}


def test_enrichment_payload_orders_caps_and_reindexes_links():
    """Three enriched pathways, cap of two: the two strongest are drawn, the link to the third is dropped, the
    kept link points at the right node positions, and the total still says three."""
    rows = [{"pathway": "R:3", "name": "third", "size": 20, "overlap": 3, "expected": 0.5, "q": 0.04, "cluster": 1, "genes": ["g9"]},
            {"pathway": "R:1", "name": "first", "size": 10, "overlap": 8, "expected": 0.8, "q": 1.234e-9, "cluster": 0,
             "genes": ["g1", "g2"], "gene_names": ["AAA", "BBB"]},
            {"pathway": "R:2", "name": None, "size": 12, "overlap": 5, "expected": 0.96, "q": 0.001, "cluster": 0, "genes": ["g1"]}]
    links = [{"a": "R:1", "b": "R:2", "coef": 0.6666, "shared": 4}, {"a": "R:2", "b": "R:3", "coef": 0.5, "shared": 3}]
    p = W.enrichment_payload(rows, links, {"genes_in_universe": 30, "clusters": 2}, {"q_max": 0.05}, top=2)
    assert p["pathways"] == 3 and p["genes"] == 30 and p["groups"] == 2 and p["rules"] == {"q_max": 0.05}
    assert p["nodes"] == [["R:1", "first", 10, 8, 0.8, 1.2e-9, 0, ["AAA", "BBB"]], ["R:2", "R:2", 12, 5, 0.96, 0.001, 0, ["g1"]]]
    assert p["links"] == [[0, 1, 0.67]]


def test_enrichment_q_is_never_rounded_up_to_the_threshold_or_down_to_zero():
    from dig.web_v3 import _q
    assert _q(0.0123, 0.05) == 0.012 and _q(0.0296, 0.05) == 0.03 and _q(1.96e-7, 0.05) == 2e-07      # to nearest
    assert _q(0.0496, 0.05) == 0.0496 and _q(0.04999, 0.05) == 0.04999                              # not shown as 0.05
    assert _q(0.0496) == 0.05 and _q(0.05, 0.05) == 0.05
    assert _q(0.0) > 0 and _q(1e-320) > 0


def test_enrichment_payload_for_a_tested_disease_with_nothing_enriched():
    from dig.web_v3 import enrichment_payload
    p = enrichment_payload([], [], {"genes_in_universe": 12, "pathways": 0, "clusters": 0}, {"q_max": 0.05})
    assert p == {"rules": {"q_max": 0.05}, "genes": 12, "pathways": 0, "groups": 0, "nodes": [], "links": []}


def test_enrichment_report_sentence_follows_the_sign_and_size_of_the_correlation():
    from dig.v3.index import enrichment_attention
    assert "could not be compared" in enrichment_attention(None)
    assert "+0.71" in enrichment_attention(0.71) and "get more enriched pathways" in enrichment_attention(0.71)
    assert "tend to get more" in enrichment_attention(0.4)
    assert "does not follow" in enrichment_attention(0.05) and "does not follow" in enrichment_attention(-0.2)
    neg = enrichment_attention(-0.87)
    assert "-0.87" in neg and "fewer enriched pathways" in neg and "get more enriched" not in neg
    assert all("whatever its biology" not in enrichment_attention(r) for r in (0.9, 0.4, 0.0, -0.9))


def test_module_rows_copies_the_table_in_a_fixed_order_and_never_rounds_fdr_to_zero():
    from dig.web_v3 import module_rows
    df = pl.DataFrame({"network": ["huri", "string", "string", "other"], "null": ["degree", "degree+literature", "degree", "degree"],
                       "disease": ["D1", "D1", "D1", "D1"], "n_genes": [50, 90, 90, 9], "lcc": [4, 30, 30, 1],
                       "z": [0.4567, 3.5788, 6.2136, 1.0], "p_empirical": [0.3, 0.005, 0.005, 0.5], "p": [0.3, 1e-4, 1e-10, 0.5],
                       "fdr": [0.4784, 0.000402, 6.8959e-10, 0.5]})
    assert module_rows(df) == {"D1": [["string", "degree", 90, 30, 6.21, 6.9e-10], ["string", "degree+literature", 90, 30, 3.58, 0.000402],
                                      ["huri", "degree", 50, 4, 0.46, 0.478]]}
    z = module_rows(df.with_columns(pl.lit(0.0).alias("fdr")))["D1"][0][5]
    assert z > 0
    # 0.04996 would round to 0.05 and stop being "below 0.05": it is kept as it is
    assert module_rows(df.with_columns(pl.lit(0.04996).alias("fdr")))["D1"][0][5] == 0.04996
