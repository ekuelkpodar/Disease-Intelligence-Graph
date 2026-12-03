"""Known-answer tests for the Phase 5d ensemble (dig/v3/ensemble.py)."""
from types import SimpleNamespace

import numpy as np

from dig.v3 import ensemble as E


def test_rank_rows_percentiles():
    R = E.rank_rows(np.array([[3.0, 1.0, 2.0], [0.0, 0.0, 1.0]]))
    assert np.allclose(R[0], [1, 1 / 3, 2 / 3])
    assert np.allclose(R[1], [0.5, 0.5, 1.0])  # ties share the average rank


def test_monotone_fit_zeroes_a_harmful_component():
    rng = np.random.default_rng(0)
    n = 4000
    good = rng.random(n)
    bad = rng.random(n)
    y = (good + 0.1 * rng.standard_normal(n) > 0.7).astype(float)
    bad = 1 - good + 0.05 * rng.standard_normal(n)        # anti-correlated with the label
    X = np.c_[good, bad, np.ones(n)]
    w = E._fit(X, y, n_comp=2)
    assert w[0] > 1 and w[1] == 0.0


def test_groups_keep_folds_together():
    split = SimpleNamespace(diseases=[f"d{i}" for i in range(12)],
                            folds={f"d{i}": ("A" if i < 5 else "B" if i < 9 else "C") for i in range(12)})
    gs = E.disease_groups(split, k=3)
    owner = {i: k for k, g in enumerate(gs) for i in g}
    for f in "ABC":
        assert len({owner[i] for i in range(12) if split.folds[f"d{i}"] == f}) == 1
    assert sorted(i for g in gs for i in g) == list(range(12))


def test_standardise_uses_the_saved_scale_and_zeroes_constant_covariates():
    C = np.array([[[1.0, 0.0], [3.0, 1.0]]])                       # 1 disease x 2 candidates x 2 covariates
    out = E.standardise(C, {"mean": [2.0, 0.0], "std": [1.0, 0.0]})
    assert np.allclose(out[..., 0], [[-1.0, 1.0]])
    assert np.allclose(out[..., 1], 0.0)                           # constant at fit time: cannot move a score later


def _toy_split(n_dis=60, n_cand=150, seed=0):
    from dig.eval.splits import Split
    rng = np.random.default_rng(seed)
    latent = rng.random((n_dis, n_cand))
    ds = [f"D{i}" for i in range(n_dis)]
    test = {d: set(np.argsort(-(latent[i] + 0.15 * rng.standard_normal(n_cand)))[:4].tolist()) for i, d in enumerate(ds)}
    sp = Split(name="toy_stack", task="drug", candidates=[f"X{j}" for j in range(n_cand)], diseases=ds,
               seeds={d: np.array([0]) for d in ds}, test=test, exclude={d: set() for d in ds},
               folds={d: "all" for d in ds}, fold_train={"all": {}})
    return sp, latent, rng


def test_stacker_end_to_end_on_synthetic_split(monkeypatch, tmp_path):
    """One informative component, one noise component: the stacker must weight the informative one, rank the
    held-out positives first, be roughly calibrated, cover about the target share, and round-trip through its artifact."""
    import json

    from dig.eval import registry as RG
    from dig.eval.baselines import EarlierTrial, Scorer
    sp, latent, rng = _toy_split()
    noise = rng.random(latent.shape)

    class Fake(Scorer):
        def __init__(self, name, S):
            self.name, self.S = name, S

        def score(self, split):
            return self.S
    fake = {"good": Fake("good", latent), "noise": Fake("noise", noise), "earlier_trial": EarlierTrial()}
    monkeypatch.setattr(RG, "REGISTRY", fake)
    monkeypatch.setattr(RG, "_SCORES", {})
    monkeypatch.setattr(E, "COMPONENTS", {"drug": ["good", "noise"]})
    monkeypatch.setattr(E, "CACHE", tmp_path)
    monkeypatch.setattr(E, "NEG_PER_DISEASE", 40)
    st = E.Ensemble("stacker")
    Z = st.score(sp)
    meta = st.meta[sp.name]
    assert meta["weights_mean"]["good"] > 5 * max(meta["weights_mean"]["noise"], 1e-3)
    assert meta["covariates_constant"] == ["log_popularity", "log_earlier_trial"]   # nothing known in training
    y = np.zeros(Z.shape, bool)
    for i, d in enumerate(sp.diseases):
        y[i, list(sp.test[d])] = True
    assert Z[y].mean() > np.quantile(Z, 0.85)
    assert meta["ece"] < 0.02
    for c in meta["conformal"].values():
        assert abs(c["coverage"] - c["target_coverage"]) < 0.12
    a = json.loads(E._artifact(sp.name).read_text())
    assert a["covariate_scale"]["std"] == [0.0, 0.0]
    R = [E.rank_rows(latent), E.rank_rows(noise)]
    # production-like raw covariates far off the fitting scale must not change anything: they were constant at fit time
    z1, p1, thr = E.apply_artifact(sp.name, R, np.zeros(latent.shape + (2,)))
    z2, _, _ = E.apply_artifact(sp.name, R, np.full(latent.shape + (2,), 7.0))
    assert np.allclose(z1, z2) and 0 <= p1.min() and p1.max() <= 1
    assert set(thr) == {"0.1", "0.2"} and thr["0.1"] <= thr["0.2"]
    borda = E.Ensemble("borda").score(sp)
    assert np.allclose(borda, (R[0] + R[1]) / 2)
