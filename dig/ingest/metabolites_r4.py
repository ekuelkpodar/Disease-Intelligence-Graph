"""Roadmap R4: an open metabolite layer from shippable sources (`python -m dig.ingest.metabolites_r4`).

Sources, all approved as shippable on 2026-12-04 (attribution required for the first three):
  human_gem                 Human-GEM 2.1.1, CC BY 4.0     reactions of a human metabolic model, with gene rules
  rhea                      Rhea 143, CC BY 4.0            curated reactions with ChEBI participants + Swiss-Prot enzymes
  reactome_small_molecules  Reactome, CC0                  small molecule and gene per reaction, small molecule per pathway
  chebi                     ChEBI 257 (lite), CC BY 4.0    names and classes for the metabolite identifiers

Outputs (data/processed/metabolites_r4/, counts in data/processed/metabolites_r4.json):
  chebi.parquet                 id, name, parents, stars
  metabolite_gene.parquet       metabolite, gene, source, source_version, evidence_type, n_reactions, transport_only, currency
  metabolite_reaction.parquet   metabolite_a, metabolite_b, source, source_version, evidence_type, n_reactions
  metabolite_pathway.parquet    metabolite, pathway, pathway_name, source, source_version, evidence_type

Rows are kept per source (not merged), so a link found in two sources is two rows; the JSON reports the overlap.

Graph form (predicates approved 2026-12-04, in dig/schema.py). The same folder also gets the tables in the graph's
edge and node schema, ready for `collapse`:
  edges_acts_on_metabolite.parquet    gene -> metabolite, ACTS_ON_METABOLITE, from Human-GEM and Rhea only
  edges_metabolite_reaction.parquet   metabolite -> metabolite, METABOLITE_REACTION (subject < object)
  edges_metabolite_in_pathway.parquet metabolite -> pathway, METABOLITE_IN_PATHWAY, from Reactome (TAS rows only)
  nodes_metabolite_chebi.parquet      the ChEBI metabolites those edges use
METABOLITE_IN_PATHWAY objects are "REACT:" + the Reactome stable id, the pathway node id the graph already uses.
Reactome's file names the lowest pathway a molecule is annotated to; whether each one is a pathway node in the graph
can only be counted where the graph is. Currency metabolites are not removed from this table, because the currency
rule is defined on reactions per source and Reactome's pathway file has none; water or ATP in a pathway is a true
but uninformative row, so anything that walks these edges should weight by degree.
Currency metabolites make no edge of the other two kinds. Reactome makes no ACTS_ON_METABOLITE edge, because "same reaction" does not
mean the gene's product acts on the metabolite. The files are NOT in data/processed itself, where `make graph` looks
for edges_*.parquet, so `make r4-ingest` alone puts nothing in the graph or the web bundle.

Into the graph (`make r4-graph` = `python -m dig.ingest.metabolites_r4 --into-graph`, a separate step on purpose).
Since 2026-12-04 the HMDB ingest writes its metabolite nodes with the same ChEBI ids (dig/ingest/hmdb.py), so the
two layers meet on one node. `into_graph` copies the three edge tables to data/processed/edges_*.parquet and the
nodes to _nodes_metabolite_r4.parquet, which dig/ingest/merge.py adds to nodes_metabolite. It drops, and counts,
METABOLITE_IN_PATHWAY edges whose pathway is not a pathway node. Afterwards run `python -m dig.ingest.merge` and
`make graph`. It is not part of `make data`, because new edges change every analysis that walks the graph: run it
when the benchmark is to be re-run with them, and say in the report that the graph changed.

What a row means, and what it does not:
  * metabolite_gene: the gene's product catalyses or transports a reaction the metabolite takes part in (Human-GEM
    gene rule, Rhea Swiss-Prot annotation), or, for Reactome, the gene and the small molecule take part in the same
    reaction. The Reactome meaning is looser: it includes binding and signalling steps. `transport_only` is true when
    every supporting reaction only moves the metabolite between compartments. It is biochemistry, not a disease link.
  * metabolite_reaction: the two metabolites are on opposite sides of at least one reaction (substrate and product).
    Undirected; `metabolite_a` < `metabolite_b`. Reactome has no row here: its mapping files do not give sides.

Identifiers. Metabolites are ChEBI ids. Sources use different protonation states of the same compound (ATP against
ATP(4-)), so every id is mapped to its major microspecies at pH 7.3 with Rhea's own table (chebi_pH7_3_mapping.tsv).
Human-GEM metabolites without a ChEBI id are dropped and counted. Rhea participants that are generic or polymer
classes without a single ChEBI id are dropped and counted. Rhea covers all species: a reaction is kept only when a
human Swiss-Prot enzyme is annotated to it, which needs a UniProt accession to Ensembl gene map (the Open Targets
target table; `main` falls back to Human-GEM's own gene table and records that it did, because that fallback only
knows genes already in Human-GEM and so overstates the agreement between the two sources).

Evidence type. Human-GEM and Rhea reactions are manually curated: `curated`. Reactome rows are kept only with
evidence code TAS (traceable author statement): `curated`. Reactome IEA rows (inferred electronically) are dropped
and counted; they would be `predicted` and must not enter a curated table.

Currency metabolites. Water, protons, ATP, NAD(H) and the like take part in so many reactions that a substrate-product
link through them says nothing. The rule is fixed here and not tuned: within one source, a metabolite that takes part
in more than CURRENCY_SHARE of the reactions is a currency metabolite. Such metabolites make no metabolite_reaction
row and are flagged (`currency`) in metabolite_gene. The removed list is written to the JSON with names, because the
rule also removes a few real hubs (acetyl-CoA and L-carnitine in Human-GEM), and a reader should see that.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path

import polars as pl
import yaml

from ..config import DATA, PROCESSED, RAW, source
from ..schema import EDGE_SCHEMA, NODE_COLUMNS, NODE_TYPES, conform

OUT = PROCESSED / "metabolites_r4"
CURRENCY_SHARE = 0.02
ENSG = re.compile(r"ENSG\d{11}")
GENE_COLS = {"metabolite": pl.Utf8, "gene": pl.Utf8, "source": pl.Utf8, "source_version": pl.Utf8,
             "evidence_type": pl.Utf8, "n_reactions": pl.UInt32, "transport_only": pl.Boolean, "currency": pl.Boolean}
PAIR_COLS = {"metabolite_a": pl.Utf8, "metabolite_b": pl.Utf8, "source": pl.Utf8, "source_version": pl.Utf8,
             "evidence_type": pl.Utf8, "n_reactions": pl.UInt32}


@dataclass
class Reaction:
    id: str
    left: set[str] = field(default_factory=set)       # ChEBI ids (pH 7.3 form); for Reactome every participant is here
    right: set[str] = field(default_factory=set)
    genes: set[str] = field(default_factory=set)      # Ensembl gene ids
    transport: bool = False                            # the same metabolites on both sides, in other compartments

    @property
    def metabolites(self) -> set[str]:
        return self.left | self.right


# ---------------------------------------------------------------- identifiers
def read_ph_map(path: Path) -> dict[str, str]:
    """ChEBI id -> ChEBI id of its major microspecies at pH 7.3 (Rhea's table; ids are written without the prefix)."""
    with open(path, encoding="utf-8") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    if rows[0][:2] != ["CHEBI", "CHEBI_PH7_3"]:
        raise ValueError(f"{path.name}: expected columns CHEBI, CHEBI_PH7_3; found {rows[0]}")
    return {f"CHEBI:{a}": f"CHEBI:{b}" for a, b, *_ in rows[1:]}


def canon(chebi: str, ph: dict[str, str]) -> str:
    c = chebi if chebi.startswith("CHEBI:") else f"CHEBI:{chebi}"
    return ph.get(c, c)


def read_chebi(path: Path) -> pl.DataFrame:
    """ChEBI lite OBO -> one row per current term: id, name, parents (is_a), stars (3 = checked by the ChEBI team)."""
    rows, cur = [], None
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if line.startswith("["):
                if cur and cur.get("id") and not cur.get("obsolete"):
                    rows.append(cur)
                cur = {"parents": []} if line == "[Term]" else None
            elif cur is not None and ": " in line:
                k, v = line.split(": ", 1)
                if k in ("id", "name"):
                    cur[k] = v
                elif k == "is_a":
                    cur["parents"].append(v.split(" ! ")[0])
                elif k == "subset" and v.endswith(":STAR"):
                    cur["stars"] = int(v[0])
                elif k == "is_obsolete" and v == "true":
                    cur["obsolete"] = True
    if cur and cur.get("id") and not cur.get("obsolete"):
        rows.append(cur)
    if not rows:
        raise ValueError(f"{path.name}: no [Term] stanza found")
    return pl.DataFrame([{"id": r["id"], "name": r.get("name"), "parents": r["parents"], "stars": r.get("stars")}
                         for r in rows], schema={"id": pl.Utf8, "name": pl.Utf8, "parents": pl.List(pl.Utf8), "stars": pl.Int8})


# ---------------------------------------------------------------- Human-GEM
def _plain(x):
    """PyYAML reads `!!omap` as a list of pairs; turn those into dicts, at every depth."""
    if isinstance(x, list):
        if x and all(isinstance(i, tuple) and len(i) == 2 for i in x):
            return {k: _plain(v) for k, v in x}
        return [_plain(i) for i in x]
    return x


def read_human_gem(yml: Path, mets_tsv: Path, ph: dict[str, str]) -> tuple[list[Reaction], dict]:
    """Reactions of the model. A metabolite id is a base id plus one compartment letter (MAM00001c); the ChEBI id
    comes from metabolites.tsv. Metabolites without a ChEBI id are left out of the reaction and counted."""
    with open(mets_tsv, encoding="utf-8") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        if not {"mets", "metChEBIID"} <= set(rd.fieldnames or []):
            raise ValueError(f"{mets_tsv.name}: expected columns mets, metChEBIID; found {rd.fieldnames}")
        chebi = {r["mets"]: canon(r["metChEBIID"].split(";")[0].strip(), ph) for r in rd if r["metChEBIID"].strip()}
        n_mets = rd.line_num - 1
    with open(yml, encoding="utf-8") as fh:
        model = _plain(yaml.load(fh, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)))
    if not isinstance(model, dict) or "reactions" not in model:
        raise ValueError(f"{yml.name}: no `reactions` section")
    out, no_chebi, used = [], set(), set()
    for r in model["reactions"]:
        sides = {-1: set(), 1: set()}
        base = {-1: set(), 1: set()}
        for m, coef in (r.get("metabolites") or {}).items():
            s = 1 if coef > 0 else -1
            base[s].add(m[:-1])
            used.add(m[:-1])
            if m in chebi:
                sides[s].add(chebi[m])
            else:
                no_chebi.add(m[:-1])
        out.append(Reaction(id=r["id"], left=sides[-1], right=sides[1],
                            genes=set(ENSG.findall(str(r.get("gene_reaction_rule") or ""))),
                            transport=bool(base[-1]) and base[-1] == base[1]))
    stats = {"version": str((model.get("metaData") or {}).get("version")), "reactions": len(out),
             "reactions_with_gene_rule": sum(1 for r in out if r.genes),
             "transport_reactions": sum(1 for r in out if r.transport),
             "metabolite_rows": n_mets, "metabolite_rows_with_chebi": len(chebi),
             "metabolites_used": len(used), "metabolites_used_without_chebi": len(no_chebi)}
    return out, stats


# ---------------------------------------------------------------- Rhea
_ABOUT = re.compile(r'rdf:about="http://rdf\.rhea-db\.org/([^"]+)"')
_CONTAINS = re.compile(r'<rh:contains\w* rdf:resource="http://rdf\.rhea-db\.org/(Participant_[^"]+)"')
_COMPOUND = re.compile(r'<rh:compound rdf:resource="http://rdf\.rhea-db\.org/(Compound_\d+)"')
_ACCESSION = re.compile(r"<rh:accession>([^<]+)</rh:accession>")
_TRANSPORT = re.compile(r"<rh:isTransport[^>]*>true</rh:isTransport>")


def read_rhea(rdf: Path, rhea2uniprot: Path, uniprot_gene: dict[str, str], ph: dict[str, str]) -> tuple[list[Reaction], dict]:
    """Rhea master reactions that have a human Swiss-Prot enzyme. Sides and participants come from the RDF file
    (reaction N has sides N_L and N_R; a side `contains` participants; a participant points at a compound; a
    compound's accession is a ChEBI id, or GENERIC:/POLYMER: for classes, which are dropped)."""
    side, part_compound, accession, transport, masters = defaultdict(set), {}, {}, set(), set()
    opener = gzip.open if rdf.suffix == ".gz" else open
    with opener(rdf, "rt", encoding="utf-8") as fh:
        block: list[str] = []
        for line in fh:
            block.append(line)
            if "</rdf:Description>" not in line:
                continue
            text, block = "".join(block), []
            m = _ABOUT.search(text)
            if not m:
                continue
            about = m.group(1)
            if about.endswith(("_L", "_R")):
                side[about].update(_CONTAINS.findall(text))
            elif about.startswith("Participant_"):
                if c := _COMPOUND.search(text):
                    part_compound[about] = c.group(1)
            elif about.startswith("Compound_"):
                if a := _ACCESSION.search(text):
                    accession[about] = a.group(1)
            elif about.isdigit():
                if f"rhea-db.org/{about}_L" in text:
                    masters.add(about)
                if _TRANSPORT.search(text):
                    transport.add(about)
    if not masters:
        raise ValueError(f"{rdf.name}: no reaction with sides found (format changed?)")
    genes, enzymes_all = defaultdict(set), set()
    with open(rhea2uniprot, encoding="utf-8") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        if not {"MASTER_ID", "ID"} <= set(rd.fieldnames or []):
            raise ValueError(f"{rhea2uniprot.name}: expected columns MASTER_ID, ID; found {rd.fieldnames}")
        for r in rd:
            enzymes_all.add(r["MASTER_ID"])
            if g := uniprot_gene.get(r["ID"]):
                genes[r["MASTER_ID"]].add(g)
    out, generic = [], 0
    for rid in sorted(masters & set(genes), key=int):
        sides = []
        for s in ("_L", "_R"):
            acc = [accession.get(part_compound.get(p, ""), "") for p in side.get(rid + s, ())]
            generic += sum(1 for a in acc if not a.startswith("CHEBI:"))
            sides.append({canon(a, ph) for a in acc if a.startswith("CHEBI:")})
        out.append(Reaction(id=f"RHEA:{rid}", left=sides[0], right=sides[1], genes=genes[rid], transport=rid in transport))
    stats = {"master_reactions": len(masters), "reactions_with_any_swissprot_enzyme": len(masters & enzymes_all),
             "reactions_with_human_enzyme": len(out), "transport_reactions": sum(1 for r in out if r.transport),
             "participants_without_chebi_dropped": generic}
    return out, stats


# ---------------------------------------------------------------- Reactome
def _reactome_rows(path: Path, n_cols: int = 6):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) != n_cols:
                raise ValueError(f"{path.name}: expected {n_cols} tab-separated columns, found {len(p)}: {line[:80]!r}")
            if p[5] == "Homo sapiens":
                yield p


def read_reactome(chebi_rx: Path, gene_rx: Path, chebi_pw: Path, ph: dict[str, str]) -> tuple[list[Reaction], pl.DataFrame, dict]:
    """Human Reactome reactions with their small molecules and genes, and the small molecule to pathway table.
    Only rows with evidence code TAS are kept; IEA rows are counted and dropped. The gene file lists gene,
    transcript and protein ids for the same reaction; only gene ids (ENSG) are read."""
    mets, genes, dropped = defaultdict(set), defaultdict(set), Counter()
    for p in _reactome_rows(chebi_rx):
        if p[4] == "TAS":
            mets[p[1]].add(canon(p[0], ph))
        else:
            dropped["reaction_small_molecule_rows_not_TAS"] += 1
    for p in _reactome_rows(gene_rx):
        if not ENSG.fullmatch(p[0]):
            continue
        if p[4] == "TAS":
            genes[p[1]].add(p[0])
        else:
            dropped["reaction_gene_rows_not_TAS"] += 1
    rows = []
    for p in _reactome_rows(chebi_pw):
        if p[4] == "TAS":
            rows.append((canon(p[0], ph), p[1], p[3]))
        else:
            dropped["pathway_rows_not_TAS"] += 1
    v = source("reactome_small_molecules")["version"]
    pathways = pl.DataFrame(sorted(set(rows)), schema=["metabolite", "pathway", "pathway_name"], orient="row").with_columns(
        pl.lit("Reactome").alias("source"), pl.lit(v).alias("source_version"), pl.lit("curated").alias("evidence_type"))
    out = [Reaction(id=r, left=mets[r], genes=genes.get(r, set())) for r in sorted(mets)]
    stats = {"reactions_with_small_molecule": len(out), "reactions_with_small_molecule_and_gene": sum(1 for r in out if r.genes),
             "pathway_links": pathways.height, **dropped}
    return out, pathways, stats


# ---------------------------------------------------------------- tables
def currency(reactions: list[Reaction], share: float = CURRENCY_SHARE) -> dict[str, int]:
    """Metabolites that take part in more than `share` of the reactions -> the number of reactions they are in."""
    n = Counter(m for r in reactions for m in r.metabolites)
    return {m: c for m, c in n.items() if c > share * len(reactions)}


def gene_links(reactions: list[Reaction], src: str, version: str, cur: set[str]) -> pl.DataFrame:
    n, enzymatic = Counter(), set()
    for r in reactions:
        for m, g in product(r.metabolites, r.genes):
            n[m, g] += 1
            if not r.transport:
                enzymatic.add((m, g))
    rows = [(m, g, src, version, "curated", c, (m, g) not in enzymatic, m in cur) for (m, g), c in sorted(n.items())]
    return pl.DataFrame(rows, schema=GENE_COLS, orient="row")


def reaction_pairs(reactions: list[Reaction], src: str, version: str, cur: set[str]) -> pl.DataFrame:
    n = Counter()
    for r in reactions:
        for a, b in {tuple(sorted(p)) for p in product(r.left - cur, r.right - cur) if p[0] != p[1]}:
            n[a, b] += 1
    return pl.DataFrame([(a, b, src, version, "curated", c) for (a, b), c in sorted(n.items())], schema=PAIR_COLS, orient="row")


def graph_edges(genes: pl.DataFrame, pairs: pl.DataFrame, pathways: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """The three tables in the graph's edge schema (one row per source; `collapse` merges sources later).
    ACTS_ON_METABOLITE: gene -> metabolite, without currency metabolites and without Reactome rows.
    METABOLITE_REACTION: metabolite_a -> metabolite_b. The number of supporting reactions goes to `qualifiers`.
    METABOLITE_IN_PATHWAY: metabolite -> "REACT:<pathway id>", one row per pair (Reactome only)."""
    def quals(*cols: str) -> pl.Expr:
        return pl.struct(cols).struct.json_encode().alias("qualifiers")
    acts = genes.filter(~pl.col("currency") & (pl.col("source") != "Reactome")).select(
        pl.col("gene").alias("subject"), pl.lit("ACTS_ON_METABOLITE").alias("predicate"), pl.col("metabolite").alias("object"),
        "source", "source_version", "evidence_type", quals("n_reactions", "transport_only"))
    react = pairs.select(
        pl.col("metabolite_a").alias("subject"), pl.lit("METABOLITE_REACTION").alias("predicate"),
        pl.col("metabolite_b").alias("object"), "source", "source_version", "evidence_type", quals("n_reactions"))
    inpw = pathways.select(
        pl.col("metabolite").alias("subject"), pl.lit("METABOLITE_IN_PATHWAY").alias("predicate"),
        ("REACT:" + pl.col("pathway")).alias("object"), "source", "source_version", "evidence_type").unique(
        ["subject", "object", "source", "evidence_type"], maintain_order=True)
    return conform(acts), conform(react), conform(inpw)


def graph_nodes(chebi: pl.DataFrame, edges: list[pl.DataFrame]) -> pl.DataFrame:
    """Metabolite nodes for the ChEBI ids the edges use. An id that ChEBI does not list (retired) keeps its id as name."""
    ids = sorted({x for e in edges for c in ("subject", "object") for x in e[c].to_list() if x.startswith("CHEBI:")})
    names = dict(chebi.select("id", "name").iter_rows())
    v = source("chebi")["version"]
    return pl.DataFrame([(i, names.get(i) or i, NODE_TYPES["metabolite"], "ChEBI", v) for i in ids], schema=NODE_COLUMNS, orient="row")


def overlap(frame: pl.DataFrame, keys: list[str]) -> dict:
    """How many distinct links are found in one, two or three sources, and for each pair of sources."""
    per = frame.group_by(keys).agg(pl.col("source").unique().sort().alias("s"))
    by_n = dict(sorted(per.group_by(pl.col("s").list.len().alias("n")).len().iter_rows()))
    combos = dict(sorted((" + ".join(s), c) for s, c in per.group_by("s").len().iter_rows()))
    return {"distinct_links": per.height, "by_number_of_sources": {str(k): v for k, v in by_n.items()}, "by_sources": combos}


def uniprot_to_gene(pairs) -> dict[str, str]:
    """Swiss-Prot accession -> Ensembl gene, kept only when the accession names one gene."""
    by_acc = defaultdict(set)
    for gene, acc in pairs:
        if gene and acc:
            by_acc[acc].add(gene)
    return {a: next(iter(g)) for a, g in by_acc.items() if len(g) == 1}


def _project_uniprot(raw: Path) -> tuple[dict[str, str], str]:
    files = sorted((DATA / "raw" / "open_targets" / "target").glob("*.parquet"))
    if files:
        t = pl.read_parquet(files, columns=["id", "proteinIds"]).explode("proteinIds").drop_nulls("proteinIds")
        t = t.select(pl.col("id"), pl.col("proteinIds").struct.field("id").alias("acc"),
                     pl.col("proteinIds").struct.field("source").alias("src")).filter(pl.col("src") == "uniprot_swissprot")
        return uniprot_to_gene(t.select("id", "acc").iter_rows()), "Open Targets target table"
    with open(raw / "human_gem" / "genes.tsv", encoding="utf-8") as fh:
        pairs = [(r["genes"], acc) for r in csv.DictReader(fh, delimiter="\t") for acc in r["geneUniProtID"].split(";") if acc]
    return uniprot_to_gene(pairs), "Human-GEM genes.tsv (stand-in: only genes already in Human-GEM)"


def build(raw: Path, out: Path) -> dict:
    ph = read_ph_map(raw / "rhea" / "chebi_pH7_3_mapping.tsv")
    chebi = read_chebi(raw / "chebi" / "chebi_lite.obo.gz")
    names = dict(chebi.select("id", "name").iter_rows())
    acc_gene, map_name = _project_uniprot(raw)
    gem, gem_stats = read_human_gem(raw / "human_gem" / "Human-GEM.yml", raw / "human_gem" / "metabolites.tsv", ph)
    rhea, rhea_stats = read_rhea(raw / "rhea" / "rhea.rdf.gz", raw / "rhea" / "rhea2uniprot_sprot.tsv", acc_gene, ph)
    rx = raw / "reactome"
    reac, pathways, reac_stats = read_reactome(rx / "ChEBI2ReactomeReactions.txt", rx / "Ensembl2ReactomeReactions.txt",
                                               rx / "ChEBI2Reactome.txt", ph)
    stats = {"sources": {}, "uniprot_map": map_name, "uniprot_accessions_mapped": len(acc_gene),
             "currency_share": CURRENCY_SHARE, "chebi_terms": chebi.height}
    genes, pairs = [], []
    for name, key, reactions, st in (("Human-GEM", "human_gem", gem, gem_stats), ("Rhea", "rhea", rhea, rhea_stats),
                                     ("Reactome", "reactome_small_molecules", reac, reac_stats)):
        version = source(key)["version"]
        cur = currency(reactions)
        g, p = gene_links(reactions, name, version, set(cur)), reaction_pairs(reactions, name, version, set(cur))
        genes.append(g)
        pairs.append(p)
        mets = {m for r in reactions for m in r.metabolites}
        stats["sources"][name] = st | {
            "metabolites": len(mets), "metabolites_not_in_chebi": sum(1 for m in mets if m not in names),
            "genes": g["gene"].n_unique(), "metabolite_gene_links": g.height,
            "metabolite_gene_links_non_currency": g.filter(~pl.col("currency")).height, "metabolite_reaction_pairs": p.height,
            "currency_removed": [{"id": m, "name": names.get(m), "reactions": c} for m, c in sorted(cur.items(), key=lambda kv: -kv[1])]}
    genes, pairs = pl.concat(genes), pl.concat(pairs)
    stats["overlap_metabolite_gene_non_currency"] = overlap(genes.filter(~pl.col("currency")), ["metabolite", "gene"])
    stats["overlap_metabolite_reaction"] = overlap(pairs, ["metabolite_a", "metabolite_b"])
    used = set(genes["metabolite"]) | set(pairs["metabolite_a"]) | set(pairs["metabolite_b"]) | set(pathways["metabolite"])
    stats["metabolites_total"] = len(used)
    out.mkdir(parents=True, exist_ok=True)
    chebi.filter(pl.col("id").is_in(sorted(used))).write_parquet(out / "chebi.parquet")
    genes.write_parquet(out / "metabolite_gene.parquet")
    pairs.write_parquet(out / "metabolite_reaction.parquet")
    pathways.write_parquet(out / "metabolite_pathway.parquet")
    acts, react, inpw = graph_edges(genes, pairs, pathways)
    nodes = graph_nodes(chebi, [acts, react, inpw])
    assert all(e.columns == list(EDGE_SCHEMA) for e in (acts, react, inpw))
    inpw.write_parquet(out / "edges_metabolite_in_pathway.parquet")
    acts.write_parquet(out / "edges_acts_on_metabolite.parquet")
    react.write_parquet(out / "edges_metabolite_reaction.parquet")
    nodes.write_parquet(out / "nodes_metabolite_chebi.parquet")
    stats["graph_form"] = {
        "in_graph": False, "nodes_metabolite_chebi": nodes.height,
        "ACTS_ON_METABOLITE": {"rows": acts.height, "distinct_edges": acts.select("subject", "object").n_unique(),
                               "by_source": dict(sorted(acts.group_by("source").len().iter_rows()))},
        "METABOLITE_REACTION": {"rows": react.height, "distinct_edges": react.select("subject", "object").n_unique(),
                                "by_source": dict(sorted(react.group_by("source").len().iter_rows()))},
        "METABOLITE_IN_PATHWAY": {"rows": inpw.height, "distinct_edges": inpw.select("subject", "object").n_unique(),
                                  "metabolites": inpw["subject"].n_unique(), "pathways": inpw["object"].n_unique(),
                                  "by_source": dict(sorted(inpw.group_by("source").len().iter_rows()))}}
    return stats


GRAPH_FILES = {"ACTS_ON_METABOLITE": "acts_on_metabolite", "METABOLITE_REACTION": "metabolite_reaction",
               "METABOLITE_IN_PATHWAY": "metabolite_in_pathway"}


def into_graph(out: Path, processed: Path) -> dict:
    """Copy the graph-form tables to where `make graph` reads. Pathway edges need an existing pathway node."""
    pathways = set(pl.read_parquet(processed / "nodes_pathway.parquet", columns=["id"])["id"])
    stats, kept = {}, []
    for pred, rel in GRAPH_FILES.items():
        e = pl.read_parquet(out / f"edges_{rel}.parquet")
        n_in = e.height
        if pred == "METABOLITE_IN_PATHWAY":
            e = e.filter(pl.col("object").is_in(sorted(pathways)))
        e.write_parquet(processed / f"edges_{rel}.parquet")
        kept.append(e)
        stats[pred] = {"rows_in": n_in, "rows_written": e.height, "dropped_no_pathway_node": n_in - e.height}
    used = {x for e in kept for c in ("subject", "object") for x in e[c].to_list()}
    nodes = pl.read_parquet(out / "nodes_metabolite_chebi.parquet").filter(pl.col("id").is_in(sorted(used)))
    nodes.write_parquet(processed / "_nodes_metabolite_r4.parquet")
    return stats | {"in_graph": True, "nodes_metabolite_chebi": nodes.height}


def main() -> None:
    import sys
    report = PROCESSED / "metabolites_r4.json"
    if "--into-graph" in sys.argv[1:]:
        stats = json.loads(report.read_text())
        stats["into_graph"] = into_graph(OUT, PROCESSED)
        report.write_text(json.dumps(stats, indent=1))
        print(json.dumps(stats["into_graph"], indent=1))
        return
    stats = build(RAW, OUT)
    report.write_text(json.dumps(stats, indent=1))
    print(json.dumps({k: v for k, v in stats.items() if k != "sources"}, indent=1))


if __name__ == "__main__":
    main()
