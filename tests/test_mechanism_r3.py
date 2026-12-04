"""Roadmap R3 ingests (DepMap, SynLethDB, Repurposing Hub) on small synthetic tables with known answers."""
import numpy as np
import polars as pl
import pytest

from dig.ingest import mechanism_r3 as m

ENTREZ = {"1": "ENSG01", "2": "ENSG02", "3": "ENSG03", "4": "ENSG03"}


def test_dependency_known_values():
    cols = ["A (1)", "B (2)", "C (3)", "C2 (4)", "NOMAP (99)"]
    X = np.array([[-1.0, 0.1, -0.6, np.nan, -2.0],
                  [-1.2, 0.0, -0.4, np.nan, -2.0],
                  [-0.8, np.nan, 0.0, -0.9, -2.0],
                  [-1.0, -0.6, 0.2, np.nan, -2.0]], dtype=np.float32)
    d = m.dependency(cols, X, ENTREZ, {"A (1)"}, "t")
    assert d["gene"].to_list() == ["ENSG01", "ENSG02", "ENSG03"]          # the unmapped column is dropped
    a, b, c = d.to_dicts()
    assert (a["n_lines"], a["share_dependent"], a["common_essential"]) == (4, 1.0, True)
    assert a["median_effect"] == pytest.approx(-1.0)
    assert (b["n_lines"], b["common_essential"]) == (3, False) and b["share_dependent"] == pytest.approx(1 / 3)
    # two Entrez genes on one Ensembl gene: the one screened in more lines is kept
    assert (c["symbol"], c["n_lines"]) == ("C", 4) and c["share_dependent"] == pytest.approx(0.25)
    assert set(d["source"]) == {"DepMap"}


def test_dependency_rejects_other_headers():
    with pytest.raises(ValueError, match="SYMBOL"):
        m.dependency(["ENSG01", "ENSG02"], np.zeros((1, 2), dtype=np.float32), ENTREZ, set(), "t")


def test_read_gene_effect_and_essentials(tmp_path):
    p = tmp_path / "ge.csv"
    p.write_text(",A (1),B (2)\nACH-1,-1.0,\nACH-2,0.5,0.25\n")
    cols, X = m.read_gene_effect(p)
    assert cols == ["A (1)", "B (2)"] and X.shape == (2, 2) and np.isnan(X[0, 1]) and X[1, 1] == 0.25
    e = tmp_path / "ce.csv"
    e.write_text("Essentials\nA (1)\n")
    assert m.read_essentials(e) == {"A (1)"}


def _sl(rows):
    cols = ["x:START_ID", "y:END_ID", "x_name", "y_name", "rel_source", "cell_line", "pubmed_id", "cancer"]
    return pl.DataFrame(rows, schema=cols, orient="row")


def test_synthetic_lethality_keeps_predictions_apart():
    raw = _sl([("1", "2", "A", "B", "CRISPR/CRISPRi", "HeLa;A549", "11", "Cervical"),
               ("2", "1", "B", "A", "Computational Prediction", "", "12", ""),       # same pair, other order
               ("1", "3", "A", "C", "Text Mining", "", "13", ""),
               ("2", "3", "B", "C", "Computational Prediction|Daisy", "", "14", ""),
               ("3", "4", "C", "C2", "GenomeRNAi", "", "15", ""),                    # both map to one gene: dropped
               ("1", "99", "A", "X", "GenomeRNAi", "", "16", "")])                   # no Ensembl gene: dropped
    main, pred, st = m.synthetic_lethality(raw, ENTREZ, "t")
    assert main.select("gene_a", "gene_b", "evidence_type").rows() == [("ENSG01", "ENSG02", "statistical"),
                                                                       ("ENSG01", "ENSG03", "text_mined")]
    first = main.row(0, named=True)
    assert first["methods"] == "CRISPR/CRISPRi;Computational Prediction" and first["n_pubmed"] == 2
    assert first["cancers"] == "Cervical" and first["n_cell_lines"] == 2
    assert pred.select("gene_a", "gene_b", "methods").rows() == [("ENSG02", "ENSG03", "Computational Prediction;Daisy")]
    assert "predicted" not in set(main["evidence_type"])
    assert st["pairs_by_evidence"] == {"curated": 0, "statistical": 1, "text_mined": 1, "predicted": 1}
    assert st["rows_without_both_genes"] == 2 and st["pairs_with_a_cancer"] == 1


def test_synthetic_lethality_unknown_evidence_raises():
    with pytest.raises(ValueError, match="without a mapping"):
        m.synthetic_lethality(_sl([("1", "2", "A", "B", "Tea Leaves", "", "", "")]), ENTREZ, "t")
    with pytest.raises(ValueError, match="not found"):
        m.synthetic_lethality(pl.DataFrame({"x": ["1"]}), ENTREZ, "t")


def test_every_evidence_kind_maps_to_a_dig_evidence_type():
    assert set(m.EVIDENCE.values()) <= {"curated", "statistical", "text_mined", "predicted"}
    assert m.EVIDENCE["Computational Prediction"] == "predicted" and m.EVIDENCE["Text Mining"] == "text_mined"


def test_repurposing_hub():
    raw = pl.DataFrame({"pert_iname": ['"Aspirin"', "newdrug", "olddrug"],
                        "clinical_phase": ["Launched", "Phase 1/Phase 2", "Withdrawn"],
                        "moa": ["cyclooxygenase inhibitor", None, "x"], "target": ["PTGS1|PTGS2|NOPE", None, "PTGS1"],
                        "disease_area": ["rheumatology", None, None], "indication": ["pain", None, None]})
    df, st = m.repurposing_hub(raw, {"aspirin": "CHEMBL25"}, {"PTGS1": "ENSG01", "PTGS2": "ENSG02"})
    a, n, o = df.to_dicts()
    assert (a["drug"], a["phase"], a["withdrawn"], a["targets"], a["n_target_symbols"]) == ("CHEMBL25", 4.0, False, ["ENSG01", "ENSG02"], 3)
    assert (n["drug"], n["phase"], n["targets"]) == (None, 1.5, [])
    assert o["withdrawn"] is True
    assert st == {"local_only": True, "drugs": 3, "matched_to_a_dig_drug": 1, "launched": 1, "with_a_mechanism": 2,
                  "with_a_mapped_target": 2}
    with pytest.raises(ValueError, match="phases"):
        m.repurposing_hub(raw.with_columns(pl.lit("Phase 9").alias("clinical_phase")), {}, {})


def test_repurposing_hub_is_local_only():
    from dig import store
    assert "repurposing_hub" in store.RESTRICTED and "RepurposingHub" in store.LOCAL_ONLY_EDGE_SOURCES


def test_strongest_evidence_wins():
    raw = _sl([("1", "2", "A", "B", "Text Mining;High Throughput|Low Throughput", "", "", ""),
               ("1", "3", "A", "C", "Synlethality", "", "", "")])
    main, pred, _ = m.synthetic_lethality(raw, ENTREZ, "t")
    assert main["evidence_type"].to_list() == ["curated", "text_mined"] and pred.height == 0
