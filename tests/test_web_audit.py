"""Known-answer tests for the web bundle audit: a small synthetic bundle with planted local-only content."""
import gzip
import json

from dig import web_audit as A

NAMES = ("HMDB", "CTD", "FooDB", "LOINC", "HuRI", "Deng", "ClinicalTrials")


def _write(root, rel, obj, gz=False):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(obj).encode()
    p.write_bytes(gzip.compress(raw) if gz else raw)


def _clean(root):
    row = ["ENSG1", "CTDSP1", "ASSOCIATED_WITH", "curated", 0.9, ["GenCC", "OpenTargets:gwas_credible_sets"], None]
    _write(root, "e/disease/MONDO_1.json.gz", {"id": "MONDO:1", "name": "dengue disease", "genes": [row]}, gz=True)
    _write(root, "meta.json", {"caveats": ["FooDB (non-commercial) and CTD (no redistribution) are used on the build machine only."],
                               "networks": ["string", "huri"], "foodsIncluded": False})
    (root / "sab.bin").write_bytes(b"\x00\x01")


def test_clean_bundle_passes_and_reports_what_it_did_not_inspect(tmp_path):
    _clean(tmp_path)
    r = A.audit(tmp_path, NAMES)
    assert r["clean"] and r["failing_findings"] == 0
    assert r["files_scanned"] == 2 and r["files_not_inspected"] == 1 and r["not_inspected"] == ["sab.bin (not JSON, not inspected)"]
    # a gene symbol that starts with a source name (CTDSP1) and a disease called dengue are not findings;
    # prose and a bare label are counted, but do not fail
    assert r["findings"] == {"label": {"HuRI": 1}, "mention": {"FooDB": 1}}


def test_every_planted_kind_is_found(tmp_path):
    _clean(tmp_path)
    _write(tmp_path, "e/disease/MONDO_2.json.gz", {"molecules": [
        ["CHEBI:1", "water", "METABOLITE_ASSOCIATED", "statistical", 0.5, ["HMDB:5.0"], None],            # edge_source
        ["HMDB:HMDB0000001", "x", "METABOLITE_ASSOCIATED", "curated", None, ["hmdb"], None]]}, gz=True)   # edge_source + identifier
    _write(tmp_path, "e/phenotype/HP_1.json", {"loinc": ["1234-5"], "name": "p"})                          # field
    _write(tmp_path, "v2/foods.json", {"foodsIncluded": True, "rows": [{"source": "CTD", "id": "x"}]})    # flag + source_field
    _write(tmp_path, "v3/trials.json", {"note": "failed in NCT01234567"})                                  # identifier
    _write(tmp_path, "foodb/list.json", [1, 2])                                                            # file_name
    r = A.audit(tmp_path, NAMES)
    assert not r["clean"]
    f = r["findings"]
    assert f["edge_source"] == {"HMDB": 2}
    assert f["identifier"] == {"ClinicalTrials": 1, "HMDB": 1}
    assert f["field"] == {"LOINC": 1}
    assert f["flag"] == {"FooDB": 1}
    assert f["source_field"] == {"CTD": 1}
    assert f["file_name"] == {"FooDB": 1}
    assert r["failing_findings"] == 8 and r["files_with_failing_findings"] == 5
    assert set(r["failing_files"]) == {"e/disease/MONDO_2.json.gz", "e/phenotype/HP_1.json", "v2/foods.json",
                                       "v3/trials.json", "foodb/list.json"}


def test_unreadable_file_is_not_clean_and_main_exit_codes(tmp_path, capsys):
    assert A.main([str(tmp_path / "missing")]) == 2
    _clean(tmp_path)
    (tmp_path / "broken.json.gz").write_bytes(b"not gzip")
    r = A.audit(tmp_path, NAMES)
    assert r["files_unreadable"] == 1 and not r["clean"]
    (tmp_path / "broken.json.gz").unlink()
    assert A.main([str(tmp_path)]) == 0                      # uses the real list from dig/store.py
    _write(tmp_path, "x.json", {"sources": ["DisGeNET"]})
    assert A.main([str(tmp_path)]) == 1
    assert "NOT CLEAN" in capsys.readouterr().out


def test_audit_list_covers_every_restricted_edge_source():
    from dig.store import RESTRICTED
    assert {v for v in RESTRICTED.values() if v} <= set(A.local_only())
