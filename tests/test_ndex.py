"""NDEx CX2 export of disease modules (roadmap R8.3): known answers on a hand-made graph. No project data needed."""
import copy
import json

import polars as pl
import pytest

from dig import ndex

# G1-G2-G3 form a path, G4 is alone, G9 is not a disease gene
PPI = [("G1", "G2"), ("G2", "G3"), ("G3", "G2"), ("G4", "G4"), ("G1", "G9")]
GENES = {g: {"symbol": g.lower(), "evidence": {"curated"}, "own": True} for g in ("G1", "G2", "G3", "G4")}
STATS = {"n_genes": 4, "lcc": 3, "z": 2.5, "fdr": 0.01}


def _aspect(doc, name):
    return next(x[name] for x in doc if name in x)


def test_module_document_has_the_known_nodes_edges_and_component():
    doc = ndex.module_cx2("MONDO:1", "toy disease", GENES, PPI, STATS, "2026-12-07")
    assert ndex.check_cx2(doc) == {"nodes": 4, "edges": 2}
    assert next(iter(doc[0])) == "CXVersion" and next(iter(doc[-1])) == "status"
    nodes = {n["v"]["represents"]: n for n in _aspect(doc, "nodes")}
    assert set(nodes) == {"ensembl:G1", "ensembl:G2", "ensembl:G3", "ensembl:G4"}
    assert [nodes[f"ensembl:G{i}"]["v"]["in_largest_component"] for i in (1, 2, 3, 4)] == [True, True, True, False]
    assert nodes["ensembl:G1"]["v"]["name"] == "g1"
    ends = {frozenset((e["s"], e["t"])) for e in _aspect(doc, "edges")}
    assert ends == {frozenset((nodes["ensembl:G1"]["id"], nodes["ensembl:G2"]["id"])),
                    frozenset((nodes["ensembl:G2"]["id"], nodes["ensembl:G3"]["id"]))}
    net = _aspect(doc, "networkAttributes")[0]
    assert (net["genes_in_file"], net["largest_component_in_file"], net["genes_analysed"]) == (4, 3, 4)
    assert net["significant_module"] is True and "not for clinical decisions" in net["description"]
    assert "left out" not in net["description"]


def test_description_says_when_the_file_has_fewer_genes_than_the_analysis():
    doc = ndex.module_cx2("MONDO:1", "toy disease", GENES, PPI, {**STATS, "n_genes": 6, "lcc": 5}, "v")
    net = _aspect(doc, "networkAttributes")[0]
    assert net["genes_analysed"] == 6 and net["genes_in_file"] == 4
    assert "This file holds 4 genes" in net["description"] and "not recomputed" in net["description"]
    untested = _aspect(ndex.module_cx2("MONDO:1", "toy", GENES, PPI, {}, "v"), "networkAttributes")[0]
    assert "module_z" not in untested and "not in the module analysis" in untested["description"]


def test_single_genes_are_not_called_a_component():
    doc = ndex.module_cx2("MONDO:1", "toy", {g: GENES[g] for g in ("G1", "G4")}, PPI, {}, "v")
    assert not any(n["v"]["in_largest_component"] for n in _aspect(doc, "nodes"))
    assert _aspect(doc, "networkAttributes")[0]["largest_component_in_file"] == 0


@pytest.mark.parametrize("breakage, message", [
    (lambda d: d[4]["nodes"][0]["v"].update(colour="red"), "not declared"),
    (lambda d: d[4]["nodes"][0]["v"].update(own_link="yes"), "not of type boolean"),
    (lambda d: d[5]["edges"][0].update(t=99), "not in the file"),
    (lambda d: d[4]["nodes"][1].update(id=0), "repeated"),
    (lambda d: d.pop(), "status"),
    (lambda d: d.insert(2, d.pop(4)), "attributeDeclarations must come before"),
    (lambda d: d[1]["metaData"][2].update(elementCount=7), "count for nodes"),
])
def test_check_rejects_broken_documents(breakage, message):
    doc = copy.deepcopy(ndex.module_cx2("MONDO:1", "toy disease", GENES, PPI, STATS, "v"))
    breakage(doc)
    with pytest.raises(ValueError, match=message):
        ndex.check_cx2(doc)


def _edges():
    rows = [("MONDO:child", "CAUSED_BY_GENE", "G1", 1.0, ["Orphanet"]),
            ("MONDO:child", "GWAS_LOCUS", "G1", 0.9, ["OpenTargets"]),
            ("MONDO:child", "GWAS_LOCUS", "G2", 0.4, ["OpenTargets"]),      # below the L2G threshold
            ("MONDO:child", "CAUSED_BY_GENE", "G3", 1.0, ["CTD"]),          # local-only source: must not appear
            ("MONDO:parent", "CAUSED_BY_GENE", "G4", 1.0, ["CTD", "ClinGen"]),
            ("MONDO:parent", "CAUSED_BY_GENE", "G8", 1.0, ["ClinGen"]),     # not in the network
            ("MONDO:child", "ASSOCIATED_WITH_GENE", "G2", 1.0, ["OpenTargets"])]
    return pl.DataFrame(rows, schema=["subject", "predicate", "object", "score", "sources"], orient="row")


def test_gene_links_drop_local_only_support_and_inherit_upwards():
    links, counts = ndex.disease_gene_links(_edges(), {"G1", "G2", "G3", "G4"}, {"MONDO:child": ["MONDO:parent"]})
    assert links["MONDO:child"] == {"G1": {"evidence": {"curated", "statistical"}, "own": True}}
    assert links["MONDO:parent"] == {"G4": {"evidence": {"curated"}, "own": True},
                                     "G1": {"evidence": {"curated", "statistical"}, "own": False}}
    assert counts["edges_dropped"] == 1 and counts["edges_stripped"] == 1


def test_export_writes_checked_files_and_never_claims_an_upload(tmp_path):
    links, _ = ndex.disease_gene_links(_edges(), {"G1", "G2", "G3", "G4"}, {"MONDO:child": ["MONDO:parent"]})
    s = ndex.export(["MONDO:parent", "MONDO:none"], {"MONDO:parent": "parent disease"}, {"G1": "AAA"}, links,
                    [("G1", "G4"), ("G1", "G3")], {"MONDO:parent": {"n_genes": 3, "lcc": 2, "z": 1.0, "fdr": 0.2}},
                    tmp_path, "v")
    assert s["files"] == 1 and s["skipped_no_shippable_gene"] == ["MONDO:none"]
    assert s["uploaded_to_ndex"] is False and s["files_with_fewer_genes_than_analysed"] == 1
    doc = json.loads((tmp_path / "MONDO_parent.cx2").read_text())
    assert ndex.check_cx2(doc) == {"nodes": 2, "edges": 1}
    text = json.dumps(doc)
    assert "G3" not in text and "CTD" not in text and "AAA" in text
    assert _aspect(doc, "networkAttributes")[0]["significant_module"] is False


def test_file_is_read_by_the_ndex2_client(tmp_path):
    """The reference reader for CX2. Skipped when the ndex2 client is not installed (it is not a project dependency)."""
    cx2 = pytest.importorskip("ndex2.cx2")
    import json
    doc = ndex.module_cx2("MONDO:1", "toy disease", GENES, PPI, STATS, "2026-12-07")
    f = tmp_path / "toy.cx2"
    f.write_text(json.dumps(doc))
    net = cx2.RawCX2NetworkFactory().get_cx2network(str(f))
    assert len(net.get_nodes()) == 4 and len(net.get_edges()) == 2
    names = {n["v"]["represents"]: n["v"]["name"] for n in net.get_nodes().values()}
    assert names["ensembl:G1"] == "g1"
    attrs = net.get_network_attributes()
    assert attrs["genes_in_file"] == 4 and "not for clinical decisions" in attrs["description"]
    back = net.to_cx2()                                                         # and the client writes it back unchanged in size
    assert len(next(x["nodes"] for x in back if "nodes" in x)) == 4
    assert len(next(x["edges"] for x in back if "edges" in x)) == 2
    g = cx2.CX2NetworkXFactory().get_graph(net)
    assert g.number_of_nodes() == 4 and g.number_of_edges() == 2
