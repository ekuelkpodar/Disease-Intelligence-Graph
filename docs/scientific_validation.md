# v4 scientific validation: what is tested, and what the tests can and cannot show

The numbers are in `reports/v4/` (generated from `benchmark.json` and `similarity.json`). This page explains the
design, so that the numbers are read for what they are.

## The question

Does a biomedical text embedding place diseases near each other when independent knowledge says they are related, and
does it do so better than counting shared words?

## Status vocabulary

Every experiment carries exactly one of: **Completed on real data**, **Completed on synthetic fixtures**,
**Partially completed**, **Pending data**, **Pending model access**, **Failed**, **Inconclusive**. A passing unit test
on synthetic input is never reported as a real-data result.

## Design

- **Entities**: all MONDO diseases that every compared model has embedded.
- **Input text**: name, definition and synonyms (`disease/definition_synonyms`). An ablation compares name only and
  definition only on the diseases that have a definition.
- **Spaces compared**: TF-IDF (the word-overlap baseline), PubMedBERT and SapBERT; EmbeddingGemma for Biomedicine
  when its weights can be loaded. A random neighbour table is the floor.
- **Per disease**: the 50 nearest neighbours by cosine, scored against a reference.
- **Uncertainty**: 95% bootstrap intervals over diseases; model differences by *paired* bootstrap over the same
  diseases. "Better" is written only when the paired interval excludes zero.
- **Fixed in advance**: k, the baseline, the family-size limits, the hard-pair rule and the quadrant thresholds are
  constants in the code (`configs/v4.yaml` mirrors them; a test keeps the two in step). Nothing was tuned on results.

## Tasks and their weaknesses

| Task | Reference | Main weakness |
|---|---|---|
| category | top MONDO category | derived from the same ontology as the text |
| sibling | shared direct MONDO parent | siblings share most of their name |
| causal_gene | MONDO germline-gene axioms | relatives and gene symbols in names give the answer away |
| causal_gene_hard | the same, minus relatives and symbol mentions | the fairest task here; still knowledge the model may have read |
| graph_genes, graph_phenotypes, graph_drugs | committed v1 projections | curated knowledge older than every model |

## What these tests cannot show

1. **Nothing here is prospective.** DIG's central result is that no method beats popularity on associations found
   after 2021. v4 does not test that claim. An embedding from a language model with no published training cutoff
   cannot test it cleanly: the model may have read the papers that the split hides.
2. **Agreement is not discovery.** Recovering MONDO's own structure from MONDO's own text shows the encoder reads
   biomedical language. It does not show that a new neighbour is a biological relationship.
3. **Text length and style matter.** A disease with a long definition is embedded from more information than one with
   a name only. The ablation shows how much.
4. **No downstream use is validated.** Fused scores and quadrants are browsing tools. Their weights are equal by
   default and any other weights are labelled exploratory.

## What would be a real test

- Put an embedding scorer into `dig.eval` on the time and zero-shot splits **with a model whose cutoff predates the
  split**, or report the result as contaminated beside the popularity baseline. Not built.
- A held-out, licensed query set for free-text retrieval (paraphrases, negations), written before any model is run.
- For images and single cells: the designs in `reports/v4/multimodal_validation.md`. Neither data set is approved.

## Negative and null results

They are reported in the same tables as everything else. If a biomedical encoder does not beat TF-IDF on a task, the
paired table says "worse" or "no difference shown", and the summary counts them.
