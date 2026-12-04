"""HMDB stream parser on a synthetic two-metabolite XML (the real file needs a manual download)."""
import io

import polars as pl

from dig.ingest.hmdb import metabolite_nodes, node_ids, parse_xml

XML = b'''<?xml version="1.0" encoding="UTF-8"?>
<hmdb xmlns="http://www.hmdb.ca">
<metabolite>
  <accession>HMDB0000586</accession><name>Potassium</name><chebi_id>26216</chebi_id><chemical_formula>K</chemical_formula>
  <taxonomy><kingdom>Inorganic compounds</kingdom><super_class>Homogeneous metal compounds</super_class></taxonomy>
  <abnormal_concentrations><concentration><biospecimen>Blood</biospecimen>
    <concentration_value>2.5</concentration_value><concentration_units>mM</concentration_units>
    <subject_condition>Bartter syndrome</subject_condition></concentration></abnormal_concentrations>
  <diseases><disease><name>Bartter syndrome</name><omim_id>601678</omim_id>
    <references><reference><pubmed_id>123</pubmed_id></reference></references></disease></diseases>
</metabolite>
<metabolite>
  <accession>HMDB0000067</accession><name>Cholesterol</name>
  <taxonomy><kingdom>Organic compounds</kingdom><super_class>Lipids and lipid-like molecules</super_class></taxonomy>
  <diseases><disease><name>Familial hypercholesterolemia</name></disease></diseases>
</metabolite>
</hmdb>'''


def test_parse_xml():
    mets, dis, conc = parse_xml(io.BytesIO(XML))
    assert [m["id"] for m in mets] == ["HMDB:HMDB0000586", "HMDB:HMDB0000067"]
    assert (mets[0]["chebi"], mets[1]["chebi"]) == ("26216", None)
    assert mets[0]["kingdom"] == "Inorganic compounds"
    assert mets[1]["super_class"] == "Lipids and lipid-like molecules"
    assert dis[0] == {"met": "HMDB:HMDB0000586", "disease_name": "Bartter syndrome", "omim": "OMIM:601678",
                      "pmids": ["123"]}
    assert dis[1]["omim"] is None
    assert conc == [{"met": "HMDB:HMDB0000586", "condition": "Bartter syndrome", "biospecimen": "Blood",
                     "value": "2.5", "units": "mM"}]


def test_node_ids_move_to_chebi_at_ph7_known_answer():
    """An acid and its anion are one ChEBI node (pH 7.3 form); a record without a ChEBI id, or with a retired one,
    keeps its HMDB id. A ChEBI node is named by ChEBI, never by HMDB."""
    mets = [{"id": "HMDB:HMDB0000001", "name": "Citric acid (HMDB name)", "chebi": "30769"},
            {"id": "HMDB:HMDB0000002", "name": "Citrate (HMDB name)", "chebi": "16947"},
            {"id": "HMDB:HMDB0000003", "name": "No xref", "chebi": None},
            {"id": "HMDB:HMDB0000004", "name": "Retired xref", "chebi": "999"},
            {"id": "HMDB:HMDB0000005", "name": "Unused", "chebi": "5"}]
    ph, names = {"CHEBI:30769": "CHEBI:16947"}, {"CHEBI:16947": "citrate(3-)", "CHEBI:5": "five"}
    ids, st = node_ids(mets, ph, names)
    assert ids == {"HMDB:HMDB0000001": "CHEBI:16947", "HMDB:HMDB0000002": "CHEBI:16947", "HMDB:HMDB0000003": "HMDB:HMDB0000003",
                   "HMDB:HMDB0000004": "HMDB:HMDB0000004", "HMDB:HMDB0000005": "CHEBI:5"}
    assert st == {"records": 5, "on_chebi": 3, "chebi_nodes": 2, "records_sharing_a_chebi_node": 1, "no_chebi_id": 1,
                  "chebi_id_not_current": 1}
    M = pl.DataFrame(mets).with_columns(pl.col("id").replace_strict(ids).alias("node"))
    n = metabolite_nodes(M, {"CHEBI:16947", "HMDB:HMDB0000003", "HMDB:HMDB0000004"}, names, "5.0", "257")
    assert sorted(n.rows()) == [("CHEBI:16947", "citrate(3-)", "biolink:SmallMolecule", "ChEBI", "257"),
                                ("HMDB:HMDB0000003", "No xref", "biolink:SmallMolecule", "HMDB", "5.0"),
                                ("HMDB:HMDB0000004", "Retired xref", "biolink:SmallMolecule", "HMDB", "5.0")]
    assert not any("HMDB name" in r[1] for r in n.rows())
