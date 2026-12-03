"""v3 Phase 5d: Phase 2-4 signals as benchmark scorers, and the ensemble (Borda + monotone stacker), calibrated.

Wrapped signals
  signed_consistency   Phase 2 signed therapeutic consistency (drug pushes risk genes the protective way); drug tasks
  signature_reversal   Phase 4c reversal score, max of LINCS and Tahoe where present; drug tasks
  re2g_support         Phase 3a ENCODE-rE2G locus->gene support; gene tasks. LEAKY on the time split: built from 26.09
                       credible sets, the source of the held-out positives. Benchmarked, never in the ensemble.

Ensemble (non-leaky components only, per task; COMPONENTS)
  ensemble_borda       mean of per-disease rank percentiles of the components
  ensemble_stacker     logistic regression on component rank percentiles (weights constrained >= 0: a component can
                       only push a candidate up) + log popularity and log literature (gene) or earlier-trial (drug)
                       as unconstrained covariates. CROSS-FITTED over disease groups (5 groups; MONDO-category folds
                       kept together on the zero-shot split): the weights that score a disease are learned from the
                       held-out labels of OTHER diseases only. Deviation from "train only on the training side": a
                       strictly prospective stacker needs a pre-2021 pseudo-split with every component recomputed,
                       which was not done; the weights therefore know which components worked on 2021-2026 labels of
                       other diseases.
Calibration: isotonic regression of the stacker probability, cross-fitted the same way; ECE on held-out diseases.
Conformal: split-conformal threshold per held-out group from the other groups' positives (level 1 - alpha); each
disease's set is every candidate at or above it, so "the true candidate is in the top K" with K = set size.

Leak in a covariate: on gene tasks the literature covariate is the 2026 PubTator paper count, which includes papers
written after the held-out associations (the `literature` scorer is flagged leaky for the same reason). It is in the
stacker to absorb study bias, but it means the stacked ensemble on the gene time split is NOT leak-free; the report
says so (meta["leaky_covariates"]). The Borda ensemble uses no covariates and is unaffected.

Covariate scale: covariates are standardised with the mean and SD of the split they were fitted on, and the saved
artifact carries that mean and SD, so a production split is scored on the scale the weights were learned on (not
re-standardised on its own distribution). A covariate that is constant on the fitting split (earlier_trial on the
zero-shot split, where every indication of the lineage is hidden) carries no information there: it is zeroed at fit
time and at application time, so it cannot move a production score through an unlearned weight.
"""
from __future__ import annotations

import json

import numpy as np
import polars as pl
from scipy.optimize import minimize
from scipy.stats import rankdata
from sklearn.isotonic import IsotonicRegression

from ..config import PROCESSED
from ..eval import metrics as M
from ..eval.baselines import Scorer, popularity_vector
from ..eval.common import CACHE, SEED
from ..eval.splits import Split

GROUPS = 5
NEG_PER_DISEASE = 300
L2 = 1e-2
ALPHAS = (0.1, 0.2)
MIN_STD = 1e-9
COMPONENTS = {
    "gene": ["distance", "diamond", "rwr", "multimodal", "text_gene_centroid", "text_disease_gene", "pathnet"],
    "drug": ["proximity_z", "diamond", "rwr", "multimodal", "similar_diseases", "signed_consistency",
             "signature_reversal", "text_gene_centroid", "text_disease_gene", "text_similar_diseases", "pathnet"],
}


# ---------------------------------------------------------------- wrapped Phase 2-4 signals
class SignedConsistency(Scorer):
    name = "signed_consistency"
    tasks = ("drug",)
    kind = "signed"
    description = "Phase 2 signed therapeutic consistency over SIGNOR paths (0 where no risk gene is reachable)"

    def score(self, split):
        from collections import defaultdict

        from . import direction as D
        from . import signed as SG
        gd = pl.read_parquet(D.OUT_GENE)
        risk: dict[str, dict[str, int]] = defaultdict(dict)
        for dis, g, r in gd.filter(pl.col("genetic").fill_null(0) != 0).select("disease", "gene", "genetic").iter_rows():
            risk[dis][g] = int(r)
        targets: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for drug, gene, s in D.drug_target_signs().select("drug", "gene", "sign").iter_rows():
            targets[drug].append((gene, int(s)))
        G = SG.SignedGraph()
        sc, _, _ = SG.consistency(G, risk, split.diseases, split.candidates, targets)
        return np.nan_to_num(sc, nan=0.0)


class SignatureReversalAny(Scorer):
    name = "signature_reversal"
    tasks = ("drug",)
    kind = "perturbation"
    description = "Phase 4c signature reversal, max of LINCS and Tahoe (0 where no signature)"

    def score(self, split):
        S = np.zeros((len(split.diseases), len(split.candidates)))
        di = {d: i for i, d in enumerate(split.diseases)}
        cj = {c: j for j, c in enumerate(split.candidates)}
        for k in ("lincs", "tahoe"):
            f = PROCESSED / f"v3_reversal_{k}.parquet"
            if f.exists():
                for d, x, r in pl.read_parquet(f).iter_rows():
                    if d in di and x in cj:
                        S[di[d], cj[x]] = max(S[di[d], cj[x]], r)
        return S


class Re2gSupport(Scorer):
    name = "re2g_support"
    tasks = ("gene",)
    kind = "regulatory"
    leaky = True
    description = "Phase 3a ENCODE-rE2G support (built from 26.09 credible sets: leaky on the time split)"

    def score(self, split):
        from . import regulatory as R
        return R._matrix(split, R.disease_gene_support(), "re2g")


# ---------------------------------------------------------------- ensemble
def raw_covariates(split: Split) -> tuple[list[str], np.ndarray]:
    """Unscaled covariates (D x N x 2): log popularity, and log literature (gene) or earlier-trial flag (drug)."""
    from ..eval.registry import REGISTRY, cached_score
    pop = np.zeros((len(split.diseases), len(split.candidates)))
    for f, rows in split.by_fold().items():
        pop[rows] = popularity_vector(split, f)
    extra = "literature" if split.task == "gene" else "earlier_trial"
    C = np.stack([np.log1p(pop), np.log1p(np.maximum(cached_score(REGISTRY[extra], split), 0))], -1)
    return ["log_popularity", f"log_{extra}"], C


def standardise(C: np.ndarray, scale: dict) -> np.ndarray:
    """(C - mean) / std with a saved scale; a covariate with (near-)zero SD on the fitting split becomes 0."""
    mean, std = np.asarray(scale["mean"], float), np.asarray(scale["std"], float)
    live = std > MIN_STD
    return np.where(live, (C - mean) / np.where(live, std, 1.0), 0.0)


def rank_rows(S: np.ndarray) -> np.ndarray:
    return np.vstack([rankdata(r) / len(r) for r in S])


def disease_groups(split: Split, k: int = GROUPS) -> list[list[int]]:
    """Row groups for cross-fitting; zero-shot keeps a MONDO-category fold inside one group."""
    rng = np.random.default_rng(SEED)
    if len(set(split.folds.values())) > 1:
        units = {}
        for i, d in enumerate(split.diseases):
            units.setdefault(split.folds[d], []).append(i)
        order = sorted(units, key=lambda f: -len(units[f]))
        groups = [[] for _ in range(k)]
        for f in order:
            min(groups, key=len).extend(units[f])
        return [g for g in groups if g]
    idx = rng.permutation(len(split.diseases))
    return [sorted(idx[j::k].tolist()) for j in range(k)]


def _fit(X: np.ndarray, y: np.ndarray, n_comp: int) -> np.ndarray:
    """Logistic regression, weights of the first n_comp features >= 0; last column is the intercept."""
    w_pos = y.sum()
    sw = np.where(y == 1, len(y) / (2 * max(w_pos, 1)), len(y) / (2 * max(len(y) - w_pos, 1)))

    def f(w):
        z = X @ w
        loss = np.sum(sw * (np.logaddexp(0, z) - y * z)) / len(y) + L2 * np.sum(w[:-1] ** 2)
        p = 1 / (1 + np.exp(-z))
        g = X.T @ (sw * (p - y)) / len(y)
        g[:-1] += 2 * L2 * w[:-1]
        return loss, g
    bounds = [(0, None)] * n_comp + [(None, None)] * (X.shape[1] - n_comp)
    return minimize(f, np.zeros(X.shape[1]), jac=True, method="L-BFGS-B", bounds=bounds).x


class Ensemble(Scorer):
    kind = "ensemble"

    def __init__(self, mode: str):
        self.mode = mode
        self.name = f"ensemble_{mode}"
        self.description = ("mean rank percentile of the non-leaky components" if mode == "borda" else
                            "cross-fitted monotone logistic stacker over components + popularity/literature covariates")
        self.meta: dict = {}
        self.calibrated: dict = {}

    def _components(self, split: Split) -> tuple[list[str], list[np.ndarray]]:
        from ..eval.registry import REGISTRY, cached_score
        names = [n for n in COMPONENTS[split.task] if n in REGISTRY and split.task in REGISTRY[n].tasks]
        return names, [rank_rows(np.nan_to_num(cached_score(REGISTRY[n], split), nan=0.0)) for n in names]

    def _covariates(self, split: Split) -> tuple[list[str], np.ndarray, dict]:
        """Standardised covariates (D x N x k) and the scale used: {"mean": [...], "std": [...]}."""
        names, C = raw_covariates(split)
        scale = {"mean": C.mean((0, 1)).tolist(), "std": C.std((0, 1)).tolist()}
        return names, standardise(C, scale), scale

    def score(self, split):
        names, R = self._components(split)
        if self.mode == "borda":
            self.meta[split.name] = {"components": names}
            return np.mean(R, 0)
        cnames, C, scale = self._covariates(split)
        X = np.concatenate([np.stack(R, -1), C, np.ones(R[0].shape + (1,))], -1)  # D x N x F
        Y = np.zeros(R[0].shape, bool)
        mask = np.ones(R[0].shape, bool)
        for i, d in enumerate(split.diseases):
            Y[i, list(split.test[d])] = True
            if split.exclude[d]:
                mask[i, list(split.exclude[d])] = False
        rng = np.random.default_rng(SEED)
        groups = disease_groups(split)
        Z = np.zeros(R[0].shape)
        P = np.zeros(R[0].shape)
        weights, conf = [], {a: {"covered": 0, "positives": 0, "set_sizes": []} for a in ALPHAS}
        for gi, g in enumerate(groups):
            train_rows = [i for j, gg in enumerate(groups) if j != gi for i in gg]
            Xs, ys = [], []
            for i in train_rows:
                pos = np.flatnonzero(Y[i] & mask[i])
                neg = np.flatnonzero(~Y[i] & mask[i])
                neg = rng.choice(neg, min(NEG_PER_DISEASE, len(neg)), replace=False)
                idx = np.r_[pos, neg]
                Xs.append(X[i, idx])
                ys.append(Y[i, idx])
            Xt, yt = np.vstack(Xs), np.concatenate(ys).astype(float)
            w = _fit(Xt, yt, len(names))
            weights.append(w)
            Z[g] = X[g] @ w
            # isotonic calibration on the training groups' own (cross-fitted within them would need another level;
            # the base rate differs from the subsampled training set, so calibrate on all training-row pairs)
            zt = np.concatenate([X[i][mask[i]] @ w for i in train_rows])
            yt_all = np.concatenate([Y[i][mask[i]] for i in train_rows]).astype(float)
            iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(zt, yt_all)
            for i in g:
                P[i] = iso.predict(Z[i])
            # split-conformal: threshold from training rows' positives' calibrated scores
            ptr = np.concatenate([iso.predict(X[i][Y[i] & mask[i]] @ w) for i in train_rows])
            for a in ALPHAS:
                n = len(ptr)
                q = np.sort(ptr)[max(int(np.floor(a * (n + 1))) - 1, 0)] if n else 1.0
                for i in g:
                    m = mask[i]
                    conf[a]["covered"] += int((P[i][m][Y[i][m]] >= q).sum())
                    conf[a]["positives"] += int(Y[i][m].sum())
                    conf[a]["set_sizes"].append(int((P[i][m] >= q).sum()))
                self.calibrated.setdefault(split.name, {}).setdefault(a, {}).update({split.diseases[i]: float(q) for i in g})
        p_all = np.concatenate([P[i][mask[i]] for i in range(len(split.diseases))])
        y_all = np.concatenate([Y[i][mask[i]] for i in range(len(split.diseases))])
        W = np.array(weights)
        self.meta[split.name] = {
            "components": names, "covariates": cnames, "groups": len(groups),
            "leaky_covariates": [n for n in cnames if n == "log_literature"],
            "covariates_constant": [n for n, sd in zip(cnames, scale["std"], strict=True) if sd <= MIN_STD],
            "weights_mean": {n: float(v) for n, v in zip(names + cnames + ["intercept"], W.mean(0), strict=True)},
            "weights_min": {n: float(v) for n, v in zip(names + cnames + ["intercept"], W.min(0), strict=True)},
            "ece": M.ece(p_all, y_all), "reliability": M.reliability_curve(p_all, y_all),
            "base_rate": float(y_all.mean()),
            "conformal": {str(a): {"target_coverage": 1 - a, "coverage": c["covered"] / max(c["positives"], 1),
                                   "median_set_size": float(np.median(c["set_sizes"])),
                                   "median_set_share": float(np.median(c["set_sizes"]) / len(split.candidates))}
                          for a, c in conf.items()}}
        self.probabilities = getattr(self, "probabilities", {})
        self.probabilities[split.name] = P
        self._save(split, names, cnames, scale, X, Y, mask, Z, rng)
        return Z


def _artifact(split_name: str):
    return CACHE / f"ensemble_{split_name}.json"


def _final(self, split, names, cnames, scale, X, Y, mask, Z, rng) -> None:
    """Production artifacts: weights refit on all evaluated diseases, the covariates' raw scale, an isotonic map
    fitted on the CROSS-FITTED scores (honest calibration), and pooled conformal thresholds."""
    Xs, ys = [], []
    for i in range(len(split.diseases)):
        pos = np.flatnonzero(Y[i] & mask[i])
        neg = np.flatnonzero(~Y[i] & mask[i])
        idx = np.r_[pos, rng.choice(neg, min(NEG_PER_DISEASE, len(neg)), replace=False)]
        Xs.append(X[i, idx])
        ys.append(Y[i, idx])
    w = _fit(np.vstack(Xs), np.concatenate(ys).astype(float), len(names))
    z = np.concatenate([Z[i][mask[i]] for i in range(len(split.diseases))])
    y = np.concatenate([Y[i][mask[i]] for i in range(len(split.diseases))]).astype(float)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(z, y)
    pp = np.sort(iso.predict(z[y == 1]))
    thr = {str(a): float(pp[max(int(np.floor(a * (len(pp) + 1))) - 1, 0)]) for a in ALPHAS}
    _artifact(split.name).write_text(json.dumps({
        "components": names, "covariates": cnames, "covariate_scale": scale, "weights": w.tolist(),
        "iso_x": iso.X_thresholds_.tolist(), "iso_y": iso.y_thresholds_.tolist(), "conformal_threshold": thr}))


Ensemble._save = _final


def apply_artifact(split_name: str, R: list[np.ndarray], C: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict]:
    """Score with saved artifacts: R = component rank-percentile matrices (artifact order), C = RAW covariates
    (D x N x k, from raw_covariates), standardised here with the scale saved at fit time. Returns (logit, calibrated
    probability, conformal thresholds)."""
    a = json.loads(_artifact(split_name).read_text())
    X = np.concatenate([np.stack(R, -1), standardise(C, a["covariate_scale"]), np.ones(R[0].shape + (1,))], -1)
    z = X @ np.array(a["weights"])
    p = np.interp(z, a["iso_x"], a["iso_y"])
    return z, p, a["conformal_threshold"]


PHASE5_SIGNALS = [SignedConsistency(), SignatureReversalAny(), Re2gSupport()]
ENSEMBLES = [Ensemble("borda"), Ensemble("stacker")]
