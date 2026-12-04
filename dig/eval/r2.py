"""Roadmap R2 (docs/roadmap_after_v3.md), first step: evidence that was already public in 2021, used as a predictor.

The time split trains on Open Targets 21.09 and tests on associations new by 26.09. Every network and omics feature
DIG has is newer than 2021, and the literature covariate uses 2026 paper counts, so none of them is a clean
prospective predictor. The 21.09 release itself is. It is already an approved source (`open_targets_2109`, CC0), and
its per-datasource association file holds more than the genetic sources the split uses as labels. These scorers read
only that file, so they cannot see anything published after the split date:

  ot2021_animal_models     mouse-model phenotype evidence for the disease-gene pair in 21.09
  ot2021_literature        Europe PMC text-mining evidence in 21.09: a literature covariate frozen at the split date,
                           the non-leaky counterpart of the `literature` baseline
  ot2021_other_evidence    the strongest 21.09 evidence from any non-genetic source except known drugs
  ot2021_relatives_genetics   genetic evidence (the split's own label sources, any score) in 21.09 for the disease's
                           MONDO ancestors and descendants. The disease's own 21.09 pairs are excluded from ranking
                           by the split, so this asks whether a gene known for a related disease turns up later.

Score = the maximum datasource score per (disease, gene); 0 where 21.09 has nothing. Drug tasks average over targets.
Known-drug evidence (`chembl`) is left out on purpose: on the indication split it is the training label.

Datasource identifiers changed between releases and were written here without the file at hand. `load_2021`
raises if none of the requested identifiers is present, and each scorer records the identifiers it found in `meta`,
so a silent all-zero scorer cannot be reported.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import polars as pl

from ..config import RAW
from ..netsci import common as nc
from .baselines import Scorer, to_task
from .splits import SRC_2109, Split, _mondo_col

ANIMAL = {"phenodigm", "impc"}
LITERATURE = {"europepmc"}
EXCLUDED = {"chembl"}                    # known drugs: the indication split's own labels
FILE_2109 = RAW / "open_targets_2109" / "associationByDatasourceDirect" / "*.parquet"


def load_2021(sources: set[str] | None, exclude: set[str] = frozenset()) -> tuple[pl.DataFrame, list[str]]:
    """(mondo, gene, score) at the maximum score over the chosen 21.09 datasources, and the datasources found.
    sources=None means every datasource not in `exclude`."""
    lf = pl.scan_parquet(FILE_2109).select("diseaseId", "targetId", "datasourceId", "score")
    lf = lf.filter(pl.col("datasourceId").is_in(sorted(sources))) if sources is not None \
        else lf.filter(~pl.col("datasourceId").is_in(sorted(exclude)))
    df = lf.collect()
    found = sorted(df["datasourceId"].unique().to_list())
    if not found:
        raise ValueError(f"none of the datasources {sorted(sources or [])} is in Open Targets 21.09: check the identifiers")
    df = _mondo_col(df).group_by("mondo", "targetId").agg(pl.col("score").max())
    return df.select("mondo", pl.col("targetId").alias("gene"), "score"), found


def evidence_matrix(pairs: pl.DataFrame, diseases: list[str], index: dict[str, int],
                    relatives: dict[str, set[str]] | None = None) -> np.ndarray:
    """D x N maximum score per (disease, gene). With `relatives`, a disease takes the evidence of its relatives
    and not its own."""
    by: dict[str, dict[int, float]] = defaultdict(dict)
    for d, g, s in pairs.select("mondo", "gene", "score").iter_rows():
        j = index.get(g)
        if j is not None and s is not None:
            by[d][j] = max(by[d].get(j, 0.0), float(s))
    out = np.zeros((len(diseases), len(index)), dtype=np.float32)
    for i, d in enumerate(diseases):
        for src in (relatives.get(d, ()) if relatives is not None else (d,)):
            if src == d and relatives is not None:
                continue
            for j, s in by.get(src, {}).items():
                out[i, j] = max(out[i, j], s)
    return out


def lineage(diseases: list[str], ancestors: dict[str, set[str]]) -> dict[str, set[str]]:
    """disease -> its MONDO ancestors and descendants (never itself)."""
    desc: dict[str, set[str]] = defaultdict(set)
    for d, anc in ancestors.items():
        for a in anc:
            desc[a].add(d)
    return {d: (set(ancestors.get(d, ())) | desc.get(d, set())) - {d} for d in diseases}


class Evidence2021(Scorer):
    kind = "prospective"
    leaky = False

    def __init__(self, name: str, sources: set[str] | None, description: str, relatives: bool = False,
                 exclude: set[str] = frozenset()):
        self.name, self.sources, self.description = name, sources, description
        self.relatives, self.exclude = relatives, exclude
        self.meta: dict = {}

    def score(self, split: Split) -> np.ndarray:
        pairs, found = load_2021(self.sources, self.exclude)
        rel = lineage(split.diseases, nc.ancestors()) if self.relatives else None
        E = evidence_matrix(pairs, split.diseases, nc.interactome().index, rel)
        self.meta[split.name] = {"datasources": found, "pairs": pairs.height,
                                 "diseases_with_evidence": int((E > 0).any(1).sum())}
        return to_task(split, E)


R2_SCORERS = [
    Evidence2021("ot2021_animal_models", ANIMAL, "mouse-model evidence in Open Targets 21.09 (frozen at the split date)"),
    Evidence2021("ot2021_literature", LITERATURE, "Europe PMC text-mining evidence in Open Targets 21.09: literature frozen at the split date"),
    Evidence2021("ot2021_other_evidence", None, "strongest non-genetic, non-drug evidence in Open Targets 21.09",
                 exclude=SRC_2109 | EXCLUDED),
    Evidence2021("ot2021_relatives_genetics", SRC_2109, "genetic evidence in Open Targets 21.09 for the disease's MONDO ancestors and descendants",
                 relatives=True),
]
