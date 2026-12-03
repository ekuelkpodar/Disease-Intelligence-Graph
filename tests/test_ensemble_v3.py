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
