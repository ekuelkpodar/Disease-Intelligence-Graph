"""Phase 7: analytics store, `dig query`, release tarball and the read-only MCP backend, on a synthetic graph."""
import json
import tarfile

import duckdb
import polars as pl
import pytest

from dig import cli, store
from dig.graph.assemble import collapse
from dig.schema import EDGE_SCHEMA


def _graph(tmp):
    nodes = pl.DataFrame([{"id": i, "name": n, "category": c, "node_type": t, "source": "t", "source_version": "1", "attributes": "{}"}
                          for i, n, c, t in [
        ("MONDO:1", "asthma", "biolink:Disease", "disease"), ("MONDO:2", "eczema", "biolink:Disease", "disease"),
        ("MONDO:3", "allergic disease", "biolink:Disease", "disease"),
        ("ENSG1", "IL4", "biolink:Gene", "gene"), ("ENSG2", "IL13", "biolink:Gene", "gene"), ("ENSG3", "FLG", "biolink:Gene", "gene"),
        ("ENSG4", "STAT6", "biolink:Gene", "gene"),
        ("HP:1", "Wheezing", "biolink:PhenotypicFeature", "phenotype"), ("CHEMBL1", "DUPILUMAB", "biolink:Drug", "drug"),
        ("HMDB:1", "histamine", "biolink:SmallMolecule", "metabolite")]])
    # raw per-source rows, then collapsed exactly as `make graph` does: one row per edge with list column `sources`
    rows = [("MONDO:1", "IS_A", "MONDO:3", "MONDO", "v1", "curated", None),
            ("MONDO:2", "IS_A", "MONDO:3", "MONDO", "v1", "curated", None),
            ("MONDO:1", "CAUSED_BY_GENE", "ENSG1", "GenCC", "v2", "curated", 0.6),
            ("MONDO:1", "CAUSED_BY_GENE", "ENSG1", "DisGeNET", "v7", "curated", 1.0),          # same edge, local-only source
            ("MONDO:1", "GWAS_LOCUS", "ENSG2", "OpenTargets:l2g", "26.09", "statistical", 0.8),
            ("MONDO:2", "CAUSED_BY_GENE", "ENSG3", "GenCC", "v2", "curated", 1.0),
            ("MONDO:2", "GWAS_LOCUS", "ENSG2", "OpenTargets:l2g", "26.09", "statistical", 0.7),
            ("MONDO:1", "ASSOCIATED_WITH_GENE", "ENSG3", "OpenTargets:model", "26.09", "predicted", 0.2),
            ("MONDO:1", "HAS_PHENOTYPE", "HP:1", "HPO", "v3", "curated", None),
            ("MONDO:1", "TREATED_BY", "CHEMBL1", "ChEMBL", "37", "curated", None),
            ("CHEMBL1", "DRUG_TARGETS", "ENSG4", "ChEMBL", "37", "curated", None),
            ("ENSG4", "INTERACTS_WITH", "ENSG3", "STRING", "12.5", "statistical", 0.9),
            ("MONDO:1", "METABOLITE_ASSOCIATED", "HMDB:1", "HMDB", "5.0", "curated", None),      # local-only source
            ("ENSG1", "INTERACTS_WITH", "ENSG3", "HuRI", "2020", "curated", None)]             # unconfirmed licence
    edges = pl.DataFrame([dict(zip(["subject", "predicate", "object", "source", "source_version", "evidence_type", "score"], r, strict=True))
                          | {"qualifiers": json.dumps({"n": i}) if r[3] in ("GenCC", "DisGeNET") else None}
                          for i, r in enumerate(rows)], schema=EDGE_SCHEMA)
    assert edges.height == 14
    edges = collapse(edges)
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
    assert stats["nodes"] == 10 and stats["edges"] == 13 and stats["edges_shippable"] == 11
    assert stats["prediction_tables"] == ["pred_drug_repurposing_hypotheses_v3_signed"]
    assert (out / "edges" / "predicate=IS_A").is_dir() and (out / "nodes" / "node_type=gene").is_dir()
    n = duckdb.execute(f"SELECT count(*) FROM read_parquet('{out}/edges/*/*.parquet', hive_partitioning=true)").fetchone()[0]
    assert n == 13


def test_mixed_edge_keeps_only_its_shippable_sources(built):
    """Known answer: asthma - IL4 has GenCC (0.6) and DisGeNET (1.0). `edges` keeps both; `edges_shippable` keeps the
    edge with GenCC alone and recomputes every per-source field."""
    out, _ = built
    q = ("SELECT sources, source_versions, source_scores, n_sources, score, qualifiers{} FROM {} "
         "WHERE subject = 'MONDO:1' AND object = 'ENSG1'")
    _, full = store.query(q.format("", "edges"), out / "dig.duckdb")
    assert full[0][:5] == (["DisGeNET", "GenCC"], ["v7", "v2"], [1.0, 0.6], 2, 1.0)
    assert set(json.loads(full[0][5])) == {"DisGeNET", "GenCC"}
    _, ship = store.query(q.format(", source, source_version", "edges_shippable"), out / "dig.duckdb")
    assert ship[0][:5] == (["GenCC"], ["v2"], [0.6], 1, 0.6)
    assert json.loads(ship[0][5]) == {"GenCC": {"n": 2}} and ship[0][6:] == ("GenCC", "v2")
    _, n = store.query("SELECT count(*) FROM edges_shippable WHERE len(list_filter(sources, lambda x: x IN ('HMDB', 'HuRI', 'DisGeNET'))) > 0 "
                       "OR object = 'HMDB:1'", out / "dig.duckdb")
    assert n[0][0] == 0                                            # the HMDB-only and HuRI-only edges are gone
    _, sc = store.query("SELECT source, edges, shippable FROM source_counts ORDER BY source", out / "dig.duckdb")
    assert ("DisGeNET", 1, False) in sc and ("GenCC", 2, True) in sc and ("HMDB", 1, False) in sc


def test_store_agrees_with_the_web_exporter_filter(built):
    """`edges_shippable` (SQL view) and `shippable_edges` (dig/web_entities.py, polars) must give the same edges and
    the same report of what was removed."""
    from dig.web_entities import shippable_edges
    out, stats = built
    cols, rows = store.query("SELECT * FROM edges", out / "dig.duckdb")
    want, rep = shippable_edges(pl.DataFrame(rows, schema=cols, orient="row"))
    assert rep == stats["local_only_filter"] == {"edges_in": 13, "edges_dropped": 2, "edges_stripped": 1,
                                                 "by_source": {"DisGeNET": 1, "HMDB": 1, "HuRI": 1}}
    _, got = store.query(f"SELECT {', '.join(cols)} FROM edges_shippable", out / "dig.duckdb")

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


def _malformed(tmp, **override):
    """One mixed edge (GenCC + HMDB) that the assembler would never write, to check that the store refuses it."""
    e = {"subject": ["A"], "predicate": ["P"], "object": ["X"], "evidence_type": ["curated"], "score": [0.9],
         "sources": [["GenCC", "HMDB"]], "source_versions": [["v2", "5.0"]], "source_scores": [[0.2, 0.9]],
         "qualifiers": ['{"GenCC": 1, "HMDB": 2}'], "n_sources": [2]} | override
    pl.DataFrame({"id": ["A"], "name": ["a"], "node_type": ["gene"]}).write_parquet(tmp / "nodes.parquet")
    pl.DataFrame(e, schema_overrides={"n_sources": pl.UInt32}).write_parquet(tmp / "edges.parquet")
    return tmp / "nodes.parquet", tmp / "edges.parquet", tmp / "s", tmp / "no_predictions"


def test_build_and_release_stop_when_the_shippable_view_is_not_clean(tmp_path):
    # well formed: builds, and the edge is stripped to GenCC
    stats = store.build(*_malformed(tmp_path))
    assert stats["edges_shippable"] == 1 and stats["local_only_filter"]["edges_stripped"] == 1
    _, rows = store.query("SELECT sources, source_scores, score, qualifiers FROM edges_shippable", tmp_path / "s" / "dig.duckdb")
    assert rows == [(["GenCC"], [0.2], 0.2, '{"GenCC":1}')]
    # a qualifier key from a local-only source that is not in `sources`: the view cannot know to remove it
    with pytest.raises(RuntimeError, match="not clean.*ctd:inferred"):
        store.build(*_malformed(tmp_path, qualifiers=['{"GenCC": 1, "ctd:inferred": {"pmid": 1}}']))
    # score list longer than `sources`: positions cannot be trusted
    with pytest.raises(RuntimeError, match="not parallel"):
        store.build(*_malformed(tmp_path, source_scores=[[0.2, 0.9, 0.95]]))
    # release checks again: a store whose view was defined without the filter must not produce a tarball
    store.build(*_malformed(tmp_path))
    con = duckdb.connect(str(tmp_path / "s" / "dig.duckdb"))
    con.execute("CREATE OR REPLACE VIEW edges_shippable AS SELECT * FROM edges")
    con.close()
    with pytest.raises(RuntimeError, match="not clean.*HMDB"):
        store.release(tmp_path / "r.tar.gz", tmp_path / "s")
    assert not (tmp_path / "r.tar.gz").exists() and not (tmp_path / "r.tar.gz.stage").exists()


def test_uncollapsed_edge_table_is_filtered_row_by_row(tmp_path):
    g, pred = _graph(tmp_path)
    raw = pl.read_parquet(g / "edges.parquet").explode("sources", "source_versions", "source_scores").select(
        "subject", "predicate", "object", "evidence_type", pl.col("sources").alias("source"),
        pl.col("source_versions").alias("source_version"), pl.col("source_scores").alias("score"))
    raw.write_parquet(tmp_path / "raw.parquet")
    stats = store.build(g / "nodes.parquet", tmp_path / "raw.parquet", tmp_path / "store", pred)
    assert stats["edges"] == 14 and stats["edges_shippable"] == 11


def test_query_is_read_only(built):
    out, _ = built
    cols, rows = store.query("SELECT evidence_type, count(*) AS n FROM edges GROUP BY 1 ORDER BY 1", out / "dig.duckdb")
    assert cols == ["evidence_type", "n"] and dict(rows) == {"curated": 9, "predicted": 1, "statistical": 3}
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
    assert m["edges"] == 11
    with tarfile.open(tmp_path / "dig-test.tar.gz") as tar:
        names = tar.getnames()
        tar.extractall(tmp_path / "x", filter="data")
    assert any(n.endswith("SHA256SUMS") for n in names)
    rel = f"read_parquet('{tmp_path}/x/dig-test/edges/*/*.parquet')"
    src = {r[0] for r in duckdb.execute(f"SELECT DISTINCT unnest(sources) FROM {rel}").fetchall()}
    assert not src & {"HMDB", "HuRI", "DisGeNET"} and "GenCC" in src
    blob = json.dumps(duckdb.execute(f"SELECT * FROM {rel}").fetchall(), default=str)
    assert "HMDB" not in blob and "HuRI" not in blob and "DisGeNET" not in blob


@pytest.fixture(scope="module")
def be(built):
    from dig.mcp_server import Backend
    out, _ = built
    nov = out / "novelty.parquet"
    pl.DataFrame({"drug": ["CHEMBL1"], "disease": ["MONDO:2"], "n_targets": [1], "target_pct_median": [0.9], "least_studied_target": ["ENSG4"],
                  "disease_pct": [0.8], "trial_failed": [True]}).write_parquet(nov)
    return Backend(out / "dig.duckdb", modules=out / "no_modules.parquet", novelty=nov, benchmark=out / "no_benchmark.json")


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
                                  "source": "GenCC", "source_version": "v2", "score": 0.6}   # not DisGeNET's 1.0
    assert p["treatments"][0]["name"] == "DUPILUMAB" and p["parents"][0]["id"] == "MONDO:3"
    assert not any(c["predicate"] == "METABOLITE_ASSOCIATED" for c in p["edge_counts"])   # HMDB is local-only
    assert "error" in be.get_disease_profile("ENSG1") and "error" in be.get_disease_profile("MONDO:999")


def test_local_only_sources_never_appear(be):
    blob = json.dumps([be.get_disease_profile("MONDO:1"), be.explain_path("ENSG1", "ENSG3", include_text_mined=True),
                       be.query_path("MONDO:1", ["CAUSED_BY_GENE", "INTERACTS_WITH"], include_text_mined=True),
                       be.query_path("MONDO:1", ["METABOLITE_ASSOCIATED"]), be.explain_hypothesis("CHEMBL1", "MONDO:2"),
                       be.compare_diseases("MONDO:1", "MONDO:2"), be.get_hypotheses(), be.get_module("MONDO:1")], default=str)
    assert "HMDB" not in blob and "HuRI" not in blob and "NCT0" not in blob and "trial_ids" not in blob
    assert "DisGeNET" not in blob


def test_every_row_carries_evidence_and_source(be):
    for resp in (be.get_disease_profile("MONDO:1"), be.explain_path("CHEMBL1", "MONDO:2"), be.get_hypotheses("MONDO:2")):
        rows = list(_edge_rows(resp))
        assert rows and all(r["evidence_type"] and r.get("source", r.get("source_a")) for r in rows)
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


def test_query_path_known_answers(be):
    # one step: asthma's causal gene (the DisGeNET copy of the edge is local-only, the GenCC one is reported)
    r = be.query_path("MONDO:1", ["CAUSED_BY_GENE"])
    assert [(e["id"], e["routes"], e["end_degree"]) for e in r["ends"]] == [("ENSG1", 1, 1)]
    assert r["ends"][0]["examples"][0]["edges"][0] == {"subject": "MONDO:1", "predicate": "CAUSED_BY_GENE", "object": "ENSG1",
                                                       "evidence_type": "curated", "source": "GenCC", "source_version": "v2"}
    # children of the parent class, then their GWAS genes: IL13 is reached through asthma and through eczema
    r = be.query_path("MONDO:3", ["IS_A^-1", "GWAS_LOCUS"])
    assert [(e["id"], e["name"], e["routes"], e["end_degree"]) for e in r["ends"]] == [("ENSG2", "IL13", 2, 2)]
    assert (r["total_ends"], r["total_routes"]) == (1, 2)
    assert [e["nodes"] for e in r["ends"][0]["examples"]] == [["MONDO:3", "MONDO:1", "ENSG2"], ["MONDO:3", "MONDO:2", "ENSG2"]]
    assert be.query_path("MONDO:3", ["IS_A", "GWAS_LOCUS"])["ends"] == []      # plain IS_A goes to parents; the class has none
    # three steps, the mechanistic route: drug -> target -> interactor -> disease. The reverse step is found without "^-1"
    r = be.query_path("CHEMBL1", ["DRUG_TARGETS", "INTERACTS_WITH", "CAUSED_BY_GENE"])
    assert [(e["id"], e["routes"]) for e in r["ends"]] == [("MONDO:2", 1)]
    ex = r["ends"][0]["examples"][0]
    assert ex["names"] == ["DUPILUMAB", "STAT6", "FLG", "eczema"] and [e["source"] for e in ex["edges"]] == ["ChEMBL", "STRING", "GenCC"]
    # the walk never returns to the start, and end_type filters the ends
    r = be.query_path("MONDO:1", ["GWAS_LOCUS", "GWAS_LOCUS"])
    assert [(e["id"], e["routes"]) for e in r["ends"]] == [("MONDO:2", 1)]
    assert be.query_path("MONDO:1", ["GWAS_LOCUS", "GWAS_LOCUS"], end_type="gene")["ends"] == []
    assert be.query_path("MONDO:1", ["CAUSED_BY_GENE"], examples=0)["ends"][0]["examples"] == []


def test_query_path_never_follows_predicted_or_local_only_edges_and_rejects_unknown_predicates(be):
    # asthma - FLG exists only as a predicted edge; IL4 - FLG only in HuRI (local-only)
    assert be.query_path("MONDO:1", ["ASSOCIATED_WITH_GENE"], include_text_mined=True)["ends"] == []
    assert be.query_path("ENSG1", ["INTERACTS_WITH"])["ends"] == []
    assert be.query_path("MONDO:1", ["METABOLITE_ASSOCIATED"])["ends"] == []
    bad = be.query_path("MONDO:1", ["CAUSED_BY_GENE'; DROP TABLE nodes; --"])
    assert "unknown predicate" in bad["error"] and "CAUSED_BY_GENE" in bad["predicates"]
    assert "error" in be.query_path("MONDO:1", []) and "error" in be.query_path("MONDO:1", ["IS_A"] * 4)
    assert "error" in be.query_path("MONDO:999", ["IS_A"])
    assert be.search_entity("asthma")["results"]                               # the store is untouched


def test_explain_hypothesis_collects_for_and_against(be):
    r = be.explain_hypothesis("CHEMBL1", "MONDO:2")
    assert r["is_a_dig_hypothesis"] is True and [h["table"] for h in r["hypothesis_rows"]] == ["pred_drug_repurposing_hypotheses_v3_signed"]
    h = r["hypothesis_rows"][0]
    assert (h["z"], h["evidence_type"], h["label"]) == (-3.1, "predicted", "hypothesis, not medical advice") and "trial_ids" not in h
    assert (r["n_targets"], r["n_disease_genes"]) == (1, 2) and r["targets"][0]["name"] == "STAT6"
    assert r["targets_that_are_disease_genes"] == [] and r["already_known"] == [] and r["counter_evidence"] == []
    assert ["CHEMBL1", "ENSG4", "ENSG3", "MONDO:2"] in [p["nodes"] for p in r["paths"]]
    assert r["novelty"] == {"n_targets": 1, "target_pct_median": 0.9, "least_studied_target": "ENSG4", "disease_pct": 0.8}   # allow-list
    assert r["ensemble_benchmark"] is None and len(r["not_checked"]) == 3
    blob = json.dumps(r, default=str)
    assert "NCT0" not in blob and "trial_failed" not in blob and "HuRI" not in blob and "DisGeNET" not in blob
    # a pair that is already an approved treatment: reported as known, and it is not a DIG hypothesis
    k = be.explain_hypothesis("CHEMBL1", "MONDO:1")
    assert k["is_a_dig_hypothesis"] is False and k["novelty"] is None
    assert [(x["predicate"], x["disease"], x["on"], x["source"]) for x in k["already_known"]] == [("TREATED_BY", "MONDO:1", "this disease", "ChEMBL")]
    assert "error" in be.explain_hypothesis("MONDO:1", "MONDO:2") and "error" in be.explain_hypothesis("CHEMBL1", "ENSG1")


def test_explain_hypothesis_reads_parent_diseases(tmp_path):
    """Known answer: the drug is approved for the parent class and contraindicated for the grandparent; both are found
    for the child disease and marked as coming from a parent."""
    from dig.mcp_server import Backend
    nodes = pl.DataFrame([{"id": i, "name": n, "category": "c", "node_type": t, "source": "t", "source_version": "1", "attributes": "{}"}
                          for i, n, t in [("MONDO:1", "child", "disease"), ("MONDO:2", "parent", "disease"), ("MONDO:3", "grandparent", "disease"),
                                          ("CHEMBL1", "DRUG", "drug"), ("ENSG1", "G", "gene")]])
    rows = [("MONDO:1", "IS_A", "MONDO:2", "MONDO", "v1", "curated", None), ("MONDO:2", "IS_A", "MONDO:3", "MONDO", "v1", "curated", None),
            ("MONDO:2", "TREATED_BY", "CHEMBL1", "ChEMBL", "37", "curated", None),
            ("CHEMBL1", "CONTRAINDICATED_FOR", "MONDO:3", "MeDIC", "1", "text_mined", None),
            ("CHEMBL1", "DRUG_TARGETS", "ENSG1", "ChEMBL", "37", "curated", None), ("MONDO:1", "CAUSED_BY_GENE", "ENSG1", "GenCC", "v2", "curated", 1.0)]
    edges = collapse(pl.DataFrame([dict(zip(["subject", "predicate", "object", "source", "source_version", "evidence_type", "score"], r, strict=True))
                                   | {"qualifiers": None} for r in rows], schema=EDGE_SCHEMA))
    nodes.write_parquet(tmp_path / "nodes.parquet")
    edges.write_parquet(tmp_path / "edges.parquet")
    (tmp_path / "pred").mkdir()
    store.build(tmp_path / "nodes.parquet", tmp_path / "edges.parquet", tmp_path / "store", tmp_path / "pred")
    bench = tmp_path / "benchmark.json"
    bench.write_text(json.dumps({"splits": {"zero_shot_disease": {"leaderboard": [
        {"scorer": "ensemble_stacker", "delta_vs_popularity_mean": 0.01, "delta_vs_popularity_ci": [-0.02, 0.04]}]}}}))
    r = Backend(tmp_path / "store" / "dig.duckdb", modules=tmp_path / "x", novelty=tmp_path / "x", benchmark=bench).explain_hypothesis("CHEMBL1", "MONDO:1")
    assert r["is_a_dig_hypothesis"] is False and r["hypothesis_rows"] == []
    assert [(x["predicate"], x["disease_name"], x["on"]) for x in r["already_known"]] == [("TREATED_BY", "parent", "a parent disease")]
    assert [(x["predicate"], x["disease"], x["evidence_type"], x["on"]) for x in r["counter_evidence"]] == [
        ("CONTRAINDICATED_FOR", "MONDO:3", "text_mined", "a parent disease")]
    assert [(s["id"], s["target_edge"]["source"], s["disease_edge"]["source"]) for s in r["targets_that_are_disease_genes"]] == [("ENSG1", "ChEMBL", "GenCC")]
    assert r["ensemble_benchmark"] == {"beat_popularity_on_zero_shot_split": False, "delta_vs_popularity": [0.01, -0.02, 0.04]}


def test_mcp_server_registers_its_read_only_tools(be):
    pytest.importorskip("mcp")
    import asyncio

    from dig import mcp_server as M
    srv = M.build_server(be)
    tools = asyncio.run(srv.list_tools())
    assert sorted(t.name for t in tools) == sorted(M.TOOLS)
    res = asyncio.run(srv.call_tool("search_entity", {"query": "eczema"}))
    text = json.dumps(res, default=lambda o: getattr(o, "model_dump", lambda: str(o))())
    assert "MONDO:2" in text and "hypothesis, not medical advice" in text
    assert len(M.TOOLS) == 9
    res = asyncio.run(srv.call_tool("query_path", {"start_id": "MONDO:3", "predicates": ["IS_A^-1", "GWAS_LOCUS"]}))
    assert "IL13" in json.dumps(res, default=lambda o: getattr(o, "model_dump", lambda: str(o))())
