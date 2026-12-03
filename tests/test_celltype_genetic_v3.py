"""Known-answer tests for v3 Phase 3b (dig/v3/celltype_genetic.py). No project data needed."""
import numpy as np
import scipy.sparse as sp

from dig.v3.celltype_genetic import bh, celltype_stats, control_sets, gene_bins, score_cells


def _toy(seed=0):
    rng = np.random.default_rng(seed)
    n_cells, n_genes = 120, 60
    X = rng.poisson(1.0, (n_cells, n_genes)).astype(float)
    X[:60, :10] += 4                      # genes 0-9 are markers of type A (first 60 cells)
    X[60:, 10:20] += 4                    # genes 10-19 mark type B
    labels = np.array(["A"] * 60 + ["B"] * 60)
    return sp.csr_matrix(np.log1p(X)), labels


def test_score_cells_matches_dense_standardised_mean():
    X, _ = _toy()
    D = X.toarray()
    mu, sd = D.mean(0), D.std(0)
    idx, w = np.array([0, 3, 7]), np.array([1.0, 0.5, 2.0])
    ctrl = np.array([[30, 31, 32], [40, 41, 42]])
    S = score_cells(X, mu, sd, idx, w, ctrl)
    Z = (D - mu) / sd
    assert np.allclose(S[:, 0], (Z[:, idx] * w).sum(1) / w.sum())
    assert np.allclose(S[:, 2], (Z[:, [40, 41, 42]] * w).sum(1) / w.sum())


def test_marker_set_points_to_its_cell_type():
    X, labels = _toy()
    D = X.toarray()
    mu, var = D.mean(0), D.var(0)
    rng = np.random.default_rng(1)
    idx = np.arange(10)
    ctrl = control_sets(idx, gene_bins(mu, var, n_bins=4), 100, rng)
    S = score_cells(X, mu, np.sqrt(var), idx, np.ones(10), ctrl)
    types, z, p = celltype_stats(S, labels)
    a, b = types.index("A"), types.index("B")
    assert z[a] > 3 and p[a] == 1 / 101          # no control set beats the marker set in type A
    assert z[b] < 0 and p[b] > 0.5


def test_control_sets_stay_in_bin_and_avoid_disease_genes():
    bins = np.array([0, 0, 0, 1, 1, 1, 1])
    c = control_sets(np.array([0, 3]), bins, 50, np.random.default_rng(0))
    assert set(c[:, 0]) <= {1, 2} and set(c[:, 1]) <= {4, 5, 6}


def test_bh():
    q = bh(np.array([0.01, 0.04, 0.03, 0.5]))
    assert np.allclose(q, [0.04, 0.04 * 4 / 3, 0.04 * 4 / 3, 0.5])


def test_pseudobulk_equals_cell_type_mean_of_raw_scores():
    from dig.v3.celltype_genetic import _zp, pseudobulk_stats, type_means
    X, labels = _toy()
    D = X.toarray()
    mu, sd = D.mean(0), D.std(0)
    idx, w = np.arange(10), np.linspace(0.5, 1, 10)
    ctrl = control_sets(idx, gene_bins(mu, sd ** 2, n_bins=4), 30, np.random.default_rng(2))
    S = score_cells(X, mu, sd, idx, w, ctrl)
    T = np.stack([S[labels == t].mean(0) for t in ("A", "B")])
    types, Mz = type_means(X, mu, sd, labels)
    assert types == ["A", "B"]
    z, p = pseudobulk_stats(Mz, idx, w, ctrl)
    z2, p2 = _zp(T)
    assert np.allclose(z, z2) and np.allclose(p, p2)


def test_pooled_p_resolution_and_extremes():
    from dig.v3.celltype_genetic import pooled_p
    rng = np.random.default_rng(0)
    T = rng.normal(size=(50, 101))
    T[0, 0] = 100.0                         # far above every control in every type
    p = pooled_p(T)
    assert p[0] == 1 / (50 * 100 + 1)
    assert 0.0 < p.min() and p.max() <= 1.0
