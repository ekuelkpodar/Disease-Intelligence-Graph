"""Known-answer tests for the release manifest: synthetic bundles in tmp_path, no project data, no network."""
import gzip
import json

import polars as pl
import pytest

from dig import release as R
from dig.digest import ordering_digest

NOW = "2026-12-23T00:00:00Z"
IDS = ["MONDO:1", "MONDO:2", "MONDO:3"]


def _write(root, rel, obj, gz=True):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(obj).encode()
    p.write_bytes(gzip.compress(raw, mtime=0) if gz else raw)


def _bundle(root, ids=IDS, layer_digest=None):
    _write(root, "v4/diseases.json.gz", {"ids": ids, "names": ["a", "b", "c"]})
    _write(root, "v4/layers/genes.json.gz", {"key": "genes", "ids_digest": layer_digest or ordering_digest(ids), "nbr": [[1], [0], []]})
    _write(root, "v4/registry.json.gz", {"generated": "2026-12-18", "synthetic": True, "diseases": len(ids),
                                         "layers": [{"key": "genes", "withData": 2}],
                                         "coverage": {"network_layers": 1}, "participation": {"mean": 0.5}})
    row = ["ENSG1", "G1", "ASSOCIATED_WITH", "curated", 0.9, ["GenCC"], None]
    _write(root, "e/disease/MONDO_1.json.gz", {"id": "MONDO:1", "genes": [row]})
    _write(root, "meta.json", {"built": "2026-12-03", "sources": {"mondo": "v2026-11-03"}}, gz=False)
    return root


def test_manifest_is_deterministic_and_describes_the_bundle(tmp_path):
    a, b = _bundle(tmp_path / "a"), _bundle(tmp_path / "b")
    ma, mb = R.build_manifest(a, tmp_path, NOW), R.build_manifest(b, tmp_path, NOW)
    assert ma == mb and len(ma["release_id"]) == 16
    assert ma["schema_version"] == R.SCHEMA_VERSION and ma["created"] == NOW
    assert ma["build_commit"] == "unknown" and ma["dirty"] is None          # tmp_path is not a git repository
    assert [x["path"] for x in ma["artifacts"]] == ["e/disease/MONDO_1.json.gz", "meta.json", "v4/diseases.json.gz",
                                                    "v4/layers/genes.json.gz", "v4/registry.json.gz"]
    assert all(x["bytes"] == (a / x["path"]).stat().st_size and len(x["sha256"]) == 64 for x in ma["artifacts"])
    assert ma["entity_ordering"] == {"file": "v4/diseases.json.gz", "diseases": 3, "digest": ordering_digest(IDS)}
    assert ma["compatible"]["ids_digest_files"] == {"v4/layers/genes.json.gz": True} and ma["compatible"]["v4_files"] == 3
    assert ma["licensing"]["status"] == "clean" and ma["licensing"]["files_scanned"] == 5
    assert "HMDB" in ma["licensing"]["sources_checked"]
    # coverage is copied from the registry, never recomputed
    assert ma["coverage"]["coverage"] == {"network_layers": 1} and ma["coverage"]["layers_with_data"] == {"genes": 2}
    assert ma["coverage"]["participation"] == {"mean": 0.5} and ma["coverage"]["synthetic"] is True
    assert ma["bundle_meta"] == {"built": "2026-12-03", "sources": {"mondo": "v2026-11-03"}}
    assert ma["benchmarks"] == {"v3": None, "v4": None}                     # no reports under tmp_path
    keys = {m["key"] for m in ma["models"]}
    assert "pubmedbert" in keys and "hashing-fixture" not in keys           # the synthetic provider is left out
    mondo = next(s for s in ma["sources"] if s["key"] == "mondo")
    assert mondo["license"] == "CC BY 4.0" and mondo["status"] == "ok" and "redistribute" in mondo
    assert ma["limits"] and R.validate(ma, a) == []


def test_sources_and_benchmarks_are_read_from_the_repo_given(tmp_path):
    repo = tmp_path / "repo"
    (repo / "reports/v4").mkdir(parents=True)
    (repo / "reports/v4/benchmark.json").write_text(json.dumps({"generated": "2026-12-18T08:38:53+00:00"}))
    (repo / "sources.yaml").write_text("toy:\n  name: Toy\n  license: CC0\n  status: ok\n  version: 2026-01-02\n"
                                       "rejected: [a, b]\n")
    m = R.build_manifest(_bundle(tmp_path / "b"), repo, NOW)
    assert m["sources"] == [{"key": "toy", "name": "Toy", "version": "2026-01-02", "license": "CC0", "status": "ok",
                             "redistribute": None, "commercial": None, "bundle": None, "approved": None}]
    assert m["benchmarks"]["v3"] is None
    assert m["benchmarks"]["v4"]["generated"] == "2026-12-18T08:38:53+00:00" and len(m["benchmarks"]["v4"]["id"]) == 64


def test_one_changed_byte_changes_the_release_id_and_is_reported(tmp_path):
    b = _bundle(tmp_path / "b")
    m = R.write_manifest(b, tmp_path, NOW)
    assert (b / "release.json").is_file() and json.loads((b / "release.json").read_text()) == m
    assert R.validate(m, b) == []                       # the manifest itself is not an artifact
    p = b / "meta.json"
    raw = bytearray(p.read_bytes())
    raw[-2] ^= 1
    p.write_bytes(bytes(raw))
    assert R.build_manifest(b, tmp_path, NOW)["release_id"] != m["release_id"]
    assert R.validate(m, b) == ["changed file: meta.json does not match the manifest's SHA-256"]


def test_missing_and_extra_files_and_unknown_schema_are_reported(tmp_path):
    b = _bundle(tmp_path / "b")
    m = R.build_manifest(b, tmp_path, NOW)
    (b / "meta.json").unlink()
    _write(b, "v2/new.json", {"x": 1}, gz=False)
    problems = R.validate({**m, "schema_version": "dig-release/99"}, b)
    assert any(p.startswith("unknown schema version") for p in problems)
    assert "missing file: meta.json is in the manifest and not in the bundle" in problems
    assert "extra file: v2/new.json is in the bundle and not in the manifest" in problems


def test_an_empty_bundle_is_refused(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    m = R.build_manifest(empty, tmp_path, NOW)
    assert m["release_id"] is None and m["licensing"]["status"] == "unverified"
    assert any("an empty bundle is not a release" in p for p in R.validate(m, empty))
    with pytest.raises(R.ReleaseError, match="empty bundle"):
        R.write_manifest(empty, tmp_path, NOW)
    assert list(empty.iterdir()) == []
    assert R.main(["manifest", "--bundle", str(empty)]) == 2 and R.main(["validate", "--bundle", str(tmp_path / "no")]) == 2


def test_a_planted_local_only_source_stops_the_manifest_and_nothing_is_written(tmp_path):
    b = _bundle(tmp_path / "b")
    _write(b, "e/disease/MONDO_2.json.gz", {"molecules": [
        ["CHEBI:1", "water", "METABOLITE_ASSOCIATED", "statistical", 0.5, ["HMDB:5.0"], None]]})
    before = sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file())
    with pytest.raises(R.ReleaseError) as e:
        R.write_manifest(b, tmp_path, NOW)
    assert any("licensing is not clean" in p for p in e.value.problems)
    assert sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file()) == before
    m = R.build_manifest(b, tmp_path, NOW)
    assert m["licensing"]["status"] == "not_clean" and m["licensing"]["failing_files"] == {
        "e/disease/MONDO_2.json.gz": {"edge_source": 1}}
    assert "water" not in json.dumps(m["licensing"])          # kinds and file names only, never the values found
    assert R.main(["manifest", "--bundle", str(b)]) == 1 and not (b / "release.json").exists()


def test_an_audit_that_inspected_nothing_is_unverified_not_clean(tmp_path):
    b = tmp_path / "b"
    b.mkdir()
    (b / "sab.bin").write_bytes(b"\x00\x01")
    m = R.build_manifest(b, tmp_path, NOW)
    assert m["licensing"]["status"] == "unverified" and m["licensing"]["files_scanned"] == 0
    assert any("licensing is unverified" in p for p in R.validate(m, b))
    with pytest.raises(R.ReleaseError):
        R.write_manifest(b, tmp_path, NOW)
    assert not (b / "release.json").exists()


def test_a_v4_file_built_on_another_ordering_is_reported(tmp_path):
    b = _bundle(tmp_path / "b", layer_digest=ordering_digest(list(reversed(IDS))))
    m = R.build_manifest(b, tmp_path, NOW)
    assert m["compatible"]["ids_digest_files"] == {"v4/layers/genes.json.gz": False}
    problems = R.validate(m, b)
    assert len(problems) == 1 and "v4/layers/genes.json.gz carries an ids_digest" in problems[0]
    with pytest.raises(R.ReleaseError):
        R.write_manifest(b, tmp_path, NOW)


def test_reordering_the_ids_changes_the_digest_and_validate_sees_it(tmp_path):
    b = _bundle(tmp_path / "b")
    m = R.build_manifest(b, tmp_path, NOW)
    _write(b, "v4/diseases.json.gz", {"ids": [IDS[1], IDS[0], IDS[2]], "names": ["a", "b", "c"]})
    m2 = R.build_manifest(b, tmp_path, NOW)
    assert m2["entity_ordering"]["digest"] != m["entity_ordering"]["digest"]
    assert m2["entity_ordering"]["diseases"] == 3 and m2["release_id"] != m["release_id"]
    problems = R.validate(m, b)
    assert any(p.startswith("entity-ordering digest mismatch: the manifest records") for p in problems)
    assert any("v4/layers/genes.json.gz carries an ids_digest" in p for p in problems)     # the layer is now stale


def test_a_v4_directory_without_a_disease_list_is_reported(tmp_path):
    b = _bundle(tmp_path / "b")
    (b / "v4/diseases.json.gz").unlink()
    m = R.build_manifest(b, tmp_path, NOW)
    assert m["entity_ordering"] is None and "missing" in m["entity_ordering_reason"]
    assert any(p.startswith("v4 directory without a usable disease list") for p in R.validate(m, b))
    # a bundle with no v4 directory at all has no ordering to check, and says why
    c = tmp_path / "c"
    _write(c, "meta.json", {"built": "x"}, gz=False)
    mc = R.build_manifest(c, tmp_path, NOW)
    assert mc["entity_ordering"] is None and "no v4 directory" in mc["entity_ordering_reason"] and R.validate(mc, c) == []


def test_stale_flags_two_manifests_with_different_orderings(tmp_path):
    a = R.build_manifest(_bundle(tmp_path / "a"), tmp_path, NOW)
    same = R.stale(a, a)
    assert same["compatible"] and same["same_release"] and same["differing"] == {"changed": [], "only_in_a": [], "only_in_b": []}
    b_dir = _bundle(tmp_path / "b", ids=[IDS[2], IDS[0], IDS[1]])
    _write(b_dir, "v4/atlas.json.gz", {"x": [0, 1, 2]})
    s = R.stale(a, R.build_manifest(b_dir, tmp_path, NOW))
    assert not s["compatible"] and not s["same_release"] and not s["same_intelligence_bundle"]
    assert "entity-ordering digests differ" in s["reasons"][0]
    assert s["differing"] == {"changed": ["v4/diseases.json.gz", "v4/layers/genes.json.gz"], "only_in_a": [],
                              "only_in_b": ["v4/atlas.json.gz"]}
    # same ordering, one changed file: compatible, and the changed file is still listed
    c_dir = _bundle(tmp_path / "c")
    _write(c_dir, "meta.json", {"built": "2026-12-23"}, gz=False)
    s = R.stale(a, R.build_manifest(c_dir, tmp_path, NOW))
    assert s["compatible"] and not s["same_release"] and s["same_intelligence_bundle"]
    assert s["differing"]["changed"] == ["meta.json"]
    assert not R.stale(a, {**a, "schema_version": "dig-release/2"})["compatible"]


def _edges(rows):
    return pl.DataFrame(rows, schema={"subject": pl.Utf8, "predicate": pl.Utf8, "object": pl.Utf8,
                                      "sources": pl.List(pl.Utf8), "source_version": pl.Utf8}, orient="row")


def test_compare_releases_known_answer_with_a_remap():
    old = _edges([
        ("D:1", "CAUSED_BY_GENE", "G:1", ["GenCC"], "v1"),            # unchanged
        ("D:1", "CAUSED_BY_GENE", "G:2", ["GenCC"], "v1"),            # revised: a source added
        ("D:2", "TREATED_BY", "C:1", ["ChEMBL"], "34"),               # revised: version only
        ("D:3", "CAUSED_BY_GENE", "G:3", ["OMIM"], "v1"),             # withdrawn
        ("D:OLD", "CAUSED_BY_GENE", "G:4", ["OMIM"], "v1"),           # remapped D:OLD -> D:NEW, same content
        ("D:OLD", "HAS_PHENOTYPE", "P:OLD", ["HPO"], "v1"),           # remapped on both ends, sources changed
        ("D:OLD", "TREATED_BY", "C:9", ["ChEMBL"], "34"),             # mapped id, but the claim is gone: withdrawn
    ])
    new = _edges([
        ("D:1", "CAUSED_BY_GENE", "G:1", ["GenCC"], "v1"),
        ("D:1", "CAUSED_BY_GENE", "G:2", ["GenCC"], "v1"),
        ("D:1", "CAUSED_BY_GENE", "G:2", ["OMIM"], "v1"),             # two rows of one claim are merged
        ("D:2", "TREATED_BY", "C:1", ["ChEMBL"], "35"),
        ("D:NEW", "CAUSED_BY_GENE", "G:4", ["OMIM"], "v1"),
        ("D:NEW", "HAS_PHENOTYPE", "P:NEW", ["HPO", "Orphanet"], "v1"),
        ("D:5", "CAUSED_BY_GENE", "G:5", ["GenCC"], "v1"),            # added
    ])
    r = R.compare_releases(old, new, {"D:OLD": "D:NEW", "P:OLD": "P:NEW"})
    assert r["old_claims"] == 7 and r["new_claims"] == 6
    assert r["counts"] == {"added": 1, "withdrawn": 2, "revised": 2, "remapped": 2, "unchanged": 1}
    assert r["remapped_revised"] == 1
    assert r["examples"]["added"] == [["D:5", "CAUSED_BY_GENE", "G:5"]]
    assert r["examples"]["withdrawn"] == [["D:3", "CAUSED_BY_GENE", "G:3"], ["D:OLD", "TREATED_BY", "C:9"]]
    assert r["examples"]["remapped"][0] == {"old": ["D:OLD", "CAUSED_BY_GENE", "G:4"],
                                            "new": ["D:NEW", "CAUSED_BY_GENE", "G:4"], "revised": False}
    assert "not by itself a new finding" in r["note"]
    # without the mapping the same change reads as withdrawn + added: the mapping is what prevents the double count
    r0 = R.compare_releases(old, new)
    assert r0["counts"] == {"added": 3, "withdrawn": 4, "revised": 2, "remapped": 0, "unchanged": 1}
    # identical releases, and a frame without source_version
    assert R.compare_releases(old, old)["counts"] == {"added": 0, "withdrawn": 0, "revised": 0, "remapped": 0, "unchanged": 7}
    assert R.compare_releases(old.drop("source_version"), new.drop("source_version"),
                              {"D:OLD": "D:NEW"}, examples=1)["counts"]["revised"] == 1
    assert len(R.compare_releases(old, new, examples=1)["examples"]["withdrawn"]) == 1


def test_cli_and_rollback_note(tmp_path, capsys):
    b = _bundle(tmp_path / "b")
    out = tmp_path / "preview.json"
    assert R.main(["manifest", "--bundle", str(b), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["preview"]["problems"] == [] and not (b / "release.json").exists()
    assert R.main(["validate", "--bundle", str(b)]) == 0          # no release.json yet: checks the bundle as it is
    assert R.main(["manifest", "--bundle", str(b)]) == 0 and (b / "release.json").is_file()
    assert R.main(["validate", "--bundle", str(b)]) == 0
    (b / "meta.json").write_text("{}")
    assert R.main(["validate", "--bundle", str(b)]) == 1
    assert "changed file: meta.json" in capsys.readouterr().out
    note = R.rollback_note()
    assert "release_id" in note and "keeps no archive of old bundles" in note
