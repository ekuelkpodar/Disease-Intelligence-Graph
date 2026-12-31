"""SSSOM export (roadmap R8.1): known answers on hand-made mapping tables. No project data needed."""
import polars as pl
import pytest

from dig import sssom

LABELS = {"MONDO:1": "disease one", "MONDO:2": "disease two", "MONDO:3": "disease three"}


def _icd():
    return pl.DataFrame({"icd": ["A00", "B01", "B01", "C02"], "mondo": ["MONDO:1", "MONDO:2", "MONDO:3", "MONDO:1"],
                         "match": ["exact", "narrower", "narrower", "exact"]})


def test_icd10_rows_are_not_called_exact_without_the_equivalence_index():
    df = sssom.icd10_mappings(_icd(), LABELS)
    got = {(s, p, o) for s, p, o in df.select("subject_id", "predicate_id", "object_id").iter_rows()}
    assert got == {("ICD10WHO:A00", "oboInOwl:hasDbXref", "MONDO:1"), ("ICD10WHO:C02", "oboInOwl:hasDbXref", "MONDO:1"),
                   ("ICD10WHO:B01", "skos:narrowMatch", "MONDO:2"), ("ICD10WHO:B01", "skos:narrowMatch", "MONDO:3")}
    assert df["object_label"].to_list().count("disease one") == 2
    assert set(df["mapping_justification"]) == {"semapv:UnspecifiedMatching"}


def test_icd10_rows_the_index_confirms_become_exact_matches():
    # the index holds A00 under the CM spelling and nothing for C02; a narrower row is never upgraded
    eq = {("ICD10CM:A00", "MONDO:1"), ("ICD10WHO:B01", "MONDO:2")}
    df = sssom.icd10_mappings(_icd(), LABELS, eq)
    pred = {(s, o): p for s, p, o in df.select("subject_id", "predicate_id", "object_id").iter_rows()}
    assert pred[("ICD10WHO:A00", "MONDO:1")] == "skos:exactMatch"
    assert pred[("ICD10WHO:C02", "MONDO:1")] == "oboInOwl:hasDbXref"
    assert pred[("ICD10WHO:B01", "MONDO:2")] == "skos:narrowMatch"
    assert sssom.check(df)["by_predicate"] == {"oboInOwl:hasDbXref": 1, "skos:exactMatch": 1, "skos:narrowMatch": 2}


def test_unknown_match_kind_and_route_raise():
    with pytest.raises(ValueError, match="unknown match kind"):
        sssom.icd10_mappings(pl.DataFrame({"icd": ["A00"], "mondo": ["MONDO:1"], "match": ["broader"]}), LABELS)
    with pytest.raises(ValueError, match="unknown bridge route"):
        sssom.bridge_mappings(pl.DataFrame({"xref": ["EFO:1"], "mondo_id": ["MONDO:1"], "route": ["guess"]}), LABELS)


def test_xref_and_bridge_mappings_and_counts():
    x = sssom.xref_mappings(pl.DataFrame({"prefix": ["OMIM", "DOID", "OMIM"], "xref": ["OMIM:100", "DOID:5", "OMIM:100"],
                                          "mondo_id": ["MONDO:1", "MONDO:1", "MONDO:1"]}), LABELS)
    assert x.height == 2 and set(x["predicate_id"]) == {"skos:exactMatch"} and set(x["subject_id"]) == {"MONDO:1"}
    st = sssom.check(x)
    assert st["rows"] == 2 and st["subjects"] == 1 and st["object_prefixes"] == {"DOID": 1, "OMIM": 1}
    b = sssom.bridge_mappings(pl.DataFrame({"xref": ["EFO:1", "EFO:2"], "mondo_id": ["MONDO:1", "MONDO:2"],
                                            "route": ["ot_obsolete_term", "ot_efo_dbxref"]}), LABELS)
    assert dict(b.select("subject_id", "predicate_id").iter_rows()) == {"EFO:1": "IAO:0100001", "EFO:2": "oboInOwl:hasDbXref"}


def test_check_rejects_an_unknown_prefix_a_non_curie_and_a_duplicate():
    good = sssom.icd10_mappings(_icd(), LABELS)
    with pytest.raises(ValueError, match="prefixes without an entry"):
        sssom.check(good.with_columns(pl.col("object_id").str.replace("MONDO:", "NOPE:")))
    with pytest.raises(ValueError, match="not CURIEs"):
        sssom.check(good.with_columns(pl.col("subject_id").str.replace(":", "_")))
    with pytest.raises(ValueError, match="duplicate"):
        sssom.check(pl.concat([good, good.head(1)]))
    with pytest.raises(ValueError, match="empty"):
        sssom.check(good.with_columns(pl.when(pl.col("object_id") == "MONDO:2").then(None).otherwise(pl.col("object_id")).alias("object_id")))


def test_written_file_reads_back_with_its_header_and_only_the_prefixes_it_uses(tmp_path):
    df = sssom.icd10_mappings(_icd(), LABELS)
    p = tmp_path / "x.sssom.tsv"
    st = sssom.write_sssom(df, p, {"mapping_set_id": "https://example.org/x", "license": "https://creativecommons.org/licenses/by/4.0/"})
    head, back = sssom.read_sssom(p)
    assert head["mapping_set_id"] == "https://example.org/x"
    assert set(head["curie_map"]) == {"ICD10WHO", "MONDO", "oboInOwl", "skos", "semapv"}
    assert head["curie_map"]["MONDO"] == "http://purl.obolibrary.org/obo/MONDO_"
    assert back.columns == sssom.COLUMNS and back.height == st["rows"] == 4
    assert back.select("subject_id", "predicate_id", "object_id").rows() == df.select("subject_id", "predicate_id", "object_id").rows()


def test_bioregistry_check_on_a_made_up_registry():
    reg = {"mondo": {"preferred_prefix": "MONDO", "uri_format": "http://purl.obolibrary.org/obo/MONDO_$1"},
           "orphanet": {"preferred_prefix": "Orphanet", "synonyms": ["ORPHA"], "uri_format": "https://example.org/orpha/$1",
                        "rdf_uri_format": "http://www.orpha.net/ORDO/Orphanet_$1"},
           "mesh": {"preferred_prefix": "MESH", "uri_format": "https://example.org/mesh/$1"}}
    pm = {"MONDO": sssom.PREFIX_MAP["MONDO"], "ORPHA": sssom.PREFIX_MAP["ORPHA"], "MESH": sssom.PREFIX_MAP["MESH"],
          "GARD": sssom.PREFIX_MAP["GARD"], "skos": sssom.PREFIX_MAP["skos"]}
    r = sssom.bioregistry_check(reg, pm)
    assert r["checked"] == 4 and r["found"] == 3 and r["not_found"] == ["GARD"]     # skos is not an identifier prefix
    assert r["different_spelling"] == ["ORPHA"]
    assert r["different_uri_prefix"] == ["MESH"]
    assert r["prefixes"]["ORPHA"]["bioregistry_prefix"] == "orphanet" and r["prefixes"]["ORPHA"]["uri_prefix_matches"]


def test_readme_says_when_the_registry_check_did_not_run():
    s = {"labels_from": "x", "bioregistry": None, "files": {
        "icd10_mondo.sssom.tsv": {"rows": 4, "subjects": 3, "objects": 3, "by_predicate": {"skos:narrowMatch": 2}, "equivalence_index_used": False},
        "mondo_xref.sssom.tsv": {"skipped": "needs data"}}}
    text = sssom.readme(s)
    assert "not run" in text and "not written" in text and "no ICD-10 row is written as `skos:exactMatch`" in text


def test_validation_record_counts_only_while_the_file_is_unchanged(tmp_path):
    import importlib.util
    import json
    from pathlib import Path

    from dig import sssom as sm
    spec = importlib.util.spec_from_file_location("validate_sssom", Path(__file__).parents[1] / "scripts" / "validate_sssom.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)                      # importable without sssom-py: the tool is imported inside main()
    f = tmp_path / "a.sssom.tsv"
    f.write_text('#mapping_date: "2026-01-01"\n#license: "x"\nsubject_id\tobject_id\nA:1\tB:1\n')
    d = sm.content_digest(f)
    assert d == script.content_digest(f)                 # the script and the module must hash alike
    f.write_text('#mapping_date: "2027-05-05"\n#license: "x"\nsubject_id\tobject_id\nA:1\tB:1\n')
    assert sm.content_digest(f) == d                     # a new date alone does not undo a validation
    assert "not validated" in sm.validation_sentence(sm.sssom_py_status(tmp_path, ["a.sssom.tsv"]))   # no record yet
    (tmp_path / "sssom_py.json").write_text(json.dumps({"tool": "sssom-py", "version": "9.9", "files": {"a.sssom.tsv": {
        "digest": d, "checks": {"JsonSchema": "passed", "Shacl": "not implemented in this version of the tool"}}}}))
    v = sm.sssom_py_status(tmp_path, ["a.sssom.tsv", "b.sssom.tsv"])
    text = sm.validation_sentence(v)
    assert v["files"]["a.sssom.tsv"]["current"] and "passes 1 of 1 checks (JsonSchema)" in text
    assert "does not implement Shacl" in text and "`b.sssom.tsv` was not validated" in text
    assert "not whether any mapping is right" in text
    f.write_text(f.read_text() + "A:2\tB:2\n")           # a row added after validation
    text = sm.validation_sentence(sm.sssom_py_status(tmp_path, ["a.sssom.tsv"]))
    assert "changed after it was validated" in text and "passes" not in text


def test_a_held_file_is_reported_with_its_size_and_not_written():
    from dig import sssom as sm
    assert "mondo_xref.sssom.tsv" in sm.HELD                  # held until its publication is decided
    text = sm.readme({"generated": "2026-12-31", "labels_from": "x", "bioregistry": None, "files": {
        "icd10_mondo.sssom.tsv": {"rows": 2, "subjects": 1, "objects": 2, "by_predicate": {"skos:exactMatch": 2}, "equivalence_index_used": True},
        "mondo_xref.sssom.tsv": {"skipped": "held, not written: " + sm.HELD["mondo_xref.sssom.tsv"], "rows_if_written": 1234}}})
    assert "| `mondo_xref.sssom.tsv` | not written |" in text and "It would hold 1,234 rows." in text
    assert "needs Ekue's decision" in text
