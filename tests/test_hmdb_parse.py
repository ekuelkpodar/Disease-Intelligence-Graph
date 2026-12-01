"""HMDB stream parser on a synthetic two-metabolite XML (the real file needs a manual download)."""
import io

from dig.ingest.hmdb import parse_xml

XML = b'''<?xml version="1.0" encoding="UTF-8"?>
<hmdb xmlns="http://www.hmdb.ca">
<metabolite>
  <accession>HMDB0000586</accession><name>Potassium</name><chemical_formula>K</chemical_formula>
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
    assert mets[0]["kingdom"] == "Inorganic compounds"
    assert mets[1]["super_class"] == "Lipids and lipid-like molecules"
    assert dis[0] == {"met": "HMDB:HMDB0000586", "disease_name": "Bartter syndrome", "omim": "OMIM:601678",
                      "pmids": ["123"]}
    assert dis[1]["omim"] is None
    assert conc == [{"met": "HMDB:HMDB0000586", "condition": "Bartter syndrome", "biospecimen": "Blood",
                     "value": "2.5", "units": "mM"}]
