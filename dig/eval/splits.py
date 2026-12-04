"""Evaluation splits. Each returns a Split: which candidates each disease ranks, what training knowledge a scorer may
use, and which candidates are the held-out positives.

  time_split_genes          OT 21.09 -> 26.09 genetic gene-disease associations (the v2 time split, moved here)
  time_split_indications    drug-disease pairs that reached phase >= 3 or approval after 21.09
  zero_shot_disease         TxGNN-style: all indications of a disease and of its MONDO lineage are hidden from
                            training; folds = MONDO top-level categories
  random_edge               legacy random 20% hold-out of 26.09 genetic associations (comparison only; leaks time)

Candidate columns: for gene tasks, interactome node indices (column j = I.names[j]); for drug tasks, drugs with at
least one target in the interactome LCC (column j = split.candidates[j]).

Folds: a scorer that uses training labels (popularity, similar diseases) must use split.train_of(disease), which
returns the training view of that disease's fold. Time and random splits have a single fold.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import polars as pl

from ..config import PROCESSED, RAW
from ..netsci import common as nc
from .common import SEED

# ---------------------------------------------------------------- shared constants (v2 time split values)
SCORE_MIN = 0.5
MIN_TRAIN, MIN_NEW = 5, 3
SRC_2109 = {"ot_genetics_portal", "eva", "gene2phenotype", "genomics_england", "orphanet", "clingen",
            "uniprot_literature", "uniprot_variants"}
SRC_2609 = {"gwas_credible_sets", "eva", "gene2phenotype", "genomics_england", "orphanet", "clingen",
            "uniprot_literature", "uniprot_variants", "gene_burden"}
# OT 26.09 clinical stages -> phase number (21.09 uses maxPhaseForIndication 0-4)
STAGE_PHASE = {"UNKNOWN": 0.0, "PRECLINICAL": 0.0, "IND": 0.5, "EARLY_PHASE_1": 1.0, "PHASE_1": 1.0,
               "PHASE_1_2": 1.5, "PHASE_2": 2.0, "PHASE_2_3": 2.5, "PHASE_3": 3.0, "PREAPPROVAL": 3.5,
               "APPROVAL": 4.0}
LATE_PHASE = 3.0          # "phase >= 3 or approval"
MIN_DRUG_POS = 2          # indication splits: positives per evaluated disease
MIN_SEEDS_DRUG = 5        # indication splits: disease genes needed to score a disease
RANDOM_FRAC, RANDOM_MAX_DISEASES, RANDOM_MIN_GENES = 0.2, 400, 8


@dataclass
class Split:
    name: str
    task: str                                   # "gene" | "drug"
    candidates: list[str]                       # column ids
    diseases: list[str]                         # evaluated diseases
    seeds: dict[str, np.ndarray]                # disease -> interactome indices of its training disease genes
    test: dict[str, set[int]]                   # disease -> positive columns
    exclude: dict[str, set[int]]                # disease -> columns not ranked (known in training)
    folds: dict[str, str]                       # evaluated disease -> fold id
    fold_train: dict[str, dict[str, set[int]]]  # fold -> (any disease -> training columns), for label-based scorers
    targets: list[np.ndarray] | None = None     # drug tasks: interactome indices of each drug's targets
    genes_all: dict[str, set[int]] | None = None  # drug tasks: disease genes of every disease (for similarity)
    notes: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def train_of(self, disease: str) -> dict[str, set[int]]:
        return self.fold_train[self.folds[disease]]

    def by_fold(self) -> dict[str, list[int]]:
        """fold -> row positions in self.diseases"""
        out: dict[str, list[int]] = defaultdict(list)
        for i, d in enumerate(self.diseases):
            out[self.folds[d]].append(i)
        return out


# ---------------------------------------------------------------- id mapping and raw pairs
@lru_cache(maxsize=1)
def to_mondo() -> dict[str, str]:
    """OT disease ids (EFO_x, Orphanet_x, MONDO_x, ...) -> MONDO CURIE."""
    x = pl.read_parquet(PROCESSED / "xref_index.parquet")
    m = {f"{p}_{v.split(':', 1)[1]}": mid for p, v, mid in x.select("prefix", "xref", "mondo_id").iter_rows() if ":" in v}
    m |= {k.replace("ORPHA_", "Orphanet_"): v for k, v in m.items() if k.startswith("ORPHA_")}
    b = pl.read_parquet(PROCESSED / "xref_bridge_ot.parquet")
    m |= {x.replace(":", "_"): mid for x, mid in b.select("xref", "mondo_id").iter_rows()}
    return m


def _mondo_col(df: pl.DataFrame, col: str = "diseaseId") -> pl.DataFrame:
    mp = to_mondo()
    return df.with_columns(pl.when(pl.col(col).str.starts_with("MONDO_")).then(pl.col(col).str.replace("_", ":"))
                           .otherwise(pl.col(col).replace_strict(mp, default=None)).alias("mondo")).drop_nulls("mondo")


def genetic_pairs(release: str, srcs: set[str], min_score: float) -> pl.DataFrame:
    """Distinct (mondo, gene) genetic associations of an OT release at datasource score >= min_score."""
    if release == "21.09":
        lf = pl.scan_parquet(RAW / "open_targets_2109" / "associationByDatasourceDirect" / "*.parquet") \
            .filter(pl.col("datasourceId").is_in(srcs) & (pl.col("score") >= min_score)).select("diseaseId", "targetId")
    else:
        lf = pl.scan_parquet(RAW / "open_targets" / "association_by_datasource_direct" / "*.parquet") \
            .filter((pl.col("aggregationType") == "datasourceId") & pl.col("aggregationValue").is_in(srcs)
                    & (pl.col("associationScore") >= min_score)).select("diseaseId", "targetId")
    return _mondo_col(lf.unique().collect()).select("mondo", pl.col("targetId").alias("gene")).unique()


def indication_pairs(release: str) -> pl.DataFrame:
    """(mondo, drug, phase) with the maximum phase per pair, for OT 21.09 `indication` or 26.09 `clinical_indication`."""
    if release == "21.09":
        df = (pl.read_parquet(RAW / "open_targets_2109" / "indication" / "*.parquet", columns=["id", "indications"])
              .explode("indications").unnest("indications")
              .select(pl.col("id").alias("drug"), pl.col("disease").alias("diseaseId"),
                      pl.col("maxPhaseForIndication").cast(pl.Float64).alias("phase")))
    else:
        df = (pl.read_parquet(RAW / "open_targets" / "clinical_indication" / "*.parquet",
                              columns=["drugId", "diseaseId", "maxClinicalStage"])
              .select(pl.col("drugId").alias("drug"), "diseaseId",
                      pl.col("maxClinicalStage").replace_strict(STAGE_PHASE, default=0.0, return_dtype=pl.Float64).alias("phase")))
    df = _mondo_col(df.drop_nulls(["drug", "diseaseId"]))
    return df.group_by("mondo", "drug").agg(pl.col("phase").max()).sort("mondo", "drug")


@lru_cache(maxsize=1)
def drug_targets() -> dict[str, np.ndarray]:
    """drug -> interactome indices of its targets (ChEMBL mechanisms via DRUG_TARGETS)."""
    I = nc.interactome()
    t: dict[str, set[int]] = defaultdict(set)
    for d, g in nc.edges().filter(pl.col("predicate") == "DRUG_TARGETS").select("subject", "object").iter_rows():
        if g in I.index:
            t[d].add(I.index[g])
    return {d: np.array(sorted(s)) for d, s in t.items() if s}


def propagate_up(genes: dict[str, set[int]]) -> dict[str, set[int]]:
    """A disease inherits the genes of its MONDO descendants (as nc.disease_genes does)."""
    anc = nc.ancestors()
    out: dict[str, set[int]] = defaultdict(set)
    for d, gs in genes.items():
        out[d] |= gs
        for a in anc.get(d, ()):
            out[a] |= gs
    return out


def lineage_holdout(pairs: dict[str, set[int]], test_diseases: list[str], related) -> dict[str, set[int]]:
    """Training labels for a fold: drop every pair whose disease is a test disease or related to one
    (ancestor/descendant, as decided by related(a, b))."""
    tests = set(test_diseases)
    return {d: s for d, s in pairs.items() if d not in tests and not any(related(d, t) for t in tests)}


# ---------------------------------------------------------------- splits
def time_split_genes() -> Split:
    I = nc.interactome()
    old = genetic_pairs("21.09", SRC_2109, SCORE_MIN)
    old_any = genetic_pairs("21.09", SRC_2109, 0.0)
    new = genetic_pairs("26.09", SRC_2609, SCORE_MIN)
    tr: dict[str, set[int]] = defaultdict(set)
    for d, g in old.iter_rows():
        if g in I.index:
            tr[d].add(I.index[g])
    seen: dict[str, set[int]] = defaultdict(set)
    for d, g in old_any.iter_rows():
        if g in I.index:
            seen[d].add(I.index[g])
    te: dict[str, set[int]] = defaultdict(set)
    for d, g in new.iter_rows():
        if g in I.index and I.index[g] not in seen[d]:
            te[d].add(I.index[g])
    diseases = sorted(d for d in tr if len(tr[d]) >= MIN_TRAIN and len(te.get(d, ())) >= MIN_NEW)
    return Split(
        name="time_split_genes", task="gene", candidates=list(I.names), diseases=diseases,
        seeds={d: np.array(sorted(tr[d])) for d in diseases}, test={d: te[d] for d in diseases},
        exclude={d: seen[d] for d in diseases}, folds={d: "all" for d in diseases}, fold_train={"all": dict(tr)},
        notes=["Features (STRING 12.5, GTEx v10, Reactome 98, PubTator) are newer than 2021; popularity is from 21.09."],
        meta={"train_release": "21.09", "test_release": "26.09", "score_min": SCORE_MIN, "train_pairs": old.height,
              "test_pairs_all": new.height, "min_train": MIN_TRAIN, "min_new": MIN_NEW})


def time_split_indications() -> Split:
    """Train: 21.09 indications (any phase) and 21.09 genetic disease genes (propagated up MONDO).
    Positive: a pair at phase >= 3 / approval in 26.09 that was below phase 3 (or absent) in 21.09, for a drug that
    already had a 21.09 indication, excluding pairs where the drug was already phase >= 3 for a related disease
    (ancestor/descendant) in 21.09 (relabelling, not discovery)."""
    I = nc.interactome()
    T = drug_targets()
    old = indication_pairs("21.09")
    new = indication_pairs("26.09")
    drugs = sorted(set(old["drug"]) & set(T))
    col = {x: j for j, x in enumerate(drugs)}
    late_old: dict[str, set[int]] = defaultdict(set)
    any_old: dict[str, set[int]] = defaultdict(set)
    for d, x, ph in old.iter_rows():
        if x in col:
            any_old[d].add(col[x])
            if ph >= LATE_PHASE:
                late_old[d].add(col[x])
    # drug -> diseases where it was already late-phase in 2021, for the lineage filter
    late_by_drug: dict[int, set[str]] = defaultdict(set)
    for d, s in late_old.items():
        for j in s:
            late_by_drug[j].add(d)
    te: dict[str, set[int]] = defaultdict(set)
    relabel = 0
    for d, x, ph in new.iter_rows():
        j = col.get(x)
        if j is None or ph < LATE_PHASE or j in late_old.get(d, ()):
            continue
        if any(nc.related(d, e) for e in late_by_drug.get(j, ())):
            relabel += 1
            continue
        te[d].add(j)
    gen = genetic_pairs("21.09", SRC_2109, SCORE_MIN)
    g0: dict[str, set[int]] = defaultdict(set)
    for d, g in gen.iter_rows():
        if g in I.index:
            g0[d].add(I.index[g])
    seeds = propagate_up(g0)
    diseases = sorted(d for d in te if len(te[d]) >= MIN_DRUG_POS and len(seeds.get(d, ())) >= MIN_SEEDS_DRUG)
    return Split(
        name="time_split_indications", task="drug", candidates=drugs, diseases=diseases,
        seeds={d: np.array(sorted(seeds[d])) for d in diseases}, test={d: te[d] for d in diseases},
        exclude={d: late_old.get(d, set()) for d in diseases}, folds={d: "all" for d in diseases},
        fold_train={"all": dict(any_old)}, targets=[T[x] for x in drugs], genes_all=dict(seeds),
        notes=["Drug targets are ChEMBL 37 mechanisms (current), not a 2021 snapshot.",
               "Disease genes are 21.09 genetic associations, propagated up MONDO."],
        meta={"train_release": "21.09", "test_release": "26.09", "late_phase": LATE_PHASE, "candidate_drugs": len(drugs),
              "new_late_pairs_evaluated": int(sum(len(te[d]) for d in diseases)),
              "new_late_pairs_all": int(sum(len(v) for v in te.values())), "relabelled_pairs_dropped": relabel,
              "min_positives": MIN_DRUG_POS, "min_seeds": MIN_SEEDS_DRUG})


def zero_shot_disease() -> Split:
    """Indications: 26.09 pairs at phase >= 3 / approval. Disease genes: the current graph (propagated). For each
    MONDO top-level category (fold), every indication of a test disease and of any disease related to it is hidden
    from that fold's training labels."""
    T = drug_targets()
    ind = indication_pairs("26.09").filter(pl.col("phase") >= LATE_PHASE)
    drugs = sorted(set(ind["drug"]) & set(T))
    col = {x: j for j, x in enumerate(drugs)}
    pairs: dict[str, set[int]] = defaultdict(set)
    for d, x, _ in ind.iter_rows():
        if x in col:
            pairs[d].add(col[x])
    G = nc.disease_genes(propagate=True)
    meta = nc.disease_meta()
    cat = dict(zip(meta["id"], meta["top_category"]))
    diseases = sorted(d for d in pairs if len(pairs[d]) >= MIN_DRUG_POS and len(G.get(d, ())) >= MIN_SEEDS_DRUG and cat.get(d))
    folds = {d: cat[d] for d in diseases}
    fold_train = {}
    by = defaultdict(list)
    for d in diseases:
        by[folds[d]].append(d)
    for f, ds in by.items():
        fold_train[f] = lineage_holdout(pairs, ds, nc.related)
    return Split(
        name="zero_shot_disease", task="drug", candidates=drugs, diseases=diseases,
        seeds={d: np.array(sorted(G[d])) for d in diseases}, test={d: set(pairs[d]) for d in diseases},
        exclude={d: set() for d in diseases}, folds=folds, fold_train=fold_train, targets=[T[x] for x in drugs],
        genes_all={d: set(v) for d, v in G.items()},
        notes=["Disease genes come from the current graph (allowed: the hidden labels are indications, not genes).",
               "Folds are MONDO top-level categories, so similar diseases are usually hidden together."],
        meta={"indication_pairs": int(sum(len(v) for v in pairs.values())), "candidate_drugs": len(drugs),
              "folds": len(by), "late_phase": LATE_PHASE,
              "train_pairs_per_fold": {f: int(sum(len(v) for v in t.values())) for f, t in fold_train.items()}})


def random_edge() -> Split:
    """Legacy: 20% of each disease's 26.09 genetic associations held out at random (seeded). Leaks time by design."""
    I = nc.interactome()
    rng = np.random.default_rng(SEED)
    new = genetic_pairs("26.09", SRC_2609, SCORE_MIN)
    allg: dict[str, set[int]] = defaultdict(set)
    for d, g in new.iter_rows():
        if g in I.index:
            allg[d].add(I.index[g])
    elig = sorted(d for d, s in allg.items() if len(s) >= RANDOM_MIN_GENES)
    pick = sorted(rng.choice(elig, size=min(RANDOM_MAX_DISEASES, len(elig)), replace=False).tolist())
    tr = {d: set(s) for d, s in allg.items()}
    te = {}
    for d in pick:
        g = np.array(sorted(allg[d]))
        h = set(rng.choice(g, size=max(2, round(RANDOM_FRAC * len(g))), replace=False).tolist())
        te[d] = h
        tr[d] = allg[d] - h
    return Split(
        name="random_edge", task="gene", candidates=list(I.names), diseases=pick,
        seeds={d: np.array(sorted(tr[d])) for d in pick}, test=te, exclude={d: tr[d] for d in pick},
        folds={d: "all" for d in pick}, fold_train={"all": tr},
        notes=["Legacy comparison only: random hold-out lets 2026 knowledge train the model that is scored on it."],
        meta={"frac": RANDOM_FRAC, "eligible_diseases": len(elig), "sampled": len(pick), "min_genes": RANDOM_MIN_GENES})


SPLITS = {"time_split_genes": time_split_genes, "time_split_indications": time_split_indications,
          "zero_shot_disease": zero_shot_disease, "random_edge": random_edge}


def _finngen() -> Split:
    from .finngen_split import time_split_finngen
    return time_split_finngen()


# Splits that need tables which may not be on the machine (local-only sources); `available` is checked by bench.run.
OPTIONAL_SPLITS = {"time_split_finngen": _finngen}
LOCAL_ONLY_SPLITS = {"time_split_finngen"}       # per-disease results stay under data/, aggregates may be reported

