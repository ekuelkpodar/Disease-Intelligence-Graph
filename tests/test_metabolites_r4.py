"""Roadmap R4 ingest (Human-GEM, Rhea, Reactome small molecules, ChEBI) on small synthetic files with known answers.

The files copy the layout of the real ones (read on 2026-12-04); every identifier is made up."""
import gzip
import json

import polars as pl
import pytest

from dig.ingest import metabolites_r4 as m
from dig.schema import EDGE_SCHEMA

G1, G2, G3, G4 = (f"ENSG0000000000{i}" for i in range(1, 5))
PH = {"CHEBI:1": "CHEBI:10", "CHEBI:2": "CHEBI:2"}          # CHEBI:1 is the neutral form of CHEBI:10


def _raw(tmp):
    """A raw directory with all four sources. Chemistry: A (CHEBI:10) + H (CHEBI:99) <-> B (CHEBI:2); A is also
    transported; X has no ChEBI id in Human-GEM."""
    for d in ("human_gem", "rhea", "reactome", "chebi"):
        (tmp / d).mkdir()
    (tmp / "rhea" / "chebi_pH7_3_mapping.tsv").write_text("CHEBI\tCHEBI_PH7_3\tORIGIN\n1\t10\tcomputation\n2\t2\tcuration\n")
    with gzip.open(tmp / "chebi" / "chebi_lite.obo.gz", "wt") as fh:
        fh.write("format-version: 1.2\n\n[Term]\nid: CHEBI:10\nname: A(1-)\nsubset: 3:STAR\nis_a: CHEBI:50 ! acid anion\n"
                 "is_a: CHEBI:51 ! other\n\n[Term]\nid: CHEBI:2\nname: B\nsubset: 2:STAR\n\n[Term]\nid: CHEBI:99\nname: hydron\n\n"
                 "[Term]\nid: CHEBI:7\nname: gone\nis_obsolete: true\n\n[Typedef]\nid: has_role\nname: has role\n")
    (tmp / "human_gem" / "metabolites.tsv").write_text(
        "mets\tmetsNoComp\tmetChEBIID\nMAM1c\tMAM1\tCHEBI:1\nMAM1e\tMAM1\tCHEBI:1\nMAM2c\tMAM2\tCHEBI:2\nMAM3c\tMAM3\t\n"
        "MAM9c\tMAM9\tCHEBI:99\n")
    (tmp / "human_gem" / "genes.tsv").write_text(f"genes\tgeneUniProtID\n{G1}\tP00001\n{G2}\tP00002;P00003\n{G3}\tP00004\n{G4}\tP00004\n")
    (tmp / "human_gem" / "Human-GEM.yml").write_text(f"""!!omap
- metaData: !!omap
  - id: toy
  - version: 9.9.9
- metabolites:
  - !!omap
    - id: MAM1c
    - name: A
- reactions:
  - !!omap
    - id: MAR1
    - metabolites: !!omap
      - MAM1c: -1.0
      - MAM9c: -1.0
      - MAM2c: 1.0
    - gene_reaction_rule: {G1} or ({G2} and {G1})
  - !!omap
    - id: MAR2
    - metabolites: !!omap
      - MAM1c: -1.0
      - MAM1e: 1.0
    - gene_reaction_rule: {G3}
  - !!omap
    - id: MAR3
    - metabolites: !!omap
      - MAM3c: -1.0
      - MAM2c: 2.0
    - gene_reaction_rule: ""
  - !!omap
    - id: MAR4
    - metabolites: !!omap
      - MAM2c: -1.0
""")
    desc = '<rdf:Description rdf:about="http://rdf.rhea-db.org/{}">\n{}</rdf:Description>\n\n'
    res = '\t<rh:{} rdf:resource="http://rdf.rhea-db.org/{}"/>\n'
    blocks = []
    for rid, left, right, transport in (("100", ["1"], ["2", "5"], "false"), ("200", ["2"], ["2"], "true"), ("300", ["1"], ["2"], "false")):
        blocks.append(desc.format(rid, f"\t<rh:accession>RHEA:{rid}</rh:accession>\n" + res.format("side", f"{rid}_L")
                                  + res.format("side", f"{rid}_R") + f"\t<rh:isTransport rdf:datatype=\"x\">{transport}</rh:isTransport>\n"))
        for side, comps in (("L", left), ("R", right)):
            blocks.append(desc.format(f"{rid}_{side}", "\t<rh:curatedOrder>1</rh:curatedOrder>\n"))
            for c in comps:
                p = f"Participant_{rid}_compound_{c}"
                blocks.append(desc.format(p, res.format("compound", f"Compound_{c}")))
                blocks.append(desc.format(f"{rid}_{side}", res.format("contains", p) + res.format("contains1", p)))
    for c, acc in (("1", "CHEBI:1"), ("2", "CHEBI:2"), ("5", "GENERIC:5")):
        blocks.append(desc.format(f"Compound_{c}", f"\t<rh:accession>{acc}</rh:accession>\n\t<rh:name>n</rh:name>\n"))
    with gzip.open(tmp / "rhea" / "rhea.rdf.gz", "wt") as fh:
        fh.write('<?xml version="1.0"?>\n<rdf:RDF>\n\n' + "".join(blocks) + "</rdf:RDF>\n")
    (tmp / "rhea" / "rhea2uniprot_sprot.tsv").write_text(
        "RHEA_ID\tDIRECTION\tMASTER_ID\tID\n100\tUN\t100\tP00001\n101\tLR\t100\tP00002\n200\tUN\t200\tP00001\n"
        "300\tUN\t300\tQ99999\n300\tUN\t300\tP00004\n")                # Q99999: not human; P00004: two genes, ambiguous
    u = "https://reactome.org/x"
    (tmp / "reactome" / "ChEBI2ReactomeReactions.txt").write_text(
        f"1\tR-HSA-1\t{u}\trx one\tTAS\tHomo sapiens\n2\tR-HSA-1\t{u}\trx one\tTAS\tHomo sapiens\n"
        f"2\tR-HSA-2\t{u}\trx two\tIEA\tHomo sapiens\n2\tR-MMU-1\t{u}\trx mouse\tTAS\tMus musculus\n"
        f"99\tR-HSA-3\t{u}\trx three\tTAS\tHomo sapiens\n")
    (tmp / "reactome" / "Ensembl2ReactomeReactions.txt").write_text(
        f"{G1}\tR-HSA-1\t{u}\trx one\tTAS\tHomo sapiens\nENSP00000000001\tR-HSA-1\t{u}\trx one\tTAS\tHomo sapiens\n"
        f"{G2}\tR-HSA-1\t{u}\trx one\tIEA\tHomo sapiens\n{G3}\tR-MMU-1\t{u}\trx mouse\tTAS\tMus musculus\n")
    (tmp / "reactome" / "ChEBI2Reactome.txt").write_text(
        f"1\tR-HSA-P1\t{u}\tPathway one\tTAS\tHomo sapiens\n1\tR-HSA-P1\t{u}\tPathway one\tTAS\tHomo sapiens\n"
        f"2\tR-HSA-P2\t{u}\tPathway two\tIEA\tHomo sapiens\n2\tR-MMU-P1\t{u}\tPathway mouse\tTAS\tMus musculus\n")
    return tmp


def test_identifiers_and_chebi(tmp_path):
    raw = _raw(tmp_path)
    ph = m.read_ph_map(raw / "rhea" / "chebi_pH7_3_mapping.tsv")
    assert ph == PH and m.canon("1", ph) == "CHEBI:10" and m.canon("CHEBI:1", ph) == "CHEBI:10" and m.canon("777", ph) == "CHEBI:777"
    c = m.read_chebi(raw / "chebi" / "chebi_lite.obo.gz")
    assert c["id"].to_list() == ["CHEBI:10", "CHEBI:2", "CHEBI:99"]                     # the obsolete term and the typedef are not terms
    assert c.row(0, named=True) == {"id": "CHEBI:10", "name": "A(1-)", "parents": ["CHEBI:50", "CHEBI:51"], "stars": 3}
    assert c.row(2, named=True)["stars"] is None
    (tmp_path / "bad.tsv").write_text("a\tb\n1\t2\n")
    with pytest.raises(ValueError, match="CHEBI_PH7_3"):
        m.read_ph_map(tmp_path / "bad.tsv")


def test_human_gem_known_reactions(tmp_path):
    raw = _raw(tmp_path)
    rx, st = m.read_human_gem(raw / "human_gem" / "Human-GEM.yml", raw / "human_gem" / "metabolites.tsv", PH)
    r1, r2, r3, r4 = rx
    assert (r1.left, r1.right, r1.genes, r1.transport) == ({"CHEBI:10", "CHEBI:99"}, {"CHEBI:2"}, {G1, G2}, False)
    assert (r2.left, r2.right, r2.genes, r2.transport) == ({"CHEBI:10"}, {"CHEBI:10"}, {G3}, True)   # same metabolite, two compartments
    assert (r3.left, r3.right, r3.genes) == (set(), {"CHEBI:2"}, set())                 # MAM3 has no ChEBI id: left out
    assert (r4.left, r4.right, r4.transport) == ({"CHEBI:2"}, set(), False)             # an exchange reaction
    assert st == {"version": "9.9.9", "reactions": 4, "reactions_with_gene_rule": 2, "transport_reactions": 1,
                  "metabolite_rows": 5, "metabolite_rows_with_chebi": 4, "metabolites_used": 4, "metabolites_used_without_chebi": 1}


def test_rhea_keeps_reactions_with_a_human_enzyme(tmp_path):
    raw = _raw(tmp_path)
    with open(raw / "human_gem" / "genes.tsv") as fh:
        next(fh)
        acc = m.uniprot_to_gene((g, a) for g, accs in (line.rstrip("\n").split("\t") for line in fh) for a in accs.split(";"))
    assert acc == {"P00001": G1, "P00002": G2, "P00003": G2}                            # P00004 names two genes: no mapping
    rx, st = m.read_rhea(raw / "rhea" / "rhea.rdf.gz", raw / "rhea" / "rhea2uniprot_sprot.tsv", acc, PH)
    assert [r.id for r in rx] == ["RHEA:100", "RHEA:200"]                               # 300 has no mappable human enzyme
    a, b = rx
    assert (a.left, a.right, a.genes, a.transport) == ({"CHEBI:10"}, {"CHEBI:2"}, {G1, G2}, False)   # the GENERIC participant is dropped
    assert (b.left, b.right, b.genes, b.transport) == ({"CHEBI:2"}, {"CHEBI:2"}, {G1}, True)
    assert st == {"master_reactions": 3, "reactions_with_any_swissprot_enzyme": 3, "reactions_with_human_enzyme": 2,
                  "transport_reactions": 1, "participants_without_chebi_dropped": 1}


def test_reactome_keeps_human_tas_rows_only(tmp_path):
    raw = _raw(tmp_path)
    rx, pw, st = m.read_reactome(raw / "reactome" / "ChEBI2ReactomeReactions.txt", raw / "reactome" / "Ensembl2ReactomeReactions.txt",
                                 raw / "reactome" / "ChEBI2Reactome.txt", PH)
    assert [(r.id, r.left, r.genes) for r in rx] == [("R-HSA-1", {"CHEBI:10", "CHEBI:2"}, {G1}), ("R-HSA-3", {"CHEBI:99"}, set())]
    assert pw.select("metabolite", "pathway", "pathway_name", "source", "evidence_type").rows() == [
        ("CHEBI:10", "R-HSA-P1", "Pathway one", "Reactome", "curated")]                 # duplicate row merged; IEA and mouse dropped
    assert st == {"reactions_with_small_molecule": 2, "reactions_with_small_molecule_and_gene": 1, "pathway_links": 1,
                  "reaction_small_molecule_rows_not_TAS": 1, "reaction_gene_rows_not_TAS": 1, "pathway_rows_not_TAS": 1}
    (tmp_path / "short.txt").write_text("1\tR-HSA-1\tTAS\n")
    with pytest.raises(ValueError, match="6 tab-separated"):
        list(m._reactome_rows(tmp_path / "short.txt"))


def _toy():
    R = m.Reaction
    return [R("r1", {"A", "H"}, {"B"}, {"g1"}), R("r2", {"B", "H"}, {"C"}, {"g1", "g2"}), R("r3", {"A"}, {"A"}, {"g3"}, True),
            R("r4", {"C", "H"}, {"A"}, set()), R("r5", {"A"}, {"B"}, {"g3"})]


def test_currency_gene_links_and_pairs_known_answer():
    rx = _toy()
    # H is in 3 of 5 reactions, A in 4, B in 3, C in 2: above 70% only A; above 50% A, B and H
    assert m.currency(rx, 0.7) == {"A": 4} and set(m.currency(rx, 0.5)) == {"A", "B", "H"} and m.currency(rx, 0.9) == {}
    g = m.gene_links(rx, "S", "v1", {"H"})
    got = {(r["metabolite"], r["gene"]): (r["n_reactions"], r["transport_only"], r["currency"]) for r in g.to_dicts()}
    assert got == {("A", "g1"): (1, False, False), ("B", "g1"): (2, False, False), ("C", "g1"): (1, False, False),
                   ("H", "g1"): (2, False, True), ("B", "g2"): (1, False, False), ("C", "g2"): (1, False, False),
                   ("H", "g2"): (1, False, True), ("A", "g3"): (2, False, False), ("B", "g3"): (1, False, False)}
    assert m.gene_links([rx[2]], "S", "v1", set()).row(0, named=True)["transport_only"] is True     # only the transport reaction
    assert set(g["source"]) == {"S"} and set(g["evidence_type"]) == {"curated"} and g.schema == m.GENE_COLS
    p = m.reaction_pairs(rx, "S", "v1", {"H"})
    assert p.select("metabolite_a", "metabolite_b", "n_reactions").rows() == [("A", "B", 2), ("A", "C", 1), ("B", "C", 1)]
    with_h = m.reaction_pairs(rx, "S", "v1", set()).select("metabolite_a", "metabolite_b", "n_reactions").rows()
    assert with_h == [("A", "B", 2), ("A", "C", 1), ("A", "H", 1), ("B", "C", 1), ("B", "H", 1), ("C", "H", 1)]
    assert m.reaction_pairs([rx[2]], "S", "v1", set()).height == 0                      # a transport step links nothing


def test_graph_edges_follow_the_schema_and_collapse_across_sources():
    """Two sources assert the same enzyme link: after `collapse` it is one edge with two sources. Currency
    metabolites and Reactome rows make no ACTS_ON_METABOLITE edge."""
    from dig.graph.assemble import collapse
    from dig.schema import EDGE_SCHEMA, PREDICATES, node_type
    g = pl.DataFrame([("CHEBI:10", G1, "Human-GEM", "2", "curated", 3, False, False), ("CHEBI:10", G1, "Rhea", "143", "curated", 1, False, False),
                      ("CHEBI:10", G2, "Reactome", "x", "curated", 1, False, False), ("CHEBI:99", G1, "Rhea", "143", "curated", 9, False, True),
                      ("CHEBI:2", G3, "Human-GEM", "2", "curated", 2, True, False)], schema=m.GENE_COLS, orient="row")
    p = pl.DataFrame([("CHEBI:10", "CHEBI:2", "Human-GEM", "2", "curated", 2), ("CHEBI:10", "CHEBI:2", "Rhea", "143", "curated", 1)],
                     schema=m.PAIR_COLS, orient="row")
    w = pl.DataFrame([("CHEBI:10", "R-HSA-1", "Pathway one", "Reactome", "x", "curated"), ("CHEBI:10", "R-HSA-2", "Pathway two", "Reactome", "x", "curated"),
                      ("CHEBI:2", "R-HSA-1", "Pathway one", "Reactome", "x", "curated"), ("CHEBI:2", "R-HSA-1", "Renamed", "Reactome", "x", "curated")],
                     schema=["metabolite", "pathway", "pathway_name", "source", "source_version", "evidence_type"], orient="row")
    acts, react, inpw = m.graph_edges(g, p, w)
    assert acts.columns == react.columns == inpw.columns == list(EDGE_SCHEMA)
    # one edge per metabolite and pathway (a second name for the same pathway adds nothing), object = the graph's pathway id
    assert inpw.select("subject", "predicate", "object", "source", "evidence_type").rows() == [
        ("CHEBI:10", "METABOLITE_IN_PATHWAY", "REACT:R-HSA-1", "Reactome", "curated"),
        ("CHEBI:10", "METABOLITE_IN_PATHWAY", "REACT:R-HSA-2", "Reactome", "curated"),
        ("CHEBI:2", "METABOLITE_IN_PATHWAY", "REACT:R-HSA-1", "Reactome", "curated")]
    assert sorted(acts.select("subject", "object", "source").rows()) == [(G1, "CHEBI:10", "Human-GEM"), (G1, "CHEBI:10", "Rhea"),
                                                                         (G3, "CHEBI:2", "Human-GEM")]
    for e in (acts, react, inpw):
        (pred,) = set(e["predicate"])
        dom, rng, biolink, evs = PREDICATES[pred]
        assert {node_type(x) for x in e["subject"]} <= dom and {node_type(x) for x in e["object"]} <= rng
        assert set(e["evidence_type"]) <= evs and biolink.startswith("biolink:")
    assert json.loads(acts.filter(pl.col("subject") == G3)["qualifiers"][0]) == {"n_reactions": 2, "transport_only": True}
    c = collapse(pl.concat([acts, react, inpw]))
    one = c.filter((pl.col("subject") == G1) & (pl.col("object") == "CHEBI:10")).row(0, named=True)
    assert (one["predicate"], one["sources"], one["n_sources"]) == ("ACTS_ON_METABOLITE", ["Human-GEM", "Rhea"], 2)
    assert json.loads(one["qualifiers"]) == {"Human-GEM": {"n_reactions": 3, "transport_only": False},
                                             "Rhea": {"n_reactions": 1, "transport_only": False}}
    mr = c.filter(pl.col("predicate") == "METABOLITE_REACTION").row(0, named=True)
    assert (mr["subject"], mr["object"], mr["sources"]) == ("CHEBI:10", "CHEBI:2", ["Human-GEM", "Rhea"]) and c.height == 6
    assert c.filter(pl.col("predicate") == "METABOLITE_IN_PATHWAY").select("n_sources").to_series().to_list() == [1, 1, 1]
    chebi = pl.DataFrame({"id": ["CHEBI:10"], "name": ["A(1-)"]})
    n = m.graph_nodes(chebi, [acts, react, inpw])                                       # pathway ids are not metabolite nodes
    assert n.select("id", "name", "category", "source").rows() == [("CHEBI:10", "A(1-)", "biolink:SmallMolecule", "ChEBI"),
                                                                   ("CHEBI:2", "CHEBI:2", "biolink:SmallMolecule", "ChEBI")]


def test_overlap_counts_sources_per_link():
    f = pl.DataFrame({"metabolite": ["A", "A", "B", "C", "C", "C"], "gene": ["g"] * 6,
                      "source": ["X", "Y", "X", "X", "Y", "Z"]})
    assert m.overlap(f, ["metabolite", "gene"]) == {"distinct_links": 3, "by_number_of_sources": {"1": 1, "2": 1, "3": 1},
                                                    "by_sources": {"X": 1, "X + Y": 1, "X + Y + Z": 1}}


def test_build_end_to_end(tmp_path, monkeypatch):
    (tmp_path / "raw").mkdir()
    raw = _raw(tmp_path / "raw")
    monkeypatch.setattr(m, "DATA", tmp_path / "no_data")                                # no Open Targets table: stand-in map
    st = m.build(raw, tmp_path / "out")
    assert st["uniprot_map"].startswith("Human-GEM genes.tsv (stand-in") and st["uniprot_accessions_mapped"] == 3
    genes = pl.read_parquet(tmp_path / "out" / "metabolite_gene.parquet")
    pairs = pl.read_parquet(tmp_path / "out" / "metabolite_reaction.parquet")
    assert set(genes["source"]) == {"Human-GEM", "Rhea", "Reactome"} and set(pairs["source"]) <= {"Human-GEM", "Rhea"}
    assert genes.schema == m.GENE_COLS and pairs.schema == m.PAIR_COLS
    # with so few reactions every metabolite is above the 2% share, so all are currency and no pair is written;
    # the known answer for pairs is in the test above. Gene links keep their rows, flagged.
    assert pairs.height == 0 and genes["currency"].all()
    hg = {(r["metabolite"], r["gene"]): r for r in genes.filter(pl.col("source") == "Human-GEM").to_dicts()}
    assert set(hg) == {("CHEBI:10", G1), ("CHEBI:10", G2), ("CHEBI:2", G1), ("CHEBI:2", G2), ("CHEBI:99", G1), ("CHEBI:99", G2),
                       ("CHEBI:10", G3)}
    assert hg["CHEBI:10", G3]["transport_only"] is True and hg["CHEBI:10", G1]["transport_only"] is False
    assert st["overlap_metabolite_gene_non_currency"]["distinct_links"] == 0
    assert st["sources"]["Human-GEM"]["currency_removed"][0].keys() == {"id", "name", "reactions"}
    assert st["sources"]["Reactome"]["metabolite_reaction_pairs"] == 0
    assert pl.read_parquet(tmp_path / "out" / "chebi.parquet")["id"].to_list() == ["CHEBI:10", "CHEBI:2", "CHEBI:99"]
    assert pl.read_parquet(tmp_path / "out" / "metabolite_pathway.parquet").height == 1
    assert st["graph_form"]["in_graph"] is False and st["graph_form"]["ACTS_ON_METABOLITE"]["rows"] == 0   # all currency here
    assert pl.read_parquet(tmp_path / "out" / "edges_acts_on_metabolite.parquet").columns == list(EDGE_SCHEMA)
    pw, mp = pl.read_parquet(tmp_path / "out" / "edges_metabolite_in_pathway.parquet"), pl.read_parquet(tmp_path / "out" / "metabolite_pathway.parquet")
    assert pw.select("subject", "predicate", "object").rows() == [(mp["metabolite"][0], "METABOLITE_IN_PATHWAY", "REACT:" + mp["pathway"][0])]
    assert st["graph_form"]["METABOLITE_IN_PATHWAY"] == {"rows": 1, "distinct_edges": 1, "metabolites": 1, "pathways": 1, "by_source": {"Reactome": 1}}
    assert not list((tmp_path / "out").parent.glob("edges_*.parquet"))                  # nothing where `make graph` looks
    json.dumps(st)                                                                      # the counts must be serialisable


def test_into_graph_is_a_separate_step_and_needs_a_pathway_node(tmp_path, monkeypatch):
    (tmp_path / "raw").mkdir()
    monkeypatch.setattr(m, "DATA", tmp_path / "no_data")
    out, processed = tmp_path / "processed" / "metabolites_r4", tmp_path / "processed"
    m.build(_raw(tmp_path / "raw"), out)
    assert not list(processed.glob("edges_*.parquet"))
    pw = pl.read_parquet(out / "edges_metabolite_in_pathway.parquet")
    pl.DataFrame({"id": ["REACT:R-HSA-0"]}).write_parquet(processed / "nodes_pathway.parquet")     # the pathway is not a node
    st = m.into_graph(out, processed)
    assert st["METABOLITE_IN_PATHWAY"] == {"rows_in": 1, "rows_written": 0, "dropped_no_pathway_node": 1}
    pl.DataFrame({"id": pw["object"].to_list()}).write_parquet(processed / "nodes_pathway.parquet")
    st = m.into_graph(out, processed)
    assert st["METABOLITE_IN_PATHWAY"]["rows_written"] == 1 and st["in_graph"] is True
    assert sorted(p.name for p in processed.glob("edges_*.parquet")) == [
        "edges_acts_on_metabolite.parquet", "edges_metabolite_in_pathway.parquet", "edges_metabolite_reaction.parquet"]
    nodes = pl.read_parquet(processed / "_nodes_metabolite_r4.parquet")
    assert nodes["id"].to_list() == pw["subject"].to_list() and st["nodes_metabolite_chebi"] == 1
