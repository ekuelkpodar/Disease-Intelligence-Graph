"""Roadmap R2 ingest on small synthetic tables with the real files' column names (no project data needed)."""
import polars as pl
import pytest

from dig.ingest import genetics_r2 as G

SYM = {"AAA": "ENSG00000000001", "BBB": "ENSG00000000002", "CCC": "ENSG00000000003"}


def _constraint_rows(rows):
    cols = ["gene", "gene_id", "transcript", "canonical", "mane_select", "lof.oe_ci.upper", "lof.pLI", "lof.oe",
            "mis.z_score", "syn.z_score", "constraint_flags"]
    return pl.DataFrame(rows, schema=cols, orient="row")


def test_constraint_keeps_one_ensembl_row_per_gene_and_prefers_mane_select():
    raw = _constraint_rows([
        ("AAA", "1", "NM_1.1", "true", "true", "0.10", "0.99", "0.05", "3.0", "0.1", "[]"),               # RefSeq row: dropped
        ("AAA", "ENSG00000000001", "ENST2", "true", "false", "0.90", "0.01", "0.7", "0.0", "0.0", "[]"),
        ("AAA", "ENSG00000000001", "ENST9", "false", "true", "0.20", "0.98", "0.1", "2.5", "0.2", "[]"),  # MANE Select wins
        ("BBB", "ENSG00000000002", "ENST5", "false", "false", "0.70", "0.10", "0.5", "1.0", "0.0", "[]"),
        ("BBB", "ENSG00000000002", "ENST3", "true", "false", None, None, None, None, None, '["no_exp_lof"]'),  # canonical wins
    ])
    out = G.constraint(raw, "v4.1")
    assert out["gene"].to_list() == ["ENSG00000000001", "ENSG00000000002"]
    assert out["transcript"].to_list() == ["ENST9", "ENST3"]
    assert out["loeuf"].to_list() == [0.20, None] and out["pli"].to_list() == [0.98, None]
    assert out["flags"].to_list() == [None, '["no_exp_lof"]']
    assert set(out["source"]) == {"gnomAD"} and set(out["source_version"]) == {"v4.1"}


def test_constraint_refuses_a_file_with_other_columns():
    with pytest.raises(ValueError, match="lof.oe_ci.upper"):
        G.constraint(pl.DataFrame({"gene": ["AAA"], "gene_id": ["ENSG00000000001"]}), "v4.1")


def test_tdl_takes_the_most_developed_level_per_gene():
    raw = pl.DataFrame({"uniprot_id": ["P1", "P2", "P3", "P4", "P5"],
                        "tdl": ["Tbio", "Tclin", "Tdark", "Tchem", "Tbio"],
                        "symbol": ["AAA", "AAA", "BBB", "ZZZ", "QQQ"],
                        "ensembl_id": ["ENSP1.2|ENSP2.1", "ENSP3.1", None, "ENSP4.1", None]})   # proteins, not genes
    acc = {"P1": "ENSG00000000001", "P4": "ENSG00000000009"}
    out = G.tdl(raw, acc, SYM, "pharos400")
    # AAA: P1 through its accession and P2 through its symbol are the same gene, Tclin wins. BBB: found through its
    # symbol. P4: the accession wins over an unknown symbol. P5: neither maps, so it is dropped.
    assert out.select("gene", "tdl", "uniprot").rows() == [("ENSG00000000001", "Tclin", "P2"),
                                                           ("ENSG00000000002", "Tdark", "P3"),
                                                           ("ENSG00000000009", "Tchem", "P4")]
    with pytest.raises(ValueError, match="unknown level"):
        G.tdl(raw.with_columns(pl.lit("Tnew").alias("tdl")), acc, SYM, "pharos400")


def _manifest(rows):
    return pl.DataFrame(rows, schema=["phenocode", "phenotype", "category", "num_cases", "num_controls"], orient="row")


def test_endpoints_record_the_first_release():
    r6 = pl.DataFrame([("E1", "one", "I", "8", "80")], schema=["phenocode", "name", "category", "n_cases", "n_controls"],
                      orient="row")                                    # R6 uses other column names
    ep = G.endpoints({"R6": r6, "R12": _manifest([("E1", "one", "I", "10", "100"), ("E3", "three", "I", "4", "50")]),
                      "R13": _manifest([("E1", "one", "I", "12", "110"), ("E2", "two", "II", "5", "90")])})
    # releases are ordered as given, oldest first: "R6" sorts after "R12" as text and must not be treated as newer
    assert ep.select("release", "phenocode", "num_cases", "first_release").rows() == [
        ("R6", "E1", 8, "R6"), ("R12", "E1", 10, "R6"), ("R12", "E3", 4, "R12"),
        ("R13", "E1", 12, "R6"), ("R13", "E2", 5, "R13")]


def _cs(rows):
    return pl.DataFrame([(t, "chr1:1-2", cid, "5.0", "3", good, "False", "1:1:A:T", "1e-9", "0.1", "0.5", "intron_variant", g)
                         for t, cid, good, g in rows], schema=list(G.CS_COLS), orient="row")


def test_new_pairs_are_good_sets_absent_from_the_older_release():
    old = G.credible_sets(_cs([("E1", "a", "True", "AAA"), ("E1", "b", "False", "BBB"), ("E3", "a", "True", "AAA")]), "R12", SYM)
    new = G.credible_sets(_cs([("E1", "a", "True", "AAA"),       # already in R12
                               ("E1", "b", "True", "BBB"),       # in R12 as a low-quality set: seen, so not new
                               ("E1", "c", "True", "CCC"),       # new
                               ("E1", "d", "False", "AAA"),
                               ("E1", "e", "True", "NOPE"),      # symbol does not map: no gene
                               ("E1", "f", "True", "NA"),        # intergenic lead variant: no symbol, no gene
                               ("E2", "a", "True", "AAA")]),     # endpoint has no R12 credible sets: not counted
                          "R13", SYM)
    assert new.filter(pl.col("symbol") == "NOPE")["gene"].to_list() == [None]
    assert new.filter(pl.col("cs_id") == "f").select("symbol", "gene").rows() == [(None, None)]
    assert new["good_cs"].sum() == 6 and new["p"].to_list()[0] == pytest.approx(1e-9)
    assert G.new_pairs(pl.concat([old, new]), "R12").rows() == [("E1", "ENSG00000000003")]


def test_burden_file_with_a_ragged_tail_is_read(tmp_path, monkeypatch):
    d = tmp_path / "R13"
    d.mkdir()
    (d / "finngen_R13_sig.txt").write_text(
        "PHENO\tGENE\tCHROM\tGENE_BETA\tGENE_MLOGP\tTOP_VAR_MLOGP\tVAR1,MLGOP1,BETA1,AF1,VAR2...\n"
        "E1\tAAA\t11\t4.5\t98.5\t0.2\tchr11_1_G_A,0.2,0.1,0.001\n"
        "E2\tNOPE\t1\t0.5\t3.2\t1.0\tchr1_1_C_A,0.1,-0.05,0.0008,chr1_2_G_T,1.4,0.3,0.0007\n")
    monkeypatch.setattr(G, "FINNGEN_RAW", tmp_path)
    out = G.burden_hits(G.read_burden("R13"), "R13", SYM)
    assert out.select("phenocode", "gene", "beta", "mlogp").rows() == [("E1", "ENSG00000000001", 4.5, 98.5),
                                                                       ("E2", None, 0.5, 3.2)]
    assert G.read_burden("R6") is None                                           # a release without a hit list
