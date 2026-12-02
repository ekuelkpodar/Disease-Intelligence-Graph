"""v3 Phase 2c/2d: signed proximity and signed therapeutic hypotheses.

Signed propagation (SIGNOR, directed, edge sign +1/-1): a drug sets its targets' activity to its action sign
(inhibitor -1, agonist +1; targets with sign 0 are not seeds). Along every shortest directed path from the seeds the
sign multiplies; for each reached gene we count shortest paths implying "activity up" (P) and "down" (N). The
gene's propagated sign is sign(P - N) and the agreement fraction max(P, N) / (P + N). Paths are capped at MAX_DEPTH
edges (signs over long causal chains are not trustworthy).

Therapeutic consistency for drug x disease = mean over disease genes with a genetic risk direction r (+1: higher
activity increases risk) that the drug reaches with a non-zero sign m, of  m * (-1) * r  (in [-1, 1]; +1 = the drug
pushes every reachable risk gene in the protective direction).

Labels (fixed before looking at any validation): likely_therapeutic if consistency >= LABEL_T and at least MIN_GENES
genes informed it, likely_harmful if <= -LABEL_T, else direction_unknown.

Validation: enrichment (odds ratio, harmful vs therapeutic, disease-clustered bootstrap 95% CI) of
  - MeDIC contraindications (drug contraindicated for the disease or a subtype)          expect harmful > therapeutic
  - OnSIDES label adverse events and FAERS significant ADRs whose MedDRA term names the disease (exact name/synonym)
                                                                                        expect harmful > therapeutic
  - indications that reached phase >= 3 after 21.09 (eval time split, its candidate pairs) expect therapeutic > harmful
  - approved indications (curated TREATED_BY): a sanity check, not a held-out test        expect therapeutic > harmful
"""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque

import numpy as np
import polars as pl
import scipy.sparse as sp

from ..config import FIGURES, PREDICTIONS, PROCESSED, RAW
from ..eval.common import SEED, V3, load_json, write_json
from ..netsci import common as nc
from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
from . import direction as D

MAX_DEPTH = 3
LABEL_T = 0.5
MIN_GENES = 1
N_BOOT = 1000
LABELS = ("likely_therapeutic", "likely_harmful", "direction_unknown")


# ------------------------------------------------------------------------------------------------ propagation
def signed_reach(Apos: sp.csr_matrix, Aneg: sp.csr_matrix, P0: np.ndarray, N0: np.ndarray, max_depth: int = MAX_DEPTH):
    """Shortest-path signed propagation for K seed sets at once.
    Apos/Aneg: n x n, [u, v] = 1 for a +/- edge u -> v. P0/N0: n x K seed counts (1 where a seed is set up / down).
    Returns dist (n x K, -1 = unreached), P, N (n x K counts of shortest paths implying up / down)."""
    n, K = P0.shape
    dist = np.full((n, K), -1, dtype=np.int8)
    seed = (P0 + N0) > 0
    dist[seed] = 0
    P, N = P0.astype(np.float64).copy(), N0.astype(np.float64).copy()
    fP, fN = P.copy(), N.copy()
    ApT, AnT = Apos.T.tocsr(), Aneg.T.tocsr()
    for d in range(1, max_depth + 1):
        nP = ApT @ fP + AnT @ fN
        nN = ApT @ fN + AnT @ fP
        new = ((nP + nN) > 0) & (dist < 0)
        if not new.any():
            break
        dist[new] = d
        fP, fN = np.where(new, nP, 0.0), np.where(new, nN, 0.0)
        P += fP
        N += fN
    return dist, P, N


class SignedGraph:
    def __init__(self, net: pl.DataFrame | None = None):
        net = net if net is not None else pl.read_parquet(D.OUT_NET)
        self.genes = sorted(set(net["source"]) | set(net["target"]))
        self.ix = {g: i for i, g in enumerate(self.genes)}
        n = len(self.genes)
        s = np.array([self.ix[x] for x in net["source"]])
        t = np.array([self.ix[x] for x in net["target"]])
        sg = net["sign"].to_numpy()
        self.Apos = sp.csr_matrix((np.ones((sg > 0).sum()), (s[sg > 0], t[sg > 0])), shape=(n, n))
        self.Aneg = sp.csr_matrix((np.ones((sg < 0).sum()), (s[sg < 0], t[sg < 0])), shape=(n, n))
        self.out: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for a, b, x in zip(s, t, sg, strict=True):
            self.out[int(a)].append((int(b), int(x)))

    def seeds(self, targets: dict[str, list[tuple[str, int]]], drugs: list[str]):
        n = len(self.genes)
        P0, N0 = np.zeros((n, len(drugs))), np.zeros((n, len(drugs)))
        for j, d in enumerate(drugs):
            for g, s in targets[d]:
                if g in self.ix and s:
                    (P0 if s > 0 else N0)[self.ix[g], j] = 1
        return P0, N0

    def path(self, seeds: list[tuple[str, int]], gene: str, want: int, max_depth: int = MAX_DEPTH) -> list[tuple[str, int]] | None:
        """One shortest signed path from a seed to `gene` whose overall sign is `want`: [(gene, edge sign), ...];
        the first element carries the drug's action sign on that target."""
        goal = self.ix.get(gene)
        if goal is None:
            return None
        start = [(self.ix[g], s) for g, s in seeds if g in self.ix and s]
        prev: dict[tuple[int, int], tuple[int, int, int] | None] = {(i, s): None for i, s in start}
        q = deque((i, s, 0) for i, s in start)
        found = None
        depth_found = None
        while q:
            u, su, du = q.popleft()
            if u == goal and su == want:
                found = (u, su)
                break
            if du == max_depth or (depth_found is not None and du >= depth_found):
                continue
            for v, e in self.out.get(u, ()):
                key = (v, su * e)
                if key not in prev:
                    prev[key] = (u, su, e)
                    q.append((v, su * e, du + 1))
        if found is None:
            return None
        chain = []
        cur = found
        while prev[cur] is not None:
            u, su, e = prev[cur]
            chain.append((self.genes[cur[0]], e))
            cur = (u, su)
        chain.append((self.genes[cur[0]], cur[1]))
        return chain[::-1]


# ------------------------------------------------------------------------------------------------ scores
def consistency(G: SignedGraph, risk: dict[str, dict[str, int]], diseases: list[str], drugs: list[str],
                targets: dict[str, list[tuple[str, int]]], max_depth: int = MAX_DEPTH):
    """D x K consistency score, number of informative genes, and mean path-sign agreement."""
    P0, N0 = G.seeds(targets, drugs)
    dist, P, N = signed_reach(G.Apos, G.Aneg, P0, N0, max_depth)
    M = np.sign(P - N) * (dist >= 0)
    agree = np.where(P + N > 0, np.maximum(P, N) / np.maximum(P + N, 1e-12), 0.0)
    R = np.zeros((len(diseases), len(G.genes)))
    for i, d in enumerate(diseases):
        for g, r in risk.get(d, {}).items():
            if g in G.ix:
                R[i, G.ix[g]] = r
    absR, absM = np.abs(R), np.abs(M)
    num = -(R @ M)
    den = absR @ absM
    score = np.where(den > 0, num / np.maximum(den, 1), np.nan)
    ag = np.where(den > 0, (absR @ (absM * agree)) / np.maximum(den, 1), np.nan)
    return score, den.astype(int), ag


def label(score: np.ndarray, n: np.ndarray, t: float = LABEL_T, min_genes: int = MIN_GENES) -> np.ndarray:
    out = np.full(score.shape, "direction_unknown", dtype=object)
    ok = (n >= min_genes) & np.isfinite(score)
    out[ok & (score >= t)] = "likely_therapeutic"
    out[ok & (score <= -t)] = "likely_harmful"
    return out


# ------------------------------------------------------------------------------------------------ outcomes
def _with_descendants() -> dict[str, set[str]]:
    """disease -> itself + all descendants."""
    desc: dict[str, set[str]] = defaultdict(set)
    for d, anc in nc.ancestors().items():
        desc[d].add(d)
        for a in anc:
            desc[a].add(d)
    return desc


def _lift(pairs: set[tuple[str, str]], diseases: list[str]) -> set[tuple[str, str]]:
    """(drug, disease X) counts for disease d when X is d or a subtype of d."""
    by: dict[str, set[str]] = defaultdict(set)
    for drug, dis in pairs:
        by[dis].add(drug)
    desc = _with_descendants()
    return {(drug, d) for d in diseases for x in (desc.get(d) or {d}) for drug in by.get(x, ())}


def _name_index() -> dict[str, set[str]]:
    d = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name", "synonyms"])
    ix: dict[str, set[str]] = defaultdict(set)
    for i, name, syn in d.iter_rows():
        for t in [name, *(syn or [])]:
            if t:
                ix[t.lower()].add(i)
    return ix


def outcomes(diseases: list[str]) -> dict[str, set[tuple[str, str]]]:
    e = nc.edges()
    ix = _name_index()
    contra = set(e.filter(pl.col("predicate") == "CONTRAINDICATED_FOR").select("subject", "object").iter_rows())
    approved = set(e.filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated"))
                   .select("object", "subject").iter_rows())
    ons = pl.read_parquet(V3.parent / "v2" / "onsides_drug_effects.parquet", columns=["drug", "meddra_name"])
    onsides = {(dr, m) for dr, t in ons.iter_rows() for m in ix.get((t or "").lower(), ())}
    fa = pl.read_parquet(RAW / "open_targets" / "openfda_significant_adverse_drug_reactions" / "*.parquet", columns=["chembl_id", "event"])
    faers = {(dr, m) for dr, t in fa.iter_rows() for m in ix.get((t or "").lower(), ())}
    return {"contraindication": _lift(contra, diseases), "onsides_adverse_event": _lift(onsides, diseases),
            "faers_adverse_event": _lift(faers, diseases), "approved_indication": _lift(approved, diseases)}


# ------------------------------------------------------------------------------------------------ enrichment
BENEFIT = {"approved_indication", "time_split_indication"}   # expect therapeutic > harmful; every other outcome the reverse


def _ab(k: str) -> tuple[str, str]:
    return ("likely_therapeutic", "likely_harmful") if k in BENEFIT else ("likely_harmful", "likely_therapeutic")


def enrichment(lab: np.ndarray, y: np.ndarray, mask: np.ndarray, a: str, b: str, seed: int = SEED) -> dict:
    """Outcome rate in label a vs label b over mask (D x K), odds ratio a vs b with a disease-clustered bootstrap CI."""
    A = (lab == a) & mask
    B = (lab == b) & mask
    U = (lab == "direction_unknown") & mask
    c = np.stack([(A & y).sum(1), A.sum(1), (B & y).sum(1), B.sum(1)], 1).astype(float)   # D x 4

    def odds_ratio(s):
        ya, na, yb, nb = s[..., 0], s[..., 1], s[..., 2], s[..., 3]
        return ((ya + 0.5) / (na - ya + 0.5)) / ((yb + 0.5) / (nb - yb + 0.5))
    tot = c.sum(0)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(c), (N_BOOT, len(c)))
    W = np.stack([np.bincount(r, minlength=len(c)) for r in idx])
    boot = odds_ratio(W @ c)
    lo, hi = np.quantile(boot, [0.025, 0.975])
    return {"a": a, "b": b, "pairs_a": int(tot[1]), "pairs_b": int(tot[3]), "pairs_unknown": int(U.sum()),
            "rate_a": float(tot[0] / max(tot[1], 1)), "rate_b": float(tot[2] / max(tot[3], 1)),
            "rate_unknown": float((U & y).sum() / max(U.sum(), 1)),
            "odds_ratio": float(odds_ratio(tot)), "ci": [float(lo), float(hi)],
            "diseases_with_both": int(((c[:, 1] > 0) & (c[:, 3] > 0)).sum())}


# ------------------------------------------------------------------------------------------------ run
def run() -> dict:
    t0 = time.time()
    net_stats = D.signor_network()[1]
    dir_stats = load_json("_gene_direction_stats") if (V3 / "_gene_direction_stats.json").exists() else None
    if not D.OUT_GENE.exists() or dir_stats is None:
        _, dir_stats = D.gene_direction()
        write_json("_gene_direction_stats", dir_stats)
    gd = pl.read_parquet(D.OUT_GENE)
    risk: dict[str, dict[str, int]] = defaultdict(dict)
    for dis, g, r in gd.filter(pl.col("genetic").fill_null(0) != 0).select("disease", "gene", "genetic").iter_rows():
        risk[dis][g] = int(r)
    expr: dict[str, dict[str, int]] = defaultdict(dict)
    for dis, g, r in gd.filter(pl.col("expression").fill_null(0) != 0).select("disease", "gene", "expression").iter_rows():
        expr[dis][g] = int(r)

    G = SignedGraph()
    ts = D.drug_target_signs()
    targets: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for drug, gene, s in ts.select("drug", "gene", "sign").iter_rows():
        targets[drug].append((gene, int(s)))
    drugs = sorted(d for d, t in targets.items() if any(s and g in G.ix for g, s in t))
    diseases = sorted(d for d, r in risk.items() if any(g in G.ix for g in r))

    score, ngen, agree = consistency(G, risk, diseases, drugs, targets)
    lab = label(score, ngen)
    computed = np.isfinite(score)
    outc = outcomes(diseases)
    dix, rix = {d: i for i, d in enumerate(diseases)}, {d: j for j, d in enumerate(drugs)}

    def ymat(pairs):
        y = np.zeros(score.shape, bool)
        for drug, dis in pairs:
            if dis in dix and drug in rix:
                y[dix[dis], rix[drug]] = True
        return y
    val = {}
    for k, pairs in outc.items():
        val[k] = enrichment(lab, ymat(pairs), computed, *_ab(k))
    # Confounding by indication: label and FAERS adverse events often name the disease the drug treats. Added after
    # the first run showed adverse events enriched in likely_therapeutic pairs; reported next to the raw rows.
    not_approved = computed & ~ymat(outc["approved_indication"])
    for k in ("onsides_adverse_event", "faers_adverse_event"):
        val[k + "_excl_indicated"] = enrichment(lab, ymat(outc[k]), not_approved, *_ab(k))
    val["time_split_indication"] = time_split_validation(lab, computed, dix, rix)
    sens = sensitivity(G, risk, expr, diseases, drugs, targets, outc, ymat)

    hyp = hypotheses(G, risk, diseases, drugs, targets, score, ngen, agree, lab, dix, rix)
    stats = {"params": {"max_depth": MAX_DEPTH, "label_threshold": LABEL_T, "min_genes": MIN_GENES, "n_boot": N_BOOT,
                        "clpp_min": D.CLPP_MIN, "agree": D.AGREE},
             "signed_network": net_stats, "gene_direction": dir_stats,
             "drug_targets": {"edges": ts.height, "signed": int((ts["sign"] != 0).sum()),
                              "inhibiting": int((ts["sign"] < 0).sum()), "activating": int((ts["sign"] > 0).sum())},
             "coverage": {"diseases_with_direction_in_network": len(diseases), "drugs_with_signed_seed": len(drugs),
                          "pairs": int(score.size), "pairs_scored": int(computed.sum()),
                          "labels": {k: int(((lab == k) & computed).sum()) for k in LABELS}},
             "validation": val, "sensitivity": sens, "hypotheses": hyp}
    stats["seconds"] = round(time.time() - t0, 1)
    write_json("signed", stats)
    figure(stats)
    from .index import signed_md
    signed_md(stats)
    return stats


def time_split_validation(lab, computed, dix, rix) -> dict:
    from ..eval.splits import time_split_indications
    s = time_split_indications()
    y = np.zeros(lab.shape, bool)
    m = np.zeros(lab.shape, bool)
    for d in s.diseases:
        if d not in dix:
            continue
        excl = s.exclude[d]
        for j, drug in enumerate(s.candidates):
            if drug in rix and j not in excl:
                m[dix[d], rix[drug]] = True
                y[dix[d], rix[drug]] = j in s.test[d]
    r = enrichment(lab, y, computed & m, "likely_therapeutic", "likely_harmful")
    r["positives_scored"] = int((y & computed & m).sum())
    return r


def sensitivity(G, risk, expr, diseases, drugs, targets, outc, ymat) -> dict:
    """Same enrichments for contraindications and approved indications under other settings."""
    out = {}
    keys = ("contraindication", "approved_indication")
    for name, kw in (("depth_1", {"max_depth": 1}), ("depth_2", {"max_depth": 2})):
        sc, n, _ = consistency(G, risk, diseases, drugs, targets, **kw)
        lb = label(sc, n)
        out[name] = {k: _enr(lb, ymat(outc[k]), np.isfinite(sc), k) for k in keys}
    sc, n, _ = consistency(G, risk, diseases, drugs, targets)
    lb = label(sc, n, min_genes=3)
    out["min_genes_3"] = {k: _enr(lb, ymat(outc[k]), np.isfinite(sc), k) for k in keys}
    de = sorted(d for d in diseases if d in expr)
    if de:
        sc, n, _ = consistency(G, expr, de, drugs, targets)
        lb = label(sc, n)
        sub = {d: i for i, d in enumerate(de)}
        rix = {d: j for j, d in enumerate(drugs)}

        def ym(pairs):
            y = np.zeros(sc.shape, bool)
            for drug, dis in pairs:
                if dis in sub and drug in rix:
                    y[sub[dis], rix[drug]] = True
            return y
        out["expression_direction"] = {k: _enr(lb, ym(outc[k]), np.isfinite(sc), k) for k in keys}
    return out


def _enr(lb, y, mask, k):
    return enrichment(lb, y, mask, *_ab(k))


def hypotheses(G, risk, diseases, drugs, targets, score, ngen, agree, lab, dix, rix) -> dict:
    h = pl.read_parquet(PREDICTIONS / "drug_repurposing_hypotheses_v3_networks.parquet")
    names = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "symbol"]).iter_rows()) \
        if "symbol" in pl.read_parquet_schema(PROCESSED / "nodes_gene.parquet") else {}
    rows = []
    for dis, drug in h.select("disease", "drug").iter_rows():
        i, j = dix.get(dis), rix.get(drug)
        if i is None or j is None or not np.isfinite(score[i, j]):
            rows.append((dis, drug, None, 0, None, "direction_unknown", None))
            continue
        chain = _chain(G, risk[dis], targets[drug], names, label_=lab[i, j])
        rows.append((dis, drug, float(score[i, j]), int(ngen[i, j]), float(agree[i, j]), str(lab[i, j]), chain))
    s = pl.DataFrame(rows, schema={"disease": pl.String, "drug": pl.String, "signed_consistency": pl.Float64,
                                   "signed_n_genes": pl.Int32, "signed_path_agreement": pl.Float64,
                                   "direction_label": pl.String, "signed_evidence": pl.String}, orient="row")
    out = h.join(s, on=["disease", "drug"], how="left")
    out.write_parquet(PREDICTIONS / "drug_repurposing_hypotheses_v3_signed.parquet")
    by = dict(out.group_by("direction_label").len().iter_rows())
    rob = out.filter(pl.col("n_networks_supporting") >= 3)
    return {"hypotheses": out.height, "by_label": by,
            "network_robust_by_label": dict(rob.group_by("direction_label").len().iter_rows())}


def _chain(G: SignedGraph, risk: dict[str, int], seeds: list[tuple[str, int]], names: dict, label_: str) -> str:
    """JSON evidence chain: up to 3 risk genes the drug reaches, each with one signed path in the labelled direction."""
    out = []
    want_effect = {"likely_therapeutic": 1, "likely_harmful": -1}.get(label_, 1)
    for g, r in sorted(risk.items(), key=lambda kv: kv[0]):
        # protective push on gene g means activity sign = -r; harmful means +r
        want = -r * want_effect
        p = G.path(seeds, g, want)
        if p is None:
            continue
        out.append({"gene": g, "symbol": names.get(g, g), "risk_direction": r, "path_sign": want,
                    "path": [{"gene": x, "symbol": names.get(x, x), "sign": s} for x, s in p]})
        if len(out) == 3:
            break
    return json.dumps(out)


def figure(s: dict) -> None:
    val = s["validation"]
    keys = [k for k in ("contraindication", "onsides_adverse_event", "onsides_adverse_event_excl_indicated", "faers_adverse_event",
                        "faers_adverse_event_excl_indicated", "time_split_indication", "approved_indication") if k in val]
    fig, ax = new_fig(1, 1, (7.5, 4.6))
    y = np.arange(len(keys))[::-1]
    for i, k in enumerate(keys):
        v = val[k]
        col = CATEGORICAL[0] if v["a"] == "likely_harmful" else CATEGORICAL[1]
        ax.errorbar(v["odds_ratio"], y[i], xerr=[[v["odds_ratio"] - v["ci"][0]], [v["ci"][1] - v["odds_ratio"]]], fmt="o",
                    color=col, capsize=3)
    ax.axvline(1, color=TEXT, lw=0.8, ls="--")
    ax.set_xscale("log")
    ax.set_yticks(y, [f"{k.replace('_excl_indicated', ' (excl. indicated)').replace('_', ' ')}\n({val[k]['a'].replace('likely_', '')} vs {val[k]['b'].replace('likely_', '')})"
                      for k in keys], fontsize=8)
    ax.set_xlabel("odds ratio (disease-clustered bootstrap 95% CI)")
    ax.set_title("Do signed labels point the right way?", loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "v3_signed.png", "Source: reports/v3/signed.json")


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, default=str))
