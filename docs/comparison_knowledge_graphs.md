# DIG beside four other biomedical knowledge graphs

Roadmap R8 item 4. Written 2026-12-04. Status: a design note, not a benchmark. Nothing here was measured by DIG, and
no data from the four graphs was downloaded for it (PrimeKG's indication edges were already an approved source).

## How to read this note

- Every statement about another graph has a source in brackets. The facts were collected on 2026-12-04 from the papers
  (PubMed Central full text), the projects' README files and their hosting pages. The pages were read through a tool
  that summarises, so the wording below is paraphrase: check the source before quoting any of it.
- "Not stated" means the pages read did not say. It does not mean the graph lacks the feature.
- Sizes are not comparable across graphs. Each project counts nodes and edges its own way (directed or undirected
  rows, merged or unmerged synonyms, whether literature and compounds are nodes). A larger count is not more knowledge.
- DIG's own numbers are copied from `reports/graph_stats.json` and `reports/v3/benchmark.md`; if those files change,
  this note is out of date.
- Gaps in the research are listed at the end.

Sources, by short name:

| Short name | Source |
|---|---|
| SPOKE paper | Morris et al., Bioinformatics 2023, https://doi.org/10.1093/bioinformatics/btad080 (full text https://pmc.ncbi.nlm.nih.gov/articles/PMC9940622/) |
| PSEV paper | Nelson et al., Nature Communications 2019, https://doi.org/10.1038/s41467-019-11069-0 (abstract only) |
| SPOKE MS paper | https://doi.org/10.1093/jamia/ocab270 (abstract only) |
| KG2 paper | Wood et al., BMC Bioinformatics 2022, https://doi.org/10.1186/s12859-022-04932-3 (full text https://pmc.ncbi.nlm.nih.gov/articles/PMC9520835/) |
| KG2 README | https://github.com/RTXteam/RTX-KG2/blob/master/README.md |
| KG2 versions | https://github.com/RTXteam/RTX-KG2/blob/master/docs/kg2-versions.md |
| KGML-xDTD | https://doi.org/10.1093/gigascience/giad057 (full text https://pmc.ncbi.nlm.nih.gov/articles/PMC10441000/; last third not read) |
| PrimeKG paper | Chandak et al., Scientific Data 2023, https://doi.org/10.1038/s41597-023-01960-3 (full text https://pmc.ncbi.nlm.nih.gov/articles/PMC9893183/) |
| PrimeKG README | https://github.com/mims-harvard/PrimeKG |
| PrimeKG Dataverse | https://doi.org/10.7910/DVN/IXA7BM |
| TxGNN paper | Huang et al., Nature Medicine 2024, https://doi.org/10.1038/s41591-024-03233-x (full text https://pmc.ncbi.nlm.nih.gov/articles/PMC11645266/) |
| CKG paper | Santos et al., Nature Biotechnology 2022, https://doi.org/10.1038/s41587-021-01145-6 (full text https://pmc.ncbi.nlm.nih.gov/articles/PMC9110295/) |
| CKG README | https://github.com/MannLabs/CKG |
| CKG Mendeley | https://data.mendeley.com/datasets/mrcf7f4tc2/3 |

## The four graphs in brief

**SPOKE** (UCSF). About 27 million nodes of 21 types and 53 million edges of 55 types, from 41 databases; the paper
gives no date or version for these counts [SPOKE paper]. It has its own schema on Neo4j and follows the Biolink Model
where practical [SPOKE paper]. Nodes and edges keep properties from their source [SPOKE paper]. It is not offered as a
bulk download, to avoid redistributing content under several licences; access is a REST API and a web explorer
[SPOKE paper]. The paper states no licence for SPOKE itself. It is rebuilt weekly [SPOKE paper]. The paper says
predictions and text mining are not a priority, but the graph does include some computed and literature-derived
content (compound-target predictions, the DISEASES database, disease-disease edges from MeSH co-occurrence)
[SPOKE paper]. Its distinctive use is projecting patients' electronic health record codes onto the graph as
embeddings [PSEV paper]; one study reports predicting multiple sclerosis three years before diagnosis with an AUC of
0.83 [SPOKE MS paper; how the split was made was not read].

**RTX-KG2** (NCATS Translator). The paper's version (2.7.3) has 10.2 million nodes and 54.0 million edges before
merging synonyms and 6.4 million nodes and 39.3 million edges after, with 77 predicates and 56 node categories, from 70
sources [KG2 paper]. A version dated 2026-02-24 lists about 5.8 million nodes and 36.3 million edges after merging
[KG2 versions]. It uses the Biolink Model as its schema, and edges carry their knowledge source and, where available,
publications; there are no confidence scores [KG2 paper]. About a third of its edges (19.3 million) come from SemMedDB,
which is text-mined [KG2 paper]. The README says the graph's content is encumbered by licences such as UMLS that
prevent redistribution, and also says dumps are available for download; building it needs UMLS, DrugBank and SemMedDB
files obtained by the user [KG2 README, KG2 paper]. Access is by file dumps, a TRAPI API and a browser interface
[KG2 paper, KG2 README]. It is rebuilt about monthly [KG2 paper]. No predictions are described as stored in the graph
[KG2 paper]. A drug-repurposing model built on it, KGML-xDTD, splits each drug's pairs at random 8/1/1, so every drug
is seen in training, and its positives include SemMedDB "treats" pairs [KGML-xDTD].

**PrimeKG** (Harvard). 129,375 nodes of 10 types and 4,050,249 undirected edges of 30 types, with data up to
1 June 2021, from 20 sources [PrimeKG paper]. The README says 29 edge types, and the TxGNN paper reports 123,527
nodes for the graph it used [PrimeKG README, TxGNN paper]. It is one table of triples with its own schema; no per-edge
source, publication or evidence field is described [PrimeKG paper]. The Dataverse record is CC0 1.0 and the code is
MIT; neither page addresses the terms of DrugBank, CTD or DisGeNET, which are among its sources [PrimeKG Dataverse,
PrimeKG README]. Access is bulk CSV only [PrimeKG paper]. No update cadence is given, and the README says it has been
superseded by a newer graph [PrimeKG README]. Its distinctive content is text descriptions of drugs and diseases and
separate indication, contraindication and off-label edges [PrimeKG paper]. The paper's own check is network proximity
on FDA approvals after June 2021 (closer than chance in 8 of 10) [PrimeKG paper]. TxGNN, trained on this graph, holds
out whole diseases and whole disease areas (zero-shot) and compares with a random pair split; it checks ten later
approvals but has no time-based split [TxGNN paper].

**Clinical Knowledge Graph** (Mann lab). Close to 20 million nodes and 220 million relationships, with 36 node labels
and 47 relationship types [CKG paper]; the README says more than 16 million nodes, and the count of source databases
is 25 or 26 depending on the page [CKG README, CKG paper, CKG Mendeley]. It has its own Neo4j model [CKG paper]. The
code is MIT and a database dump is on Mendeley Data under CC BY 4.0, last changed in 2021; the README says the
included databases keep their own licences, and SNOMED CT, DrugBank and PhosphoSitePlus must be obtained separately
[CKG README, CKG Mendeley, CKG paper]. Access is a Neo4j dump, Docker images and a Python package; no public API is
described [CKG paper]. It includes text mining over almost 7 million abstracts and articles [CKG paper]. Its
distinctive part is not the graph but the analysis around it: a proteomics pipeline that takes the output of common
mass-spectrometry tools through statistics to a report, interpreted against the graph [CKG paper]. Link prediction is
mentioned without a benchmark [CKG paper].

## Side by side

DIG's column comes from this repository (`reports/graph_stats.json`, `sources.yaml`, `dig/schema.py`, `README.md`).

| | DIG | SPOKE | RTX-KG2 | PrimeKG | CKG |
|---|---|---|---|---|---|
| Nodes / edges (each project's own count) | 231,968 / 7,208,015 | about 27 M / 53 M | about 5.8 M / 36.3 M (2026 version, merged) | 129,375 / 4,050,249 | about 20 M / 220 M |
| Schema | own predicates with domain and range rules, each mapped to Biolink; KGX export | own, Biolink where practical | Biolink | own | own |
| Per-edge source | yes, with version | source properties kept | yes, with publications where available | not described | not confirmed |
| Evidence typing | four types kept apart on every edge | not described | none (source only) | none described | not confirmed |
| Text-mined content | yes, typed `text_mined` and separable | some | about a third of edges | not stated | yes |
| Predictions in the graph | no; kept in separate tables | some computed content | none described | not stated | not stated |
| Full download | code and reports public; graph rebuilt from pinned sources; release tarball of shippable edges written but not yet published | no | dumps, with licence caveats | yes, CC0 | yes, CC BY 4.0, minus three sources |
| Programmatic access | DuckDB store, read-only MCP server (local) | REST API | TRAPI API | none | none public |
| Web app | static site | explorer | browser interface | none | local Dash app |
| Update cadence | manual, pinned versions | weekly | about monthly | none stated | none stated; dump from 2021 |
| Predictive evaluation published | time split, zero-shot and random, each against a popularity baseline | patient-level prediction | random per-drug split (KGML-xDTD) | zero-shot by disease area, plus random (TxGNN) | none |

## What each has that DIG lacks

- **Scale and breadth.** All but PrimeKG are one to two orders of magnitude larger by their own counts. SPOKE and
  RTX-KG2 cover compounds, foods, organisms and literature far beyond DIG's disease-centred scope [SPOKE paper,
  KG2 paper].
- **Automatic rebuilds.** SPOKE is rebuilt weekly and RTX-KG2 about monthly [SPOKE paper, KG2 paper]. DIG is rebuilt
  by hand from pinned versions, which is reproducible but goes stale.
- **A standard query interface.** RTX-KG2 answers TRAPI queries and is registered with Translator [KG2 paper]. DIG has
  an MCP server that runs locally; a TRAPI endpoint is not started and is Ekue's decision.
- **Patient-level use.** SPOKE's embeddings of health-record codes have no counterpart in DIG [PSEV paper]. DIG has no
  patient data and uses only published aggregate comorbidity tables.
- **An analysis pipeline for a user's own data.** CKG takes a proteomics experiment from raw quantities to a report
  [CKG paper]. DIG analyses only its own graph.
- **Text features.** PrimeKG ships descriptions of drugs and diseases for use as model features [PrimeKG paper]. DIG
  has disease text embeddings for its Map, but no drug descriptions.
- **Synonym merging across many vocabularies.** RTX-KG2 publishes a version with equivalent nodes merged
  [KG2 paper]. DIG maps diseases to MONDO through one-to-one cross-references only and drops the rest.

## What DIG has that the others, as described, do not

Each line is limited to what the pages read say; a feature may exist without being described there.

- **Evidence types as a hard rule.** Every DIG edge is `curated`, `statistical`, `text_mined` or `predicted`, and
  predicted content never enters the graph. None of the four papers describes such a typing; RTX-KG2 records the
  source but mixes a large text-mined share with curated content under one schema [KG2 paper].
- **A licence gate that reaches the published files.** DIG keeps non-redistributable sources out of everything it
  publishes (`edges_shippable`, the web audit). SPOKE avoids the problem by not offering a download; RTX-KG2's README
  says its content is encumbered; the PrimeKG and CKG pages leave upstream terms to the user
  [SPOKE paper, KG2 README, PrimeKG README, CKG README]. DIG's filter has only been tested on synthetic data so far.
- **A prospective benchmark with a popularity baseline.** DIG evaluates on associations dated after the training
  release and reports that no method beats popularity there. Of the evaluations read, KGML-xDTD uses a random split
  and TxGNN uses zero-shot and random splits with no time split [KGML-xDTD, TxGNN paper]. Whether those papers compare
  against a popularity baseline was not checked, so this note does not claim they lack one.
- **Network-medicine analyses shipped with the graph.** Modules, separation, proximity, comorbidity and life-course
  layers are computed and reported in the repository. The four graphs are mainly data resources; PrimeKG's paper
  includes one proximity check [PrimeKG paper].
- **Non-genetic and population layers in one place.** Age-layered comorbidity from hospital data, CpG sites, plasma
  protein biomarkers. Whether the other graphs hold similar layers was not checked.

## What this suggests for DIG

These are proposals, not decisions.

1. Publishing the shippable release tarball would put DIG in the same position as PrimeKG and CKG (a citable download)
   while keeping the licence filter. It needs the store to be built and checked on the real graph first.
2. A TRAPI endpoint is the one feature that would make DIG usable from the Translator tools RTX-KG2 already serves.
   It is a new public interface and waits for a decision.
3. DIG's benchmark could be run on PrimeKG's indication edges with DIG's time split, to show how a random or zero-shot
   result changes under a prospective one. PrimeKG is already an approved source; this would be a new analysis.
4. DIG should not try to match scale. Its claim is typed evidence and honest evaluation on a smaller graph.

## What was not verified

- SPOKE's terms of use (the project's data page refused automated reading), the date of its node and edge counts and
  the full list of its 41 sources.
- Whether RTX-KG2's public dumps contain UMLS, DrugBank and SemMedDB content.
- The supplementary tables of the RTX-KG2 and CKG papers, and the last part of several full texts.
- Whether CKG's published dump omits the three licensed sources (inferred from its install steps).
- Per-edge provenance in CKG, and which subsets of DisGeNET and CTD PrimeKG uses.
- The split used in the SPOKE multiple-sclerosis study, and TxGNN's split ratios.
- Any comparison of content overlap between DIG and the four graphs: none was computed.
