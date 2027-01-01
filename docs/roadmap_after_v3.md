# Roadmap after v3: what the work of 200 systems-biology researchers suggests for DIG

Written 2026-12-03 from Ekue's list "Top 200 systems biology researchers for Disease Intelligence Graph".

## How this was made, and its limits

- The input is the list itself: each researcher, what they are known for, and a suggested use for DIG.
- I matched each row against what is already in the repository (`sources.yaml`, `dig/`, `reports/v3/`) and against my
  own knowledge of the published methods and resources.
- **I did not re-read the papers or check any website for this document.** No licence, file size or download address
  below has been verified. Every new source still has to pass the licence gate in `CLAUDE.md` (candidate entry in
  `sources.yaml`, licence table, Ekue's approval) before anything is downloaded.
- No number in this document is a result. Expected benefits are reasons to try something, and each item names the
  test that decides whether it stays.
- Affiliations in the list were marked unverified and are not used here.

## What the list says about where DIG stands

Of the 200 rows, 41 are already in DIG, 3 were tried in v3 and reported as not beating the baseline,
134 map to an item on this roadmap, 6 are blocked or limited by a licence, and 16 are not planned
(mostly because they need patient-level data, which a public static graph cannot hold). The full table is at the end.

Three things stand out.

1. **DIG already covers the classical network-medicine core.** Disease modules, separation, proximity, DIAMOnD, the
   diseasome, multiplex analysis, comorbidity and four interactomes are in. More methods of the same family are
   unlikely to change the main result, because v3 showed that these methods mostly rediscover well-studied genes.
2. **The largest gap is human-genetic causal evidence.** About 30 rows (Mendelian randomisation, TWAS, MAGMA, QTL
   atlases, constraint, genetic correlation, heritability enrichment) point at evidence that does not depend on how
   much has been published about a gene. This is the most plausible route to beating popularity, and DIG has only
   part of it (L2G, rE2G, UKB-PPP pQTLs).
3. **The second gap is honest evaluation against outside benchmarks.** Several rows are about bias and benchmarking
   (degree-aware permutation, degree leakage, the DREAM module challenge, Therapeutics Data Commons, target
   development level). They cost little, need almost no new data, and make every later claim stronger.

## The rule for every item

The v3 goal does not change: predictions that measurably beat the popularity baseline on prospective and zero-shot
holdouts, reported honestly where they do not. So:

- A new **method** is a registered `Scorer`. It is kept in the ensemble only if `make bench` shows its paired 95%
  interval against popularity above zero on a prospective or zero-shot split. Otherwise it is reported as a negative
  result and left out.
- A new **data layer** must either feed a scorer that passes that test, or answer a question a reader of the app
  actually asks. "More layers" alone is not a reason.
- A feature built from data newer than a time split is leaky on that split and must be flagged. This matters most for
  GWAS-derived features (R2).
- Evidence types stay separate, predictions stay out of the graph, local-only sources never ship, and every new
  algorithm gets a known-answer test on a synthetic graph.
- The build machine is an 8 GB laptop. Items that need a GPU or cohort-scale data are marked.

## The roadmap

Items are in the order I would do them. R1 and R2 carry most of the expected value.

### R1. Stronger baselines and a harder benchmark (no large downloads)

*Draws on: Kovács (L3), Sharan and Raphael (propagation, heat diffusion), Cowen (diffusion state distance), Baudot and
Valdeolivas (multilayer random walk), Berger and Peng (Mashup), Krishnan (GenePlexus), Fiscon (SAveRUNNER),
Himmelstein and Greene (metapaths, edge prior), Koyutürk, Blumenthal and Bonner (degree bias), Bergmann and Gustafsson
(module benchmarks), Hoyt (PyKEEN), Aloy (Bioteque), Hoehndorf (ontology embeddings), Oprea (target development
level), Huang (Therapeutics Data Commons), Agrawal (unconnected modules).*

What to build:

1. **Scorers:** L3 path counts, random walk with restart on one network and across the layers, diffusion state
   distance, similarity-adjusted proximity, metapath (degree-weighted path count) features, and a supervised
   positive-unlabelled gene classifier on network features.
2. **A degree-aware null:** the edge-prior permutation test from Hetionet, as a second null beside the degree and
   literature null of Phase 1. Report every scorer against both.
3. **Benchmark splits by how studied a target is:** use target development level (Pharos) or paper counts frozen at
   the split date to report results separately for little-studied and well-studied genes. A method that wins only on
   well-studied genes has not beaten popularity in any useful sense.
4. **Outside benchmarks:** run DIG's scorers on a Therapeutics Data Commons drug-disease task and on the DREAM
   disease-module challenge networks, so results can be compared with published ones.
5. **A plain statistic for the Methods page:** the share of diseases whose gene set is not connected in each network.

Why it could help: these are the strongest cheap baselines DIG does not yet have, and the stratified benchmark shows
where any gain actually is.

Cost: CPU only; diffusion on the consensus network needs sparse solvers and streaming, not dense matrices.

Status, 2026-12-31: item 5 (the plain statistic) is computed by the benchmark (`connectivity`) and the Methods page
shows it, with the new-candidate and little-studied results, once a benchmark run carries them.

Status, 2026-12-31: similarity-adjusted proximity (item 1) is written as the scorer `proximity_similarity_adjusted`
(`similarity_adjusted` in `dig/eval/r1.py`), from the Methods of Fiscon et al. 2021. The paper leaves several details
open; the choices are listed in the function and were not tried against a split. Synthetic tests only.

Status, 2026-12-31: item 3 is written (`studied_strata`, `level_strata` in `dig/eval/r1.py`; section in the benchmark
report): each scorer among little-studied and well-studied candidates by training-label count, and by development
level where the table exists (today's data: description only on a time split). Item 2's pair-level check against the
edge prior is written too (`dig/eval/pairs.py`). Neither has run on real data.

Done when: every new scorer has a row in `reports/v3/benchmark.md` with its interval against popularity, on both
nulls, split by target development level. Expected outcome, stated in advance: most will not beat popularity on the
time split; the report says so.

Risk: outside benchmarks may share labels with DIG's training data. Check the overlap and report it.

### R2. Human-genetic causal evidence

*Draws on: Davey Smith, Hemani and Gaunt (Mendelian randomisation, OpenGWAS, EpiGraphDB), Im and Gusev (PrediXcan,
TWAS), Posthuma (MAGMA), Franke (eQTLGen), Lappalainen (tissue eQTLs), Langenberg, Zeggini and Suhre (protein and
metabolite QTLs), MacArthur (constraint), Neale (genetic correlation), Daly (FinnGen), Finucane and Price
(heritability enrichment), Pritchard (omnigenic model), Beltrao and Zhao (GWAS on networks), Kellis, Bernstein, Ernst,
Kundaje, Claussnitzer and Min (regulatory annotation).*

What to build:

1. **Gene-level genetic scores per disease** from published summary results: MAGMA-style gene scores, TWAS and
   colocalisation hits, and protein-QTL Mendelian randomisation where a public table exists. Use published results;
   do not run GWAS pipelines on the laptop.
2. **A new predicate for causal-inference evidence** (for example `MR_SUPPORTS`), with evidence type `statistical` and
   a qualifier for the method, so Mendelian randomisation is never mixed with plain association.
3. **Constraint on gene nodes** (gnomAD loss-of-function intolerance) as a feature and a safety note.
4. **Disease-disease genetic correlation** as a new layer in the Map and Compare, next to shared genes and
   comorbidity. It also gives the "genetic share" of comorbidity that Phase 6 had to skip.
5. **A second biobank for the time split:** FinnGen releases are dated, so associations first reported after the
   split date are a clean prospective test set.
6. **Scorers:** genetics-only (no network), and network expansion seeded by genetic scores.

Status (2026-12-03): the first step needs no new source and is written in `dig/eval/r2.py`. Four scorers read only
the Open Targets 21.09 release, which is already approved, so they are frozen at the split date: mouse-model
evidence, Europe PMC text-mining evidence (a literature covariate that is not leaky), the strongest other
non-genetic evidence, and genetic evidence for the disease's MONDO relatives. Tested on synthetic tables; no numbers
until `make bench` runs on the data machine. The datasource identifiers were written without the file at hand, so
the scorers raise if they find none and the benchmark report lists what each one read. The licence gate was decided on
2026-12-03 (see `sources.yaml`): gnomAD constraint and Pharos/TCRD development levels are approved and shippable,
FinnGen manifests and credible sets are approved for local analysis only, eQTLGen and the genetic-correlation set
are held, and OpenGWAS, EpiGraphDB and GWAS Atlas are rejected. The ingest for the three approved sources is written
(`dig/ingest/genetics_r2.py`). FinnGen endpoints are mapped to MONDO through
ICD-10 (`dig/ingest/finngen_map.py`). The FinnGen prospective split is written
(`dig/eval/finngen_split.py`) with R6 (early 2022) as the baseline, because R12 to R13 gave too few diseases. It is still small.
Still to do:
use constraint and development level as features, and show them on gene pages.

Why it could help: genetic support is the best-documented predictor of which drug targets succeed in trials, and it
does not depend on how many papers a gene has.

Leakage: on a time split, only GWAS published before the split date may feed a feature. Most public gene-score tables
are current, so they are leaky on the 2021 split unless rebuilt from dated studies. Each scorer must carry the
`leaky` flag where this cannot be done.

Cost: summary tables are from megabytes to a few gigabytes each. Anything over 2 GB needs Ekue's approval first.

Done when: the genetics-only scorer is on the leaderboard with a non-leaky variant, and the README says plainly
whether genetics beats popularity on the time and zero-shot splits.

Risk: this may only confirm what L2G already captures. The Phase 3 result (rE2G did not beat L2G) is a warning.

### R3. Direction and mechanism

*Draws on: Saez-Rodriguez (OmniPath, decoupleR, CARNIVAL), Demir and Sander (CausalPath, Pathway Commons), Gyori and
Sorger (INDRA), Korcsmáros (SignaLink), Domingo-Fernández (drug2ways), Glass, Quackenbush and Kuijjer (regulatory
networks), Golub (Repurposing Hub), Iorio (dependency maps), Ruppin (synthetic lethality), Cheng, Aittokallio and Shao
Li (combinations and multi-target scoring), Keiser (predicted off-targets), Tatonetti, Altman, Bork and Iyengar
(adverse events and pharmacogenomics).*

Phase 2 found that direction labels built on SIGNOR do not predict held-out outcomes. The likely cause is coverage:
few drug-to-disease routes have a sign on every step. So:

1. **Decide the OmniPath gate.** It has been `candidate` since Phase 2. Only edges whose every upstream resource is
   redistributable could ship.
2. **Add regulatory edges** (transcription factor to gene) from the public GRAND/netZoo networks, including the sex-
   specific ones.
3. **Add text-mined signed statements** from INDRA with their belief scores, as `text_mined` evidence.
4. **Rebuild the direction label** as a signed path count over the larger signed graph, and re-run the Phase 2 test
   unchanged. If it still fails, direction stays exploratory and the report says why.
5. **Drug annotations:** clinical phase and mechanism from the Repurposing Hub; gene dependency from DepMap on gene
   pages; synthetic-lethal pairs as labelled hypotheses for cancers; combination hypotheses for diseases with two
   separated modules.

Status (2026-12-04): the re-test is written (`dig/v3/signed_r3.py`, `make r3-signed`): it runs the Phase 2 test
unchanged on every signed graph available, with shortest-path and walk counting, and reports coverage. No signed
source beside SIGNOR is approved yet, so the "larger graph" part waits for the licence gate.

Done when: the direction label's held-out test is re-run on the larger graph and reported, pass or fail.

Risk: licences. Pathway Commons, PharmGKB, DepMap and STITCH each need a per-source check.

### R4. An open metabolite layer

*Draws on: Nielsen and Mardinoglu (Human-GEM), Palsson and Thiele (Recon, Virtual Metabolic Human), Suhre,
Kastenmüller, Krumsiek and Orešič (population metabolomics), Langenberg (metabolite-disease atlas).*

HMDB is local-only, so the new filter removes most of the metabolite layer from the public site. Replace it with
sources that can ship:

1. Metabolite to enzyme-gene links from an open genome-scale metabolic model, with ChEBI identifiers.
2. Metabolite to disease links from metabolite GWAS and published metabolite-disease atlases, as `statistical`.
3. A metabolite-metabolite reaction network, so a disease's metabolites can be read as a pathway and not a list.

Status (2026-12-04): licence gate decided. Human-GEM, ChEBI, Rhea and three more Reactome files are approved as
shippable (CC BY 4.0 or CC0); MetaNetX and the 2025 metabolome-phenome atlas are held; MarkerDB, PathBank,
BiGG/Recon3D, VMH, KEGG and two paper data sets are not proposed. Items 1 and 3 have an ingest
(`dig/ingest/metabolites_r4.py`, `make fetch-r4`, `make r4-ingest`) that writes metabolite-gene, metabolite-metabolite
and metabolite-pathway tables with ChEBI ids, and also as graph edges under three new predicates
(`ACTS_ON_METABOLITE`, `METABOLITE_REACTION`, `METABOLITE_IN_PATHWAY`); nothing is in the graph or the web bundle yet. Metabolite nodes now use ChEBI ids
(the HMDB ingest was changed on 2026-12-04), and `make r4-graph` is the opt-in step that adds the edges; it has not run. Known limit: about 46%
of the metabolites Human-GEM uses have no ChEBI id and are left out. Item 2 has no new open table: the metabolite
GWAS already in DIG (GWAS Catalog through Open Targets) is the only shippable metabolite-to-disease evidence found,
so the "done when" below cannot be met in full yet.

Done when: the metabolite layer on the public site is built only from shippable sources, `make web-audit` is clean,
and the Phase 4 metabolomics evaluation is re-run on the new layer.

### R5. Context: tissue, cell type, complex and structure

*Draws on: Troyanskaya (HumanBase), Jurisica (IID), Insuk Lee (HumanNet), Lage, Benson and Teichmann (cell-type and
multicellular modules), Marcotte and Orchard (complexes), Lundberg (subcellular location), Haiyuan Yu (structural
interactome), Kuster (protein abundance), Haniffa (immune atlases), Sharma (module validation).*

1. **HumanNet as a fifth network** for the robustness count on hypotheses, and IID or HumanBase to restrict a module
   to the tissue where the disease acts.
2. **Protein complexes as nodes**, so a module can be read as "three subunits of one complex".
3. **Interface variants on the Structure tab:** where a disease variant sits on a known interaction interface.
4. **Subcellular location** on gene nodes.

Done when: tissue-restricted modules are tested against the unrestricted ones with the same null. Phase 3's warning
applies here too: the cell-type lens roughly matched the expression-only one.

Status, 2026-12-31: licence research only. Eight sources are in `sources.yaml` as `candidate` (HumanNet, IID,
HumanBase, CORUM, Complex Portal, the Human Protein Atlas location table, Interactome INSIDER, hu.MAP 3.0). None of
their official licence pages could be opened from the cloud session, so each entry says what was read instead and
needs a browser check. Nothing was downloaded and nothing is built.

### R6. Integration and module interpretation (lower priority)

*Draws on: Goldenberg (similarity network fusion), Cantini (integration benchmark), Shamir (NEMO), Lê Cao (DIABLO),
Bin Zhang, Horvath and Battle (co-expression), Xia Yang (key drivers), Yang-Yu Liu (controllability), Teschendorff
(CpG modules), Pržulj (graphlets), Krogan (host-pathogen interactions).*

Fuse the disease-disease layers into one network and compare it with the reducibility result of Phase 6. Add
co-expression modules and key-driver analysis as annotations on a disease module. None of this is expected to move
the benchmark; it is for interpretation.

Status, 2026-12-31: the fusion is done (`dig/v3/fusion_r6.py`, `make r6-fusion`, `reports/v3/fusion_r6.md`), run on
the committed diseasome projections with rules fixed beforehand and one setting. The fused network beats a plain average and a degree baseline by the
first rule, but a follow-up check shows the gain is mostly diffusion: it does not beat a diffused plain average by
the rule set for that check. Both results and the caveats are in the report. Co-expression
modules and key-driver analysis are not started (they need expression data and the graph).

### R7. Checks against the real world

*Draws on: Brunak (Danish trajectories), Hidalgo (HuDiNe), Rzhetsky, Valencia and Paccanaro (comorbidity and
similarity), Denny and Ritchie (phecodes, PheWAS), Cheng and Fei Wang (validation in health records).*

1. Compare the Austrian comorbidity pairs and the life-course communities with a second country's published pairs.
   Agreement across countries is the simplest test of whether a community is real.
2. Map ICD-10 codes to phecodes, which are built for this purpose and less coarse than three-character codes.
3. Validation of hypotheses in patient records is out of reach for a public project. The honest substitute is what
   v3 already has: trial outcomes, used locally.

Status, 2026-12-07: done for one second country. Two Danish tables (Westergaard 2019, Siggaard 2020; CC BY 4.0) were
approved and compared with the Austrian pairs in `dig/v3/replication.py` (`make fetch-r7`, `make v3-replication`);
the numbers are in `reports/v3/comorbidity_replication.md`. The "done when" below is met in a weaker form than it
asks: communities are tested as sets of codes, because no Danish table has age strata, and the report is a separate
one, not the life-course report. The only age-stratified candidates (Catalonia primary care, the English CALIBER
atlas) are held. Item 2: Phecode Map 1.2 states no licence and is used locally; with three-character Austrian codes
it can only merge codes, so it does not give the finer grouping hoped for.

Done when: the life-course report states how many of its communities are reproduced in the second data set.

### R8. Interoperability and access for agents

*Draws on: Mungall (SSSOM), Hoyt (Bioregistry), Dumontier (FAIR), Reese (KG-Hub), Su, Wu, Bizon and Ramsey
(Translator, BioThings, ROBOKOP, RTX-KG2), Ideker (NDEx), Baranzini and Mann (SPOKE, Clinical Knowledge Graph),
Schneider, Ostaszewski and Balling (Disease Maps), Jensen (DISEASES), Pico (WikiPathways).*

1. Publish cross-reference mappings as SSSOM files and validate prefixes against Bioregistry.
   Status, 2026-12-04: `dig/sssom.py` (`make sssom`) writes `reports/mappings/`. The ICD-10 to MONDO file is written
   from a committed table; the MONDO cross-reference file and the EFO bridge need the data machine. Bioregistry
   was approved and the prefix check ran: all 15 identifier prefixes found, six URI prefixes aligned to Bioregistry.
2. Add query-by-path and "explain this hypothesis" tools to the MCP server, and consider a Translator-style
   (TRAPI) endpoint so other agents can query DIG. Shippable edges only, as now.
   Status, 2026-12-04: `query_path` and `explain_hypothesis` are in `dig/mcp_server.py`, tested on synthetic stores and
   not run on the real store. The TRAPI endpoint is not started: it would be a new public interface, so it waits for
   a decision.
3. Export modules to NDEx; link disease pages to curated Disease Maps where one exists.
   Status, 2026-12-07: `dig/ndex.py` (`make ndex`) writes one CX2 file per significant disease module to
   `data/export/ndex/`, from shippable gene links only and without predicted genes. Tested on a toy graph; not run
   on the real graph, not opened in Cytoscape or NDEx, and nothing is uploaded. Disease Maps links are not started
   (licence gate).
4. A design note comparing DIG with SPOKE, RTX-KG2, PrimeKG and the Clinical Knowledge Graph: what each has that DIG
   lacks, and the reverse.
   Status, 2026-12-04: `docs/comparison_knowledge_graphs.md`. Sourced from papers and project pages; nothing measured.

Status, 2026-12-31: the ICD-10 mapping file passes sssom-py's implemented checks (`scripts/validate_sssom.py`) and now
has 317 exact matches confirmed by the MONDO equivalence index. `mondo_xref.sssom.tsv` can be written but is held
(`HELD` in `dig/sssom.py`): about 18 MB, with SNOMED CT and UMLS identifiers. An NDEx CX2 file was read back with the
ndex2 client in a test. R7's result is shown on the life-course page (fixture-tested). R1 has a pair-level
evaluation against a degree-preserving edge prior (`dig/eval/pairs.py`), not yet run on real data.

### R9. The app

*Draws on: Menche (large-graph exploration), De Domenico (multilayer drawing), Bader and Reimand (enrichment maps),
Baumbach (NeDRex), Silverman and Weiss (COPD and asthma as worked examples), Schmidt and Loscalzo (endotypes).*

1. Two worked-example pages (asthma, COPD) that walk a reader from genes to module to drugs, with every caveat.
2. An enrichment-map view of a module's pathways.
3. "How novel is this?" on every hypothesis card: target development level and paper count of the targets, so a
   reader can see at once whether a hypothesis is a rediscovery.
4. Perf budgets for the views added in v3 (still open from the v3 next steps).
   Status, 2026-12-04: eight entries added to `web/scripts/perf.mjs`; not measured (needs the bundle).

Status, 2026-12-31: item 1 is built as a "Walk-through" tab on every disease page (`web/src/components/Walkthrough.tsx`),
with asthma and COPD offered as the two worked examples from the Tools page. Five steps (genes, module, pathways,
treatments, hypotheses), each with its caveat; it reads the disease files and adds no statistic. Tested on fixtures,
and opened once against the live data for asthma and COPD (read-only). It is a tab, not a new route. Not deployed.
Step 2 also shows the module test on each protein network, copied from the committed Phase 1 table (fixture-tested;
the real files need `make web`). In that table asthma is significant on STRING only and COPD on no network.

Status, 2026-12-31: item 2 is written (`dig/v3/enrichment_map.py`, `make v3-enrichment-map`; the "Pathway themes" panel on
the disease page's Genes tab). Tested on synthetic sets and a synthetic fixture only: it needs the graph, so it has
never run on real data and no real disease has a file yet.

Status, 2026-12-04: item 3 is built (`dig/v3/novelty.py`, `make v3-novelty`, `reports/v3/novelty.md`, the "How novel?"
row on the hypothesis card) and run on the committed tables for paper counts. Development levels are not in the
committed run: they need `gene_tdl.parquet` from the data machine. It describes targets and diseases, not the
drug-disease pair, for which the project has no open literature table.

## Suggested order and stop points

1. **First, finish v3 on the data machine** (`make bench` with the Phase 5 scorers, `make web`, deploy). Nothing here
   should start before the path model and the ensemble have real numbers.
2. **R1**, because it needs no licence decisions and sharpens every later test.
3. **R2**, the main bet. Stop for a licence table before the first download.
4. **R4**, because the public site loses most of its metabolite layer without it.
5. **R3**, after the OmniPath decision.
6. R5 to R9 as time allows; R9 item 3 can ship with R1.

Stop and ask Ekue: at every licence gate; before any download over 2 GB; before adding a predicate or a public route;
and if R2's genetics-only scorer does not beat popularity, because that result would change what is worth building
next.

## All 200 rows

Status: **in DIG** = already ingested or implemented; **tried** = implemented in v3 and reported as not beating the
baseline; **planned** = on this roadmap; **licence** = blocked or limited by a licence; **not planned** = outside what
a public, static, patient-free graph can do.

| # | Researcher | Known for | Status | Where | What DIG does with it |
|---|---|---|---|---|---|
| 1 | Albert-László Barabási | Founded network medicine; diseasome and disease-module theory | in DIG | v1 | Disease modules, diseasome; the basis of dig/netsci |
| 2 | Joseph Loscalzo | Co-founder of network medicine; endophenotypes and reticulotypes | in DIG | v2 | Endophenotype proximity; R8 adds endotype grouping |
| 3 | Jörg Menche | Module separation s_AB (Menche 2015); VR network exploration | in DIG | v1 | s_AB separation; R9 borrows large-graph UI ideas |
| 4 | Marc Vidal | HuRI reference binary human interactome | in DIG | v3 P1 | HuRI ingested (licence unverified, local-only) |
| 5 | Kwang-Il Goh | The human disease network (Goh 2007) | in DIG | v1 | Diseasome projections |
| 6 | Emre Guney | Network proximity for drug efficacy (Guney 2016) | in DIG | v1 | Drug proximity z |
| 7 | Susan Dina Ghiassian | DIAMOnD disease module detection | in DIG | v1 | DIAMOnD |
| 8 | Feixiong Cheng | Network-based drug repurposing and combinations validated in EHR data | planned | R3, R7 | Drug-combination scoring; real-world checks limited to public trial data |
| 9 | Manolis Kellis | Roadmap Epigenomics, EpiMap, GWAS-to-mechanism circuits | planned | R2 | EpiMap enhancer-gene links as a second regulatory source beside rE2G |
| 10 | Peter Klimek | Population-scale comorbidity networks and disease trajectories | in DIG | v2, v3 P6 | Austrian comorbidity and life-course view |
| 11 | Stefan Thurner | Multiplex comorbidity networks; complexity science of health | in DIG | v3 P6 | Multiplex comorbidity, age layers |
| 12 | Marinka Zitnik | PrimeKG, TxGNN, Decagon, Therapeutics Data Commons | tried | v3 P5 | TxGNN rejected (no bulk file); zero-shot protocol adopted; PrimeKG optional. R1 adds TDC benchmarks |
| 13 | Jure Leskovec | node2vec, GraphSAGE, disease pathways in the interactome | in DIG | v1 | node2vec embeddings; R1 adds GraphSAGE-style baseline only if CPU-feasible |
| 14 | Melissa Haendel | Monarch Initiative, MONDO, N3C | in DIG | v1 | MONDO backbone, Monarch KG |
| 15 | Christopher Mungall | MONDO, Biolink Model, KGX, OAK, SSSOM | in DIG | v1 | Biolink and KGX export; R8 adds SSSOM mapping files |
| 16 | Peter Robinson | Human Phenotype Ontology, Exomiser, Phenopackets | in DIG | v1 | HPO phenotypes; R8 adds cross-species phenotype evidence |
| 17 | Trey Ideker | Cytoscape, NDEx, network-based stratification, hierarchical cell maps | planned | R8, R9 | NDEx export of modules; hierarchical module view |
| 18 | Julio Saez-Rodriguez | OmniPath, decoupleR, CARNIVAL, COSMOS multi-omics causal networks | licence | R3 | OmniPath is still candidate; decoupleR/CARNIVAL-style signed scoring depends on it |
| 19 | Søren Brunak | Temporal disease trajectories from 6M Danish patients | planned | R7 | Published Danish directed diagnosis pairs as a check on the life-course view |
| 20 | Patrick Aloy | Chemical Checker, Bioteque knowledge-graph embeddings | planned | R1 | Bioteque embeddings as an external embedding baseline |
| 21 | Amitabh Sharma | Asthma disease module; module validation with omics | planned | R5 | Module validation with omics: a recipe for the Genes tab |
| 22 | Deisy Morselli Gysi | Network medicine drug repurposing for COVID-19 with experimental validation | in DIG | v3 P5d | Ensemble of predictors (Borda and stacker) |
| 23 | Marc Santolini | Personalised perturbation profiles; predicting perturbation patterns from topology | not planned | - | Needs patient-level perturbation data |
| 24 | Kimberly Glass | PANDA gene regulatory network inference | planned | R3 | PANDA regulatory networks from the GRAND database |
| 25 | John Quackenbush | netZoo; sex- and tissue-specific regulatory networks | planned | R3 | Sex- and tissue-specific regulatory networks (GRAND); answers the skipped sex-specific analysis |
| 26 | Marieke Kuijjer | LIONESS sample-specific networks | not planned | - | LIONESS needs sample-level expression; aggregate GRAND networks used instead (R3) |
| 27 | Edwin Silverman | COPD network medicine and genetics | planned | R9 | COPD as a worked example page |
| 28 | Scott Weiss | Asthma systems genetics and integrative omics | planned | R9 | Asthma as a worked example page |
| 29 | Yang-Yu Liu | Network controllability; microbiome networks | planned | R6 | Controllability driver nodes as a gene feature; microbiome layer deferred |
| 30 | István Kovács | L3 network-paths link prediction for PPIs | planned | R1 | L3 paths as a gene and PPI baseline |
| 31 | Jan Baumbach | NeDRex, CoVex, federated network medicine tools | planned | R1, R9 | NeDRex/Drugst.One as a comparison tool; no code vendored |
| 32 | David Blumenthal | ROBUST module mining; bias in disease module tools | in DIG | v3 P1 | ROBUST called as an external tool (GPL, not vendored); degree-bias controls in R1 |
| 33 | Markus List | DysRegNet, KeyPathwayMiner, network enrichment | not planned | - | DysRegNet needs patient expression data |
| 34 | Harald Schmidt | Mechanism-based disease redefinition (REPO-TRIAL) | planned | R8 | Mechanism-based disease grouping (endotypes) on the Map |
| 35 | Paola Paci | SWIM switch genes; network medicine | planned | R6 | Switch-gene annotation needs co-expression data; low priority |
| 36 | Giulia Fiscon | SAveRUNNER network drug repurposing | planned | R1 | SAveRUNNER similarity-adjusted proximity as a scorer |
| 37 | Arda Halu | The multiplex network of human diseases | in DIG | v1, v3 P6 | Multiplex disease network and layer reducibility |
| 38 | Mikael Benson | Multicellular disease models; digital twins | planned | R5 | Multicellular disease modules from cell-type data |
| 39 | Mika Gustafsson | MODifieR; module inference benchmarking | planned | R1 | MODifieR-style consensus over module methods |
| 40 | Sven Bergmann | DREAM disease module identification challenge | planned | R1 | DREAM module challenge as an outside benchmark for module detection |
| 41 | Baruch Barzel | Network dynamics and perturbation propagation | not planned | - | Dynamic propagation needs kinetic parameters the graph does not have |
| 42 | Réka Albert | Boolean network models of disease signalling | not planned | - | Boolean models are per-pathway hand-built work; link out to Disease Maps instead (R8) |
| 43 | César Hidalgo | Phenotypic disease network (HuDiNe) | planned | R7 | HuDiNe as a second-country comorbidity check |
| 44 | Andrey Rzhetsky | Disease co-occurrence and shared genetic architecture from insurance records | planned | R7 | Published disease-pair genetic overlap as a comorbidity explanation |
| 45 | Alfonso Valencia | Molecular basis of comorbidity; biomedical text mining | planned | R7 | Expression-similarity explanation of comorbidity |
| 46 | Alberto Paccanaro | Disease similarity measures; side-effect prediction | planned | R1 | Disease-similarity measures as baselines for the Map |
| 47 | Laura Furlong | DisGeNET gene-disease associations | licence | - | DisGeNET is local-only (licence); stays out of the bundle |
| 48 | Joshua Denny | PheWAS and phecodes | planned | R7 | Phecode mapping for ICD codes |
| 49 | Marylyn Ritchie | PheWAS, multi-omics integration methods | planned | R7 | PheWAS cross-phenotype associations |
| 50 | Manlio De Domenico | Multilayer network mathematics and muxViz | planned | R9 | Multilayer drawing conventions for the layer stack |
| 51 | Federico Battiston | Structural measures for multiplex networks (Battiston 2014) | in DIG | v1 | Multiplex participation |
| 52 | Anaïs Baudot | MultiXrank random walk on multilayer biological networks | planned | R1 | MultiXrank multilayer random walk as a scorer |
| 53 | Alberto Valdeolivas | Multiplex-heterogeneous random walk with restart | planned | R1 | Multiplex-heterogeneous RWR, same scorer family as rank 52 |
| 54 | Vincent Traag | Leiden community detection | in DIG | v1, v3 P6 | Leiden communities |
| 55 | Roded Sharan | Network propagation for disease genes | planned | R1 | Network propagation as a baseline |
| 56 | Benjamin Raphael | HotNet heat-diffusion subnetworks | planned | R1 | Heat-diffusion subnetworks (HotNet-style) as a module method |
| 57 | Nataša Pržulj | Graphlets; network data fusion by matrix factorisation | planned | R6 | Graphlet features; low priority |
| 58 | Lenore Cowen | Diffusion state distance; DREAM module winners | planned | R1 | Diffusion state distance as a distance for modules |
| 59 | Bonnie Berger | Mashup multi-network embeddings | planned | R1 | Mashup multi-network embedding |
| 60 | Jian Peng | Mashup, DTINet drug-target prediction | planned | R1 | Mashup and DTINet as baselines |
| 61 | Olga Troyanskaya | Tissue-specific functional networks (GIANT/HumanBase) | planned | R5 | HumanBase tissue-specific networks |
| 62 | Arjun Krishnan | Network-based supervised gene classification (GenePlexus) | planned | R1 | GenePlexus-style supervised gene classifier |
| 63 | Gary Bader | GeneMANIA, EnrichmentMap, Pathway Commons | planned | R9 | EnrichmentMap-style view of a module's pathways |
| 64 | Christian von Mering | STRING database | in DIG | v1 | STRING |
| 65 | Lars Juhl Jensen | STRING, DISEASES, text-mining associations | planned | R8 | DISEASES text-mining scores to calibrate text-mined edges |
| 66 | Peer Bork | STRING, STITCH, SIDER | planned | R3 | STITCH and SIDER: check against ChEMBL and OnSIDES first |
| 67 | Pedro Beltrao | Network expansion of GWAS; phospho-signalling | planned | R2 | Network expansion of GWAS hits as a scorer |
| 68 | Nevan Krogan | AP-MS disease interactomes (SARS-CoV-2, cancer, autism) | planned | R6 | Host-pathogen protein interactions for the pathogen layer |
| 69 | Edward Huttlin | BioPlex interactome | in DIG | v3 P1 | BioPlex ingested (licence unverified, local-only) |
| 70 | Edward Marcotte | hu.MAP protein complexes; phenologs | planned | R5 | hu.MAP protein complexes as nodes |
| 71 | Insuk Lee | HumanNet functional gene network | planned | R5 | HumanNet as a fifth network for robustness |
| 72 | Haiyuan Yu | Structurally resolved interactome; interface mutations | planned | R5, R9 | Interface variants on the Structure tab |
| 73 | Igor Jurisica | IID tissue-annotated interactions; pathDIP | planned | R5 | IID tissue-annotated interactions |
| 74 | Mehmet Koyutürk | Network-based disease gene prioritisation; degree bias | planned | R1 | Degree-bias correction in gene prioritisation |
| 75 | Kasper Lage | Disease protein networks; Genoppi | planned | R5 | Cell-type-specific disease interactomes |
| 76 | Chris Sander | Pathway Commons; perturbation biology | planned | R3 | Pathway Commons, after a per-source licence check |
| 77 | Emek Demir | BioPAX, Pathway Commons, CausalPath | planned | R3 | CausalPath-style causal explanation along signed paths |
| 78 | Henning Hermjakob | Reactome and IntAct services | in DIG | v1 | Reactome; IntAct in R5 |
| 79 | Lincoln Stein | Reactome | in DIG | v1 | Reactome hierarchy |
| 80 | Sandra Orchard | IntAct, Complex Portal, IMEx curation standards | planned | R5 | Complex Portal and IMEx evidence codes |
| 81 | Minoru Kanehisa | KEGG pathways, disease and drug databases | licence | - | KEGG needs a paid licence for bulk use; not planned |
| 82 | Alexander Pico | WikiPathways; Cytoscape | planned | R8 | WikiPathways as a second pathway source |
| 83 | Avi Ma'ayan | Enrichr, Harmonizome, LINCS tools | planned | R8 | Enrichr/Harmonizome gene-set libraries, per-library licence check |
| 84 | Jüri Reimand | g:Profiler, ActivePathways multi-omics enrichment | planned | R9 | Multi-evidence pathway enrichment for modules |
| 85 | Tamás Korcsmáros | SignaLink; host-microbe network biology | planned | R3 | SignaLink signalling layers |
| 86 | Reinhard Schneider | Disease Maps project; MINERVA | planned | R8 | Links to curated Disease Maps |
| 87 | Marek Ostaszewski | Disease Maps; COVID-19 Disease Map | planned | R8 | Links to curated Disease Maps |
| 88 | Nicole Vasilevsky | MONDO curation lead | in DIG | v1 | MONDO releases |
| 89 | Damian Smedley | Exomiser; cross-species phenotype matching | planned | R8 | Model-organism phenotype evidence (already partly in Monarch KG) |
| 90 | Justin Reese | KG-Hub, KG-COVID-19, graph ML on KGs | planned | R8 | KG-Hub build conventions |
| 91 | Robert Hoehndorf | Ontology embeddings; phenotype-based gene-disease prediction | planned | R1 | Ontology-aware embeddings as a baseline |
| 92 | Helen Parkinson | EFO, GWAS Catalog | in DIG | v1 | EFO and GWAS Catalog through Open Targets |
| 93 | Michel Dumontier | Bio2RDF, FAIR principles, SIO | planned | R8 | FAIR metadata on the release |
| 94 | Ada Hamosh | OMIM | licence | - | OMIM bulk data is licensed; GenCC and ClinVar cover the curated tier |
| 95 | Heidi Rehm | ClinGen, GenCC, Matchmaker Exchange | in DIG | v1 | GenCC validity tiers |
| 96 | Ian Dunham | Open Targets Platform | in DIG | v1 | Open Targets Platform |
| 97 | David Ochoa | Open Targets Platform and Genetics data | in DIG | v1 | Open Targets L2G |
| 98 | Andrew Leach | ChEMBL | in DIG | v1 | ChEMBL |
| 99 | David Wishart | HMDB, DrugBank | licence | R4 | HMDB is local-only; R4 builds an open metabolite layer instead |
| 100 | Carolyn Mattingly | Comparative Toxicogenomics Database | licence | - | CTD is local-only; aggregate checks only |
| 101 | Zhiyong Lu | PubTator; biomedical text mining | in DIG | v2 | PubTator3 |
| 102 | Tudor Oprea | DrugCentral, Pharos, illuminating the druggable genome | planned | R1 | Pharos target development level, to split the benchmark by how studied a target is; DrugCentral is in |
| 103 | Andrew Su | BioThings, Wikidata for biomedicine, Translator | planned | R8 | BioThings/Translator-style API |
| 104 | Chunlei Wu | MyGene.info, MyDisease.info, BioThings SDK | planned | R8 | MyGene/MyDisease for identifier checks |
| 105 | Sergio Baranzini | SPOKE knowledge graph; multiple sclerosis genetics | planned | R8 | SPOKE as a design comparison |
| 106 | Daniel Himmelstein | Hetionet; Project Rephetio | planned | R1 | Metapath (DWPC) features and PharmacotherapyDB labels |
| 107 | Casey Greene | Hetionet; ML for genomics; open science practice | planned | R1 | Degree-aware edge-prior permutation test |
| 108 | Christopher Bizon | ROBOKOP; Translator standards | planned | R8 | Query-by-path, as an MCP tool |
| 109 | Stephen Ramsey | RTX-KG2 biomedical knowledge graph | planned | R8 | RTX-KG2 as a comparison, not an ingest |
| 110 | Charles Tapley Hoyt | Bioregistry, PyKEEN, PyOBO, Biomappings | planned | R1, R8 | PyKEEN embedding baselines; Bioregistry prefixes |
| 111 | Benjamin Gyori | INDRA automated mechanism assembly | planned | R3 | INDRA statements with belief scores as text-mined signed edges |
| 112 | Daniel Domingo-Fernández | PathMe, drug2ways, KG benchmarks | planned | R3 | drug2ways-style signed path counting |
| 113 | Payal Chandak | PrimeKG lead author | in DIG | v1 | PrimeKG optional comparison |
| 114 | Kexin Huang | TxGNN, Therapeutics Data Commons | planned | R1 | Therapeutics Data Commons benchmark; TxGNN itself rejected |
| 115 | Michelle Li | PINNACLE context-specific protein embeddings | tried | v3 P3 | PINNACLE features did not beat the baseline |
| 116 | Monica Agrawal | Large-scale analysis of disease pathways in the interactome | planned | R1 | Report how many disease gene sets are not connected |
| 117 | Fei Wang | Knowledge-graph and EHR-based drug repurposing | not planned | - | Needs patient records; public trial outcomes used instead |
| 118 | Pietro Liò | Graph neural networks in computational biology | planned | R1 | Graph neural network only if it runs on CPU; path model already written |
| 119 | Stephen Bonner | Reviews and benchmarks of KG embeddings in drug discovery | planned | R1 | Degree-leakage checks for link prediction |
| 120 | Marina Sirota | Transcriptome-based drug repurposing | tried | v3 P4 | Signature reversal (LINCS, Tahoe) did not beat popularity |
| 121 | Francesco Iorio | Drug similarity networks; CRISPR dependency analysis | planned | R3 | DepMap dependency evidence on gene pages |
| 122 | Aravind Subramanian | Connectivity Map L1000 | in DIG | v3 P4 | LINCS L1000 |
| 123 | Todd Golub | Connectivity Map; drug repurposing hub; PRISM | planned | R3 | Repurposing Hub annotations for clinical phase and mechanism |
| 124 | Joshua Stuart | PARADIGM pathway integration; pan-cancer analyses | not planned | - | PARADIGM needs sample-level tumour data |
| 125 | Andrea Califano | ARACNe, VIPER master regulators | not planned | - | VIPER needs expression cohorts; regulatory layer comes from GRAND (R3) |
| 126 | Peter Sorger | Quantitative systems pharmacology; LINCS; INDRA | planned | R3 | Drug mechanism statements through INDRA |
| 127 | Ravi Iyengar | Systems pharmacology and network analysis of drug action | planned | R3 | Adverse-event reasoning along paths |
| 128 | Douglas Lauffenburger | Cue-signal-response modelling; systems immunology | not planned | - | Fitted signalling models are per-system work |
| 129 | Michael Keiser | Similarity ensemble approach for off-targets | planned | R3 | Predicted off-targets, kept as predicted evidence |
| 130 | Nicholas Tatonetti | OFFSIDES/TWOSIDES adverse event mining | in DIG | v2 | OnSIDES adverse events; TWOSIDES for combinations in R3 |
| 131 | Russ Altman | PharmGKB; pharmacogenomics | planned | R3 | PharmGKB gene-drug response, after a licence check |
| 132 | Shao Li | Network pharmacology; network target theory | planned | R3 | Multi-target network scoring |
| 133 | Tero Aittokallio | Drug combination and target deconvolution | planned | R3 | Drug-combination scoring |
| 134 | Zhongming Zhao | dmGWAS; network pharmacology | planned | R2 | GWAS-weighted module search (dmGWAS-style) |
| 135 | Oliver Stegle | MOFA; statistical genomics | in DIG | v3 P4 | MOFA+ |
| 136 | Ricard Argelaguet | MOFA and MOFA+ | in DIG | v3 P4 | MOFA+ |
| 137 | Kim-Anh Lê Cao | mixOmics, DIABLO | planned | R6 | DIABLO-style supervised integration; low priority |
| 138 | Anna Goldenberg | Similarity network fusion | planned | R6 | Similarity network fusion of the disease layers |
| 139 | Laura Cantini | Benchmark of joint multi-omics dimensionality reduction | planned | R6 | Use the published benchmark to choose between MOFA+ and alternatives |
| 140 | Ron Shamir | NEMO multi-omics clustering; network algorithms | planned | R6 | NEMO clustering for disease grouping |
| 141 | Michael Snyder | Integrative personal omics profiling; HuBMAP; ENCODE | not planned | - | Longitudinal personal profiling needs individual data |
| 142 | Leroy Hood | Systems biology founder; P4 medicine | not planned | - | Framing only |
| 143 | Eric Schadt | Causal Bayesian networks from genetics and expression | planned | R2 | Causal direction from genetics, done here with Mendelian randomisation |
| 144 | Bin Zhang | MEGENA; multiscale Alzheimer's networks | planned | R6 | Published multiscale co-expression modules |
| 145 | Steve Horvath | WGCNA; epigenetic clocks | planned | R6 | Co-expression layer; epigenetic-clock annotation on CpG nodes |
| 146 | Aldons Lusis | Systems genetics of cardiometabolic traits | not planned | - | Mouse systems genetics is outside a human graph |
| 147 | Xia Yang | Mergeomics multi-omics key driver analysis | planned | R6 | Key-driver analysis for modules |
| 148 | Johan Björkegren | STARNET cardiometabolic regulatory networks | planned | R6 | STARNET networks, after a licence check |
| 149 | Luonan Chen | Dynamical network biomarkers | not planned | - | Needs time-series data |
| 150 | Caroline Relton | Epigenetic epidemiology; EWAS Catalog | in DIG | v1 | EWAS Catalog |
| 151 | Tom Gaunt | EpiGraphDB, EWAS Catalog, MR-Base | planned | R2 | EpiGraphDB and MR-Base for causal edges |
| 152 | Josine Min | GoDMC mQTL atlas | planned | R2 | GoDMC mQTLs to link CpG sites to variants and genes |
| 153 | Gibran Hemani | TwoSampleMR; OpenGWAS | planned | R2 | OpenGWAS and two-sample MR |
| 154 | George Davey Smith | Mendelian randomisation | planned | R2 | Mendelian randomisation as a separate, labelled kind of statistical evidence |
| 155 | Andrew Teschendorff | Epigenome network analysis; cell-type deconvolution | planned | R6 | CpG modules on the interactome |
| 156 | Chirag Patel | Exposome-wide association studies | planned | R6 | Exposure nodes; low priority |
| 157 | Bradley Bernstein | Chromatin state maps; ENCODE | planned | R2 | Chromatin-state annotation of regulatory links |
| 158 | Jason Ernst | ChromHMM chromatin states | planned | R2 | ChromHMM states on CpG nodes |
| 159 | Anshul Kundaje | Deep learning for regulatory genomics; ENCODE | planned | R2 | Published variant-effect scores, no model training here |
| 160 | Jesse Engreitz | Activity-by-contact enhancer-gene model | in DIG | v3 P3 | ENCODE-rE2G (the successor of ABC); did not beat L2G |
| 161 | Melina Claussnitzer | Variant-to-function dissection | planned | R2 | Variant-to-function case studies as worked examples |
| 162 | Mark Daly | FinnGen; complex disease genetics | planned | R2 | FinnGen associations, a second biobank for the time split |
| 163 | Benjamin Neale | UK Biobank GWAS; genetic correlation | planned | R2 | Genetic correlation as disease-disease edges |
| 164 | Hilary Finucane | Stratified LD score regression; fine-mapping | planned | R2 | Heritability enrichment by tissue and cell type |
| 165 | Alkes Price | Heritability partitioning; network-informed heritability | planned | R2 | Test whether network position carries heritability |
| 166 | Jonathan Pritchard | Omnigenic model | planned | R2 | Core versus peripheral genes as a framing for the benchmark |
| 167 | Daniel MacArthur | gnomAD; gene constraint | planned | R2 | gnomAD constraint scores on gene nodes |
| 168 | Lude Franke | eQTLGen; Downstreamer core-gene networks | planned | R2 | eQTLGen trans-eQTL edges; Downstreamer-style prioritisation |
| 169 | Danielle Posthuma | MAGMA, FUMA | planned | R2 | MAGMA gene-level scores |
| 170 | Eleftheria Zeggini | Translational genomics of complex disease; multi-omics QTL | planned | R2 | Molecular QTL evidence |
| 171 | Claudia Langenberg | Proteogenomic and metabolite-disease atlases | planned | R2, R4 | Proteogenomic and metabolite-disease atlases, licence check per file |
| 172 | Karsten Suhre | Metabolomics GWAS; multi-omics networks | planned | R4 | Metabolite GWAS for the open metabolite layer |
| 173 | Gabi Kastenmüller | Metabolic networks from population metabolomics | planned | R4 | Metabolite-metabolite network |
| 174 | Jan Krumsiek | Gaussian graphical models for metabolomics | planned | R4 | Data-driven metabolite networks |
| 175 | Matej Orešič | Metabolomics in systems medicine | planned | R4 | Metabolomic disease signatures from published tables |
| 176 | Ruedi Aebersold | Quantitative proteomics; proteotype concept | not planned | - | Framing for the proteomics layer |
| 177 | Matthias Mann | Clinical proteomics; Clinical Knowledge Graph | planned | R8 | Clinical Knowledge Graph as a design comparison |
| 178 | Bernhard Kuster | ProteomicsDB; drug target profiling | planned | R5 | ProteomicsDB protein abundance, after a licence check |
| 179 | Mathias Uhlén | Human Protein Atlas | in DIG | v1 | Human Protein Atlas |
| 180 | Emma Lundberg | HPA subcellular atlas | planned | R5 | Subcellular location on gene nodes |
| 181 | Jens Nielsen | Human genome-scale metabolic models | planned | R4 | Human-GEM reactions as the metabolic layer |
| 182 | Adil Mardinoglu | Tissue-specific metabolic models; systems medicine | planned | R4 | Tissue-specific metabolic models |
| 183 | Bernhard Palsson | Constraint-based metabolic reconstruction (Recon) | planned | R4 | Recon reactions |
| 184 | Ines Thiele | Recon3D; whole-body metabolic models; Virtual Metabolic Human | planned | R4 | Virtual Metabolic Human, after a licence check |
| 185 | Kristin Ardlie | GTEx project | in DIG | v1 | GTEx |
| 186 | Tuuli Lappalainen | GTEx eQTL analysis; functional variation | planned | R2 | Tissue eQTL edges |
| 187 | Alexis Battle | GTEx; co-expression networks; rare variant effects | planned | R6 | Tissue co-expression networks |
| 188 | Hae Kyung Im | PrediXcan / S-PrediXcan | planned | R2 | Predicted-expression (PrediXcan) gene-disease evidence |
| 189 | Alexander Gusev | TWAS / FUSION | planned | R2 | TWAS gene-disease evidence |
| 190 | Aviv Regev | Human Cell Atlas; single-cell genomics | in DIG | v3 P3 | Cell-type layer |
| 191 | Sarah Teichmann | Human Cell Atlas; cell-cell communication | planned | R5 | Cell-cell communication for multicellular modules |
| 192 | Fabian Theis | scanpy, scVI ecosystem, atlas integration | in DIG | v3 P3 | Single-cell scoring (scDRS-style) |
| 193 | Rahul Satija | Seurat; multimodal integration | planned | R5 | Reference mapping; low priority |
| 194 | Stephen Quake | Tabula Sapiens | in DIG | v3 P3 | Tabula Sapiens |
| 195 | Muzlifah Haniffa | Developmental and immune cell atlases | planned | R5 | Immune cell atlases for immune diseases |
| 196 | Hiroaki Kitano | Systems biology founder; robustness theory; CellDesigner | not planned | - | Framing only |
| 197 | Rudi Balling | Systems biomedicine; Parkinson's disease map | planned | R8 | Links to Disease Maps |
| 198 | Uri Alon | Network motifs; systems medicine of ageing | planned | R6 | Motif counts on the regulatory layer; low priority |
| 199 | Isaac Kohane | Biomedical informatics; precision medicine | not planned | - | Framing only |
| 200 | Eytan Ruppin | Synthetic lethality networks; metabolic modelling | planned | R3 | Synthetic-lethality pairs as drug hypotheses for cancers |
