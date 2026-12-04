"""Roadmap R2: a second prospective gene split, from two dated FinnGen releases (LOCAL-ONLY labels).

Baseline release: R6 (public in early 2022), chosen by Ekue on 2026-12-04 over R12 because R12 to R13 gave about a
dozen usable diseases. R5 (2021) would match the 21.09 training date but its small files carry neither a lead
variant nor a gene. So the labels' window (early 2022 to mid 2026) starts a few months after the training date.

  train     Open Targets 21.09 genetic associations at score >= 0.5: the same seeds as `time_split_genes`
  positive  a gene with a good SuSiE credible set for the disease's endpoint in FinnGen R13 (2026-06-02) and no
            credible set of any quality for it in R6 (early 2022), on endpoints fine-mapped in both releases
  not ranked  every gene with any 21.09 genetic score for the disease, and every gene with an R6 credible set for
            any endpoint mapped to the disease (strictly or not)
  diseases  MONDO classes reached through the strict endpoint mapping only (dig.ingest.finngen_map.strict), whose
            ICD-10 definition is the same in the R6 and R13 definition files, with at
            least MIN_TRAIN seeds and MIN_NEW positives

What this split can and cannot show:
- The labels come from one biobank and are independent of Open Targets curation, which is the point of adding it.
- A positive is "new to FinnGen fine-mapping", not "new to science". A gene can have been reported elsewhere
  between 2021 and 2024 and still count, so literature-driven scorers have an advantage here that is not foresight.
- The gene of a credible set is the lead variant's consequence gene (positional), not a causal assignment.
- R13 has about twice the participants of R6, so new signals are weaker on average than the ones already known.
- Networks, expression and text features are newer than 2021, as on the other time split.
- The strict mapping keeps a few hundred endpoints, so the disease set is small and intervals are wide.

FinnGen has no named licence. Per-disease results of this split are written under data/processed/finngen/ and are
not committed; only aggregate metrics go to reports/v3/benchmark.json.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import polars as pl

from ..config import PROCESSED
from ..netsci import common as nc
from .splits import MIN_NEW, MIN_TRAIN, SCORE_MIN, SRC_2109, Split, genetic_pairs

DIR = PROCESSED / "finngen"
NAME = "time_split_finngen"
OLD, NEW = "R6", "R13"
DATES = {"R6": "early 2022", "R13": "2026-06-02"}
FILES = (f"new_pairs_{OLD}_{NEW}.parquet", "endpoint_mondo.parquet", "credible_sets.parquet")


def available() -> bool:
    return all((DIR / f).exists() for f in FILES)


def label_sets(new_pairs: pl.DataFrame, mapping: pl.DataFrame, old_sets: pl.DataFrame,
               index: dict[str, int]) -> tuple[dict[str, set[int]], dict[str, set[int]], dict]:
    """(positives, known, counts) per MONDO disease, as candidate columns.

    new_pairs: (phenocode, gene) new in the later release. mapping: endpoint_mondo rows of both releases.
    old_sets: (phenocode, gene) of the earlier release, any quality. Positives use the strict mapping of the later
    release; `known` uses every mapped endpoint of either release, and is removed from the positives."""
    from ..ingest.finngen_map import strict
    lab = strict(mapping.filter(pl.col("release") == NEW), OLD).select("phenocode", "mondo").unique()
    to_mondo = dict(lab.iter_rows())
    wide: dict[str, set[str]] = defaultdict(set)
    for p, m in mapping.select("phenocode", "mondo").unique().iter_rows():
        wide[p].add(m)
    known: dict[str, set[int]] = defaultdict(set)
    for p, g in old_sets.select("phenocode", "gene").drop_nulls().iter_rows():
        if g in index:
            for m in wide.get(p, ()):
                known[m].add(index[g])
    pos: dict[str, set[int]] = defaultdict(set)
    used = set()
    for p, g in new_pairs.select("phenocode", "gene").drop_nulls().iter_rows():
        if p in to_mondo and g in index:
            pos[to_mondo[p]].add(index[g])
            used.add(p)
    pos = {m: s - known.get(m, set()) for m, s in pos.items()}
    pos = {m: s for m, s in pos.items() if s}
    counts = {"strict_endpoints": len(to_mondo), "strict_endpoints_with_new_pairs": len(used),
              "diseases_with_new_pairs": len(pos), "new_pairs": int(sum(len(s) for s in pos.values()))}
    return pos, dict(known), counts


def assemble(pos: dict[str, set[int]], known: dict[str, set[int]], train: dict[str, set[int]],
             seen: dict[str, set[int]], candidates: list[str], counts: dict) -> Split:
    """Apply the 2021 exclusion and the size thresholds."""
    te = {d: s - seen.get(d, set()) for d, s in pos.items()}
    diseases = sorted(d for d in te if len(train.get(d, ())) >= MIN_TRAIN and len(te[d]) >= MIN_NEW)
    meta = {"train_release": "Open Targets 21.09", "old_release": f"FinnGen {OLD} ({DATES[OLD]})",
            "new_release": f"FinnGen {NEW} ({DATES[NEW]})", "score_min": SCORE_MIN, "min_train": MIN_TRAIN,
            "min_new": MIN_NEW, "labels_local_only": True, **counts,
            "diseases_with_new_pairs_after_2021_exclusion": int(sum(1 for s in te.values() if s)),
            "diseases_failing_min_train": int(sum(1 for d, s in te.items()
                                                  if len(s) >= MIN_NEW and len(train.get(d, ())) < MIN_TRAIN)),
            "test_pairs": int(sum(len(te[d]) for d in diseases))}
    return Split(
        name=NAME, task="gene", candidates=candidates, diseases=diseases,
        seeds={d: np.array(sorted(train[d])) for d in diseases}, test={d: te[d] for d in diseases},
        exclude={d: seen.get(d, set()) | known.get(d, set()) for d in diseases},
        folds={d: "all" for d in diseases}, fold_train={"all": dict(train)},
        notes=["Positives are new to FinnGen fine-mapping between R6 and R13, not necessarily new to science.",
               "The gene of a credible set is the lead variant's consequence gene, not a causal assignment.",
               "Only strictly mapped endpoints are used, so the disease set is small.",
               "Features (STRING 12.5, GTEx v10, Reactome 98, PubTator) are newer than 2021; popularity is from 21.09."],
        meta=meta)


def time_split_finngen() -> Split:
    I = nc.interactome()
    cs = pl.read_parquet(DIR / "credible_sets.parquet")
    pos, known, counts = label_sets(pl.read_parquet(DIR / FILES[0]),
                                    pl.read_parquet(DIR / "endpoint_mondo.parquet"),
                                    cs.filter(pl.col("release") == OLD), I.index)
    train: dict[str, set[int]] = defaultdict(set)
    for d, g in genetic_pairs("21.09", SRC_2109, SCORE_MIN).iter_rows():
        if g in I.index:
            train[d].add(I.index[g])
    seen: dict[str, set[int]] = defaultdict(set)
    for d, g in genetic_pairs("21.09", SRC_2109, 0.0).iter_rows():
        if g in I.index:
            seen[d].add(I.index[g])
    return assemble(pos, known, train, seen, list(I.names), counts)
