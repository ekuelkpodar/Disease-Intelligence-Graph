"""Roadmap R3, step 4: the Phase 2 direction test, re-run on a larger signed graph and with path counting.

Phase 2 (dig/v3/signed.py) found that direction labels built on SIGNOR do not predict held-out outcomes. The roadmap's
guess is coverage: few drug-to-disease routes have a sign on every step. This module measures that guess and re-runs
the same test, unchanged, under settings fixed here before any of them has been run:

  graphs    signor    the Phase 2 graph
            <name>    any other signed table at data/processed/networks/<name>_signed.parquet (source, target, sign);
                      none exists until a further signed source is approved and ingested
            merged    the union of all of them; a pair on which two sources disagree is dropped
  variants  shortest  Phase 2's rule: only shortest paths count, up to MAX_DEPTH edges (the reproduction)
            walks     every directed walk of up to MAX_LEN edges counts (drug2ways-style counting; walks, not simple
                      paths, so a route through a cycle is counted again). A gene's sign is (up - down) / (up + down)

Labels use Phase 2's thresholds (LABEL_T, MIN_GENES) and the same outcomes and odds ratios (signed.enrichment).

Pass rule, fixed in advance: a (graph, variant) passes only if the 95% interval of the odds ratio is above 1 for
BOTH held-out outcomes in PASS_ON: new late-phase indications after 21.09 (therapeutic > harmful) and curated
contraindications (harmful > therapeutic). Adverse-event outcomes are reported but not part of the rule, because
Phase 2 showed they are confounded by indication. With several settings tried, one pass in the table is weak
evidence; the report says how many settings were tried.

Coverage is reported for every setting, so "the graph is too small" can be told apart from "direction does not help".
"""
from __future__ import annotations

import time
from collections import defaultdict

import numpy as np
import polars as pl
import scipy.sparse as sp

from ..config import PROCESSED
from ..eval.common import V3, load_json, write_json
from . import direction as D
from . import signed as S

MAX_LEN = 4                      # walks variant: longest walk counted
PASS_ON = ("time_split_indication", "contraindication")
NET_DIR = PROCESSED / "networks"


# ------------------------------------------------------------------------------------------------ graphs
def merge_signed(nets: dict[str, pl.DataFrame]) -> tuple[pl.DataFrame, dict]:
    """Union of signed directed edge tables (source, target, sign). An ordered pair keeps its sign when every source
    that has it agrees; pairs with both signs are dropped and counted."""
    parts = [n.select("source", "target", pl.col("sign").cast(pl.Int8), pl.lit(k).alias("net")) for k, n in nets.items()]
    g = (pl.concat(parts).filter((pl.col("sign") != 0) & (pl.col("source") != pl.col("target")))
         .group_by("source", "target").agg(pl.col("sign").min().alias("lo"), pl.col("sign").max().alias("hi"),
                                           pl.col("net").unique().sort().alias("sources")))
    conflict = int((g["lo"] != g["hi"]).sum())
    out = (g.filter(pl.col("lo") == pl.col("hi"))
           .select("source", "target", pl.col("lo").alias("sign"), pl.col("sources").list.len().alias("n_sources"),
                   pl.col("sources").list.join(";")).sort("source", "target"))
    stats = {"edges": out.height, "conflicting_pairs_dropped": conflict,
             "edges_in_more_than_one_source": int((out["n_sources"] > 1).sum()),
             "edges_by_source": {k: n.height for k, n in nets.items()},
             "genes": len(set(out["source"]) | set(out["target"]))}
    return out, stats


def extra_networks() -> dict[str, pl.DataFrame]:
    """Signed tables other than SIGNOR that an ingest has written."""
    out = {}
    for p in sorted(NET_DIR.glob("*_signed.parquet")):
        name = p.name[: -len("_signed.parquet")]
        if name not in ("signor", "merged"):
            out[name] = pl.read_parquet(p)
    return out


# ------------------------------------------------------------------------------------------------ walk counting
def signed_walks(Apos: sp.csr_matrix, Aneg: sp.csr_matrix, P0: np.ndarray, N0: np.ndarray, max_len: int = MAX_LEN):
    """Count directed walks of 1..max_len edges from the seeds, by implied sign. Returns (P, N): n x K counts of walks
    ending at each gene that imply activity up / down. Seeds themselves count as length-0 walks."""
    ApT, AnT = Apos.T.tocsr(), Aneg.T.tocsr()
    fP, fN = P0.astype(np.float64), N0.astype(np.float64)
    P, N = fP.copy(), fN.copy()
    for _ in range(max_len):
        fP, fN = ApT @ fP + AnT @ fN, ApT @ fN + AnT @ fP
        P += fP
        N += fN
    return P, N


def _risk_matrix(G: S.SignedGraph, risk: dict[str, dict[str, int]], diseases: list[str]) -> np.ndarray:
    R = np.zeros((len(diseases), len(G.genes)))
    for i, d in enumerate(diseases):
        for g, r in risk.get(d, {}).items():
            if g in G.ix:
                R[i, G.ix[g]] = r
    return R


def consistency_walks(G: S.SignedGraph, risk: dict[str, dict[str, int]], diseases: list[str], drugs: list[str],
                      targets: dict[str, list[tuple[str, int]]], max_len: int = MAX_LEN):
    """D x K score in [-1, 1] and the number of informative genes. A reached gene contributes its net sign
    (up - down) / (up + down), so a gene reached equally both ways contributes 0 but still counts as informative."""
    P0, N0 = G.seeds(targets, drugs)
    P, N = signed_walks(G.Apos, G.Aneg, P0, N0, max_len)
    reached = (P + N) > 0
    M = np.where(reached, (P - N) / np.maximum(P + N, 1e-12), 0.0)
    R = _risk_matrix(G, risk, diseases)
    den = np.abs(R) @ reached.astype(float)
    score = np.where(den > 0, -(R @ M) / np.maximum(den, 1), np.nan)
    return score, den.astype(int)


# ------------------------------------------------------------------------------------------------ coverage
def coverage(G: S.SignedGraph, risk: dict[str, dict[str, int]], diseases: list[str], drugs: list[str],
             targets: dict[str, list[tuple[str, int]]], ngen: np.ndarray) -> dict:
    """How much of the question the signed graph can address at all. `ngen` is the D x K count of informative genes
    of the setting being described."""
    R = np.abs(_risk_matrix(G, risk, diseases))
    in_net = R.sum(1)                                                   # directed risk genes of each disease in the graph
    total = np.array([len(risk.get(d, {})) for d in diseases], dtype=float)
    scored = ngen > 0
    frac = np.where(in_net[:, None] > 0, ngen / np.maximum(in_net[:, None], 1), 0.0)
    all_targets = sum(1 for d in drugs for _, s in targets[d] if s)
    seeded = sum(1 for d in drugs for g, s in targets[d] if s and g in G.ix)
    return {"diseases": len(diseases), "drugs": len(drugs), "pairs": int(ngen.size),
            "directed_risk_genes": int(total.sum()), "directed_risk_genes_in_graph": int(in_net.sum()),
            "share_of_directed_risk_genes_in_graph": float(in_net.sum() / max(total.sum(), 1)),
            "signed_drug_targets": int(all_targets), "signed_drug_targets_in_graph": int(seeded),
            "pairs_scored": int(scored.sum()), "share_of_pairs_scored": float(scored.mean()) if ngen.size else 0.0,
            "median_informative_genes_when_scored": float(np.median(ngen[scored])) if scored.any() else 0.0,
            "pairs_reaching_half_of_the_disease_genes": int((frac >= 0.5).sum()),
            "diseases_with_any_scored_pair": int(scored.any(1).sum()), "drugs_with_any_scored_pair": int(scored.any(0).sum())}


# ------------------------------------------------------------------------------------------------ the test
def passes(validation: dict) -> bool:
    return all(k in validation and validation[k]["ci"][0] > 1 for k in PASS_ON)


def score_setting(G: S.SignedGraph, variant: str, risk, diseases, drugs, targets):
    if variant == "shortest":
        score, ngen, _ = S.consistency(G, risk, diseases, drugs, targets)
    elif variant == "walks":
        score, ngen = consistency_walks(G, risk, diseases, drugs, targets)
    else:
        raise ValueError(variant)
    return score, ngen, S.label(score, ngen)


def evaluate(G: S.SignedGraph, variant: str, risk, targets, outcome_pairs=None, time_split=None) -> dict:
    """One (graph, variant): coverage, label counts and the held-out odds ratios. `outcome_pairs(diseases)` and
    `time_split(lab, computed, dix, rix)` default to Phase 2's (they need project data)."""
    drugs = sorted(d for d, t in targets.items() if any(s and g in G.ix for g, s in t))
    diseases = sorted(d for d, r in risk.items() if any(g in G.ix for g in r))
    score, ngen, lab = score_setting(G, variant, risk, diseases, drugs, targets)
    computed = np.isfinite(score)
    dix, rix = {d: i for i, d in enumerate(diseases)}, {d: j for j, d in enumerate(drugs)}
    outc = (outcome_pairs or S.outcomes)(diseases)

    def ymat(pairs):
        y = np.zeros(score.shape, bool)
        for drug, dis in pairs:
            if dis in dix and drug in rix:
                y[dix[dis], rix[drug]] = True
        return y
    val = {k: S.enrichment(lab, ymat(pairs), computed, *S._ab(k)) for k, pairs in outc.items()}
    val["time_split_indication"] = (time_split or S.time_split_validation)(lab, computed, dix, rix)
    return {"coverage": coverage(G, risk, diseases, drugs, targets, ngen),
            "labels": {k: int(((lab == k) & computed).sum()) for k in S.LABELS},
            "validation": val, "passes": passes(val)}


def _inputs():
    if not D.OUT_GENE.exists():
        _, st = D.gene_direction()
        write_json("_gene_direction_stats", st)
    gd = pl.read_parquet(D.OUT_GENE)
    risk: dict[str, dict[str, int]] = defaultdict(dict)
    for dis, g, r in gd.filter(pl.col("genetic").fill_null(0) != 0).select("disease", "gene", "genetic").iter_rows():
        risk[dis][g] = int(r)
    targets: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for drug, gene, s in D.drug_target_signs().select("drug", "gene", "sign").iter_rows():
        targets[drug].append((gene, int(s)))
    return risk, targets


def run() -> dict:
    t0 = time.time()
    if not D.OUT_NET.exists():
        D.signor_network()
    nets = {"signor": pl.read_parquet(D.OUT_NET), **extra_networks()}
    graphs = {k: S.SignedGraph(n) for k, n in nets.items()}
    merged_stats = None
    if len(nets) > 1:
        merged, merged_stats = merge_signed(nets)
        merged.write_parquet(NET_DIR / "merged_signed.parquet")
        graphs["merged"] = S.SignedGraph(merged)
    risk, targets = _inputs()
    settings = {}
    for gname, G in graphs.items():
        for variant in ("shortest", "walks"):
            settings[f"{gname}/{variant}"] = {"graph": gname, "variant": variant, "edges": int(G.Apos.nnz + G.Aneg.nnz),
                                              "genes": len(G.genes), **evaluate(G, variant, risk, targets)}
            print(f"{gname}/{variant}: passes={settings[f'{gname}/{variant}']['passes']}", flush=True)
    phase2 = load_json("signed") if (V3 / "signed.json").exists() else None
    out = {"params": {"max_depth_shortest": S.MAX_DEPTH, "max_len_walks": MAX_LEN, "label_threshold": S.LABEL_T,
                      "min_genes": S.MIN_GENES, "pass_on": list(PASS_ON)},
           "graphs": sorted(graphs), "extra_signed_sources": sorted(set(nets) - {"signor"}), "merged": merged_stats,
           "settings": settings, "settings_tried": len(settings),
           "settings_passing": sorted(k for k, v in settings.items() if v["passes"]),
           "phase2_pairs_scored": phase2["coverage"]["pairs_scored"] if phase2 else None,
           "seconds": round(time.time() - t0, 1)}
    write_json("signed_r3", out)
    from .index import signed_r3_md
    signed_r3_md(out)
    return out


if __name__ == "__main__":
    run()
