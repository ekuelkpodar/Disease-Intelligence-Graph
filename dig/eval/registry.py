"""Scorer registry. Every DIG prediction method registers here and is benchmarked on every split whose task it
supports.

Protocol (deviation from the plan's `score(disease_ids, candidate_ids, train_graph) -> DataFrame`, for speed):
a scorer implements `score(split) -> ndarray (len(split.diseases) x len(split.candidates))`, reading its training
knowledge from the Split (seeds, fold_train, targets, genes_all). `score_frame` gives the long DataFrame form.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from .baselines import BASELINES, Scorer
from .methods import METHODS
from .splits import Split

REGISTRY: dict[str, Scorer] = {}


def register(s: Scorer) -> Scorer:
    if s.name in REGISTRY:
        raise ValueError(f"duplicate scorer {s.name}")
    REGISTRY[s.name] = s
    return s


for _s in BASELINES + METHODS:
    register(_s)


def applicable(split: Split, names: list[str] | None = None) -> list[Scorer]:
    return [s for k, s in REGISTRY.items() if split.task in s.tasks and (names is None or k in names)]


def score_frame(scorer: Scorer, split: Split, disease_ids: list[str] | None = None,
                candidate_ids: list[str] | None = None) -> pl.DataFrame:
    """Long form (disease, candidate, score) for selected diseases/candidates."""
    S = scorer.score(split)
    di = [split.diseases.index(d) for d in disease_ids] if disease_ids else list(range(len(split.diseases)))
    cpos = {c: j for j, c in enumerate(split.candidates)}
    ci = [cpos[c] for c in candidate_ids] if candidate_ids else list(range(len(split.candidates)))
    sub = S[np.ix_(di, ci)]
    return pl.DataFrame({"disease": np.repeat([split.diseases[i] for i in di], len(ci)),
                         "candidate": np.tile([split.candidates[j] for j in ci], len(di)),
                         "score": sub.ravel()})
