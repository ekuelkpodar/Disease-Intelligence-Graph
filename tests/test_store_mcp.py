"""Phase 7: analytics store, `dig query`, release tarball and the read-only MCP backend, on a synthetic graph.

The synthetic edges are written per source and then passed through the real `collapse` (dig/graph/assemble.py), so
the store is tested on the schema of data/graph/edges.parquet: one row per (subject, predicate, object,
evidence_type) with the list columns sources / source_versions / source_scores."""
import json
import tarfile

import duckdb
import polars as pl
import pytest

from dig import cli, store
from dig.graph.assemble import collapse
from dig.schema import EDGE_SCHEMA
from dig.web_entities import shippable_edges


def _graph(tmp):
    nodes = pl.DataFrame([{"id": i, "name": n, "category": c, "node_type": t, "source": "t", "source_version": "1", "attributes": "{}"}
                          for i, n, c, t in [
        ("MONDO:1", "asthma", "biolink:Disease", "disease"), ("MONDO:2", "eczema", "biolink:Disease", "disease"),
        ("MONDO:3", "allergic disease", "biolink:Disease", "disease"),
        ("ENSG1", "IL4", "biolink:Gene", "gene"), ("ENSG2", "IL13", "biolink:Gene", "gene"), ("ENSG3", "FLG", "biolink:Gene", "gene"),
        ("ENSG4", "STAT6", "biolink:Gene", "gene"),
        ("MONDO:4", "rhinitis", "biolink:Disease", "disease"),      # only used by the multi-source edges below
        ("HP:1", "Wheezing", "biolink:PhenotypicFeature", "phenotype"), ("CHEMBL1", "DUPILUMAB", "biolink:Drug", "drug"),
        ("HMDB:1", "histamine", "biolink:SmallMolecule", "metabolite")]])
    rows = [("MONDO:1", "IS_A", "MONDO:3", "MONDO", "v1", "curated", None),
            ("MONDO:2", "IS_A", "MONDO:3", "MONDO", "v1", "curated", None),
            ("MONDO:1", "CAUSED_BY_GENE", "ENSG1", "GenCC", "v2", "curated", 1.0),
            ("MONDO:1", "GWAS_LOCUS", "ENSG2", "OpenTargets:l2g", "26.09", "statistical", 0.8),
            ("MONDO:2", "CAUSED_BY_GENE", "ENSG3", "GenCC", "v2", "curated", 1.0),
            ("MONDO:2", "GWAS_LOCUS", "ENSG2", "OpenTargets:l2g", "26.09", "statistical", 0.7),
            ("MONDO:1", "ASSOCIATED_WITH_GENE", "ENSG3", "OpenTargets:model", "26.09", "predicted", 0.2),
            ("MONDO:1", "HAS_PHENOTYPE", "HP:1", "HPO", "v3", "curated", None),
            ("MONDO:1", "TREATED_BY", "CHEMBL1", "ChEMBL", "37", "curated", None),
            ("CHEMBL1", "DRUG_TARGETS", "ENSG4", "ChEMBL", "37", "curated", None),
            ("ENSG4", "INTERACTS_WITH", "ENSG3", "STRING", "12.5", "statistical", 0.9),
            # all-local edges: every source is local-only, so the edge must not ship at all
            ("MONDO:1", "METABOLITE_ASSOCIATED", "HMDB:1", "HMDB", "5.0", "curated", None),      # local-only source
            ("ENSG1", "INTERACTS_WITH", "ENSG3", "HuRI", "2020", "curated", None),              # unconfirmed licence
            ("ENSG1", "INTERACTS_WITH", "ENSG3", "BioPlex:293T", "3.0", "curated", 0.9),        # same edge, also local
            # mixed edges: kept, with the local-only source removed from every per-source field
            ("MONDO:1", "ASSOCIATED_WITH_GENE", "ENSG2", "DisGeNET", "7.0", "text_mined", 0.95, '{"pmids": 12}'),
            ("MONDO:1", "ASSOCIATED_WITH_GENE", "ENSG2", "EuropePMC", "2026", "text_mined", 0.4, '{"pmids": 3}'),
            ("MONDO:1", "ASSOCIATED_WITH_GENE", "ENSG2", "ctd:inferred", "2026-01", "text_mined", 0.7),
            ("MONDO:4", "CAUSED_BY_GENE", "ENSG1", "CTD", "2026-01", "curated", 0.6),
            ("MONDO:4", "CAUSED_BY_GENE", "ENSG1", "GenCC", "v2", "curated", None),
            # shippable sources only, two of them: copied unchanged
            ("MONDO:4", "HAS_PHENOTYPE", "HP:1", "HPO", "v3", "curated", 0.5, '{"frequency": "HP:0040281"}'),
            ("MONDO:4", "HAS_PHENOTYPE", "HP:1", "Orphanet", "2026", "curated", 0.3)]
    cols = ["subject", "predicate", "object", "source", "source_version", "evidence_type", "score", "qualifiers"]
    raw = pl.DataFrame([dict(zip(cols, (*r, None)[:8], strict=True)) for r in rows], schema=EDGE_SCHEMA)
    edges = collapse(raw)                               # 21 per-source rows -> 16 graph edges
    assert "source" not in edges.columns and edges.schema["sources"] == pl.List(pl.Utf8)
    g = tmp / "graph"
    g.mkdir()
    nodes.write_parquet(g / "nodes.parquet")
    edges.write_parquet(g / "edges.parquet")
    pred = tmp / "predictions"
    pred.mkdir()
    pl.DataFrame({"disease": ["MONDO:2", "MONDO:2"], "disease_name": ["eczema"] * 2, "drug": ["CHEMBL1", "CHEMBL9"],
                  "drug_name": ["DUPILUMAB", "OTHER"], "z": [-3.1, -2.2], "n_networks_supporting": [3, 1],
                  "direction_label": ["likely_therapeutic", "direction_unknown"],
                  "trial_ids": [["NCT00000001"], []]}).write_parquet(pred / "drug_repurposing_hypotheses_v3_signed.parquet")
    return g, pred


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("store")
    g, pred = _graph(tmp)
    stats = store.build(g / "nodes.parquet", g / "edges.parquet", tmp / "store", pred)
    return tmp / "store", stats


def test_build_counts_and_partitions(built):
    out, stats = built
    # 16 graph edges; the HMDB edge and the HuRI + BioPlex edge have no shippable source
    assert stats["nodes"] == 11 and stats["edges"] == 16 and stats["edges_shippable"] == 14
    assert stats["local_only_filter"] == {"edges_in": 16, "edges_dropped": 2, "edges_stripped": 2, "by_source": {
        "BioPlex:293T": 1, "CTD": 1, "DisGeNET": 1, "HMDB": 1, "HuRI": 1, "ctd:inferred": 1}}
    assert stats["prediction_tables"] == ["pred_drug_repurposing_hypotheses_v3_signed"]
    assert (out / "edges" / "predicate=IS_A").is_dir() and (out / "nodes" / "node_type=gene").is_dir()
    n = duckdb.execute(f"SELECT count(*) FROM read_parquet('{out}/edges/*/*.parquet', hive_partitioning=true)").fetchone()[0]
    assert n == 16


def _one(out, table, s, p, o):
    cols, rows = store.query(f"SELECT * FROM {table} WHERE subject = '{s}' AND predicate = '{p}' AND object = '{o}'",
                             out / "dig.duckdb")
    return [dict(zip(cols, r, strict=True)) for r in rows]


def test_all_local_edge_is_dropped_and_mixed_edge_is_stripped(built):
    """Known answer for the shippable rule on the collapsed schema."""
    out, _ = built
    # the full table keeps everything (it never leaves the machine)
    full = _one(out, "edges", "MONDO:1", "ASSOCIATED_WITH_GENE", "ENSG2")[0]
    assert full["sources"] == ["DisGeNET", "EuropePMC", "ctd:inferred"] and full["score"] == 0.95 and full["n_sources"] == 3
    # all-local: one source, and two sources that are both local-only
    assert _one(out, "edges_shippable", "MONDO:1", "METABOLITE_ASSOCIATED", "HMDB:1") == []
    assert _one(out, "edges_shippable", "ENSG1", "INTERACTS_WITH", "ENSG3") == []
    # mixed, three sources, the best score came from a local-only one: only EuropePMC is left, in every field
    m = _one(out, "edges_shippable", "MONDO:1", "ASSOCIATED_WITH_GENE", "ENSG2")
    assert len(m) == 1
    m = m[0]
    assert m["sources"] == ["EuropePMC"] and m["source_versions"] == ["2026"] and m["source_scores"] == [0.4]
    assert m["score"] == 0.4 and m["n_sources"] == 1 and m["evidence_type"] == "text_mined"
    assert json.loads(m["qualifiers"]) == {"EuropePMC": {"pmids": 3}}
    # mixed, the only score came from the local-only source: no score is left
    m = _one(out, "edges_shippable", "MONDO:4", "CAUSED_BY_GENE", "ENSG1")[0]
    assert m["sources"] == ["GenCC"] and m["source_versions"] == ["v2"] and m["source_scores"] == [None]
    assert m["score"] is None and m["n_sources"] == 1 and json.loads(m["qualifiers"]) == {"GenCC": None}
    # shippable sources only: the row is identical to the one in `edges`
    assert (_one(out, "edges_shippable", "MONDO:4", "HAS_PHENOTYPE", "HP:1")
            == _one(out, "edges", "MONDO:4", "HAS_PHENOTYPE", "HP:1"))
    assert _one(out, "edges", "MONDO:4", "HAS_PHENOTYPE", "HP:1")[0]["sources"] == ["HPO", "Orphanet"]


def test_no_local_only_name_anywhere_in_edges_shippable(built):
    out, _ = built
    _, rows = store.query("SELECT * FROM edges_shippable", out / "dig.duckdb")
    blob = json.dumps(rows, default=str).lower()
    for name in ("hmdb\"", "huri", "bioplex", "disgenet", "ctd", "2026-01", "0.95"):   # names, a version, a score
        assert name not in blob, name
    _, rows = store.query("SELECT DISTINCT source FROM edge_sources_shippable", out / "dig.duckdb")
    assert not any(store.is_local_only(r[0]) for r in rows) and len(rows) == 9


def test_store_agrees_with_the_web_exporter_filter(built, tmp_path_factory):
    """`edges_shippable` (SQL) and `shippable_edges` (dig/web_entities.py, polars) must give the same edges."""
    out, stats = built
    cols, rows = store.query("SELECT * FROM edges", out / "dig.duckdb")
    want, rep = shippable_edges(pl.DataFrame(rows, schema=cols, orient="row"))
    assert rep == stats["local_only_filter"]
    _, got = store.query("SELECT * FROM edges_shippable", out / "dig.duckdb")

    def norm(frame_rows):
        return sorted(({k: (json.loads(v) if k == "qualifiers" and v else v) for k, v in zip(cols, r, strict=True)}
                       for r in frame_rows), key=lambda d: (d["subject"], d["predicate"], d["object"], d["evidence_type"]))
    assert norm(got) == norm(want.select(cols).rows())


def test_sql_rule_matches_is_local_only():
    names = ["HMDB", "hmdb:5", "CTD", "ctd_chem", "ClinicalTrials.gov", "DisGeNET", "Dengue", "GenCC", "OpenTargets:l2g",
             "STRING", "xHMDB", "Foo", "FooDB", "Human Protein Atlas", "HuRI", "Hu", "", "O'Neil"]
    got = dict(duckdb.execute(f"SELECT s, {store.shippable_sql('s')} FROM (SELECT unnest(?) AS s)", [names]).fetchall())
    assert got == {n: not store.is_local_only(n) for n in names}
    assert [n for n in names if not got[n]] == ["HMDB", "hmdb:5", "CTD", "ctd_chem", "ClinicalTrials.gov", "DisGeNET",
                                                "Dengue", "FooDB", "HuRI"]


def _fragile(tmp):
    """Edges the assembler should never write, to check that the store fails closed on them."""
    e = pl.DataFrame({
        "subject": ["A", "B", "C", "D", "E"], "predicate": ["P"] * 5, "object": ["X"] * 5, "evidence_type": ["curated"] * 5,
        "score": [0.9, 0.9, 0.9, 0.9, 0.9],
        "sources": [["GenCC", "HMDB"], ["GenCC", "HMDB"], ["GenCC", None], None, ["GenCC", "HPO"]],
        "source_versions": [["v2"], ["v2", "5.0"], ["v2", "x"], ["v"], ["v2"]],                 # A, E: not parallel
        "source_scores": [[0.9, 0.1, 0.5], [0.2, 0.9], [0.2, 0.9], [0.9], [0.9, 0.1, 0.5]],     # A, E: not parallel
        "qualifiers": ['{"GenCC": 1, "HMDB": 2}', '"HMDB": 2', '{"GenCC": 1}', None, "not json"],
        "n_sources": [2, 2, 2, 1, 2]}, schema_overrides={"n_sources": pl.UInt32})
    nodes = pl.DataFrame({"id": ["A"], "name": ["a"], "node_type": ["gene"]})
    nodes.write_parquet(tmp / "nodes.parquet")
    e.write_parquet(tmp / "edges.parquet")
    return e


def test_store_fails_closed_on_malformed_edges(tmp_path):
    _fragile(tmp_path)
    # E has shippable sources only, so it is copied as it is; its ragged lists are caught by the read-back check
    with pytest.raises(RuntimeError, match="not clean"):
        store.build(tmp_path / "nodes.parquet", tmp_path / "edges.parquet", tmp_path / "s", tmp_path / "none")
    pl.read_parquet(tmp_path / "edges.parquet").filter(pl.col("subject") != "E").write_parquet(tmp_path / "edges.parquet")
    stats = store.build(tmp_path / "nodes.parquet", tmp_path / "edges.parquet", tmp_path / "s", tmp_path / "none")
    assert stats["edges"] == 4 and stats["edges_shippable"] == 3             # D has no source list: dropped
    cols, rows = store.query("SELECT * FROM edges_shippable ORDER BY subject", tmp_path / "s" / "dig.duckdb")
    a, b, c = (dict(zip(cols, r, strict=True)) for r in rows)
    # A is stripped, but its version and score lists are not parallel to `sources`: none of them is kept, nor the score
    assert (a["sources"], a["source_versions"], a["source_scores"], a["score"], a["n_sources"]) == (["GenCC"], None, None, None, 1)
    assert json.loads(a["qualifiers"]) == {"GenCC": 1}
    assert (b["sources"], b["source_versions"], b["source_scores"], b["score"]) == (["GenCC"], ["v2"], [0.2], 0.2)
    assert b["qualifiers"] is None                              # not a JSON object: cannot tell whose detail it is
    assert (c["sources"], c["source_scores"], c["score"], c["n_sources"]) == (["GenCC"], [0.2], 0.2, 1)   # missing name removed


def test_build_refuses_a_raw_per_source_edge_table(tmp_path):
    """The old synthetic schema (a scalar `source` column) is not what `make graph` writes."""
    pl.DataFrame({"id": ["A"], "name": ["a"], "node_type": ["gene"]}).write_parquet(tmp_path / "nodes.parquet")
    pl.DataFrame([{"subject": "A", "predicate": "P", "object": "A", "source": "GenCC", "source_version": "1",
                   "evidence_type": "curated", "score": None, "qualifiers": None}], schema=EDGE_SCHEMA).write_parquet(tmp_path / "edges.parquet")
    with pytest.raises(ValueError, match="collapsed graph"):
        store.build(tmp_path / "nodes.parquet", tmp_path / "edges.parquet", tmp_path / "s", tmp_path / "none")
    assert not (tmp_path / "s").exists()


def test_source_counts_is_per_edge_and_source(built):
    out, _ = built
    cols, rows = store.query("SELECT * FROM source_counts", out / "dig.duckdb")
    assert cols == ["source", "source_version", "evidence_type", "edges", "shippable"]
    got = {(r[0], r[1], r[2]): (r[3], r[4]) for r in rows}
    assert got[("GenCC", "v2", "curated")] == (3, True) and got[("ChEMBL", "37", "curated")] == (2, True)
    assert got[("CTD", "2026-01", "curated")] == (1, False) and got[("ctd:inferred", "2026-01", "text_mined")] == (1, False)
    assert sum(n for n, _ in got.values()) == 21                 # the 21 per-source rows that went into collapse
    assert sum(n for n, ok in got.values() if not ok) == 6


def test_query_is_read_only(built):
    out, _ = built
    cols, rows = store.query("SELECT evidence_type, count(*) AS n FROM edges GROUP BY 1 ORDER BY 1", out / "dig.duckdb")
    assert cols == ["evidence_type", "n"] and dict(rows) == {"curated": 11, "predicted": 1, "statistical": 3, "text_mined": 1}
    with pytest.raises(duckdb.Error):
        store.query("DELETE FROM edges", out / "dig.duckdb")
    with pytest.raises(duckdb.Error):
        store.query("CREATE TABLE x AS SELECT 1", out / "dig.duckdb")


def test_cli_query_formats(built, capsys):
    out, _ = built
    assert cli.main(["query", "SELECT id, name FROM nodes WHERE node_type = 'drug'", "--format", "json", "--db", str(out / "dig.duckdb")]) == 0
    assert json.loads(capsys.readouterr().out) == [{"id": "CHEMBL1", "name": "DUPILUMAB"}]
    assert cli.main(["query", "SELECT nope FROM nodes", "--db", str(out / "dig.duckdb")]) == 1
    assert cli.main(["query", "SELECT 1", "--db", str(out / "missing.duckdb")]) == 2
    assert cli.main(["tables", "--db", str(out / "dig.duckdb")]) == 0
    assert "edges_shippable" in capsys.readouterr().out


def test_every_restricted_source_is_covered():
    """A new sources.yaml entry that may not be redistributed must be added to store.RESTRICTED (with the edge-source
    pattern that hides its edges, or None if it never produces graph edges)."""
    missing = [k for k in store.restricted_sources() if k not in store.RESTRICTED]
    assert not missing, f"add to dig/store.py RESTRICTED: {missing}"
    for k, pat in store.RESTRICTED.items():
        assert pat is None or pat in store.LOCAL_ONLY_EDGE_SOURCES, k


def test_release_ships_only_shippable_edges(built, tmp_path):
    out, _ = built
    m = store.release(tmp_path / "dig-test.tar.gz", out)
    assert m["edges"] == 14
    with tarfile.open(tmp_path / "dig-test.tar.gz") as tar:
        names = tar.getnames()
        tar.extractall(tmp_path / "x", filter="data")
    assert any(n.endswith("SHA256SUMS") for n in names)
    files = f"read_parquet('{tmp_path}/x/dig-test/edges/*/*.parquet', hive_partitioning=true)"
    assert "source" not in {r[0] for r in duckdb.execute(f"DESCRIBE SELECT * FROM {files}").fetchall()}
    src = {r[0] for r in duckdb.execute(f"SELECT DISTINCT unnest(sources) FROM {files}").fetchall()}
    assert not any(store.is_local_only(s) for s in src) and {"GenCC", "EuropePMC", "Orphanet"} <= src and len(src) == 9
    blob = json.dumps(duckdb.execute(f"SELECT * FROM {files}").fetchall(), default=str).lower()
    assert not any(x in blob for x in ("hmdb\"", "huri", "bioplex", "disgenet", "ctd"))
    mixed = duckdb.execute(f"SELECT sources, score, qualifiers FROM {files} WHERE subject = 'MONDO:1' AND object = 'ENSG2' "
                           "AND predicate = 'ASSOCIATED_WITH_GENE'").fetchall()
    assert [(m[0], m[1], json.loads(m[2])) for m in mixed] == [(["EuropePMC"], 0.4, {"EuropePMC": {"pmids": 3}})]


@pytest.fixture(scope="module")
def be(built):
    from dig.mcp_server import Backend
    out, _ = built
    return Backend(out / "dig.duckdb", modules=out / "no_modules.parquet")


def _edge_rows(obj):
    """Every dict in a response that looks like an edge or entity row with evidence."""
    if isinstance(obj, dict):
        if "evidence_type" in obj and "edges" not in obj:      # aggregate counts have no single source
            yield obj
        for v in obj.values():
            yield from _edge_rows(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _edge_rows(v)


def test_search_and_profile(be):
    r = be.search_entity("asth")
    assert r["label"] == "hypothesis, not medical advice" and r["results"][0]["id"] == "MONDO:1"
    assert be.search_entity("ENSG1")["results"][0]["name"] == "IL4"
    assert be.search_entity("il", node_type="gene")["results"][0]["node_type"] == "gene"
    p = be.get_disease_profile("MONDO:1")
    assert [g["id"] for g in p["genes"]] == ["ENSG1", "ENSG2"]                 # curated first; predicted edge not listed
    assert p["genes"][0] | {} == {"id": "ENSG1", "name": "IL4", "predicate": "CAUSED_BY_GENE", "evidence_type": "curated",
                                  "sources": ["GenCC"], "source_versions": ["v2"], "score": 1.0}
    assert p["treatments"][0]["name"] == "DUPILUMAB" and p["parents"][0]["id"] == "MONDO:3"
    assert not any(c["predicate"] == "METABOLITE_ASSOCIATED" for c in p["edge_counts"])   # HMDB is local-only
    # a mixed edge is counted, and returned with its shippable source only
    assert {"predicate": "ASSOCIATED_WITH_GENE", "evidence_type": "text_mined", "edges": 1} in p["edge_counts"]
    e = be.get_disease_profile("MONDO:4")["genes"]
    assert [(g["id"], g["sources"], g["source_versions"], g["score"]) for g in e] == [("ENSG1", ["GenCC"], ["v2"], None)]
    assert "error" in be.get_disease_profile("ENSG1") and "error" in be.get_disease_profile("MONDO:999")


def test_local_only_sources_never_appear(be):
    blob = json.dumps([be.get_disease_profile("MONDO:1"), be.get_disease_profile("MONDO:4"),
                       be.explain_path("ENSG1", "ENSG3", include_text_mined=True),
                       be.explain_path("MONDO:1", "ENSG2", include_text_mined=True), be.explain_path("MONDO:4", "ENSG1"),
                       be.compare_diseases("MONDO:1", "MONDO:2"), be.compare_diseases("MONDO:4", "MONDO:1"),
                       be.get_hypotheses(), be.get_module("MONDO:1"), be.get_module("MONDO:4")], default=str)
    assert "GenCC" in blob and "EuropePMC" in blob             # the mixed edges are in the responses
    assert "HMDB\"" not in blob and "HuRI" not in blob and "NCT0" not in blob and "trial_ids" not in blob
    assert "bioplex" not in blob.lower() and "disgenet" not in blob.lower() and "ctd" not in blob.lower()


def test_every_row_carries_evidence_and_source(be):
    for resp in (be.get_disease_profile("MONDO:1"), be.explain_path("CHEMBL1", "MONDO:2"), be.get_hypotheses("MONDO:2")):
        rows = list(_edge_rows(resp))
        assert rows and all(r["evidence_type"] and (r.get("source") or r.get("source_a") or r["sources"]) for r in rows)
        assert all(len(r["sources"]) == len(r["source_versions"]) for r in rows if "sources" in r)
        assert resp["label"] == "hypothesis, not medical advice"


def test_explain_path_finds_the_mechanistic_route_without_predicted_edges(be):
    # routes from dupilumab to eczema over curated/statistical edges: via its target STAT6 and FLG, via asthma and
    # the shared GWAS gene IL13, and via asthma and the common parent class. No shorter route exists.
    r = be.explain_path("CHEMBL1", "MONDO:2")
    assert sorted(p["nodes"] for p in r["paths"]) == [["CHEMBL1", "ENSG4", "ENSG3", "MONDO:2"],
                                                      ["CHEMBL1", "MONDO:1", "ENSG2", "MONDO:2"],
                                                      ["CHEMBL1", "MONDO:1", "MONDO:3", "MONDO:2"]]
    mech = next(p for p in r["paths"] if p["nodes"][1] == "ENSG4")
    assert mech["names"] == ["DUPILUMAB", "STAT6", "FLG", "eczema"]
    assert [e["predicate"] for e in mech["edges"]] == ["DRUG_TARGETS", "INTERACTS_WITH", "CAUSED_BY_GENE"]
    assert all(e["evidence_type"] != "predicted" for p in r["paths"] for e in p["edges"])
    # asthma - FLG is linked only by a predicted edge (and a HuRI edge via IL4): no direct path may be reported
    assert all(p["length"] > 1 for p in be.explain_path("MONDO:1", "ENSG3")["paths"])
    assert be.explain_path("MONDO:1", "CHEMBL1")["paths"][0]["length"] == 1


def test_compare_diseases_known_jaccard(be):
    r = be.compare_diseases("MONDO:1", "MONDO:2")
    g = r["layers"]["genes"]
    assert (g["n_a"], g["n_b"], g["shared"], g["jaccard"]) == (2, 2, 1, round(1 / 3, 4))
    assert g["shared_items"][0]["id"] == "ENSG2" and g["shared_items"][0]["evidence_type"] == "statistical"
    assert g["shared_items"][0]["source_a"] == "OpenTargets:l2g"
    # rhinitis: a two-source phenotype edge, and a gene edge whose CTD source must not be named
    r4 = be.compare_diseases("MONDO:4", "MONDO:1")["layers"]
    ph = r4["phenotypes"]
    assert ph["shared"] == 1 and ph["shared_items"][0]["source_a"] == "HPO; Orphanet" and ph["shared_items"][0]["source_b"] == "HPO"
    assert (r4["genes"]["n_a"], r4["genes"]["n_b"], r4["genes"]["shared"], r4["genes"]["jaccard"]) == (1, 2, 1, 0.5)
    assert r4["genes"]["shared_items"][0] | {} == {"id": "ENSG1", "name": "IL4", "evidence_type": "curated",
                                                  "source_a": "GenCC", "source_b": "GenCC"}
    assert r["layers"]["phenotypes"]["shared"] == 0 and r["parent_child"] is False
    assert be.compare_diseases("MONDO:1", "MONDO:3")["parent_child"] is True


def test_hypotheses_are_labelled_predicted_and_filtered(be):
    r = be.get_hypotheses(disease_id="MONDO:2", min_networks=2)
    assert [h["drug"] for h in r["hypotheses"]] == ["CHEMBL1"]
    h = r["hypotheses"][0]
    assert h["evidence_type"] == "predicted" and h["label"] == "hypothesis, not medical advice" and "trial_ids" not in h
    assert be.get_hypotheses(direction="direction_unknown")["hypotheses"][0]["drug"] == "CHEMBL9"


def test_cite_sources_flags_local_only(be):
    s = {x["key"]: x for x in be.cite_sources()["sources"]}
    assert s["mondo"]["license"] and s["mondo"]["local_only"] is False
    assert s["ctd_chem_disease"]["local_only"] is True


def test_mcp_server_registers_seven_read_only_tools(be):
    pytest.importorskip("mcp")
    import asyncio

    from dig import mcp_server as M
    srv = M.build_server(be)
    tools = asyncio.run(srv.list_tools())
    assert sorted(t.name for t in tools) == sorted(M.TOOLS)
    res = asyncio.run(srv.call_tool("search_entity", {"query": "eczema"}))
    text = json.dumps(res, default=lambda o: getattr(o, "model_dump", lambda: str(o))())
    assert "MONDO:2" in text and "hypothesis, not medical advice" in text
