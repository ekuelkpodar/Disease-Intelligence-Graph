# How novel is each hypothesis? (roadmap R9, item 3)

Numbers are read from `novelty.json`; one row per hypothesis is in `hypothesis_novelty.parquet`. This report describes
the hypotheses. It adds no score and changes no ranking.

**Finding.** For the 9,445 drug-repurposing hypotheses (1,066 drugs, 444 diseases), the median target of a
hypothesis sits at paper percentile 0.93 (quartiles 0.86 to 0.98), where 0.50 is the median protein-coding gene and 1 the most
studied; the least-studied target sits at 0.91 (quartiles 0.74 to 0.97). In 8,466 of 9,445 (90%) hypotheses with paper counts, every mechanism target is
more studied than the median gene; 979 of 9,445 (10%) have at least one target below it and
389 of 9,445 (4%) have a target in the bottom quarter. On the disease side the percentile is
0.97 (quartiles 0.92 to 0.99) among diseases with a paper count, and 35 of 5,393 (1%)
hypotheses with a disease count concern a disease below the median. 0 of 9,445 (0%) combine a
below-median target with a below-median disease.

![Paper percentiles of targets and diseases](../figures/v3_novelty.png)

**Per drug.** One drug appears in many hypotheses. Over the 1,066 distinct drugs, the median target percentile is
0.94 (quartiles 0.87 to 0.98), the least-studied target's percentile 0.92 (quartiles 0.80 to 0.98), and
28 of 1,066 (3%) drugs have an understudied target.

**In trials against untested.** 38 hypotheses are already in clinical trials: median target percentile
0.90 (quartiles 0.83 to 0.96), disease percentile 0.98 (quartiles 0.97 to 0.99). The other
9,407: 0.93 (quartiles 0.86 to 0.98) and 0.97 (quartiles 0.92 to 0.99). The first group is small, so read
the comparison as a description, not a test.

**Target development level (Pharos/TCRD).** Not available in this run: `data/processed/gene_tdl.parquet` was not found (`make fetch-r2 && make r2-ingest` on the data machine, then `python -m dig.v3.novelty`).

**Method.** Targets are the drug's mechanism targets (`reports/v2/drug_targets_full.parquet`, source `mechanism`); measured
off-targets are left out. Paper counts are PubTator3 mentions per gene (`reports/v2/gene_attention.parquet`) and per disease
(`reports/v2/attention.parquet`). A percentile is the share of protein-coding genes (or diseases) with a paper count that have
strictly fewer papers. A hypothesis's targets are summarised by the median percentile and by the least-studied target.

**Caveats.**
- Mechanism targets of a drug are drugged genes, so a high target percentile is expected by construction. It is not
  evidence for or against a hypothesis; it says the hypothesis does not rest on a little-known gene.
- A count of 0 is a mapping gap, not "unstudied": 654 genes and 14,100 diseases have
  no count and are left out of every percentile. 0 hypotheses have no target with a count and
  4,052 have no disease count. A disease without a MeSH term is more likely to be a rare or narrowly
  defined one, so the disease percentile describes the mapped part only and probably overstates how well studied the
  hypotheses' diseases are.
- Nothing here measures whether the drug-disease pair itself has been studied. The project has no open pair-level
  literature table; the "in clinical trials" flag is the only pair-level signal.
- Paper counts and development levels are current (2026). They describe today's knowledge and are not used as
  features; used that way on a time split they would be a leak.
- Popular diseases have more hypotheses for the same reason they have more of everything, so the disease percentile
  is not a statement about the method.
