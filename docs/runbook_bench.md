# Runbook: re-running the benchmark on the data machine

This is the procedure for milestone M2: run every scorer, including the path model and the ensembles, on every
split, read the result in an isolated directory, and only then replace the committed report.

Nothing in this runbook has been run. It was written in a cloud session without `data/graph`, so the harness was
checked on synthetic fixtures only (`tests/test_eval_stats.py`, `tests/test_leakage_audit.py`,
`tests/test_ranking_metrics.py`, `tests/test_eval.py`). The committed `reports/v3/benchmark.json` predates the
Phase 5 scorers, the R1 and R2 scorers, the tie-aware metrics and everything described here.

**The rule.** No improvement is claimed until it has run. Until step 6 is done, the path model, the ensembles and
the R1 and R2 scorers are "not run", and the README table says so. A prospective claim ("beats popularity on data it
could not have seen") also needs the leakage audit to clear the scorer on that split; see step 5.

## 1. What must be on the machine

Paths are read from the code (`dig/eval/splits.py`, `dig/netsci/common.py`, `dig/eval/baselines.py`,
`dig/eval/methods.py`, `dig/eval/r1.py`, `dig/eval/r2.py`, `dig/v3/ensemble.py`, `dig/v3/text.py`,
`dig/v3/pathnet.py`, `dig/eval/finngen_split.py`). Check them before starting:

```bash
.venv/bin/python - <<'EOF'
from pathlib import Path
need = """data/graph/edges.parquet
data/processed/xref_index.parquet
data/processed/xref_bridge_ot.parquet
data/processed/nodes_disease.parquet
data/raw/open_targets_2109/associationByDatasourceDirect
data/raw/open_targets_2109/indication
data/raw/open_targets/association_by_datasource_direct
data/raw/open_targets/clinical_indication
reports/v2/gene_attention.parquet
reports/v2/timesplit.json
data/processed/gtex_tpm.parquet
reports/netsci/embeddings.parquet
data/processed/networks/huri.parquet
data/processed/networks/bioplex.parquet
data/processed/networks/consensus.parquet
data/processed/v3_text_gene_pubmedbert.parquet
data/processed/v3_text_disease_pubmedbert.parquet
data/processed/nodes_gene_direction.parquet
data/processed/v3_regulatory/locus_gene.parquet
data/processed/v3_trial_pairs.parquet
data/processed/finngen/new_pairs_R6_R13.parquet
data/processed/finngen/endpoint_mondo.parquet
data/processed/finngen/credible_sets.parquet""".split()
for p in need:
    print("ok     " if Path(p).exists() else "MISSING", p)
EOF
```

| Needed by | Files | If missing |
|---|---|---|
| Every split (interactome, identifier map) | `data/graph/edges.parquet`, `data/processed/xref_index.parquet`, `data/processed/xref_bridge_ot.parquet` | Nothing runs. `make graph`. |
| `time_split_genes`, `time_split_indications`, `random_edge`, the `ot2021_*` scorers | `data/raw/open_targets_2109/associationByDatasourceDirect`, `.../indication`; `data/raw/open_targets/association_by_datasource_direct`, `.../clinical_indication` | The split fails to build. |
| `zero_shot_disease` | `data/processed/nodes_disease.parquet` (MONDO top-level categories for the folds), the current graph's disease genes | The split fails to build. |
| `time_split_finngen` (optional, local-only) | the three files under `data/processed/finngen/` | Skipped and reported as skipped. `make fetch-r2 && make r2-ingest`. |
| `literature`, `proximity_z_lit`, the stacker's literature covariate, literature-matched negatives | `reports/v2/gene_attention.parquet` (committed) | Gene splits fail. |
| Reproduction check | `reports/v2/timesplit.json` (committed) | The check is reported as not done. |
| `expression`, `multimodal`, `multimodal+popularity` | `data/processed/gtex_tpm.parquet` | Those scorers fail. |
| `node2vec` (leaky reference) | `reports/netsci/embeddings.parquet` (gitignored; written by `make analyze`) | That scorer fails. |
| `rwr@…`, `distance@…`, `proximity_closest@…`, `multiplex_rwr` | `data/processed/networks/{huri,bioplex,consensus}.parquet` | `make v3-networks` writes them. |
| `text_gene_centroid`, `text_disease_gene`, `text_similar_diseases` | `data/processed/v3_text_{gene,disease}_pubmedbert.parquet` | Written by the Phase 5a text module (`dig/v3/text.py`). |
| `signed_consistency` | `data/processed/nodes_gene_direction.parquet` and the signed network of Phase 2 | `make v3-signed`. |
| `signature_reversal` | `data/processed/v3_reversal_*.parquet` (LINCS, Tahoe) | A missing file is not an error: the scorer reads it as "no signal" and scores 0. Check that the files exist, or its row means nothing. |
| `re2g_support` (leaky reference) | `data/processed/v3_regulatory/locus_gene.parquet` | Phase 3a module. |
| Known negatives (trial failures; local-only) | `data/processed/v3_trial_pairs.parquet` | The block says "not run"; the main metrics do not change. |
| `pathnet`, `ensemble_borda`, `ensemble_stacker`, the text scorers | the `learn` extra (`pip install -e '.[learn]'`: torch, sentence-transformers) | The registry skips all Phase 5 scorers; `python -m dig.eval.leakage` lists each as "not importable". |

Apart from `signature_reversal`, a scorer whose file is missing raises and stops the run; the harness does not
skip it. The path model is not trained on `random_edge` (it returns no score there, by design). Either produce the file or
leave the scorer out by name (step 3, last snippet) and say so in the report.

Run time and memory:

- The committed run (before the Phase 5, R1 and R2 scorers) records its own wall time. Read it, do not quote it
  from memory: `.venv/bin/python -c "import json; b = json.load(open('reports/v3/benchmark.json')); print(b['seconds'])"`.
- Path model: 600 training steps per model (`STEPS` in `dig/v3/pathnet.py`); the module comment gives 1.0 s per step on
  an Apple-silicon GPU and 1.6 s on CPU for the gene graph, and says batch 8 swaps on an 8 GB machine (the batch is
  4). One model per time split and four fold groups on the zero-shot split (`FOLD_GROUPS`). Total time for a full
  run: not measured. Models and scores are cached under `data/v3_cache/pathnet/`, keyed on a fingerprint, so a second
  run reuses them.
- `multiplex_rwr`, `gene_classifier`, `heat`, `l3`, `dwpc_*`, the `ot2021_*` scorers, the ensembles: not measured.
- Peak memory of a full run: not measured. Diffusion state distance was dropped because it needs a dense N x N
  matrix; nothing else in the harness is known to need one.
- The permutation tests add 10,000 sign patterns per scorer, metric and comparator on each split, drawn in blocks
  that hold at most 2 million values in memory at a time. Time: not measured.

## 2. Before the run

```bash
git status --short reports/ README.md      # must be clean: you want to see exactly what the run changes
make test                                  # about 110 tests; must pass
.venv/bin/python -m dig.eval.leakage > /tmp/leakage_before.json    # needs no data; read `not_importable` first
```

If `not_importable` in that file is not empty, the Phase 5 scorers will not run. Install the `learn` extra first.

## 3. Run into an isolated directory first

`DIG_BENCH_OUT` (or `run(out=...)`) sends every output of the run to one directory and leaves
`reports/v3/benchmark.*`, `reports/figures/v3_benchmark.png` and the README untouched. Use a directory outside the
repository, or one that is gitignored: the per-disease table must not be committed by accident before it has been
read.

```bash
export DIG_BENCH_OUT=/tmp/dig_bench_$(date +%Y%m%d)
make bench                      # = .venv/bin/python -m dig.eval ; every registered scorer on every split
unset DIG_BENCH_OUT
```

`make bench` runs the path model and both ensembles: they are registered scorers, and the ensembles are registered
last because they read the other scorers' cached scores. There is no separate command for them.

What lands in `$DIG_BENCH_OUT`:

| File | Content |
|---|---|
| `benchmark.json` | every number, the leakage audit (`leakage_audit`) and the kinds of evaluation |
| `benchmark.md` | the report generated from that JSON |
| `benchmark_per_disease.parquet` | one row per split, scorer and disease (not for the FinnGen split) |
| `v3_benchmark.png` | the figure |

Not redirected, on purpose or by limitation:

- `data/processed/finngen/benchmark_per_disease.parquet` (the FinnGen split's per-disease rows are local-only and
  always stay under `data/`). An isolated run overwrites that file.
- `data/v3_cache/` (path-model weights and scores, DIAMOnD orders, the stacker's saved artifact). These are caches
  keyed on their inputs, not results.

To run one split, or to leave a scorer out:

```bash
DIG_BENCH_OUT=/tmp/dig_bench_one .venv/bin/python -m dig.eval time_split_genes

DIG_BENCH_OUT=/tmp/dig_bench_no_text .venv/bin/python - <<'EOF'
from dig.eval import bench
from dig.eval.registry import REGISTRY
skip = {"text_similar_diseases"}                 # name what you leave out, and say so in the report
bench.run(scorer_names=[n for n in REGISTRY if n not in skip])
EOF
```

`popularity` must always be among the scorers: every comparison is against it. Leaving out a component of the
ensembles changes the ensembles; they then combine fewer scorers and `phase5.stacker.components` lists which.

## 4. Compare the new file with the committed one

```bash
.venv/bin/python -m dig.eval.report --compare reports/v3/benchmark.json $DIG_BENCH_OUT/benchmark.json
```

For every split and scorer this prints the paired mean AUROC difference against popularity in the old and in the
new file, marks every scorer whose verdict changed ("beats", "no difference", "worse"), and shows the audit status
of the scorers that are not cleared. Expect: the scorers that existed before give the same numbers (the reproduction
check in the new file must say "passed"); the Phase 5, R1 and R2 scorers are "absent" in the old file.

If an existing scorer's number moved, stop and find out why before going on. Likely causes: a rebuilt graph, a
different interactome, a changed cache.

## 5. What to read first, in this order

1. **`reproduction` in the new JSON.** `passed` must be true (v2 time split within 0.005).
2. **The leakage audit** (`## Leakage audit` at the end of `benchmark.md`, or `leakage_audit` in the JSON). For each
   prospective split: which scorers are "none declared or detected by these checks", which are "contaminated", which
   are "not cleared (possible, needs review)". The audit reads code and declared metadata, not results. It cannot
   show that a scorer is free of leakage. Duplicate studies are not checked.
3. **`Prospective claims`** under each split: the scorers that are above popularity *and* cleared, and the ones that
   are above popularity but excluded. Only the first list may be described as beating popularity prospectively.
4. **The verdict and the leaderboard** of each split (paired 95% interval of the mean AUROC difference).
5. **`Paired differences with permutation tests`**: macro mean, median and paired mean difference are separate
   columns. Read the Holm-adjusted p, not the raw one, when looking across scorers.
6. **`Sensitivity to related diseases`**: on the zero-shot split the interval is recomputed by resampling MONDO
   families. A difference whose family interval crosses 0 does not survive this check. On the time splits this is
   "not available" (the split carries no family); see the open point below.
7. **`Results by stratum`** and **`How far to trust a top-10 list`**: where a method works (well-studied or
   little-studied diseases) and how often its top 10 holds no known positive at all.
8. **`phase5`**: stacker weights, calibration (cross-fitted, so optimistic), conformal coverage, path-model settings,
   and the trial-failure analysis (known negatives; a separate analysis that enters no other number).
9. **`New versus known`** candidates: popularity is exactly 0.5 among candidates with no training label.
10. **`Little-studied versus well-studied`** candidates (`studied` in the JSON; added 2026-12-31, first numbers come
    from this run). The row that matters is a scorer's paired difference against popularity in the "few" group. A
    scorer is called ahead only on at least 10 diseases. The development-level table under it uses today's levels,
    so on a time split it is description, not a prospective test; it is "not run" without `gene_tdl.parquet`.
11. **`pair_level`**: each scorer against a degree-preserving edge prior, pooled and inside bins of the prior. Only
    the prior's ordering is used (the paper that gives its closed form calls it poorly calibrated).
12. **`Similarity-adjusted proximity`** (`similarity_adjusted`): how many pairs were proximal, how many clusters, how
    many pairs were raised. If no pair was proximal the scorer ranks exactly like closest proximity. Its clustering
    step has never been timed on the real pair network: note how long it took.

Kinds of evaluation are never pooled: a result on the zero-shot split is not a prospective result, and the report
has no number averaged over splits.

## 6. Publish the result

Only after steps 4 and 5:

```bash
make bench                         # without DIG_BENCH_OUT: writes reports/v3/benchmark.*, the figure, the README table
.venv/bin/python -m dig.v3.index   # regenerates the v3 report index from the JSON files
.venv/bin/python -m dig.eval.leakage > /tmp/leakage_after.json    # the same audit as the one stored in the JSON
git diff --stat reports/ README.md
```

The second `make bench` reuses the cached path models and DIAMOnD orders, but scores every other scorer again.
Then `make v3-hypotheses` (it needs the benchmark), and the remaining steps in `CLAUDE.md` ("Next steps").

Do not commit: `$DIG_BENCH_OUT` if it is inside the repository, anything under `data/`, and
`data/processed/finngen/benchmark_per_disease.parquet` in particular.

## 7. What to write afterwards

- For each split, say plainly whether the path model and each ensemble beats popularity, is not distinguishable
  from it, or is worse (the sentence is generated; do not rewrite it).
- If a scorer is above popularity on a time split but the audit does not clear it, say both things in the same
  sentence.
- If nothing beats popularity, that is the result.

## Open points this run will not settle

- **Features newer than the cutoff.** On the time splits every network, expression, pathway and text feature is
  newer than Open Targets 21.09 (the splits' own notes say so). The audit therefore clears only `popularity`,
  `random`, `earlier_trial` and the `ot2021_*` scorers for a prospective claim. Rebuilding the features from 2021
  releases (a 2021 STRING, GTEx and Reactome snapshot) needs new downloads and a licence gate; it has not been done.
- **The stacker is cross-fitted**, not trained before the cutoff, and on gene tasks its literature covariate is the
  2026 paper count. The audit marks it contaminated on every time split. A strictly prospective stacker needs a
  pre-2021 pseudo-split with every component recomputed.
- **The ensembles include the text scorers**, whose gene text is a 2026 snapshot and whose encoder has no published
  training cutoff. The audit marks both ensembles contaminated on the time splits for that reason.
- **Families on the time splits.** The related-disease analysis needs a disease family from the Split. Only the
  zero-shot split carries one. Attaching the MONDO top-level category to the time splits is a change to
  `dig/eval/splits.py` (`meta["families"]`); MONDO is an ontology, not a label source, so this is likely harmless,
  but it is Ekue's call.
- **Duplicate studies** between training and held-out labels are not checked: labels carry no study identifier.
- **No forward evaluation and no disease-family split exist.** The report lists both kinds as absent.
