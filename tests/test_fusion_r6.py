"""Known-answer tests for the R6 fusion module, on small synthetic layers. No downloaded data."""
import numpy as np
import scipy.sparse as sp

from dig.v3 import fusion_r6 as fr


def complete(n, w=1.0):
    return w * (np.ones((n, n)) - np.eye(n))


def blocks(n_per, noise, seed):
    """Two groups of n_per nodes: strong links inside a group, weak random links between groups."""
    rng = np.random.default_rng(seed)
    n = 2 * n_per
    g = np.repeat([0, 1], n_per)
    W = np.where(g[:, None] == g[None, :], 1.0, 0.0) * rng.uniform(0.5, 1.0, (n, n))
    W += (rng.random((n, n)) < noise) * rng.uniform(0.5, 1.0, (n, n))
    W = np.maximum(W, W.T)
    np.fill_diagonal(W, 0)
    return W, g


def test_full_kernel_rows_and_isolated_node():
    W = np.array([[0, 2, 2, 0], [2, 0, 0, 0], [2, 0, 0, 0], [0, 0, 0, 0.0]])
    P = fr.full_kernel(W)
    assert np.allclose(P[0], [0.5, 0.25, 0.25, 0])
    assert np.allclose(P[1], [0.5, 0.5, 0, 0])
    assert np.allclose(P[3], [0, 0, 0, 1])                    # no link: the row says nothing about neighbours
    assert np.allclose(P.sum(1), 1)


def test_local_kernel_keeps_the_k_strongest_and_breaks_ties_by_column():
    W = np.array([[0, 3, 1, 1, 0], [3, 0, 0, 0, 0], [1, 0, 0, 0, 0], [1, 0, 0, 0, 0], [0, 0, 0, 0, 0.0]])
    S = fr.local_kernel(W, k=2).toarray()
    assert np.allclose(S[0], [0, 0.75, 0.25, 0, 0])           # 3 and the first of the two tied 1s
    assert np.allclose(S[4], [0, 0, 0, 0, 1])
    assert np.allclose(S.sum(1), 1)


def test_complete_graphs_are_a_fixed_point():
    # K_n in every layer: by symmetry the diffusion returns a uniform matrix, and normalising gives P again.
    n = 7
    P = fr.full_kernel(complete(n))
    F = fr.snf([complete(n), complete(n, 3.0), complete(n)], k=n - 1, t=5)
    assert np.allclose(F, P, atol=1e-6)
    assert np.allclose(P[0, 1], 1 / (2 * (n - 1)))


def test_one_layer_is_its_own_kernel_and_result_is_symmetric():
    W, _ = blocks(6, 0.2, 1)
    assert np.allclose(fr.snf([W]), fr.full_kernel(W))
    F = fr.snf([W, blocks(6, 0.2, 2)[0]], k=4, t=4)
    assert np.allclose(F, F.T, atol=1e-6)


def test_fusion_separates_two_groups_that_each_noisy_layer_blurs():
    A, g = blocks(15, 0.35, 1)
    B, _ = blocks(15, 0.35, 2)
    F = fr.snf([A, B], k=8, t=10)
    same = g[:, None] == g[None, :]
    off = ~np.eye(len(g), dtype=bool)
    assert F[same & off].min() > F[~same].max()                # every within-group pair above every between-group pair
    assert not (A[same & off].min() > A[~same].max())          # which neither layer does alone


def test_auroc_known_values():
    assert fr.auroc(np.array([3.0, 4.0]), np.array([1.0, 2.0])) == 1.0
    assert fr.auroc(np.array([1.0, 2.0]), np.array([3.0, 4.0])) == 0.0
    assert fr.auroc(np.array([1.0, 1.0]), np.array([1.0, 1.0])) == 0.5          # all tied
    assert fr.auroc(np.array([2.0, 0.0]), np.array([1.0])) == 0.5


def test_sample_pairs_draws_links_and_non_links_among_linked_nodes_only():
    A = sp.csr_matrix(np.array([[0, 1, 0, 0, 0], [1, 0, 1, 0, 0], [0, 1, 0, 1, 0], [0, 0, 1, 0, 0], [0, 0, 0, 0, 0.0]]))
    pos, neg, nodes = fr.sample_pairs(A, n_pairs=10, seed=0)
    assert nodes.tolist() == [0, 1, 2, 3]                       # node 4 has no link and is never a candidate
    assert sorted(map(tuple, pos.tolist())) == [(0, 1), (1, 2), (2, 3)]
    assert sorted(map(tuple, neg.tolist())) == [(0, 2), (0, 3), (1, 3)]         # the only three non-links


def test_leave_one_out_on_copies_and_noise():
    # a and b are the same two-group structure with different noise; c is unrelated noise.
    A, _ = blocks(12, 0.1, 1)
    B, _ = blocks(12, 0.1, 2)
    rng = np.random.default_rng(3)
    C = (rng.random((24, 24)) < 0.2).astype(float)
    C = np.maximum(C, C.T)
    np.fill_diagonal(C, 0)
    layers = {"a": sp.csr_matrix(A), "b": sp.csr_matrix(B), "c": sp.csr_matrix(C)}
    s = fr.summarise(layers, {"min_layers": 1}, {"diseases": 24, "redundant_groups": [["a", "b"]],
                     "js_distance": {"a|b": 0.2, "a|c": 0.9, "b|c": 0.9}}, k=6, t=5, n_pairs=500, n_boot=20)
    loo = s["leave_one_out"]
    assert loo["a"]["auroc"]["fused"] > 0.8 and loo["a"]["best_single"] == "b"  # b carries a's structure
    assert abs(loo["c"]["auroc"]["fused"] - 0.5) < 0.2                          # nothing predicts the noise layer
    p6 = s["phase6"]
    assert p6["n_pairs"] == 3 and p6["spearman"] < 0                            # closer layers predict each other better
    assert p6["inside_group_mean"] > p6["outside_group_mean"]
    assert s["parameters"]["settings_tried"] == 1
    assert set(s["fused_follows"]) == {"a", "b", "c"}
    assert s["verdict"]["needed"] == 3                                          # never more layers than exist


def test_against_phase6_with_too_few_pairs_gives_no_correlation():
    out = fr.against_phase6({"a->b": 0.7, "b->a": 0.9}, {"a|b": 0.3}, [["a", "b"]])
    assert out["n_pairs"] == 1 and out["spearman"] is None
    assert out["inside_group_mean"] == 0.8 and out["outside_group_mean"] is None


def test_diffusion_leaves_complete_blocks_unchanged_and_spreads_along_a_path():
    """Two disjoint triangles: every row's neighbours are its own clique with equal weights, a fixed point of the
    diffusion. A path a-b-c: a and c share no link, and one diffusion step gives the pair a positive score."""
    tri = np.zeros((6, 6))
    for g in ((0, 1, 2), (3, 4, 5)):
        for i in g:
            for j in g:
                if i != j:
                    tri[i, j] = 1.0
    assert np.allclose(fr.diffuse(tri, k=2, t=5), fr.full_kernel(tri), atol=1e-6)
    path = np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]], dtype=float)
    assert fr.full_kernel(path)[0, 2] == 0 and fr.diffuse(path, k=2, t=1)[0, 2] > 0


def test_diffusion_check_reports_no_win_when_the_layers_are_copies():
    """Three identical block layers: fusing two copies cannot rank the third's links better than diffusing their
    average, so fusion is not "more than diffusion" there."""
    n = 40
    A = np.zeros((n, n))
    for b in range(4):
        idx = np.arange(b * 10, b * 10 + 10)
        A[np.ix_(idx, idx)] = 1.0
    np.fill_diagonal(A, 0)
    layers = {x: sp.csr_matrix(A) for x in ("a", "b", "c")}
    out = fr.diffusion_check(layers, k=5, t=3, n_pairs=200, n_boot=50, seed=0)
    assert out["analyses_run"] == 2 and set(out["layers"]) == {"a", "b", "c"}
    for r in out["layers"].values():
        assert r["auroc"]["fused"] == 1.0 and r["auroc"]["diffused_average"] == 1.0
        assert r["fused_beats_diffused_average"] is False
    assert out["verdict"]["fusion_is_more_than_diffusion"] is False
