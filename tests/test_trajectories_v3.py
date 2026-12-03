"""Known answers for Phase 6: structural reducibility and the age-layered comorbidity network."""
import numpy as np
import pytest

from dig.v3 import trajectories as T


def complete(n):
    return np.ones((n, n)) - np.eye(n)


def test_entropy_of_complete_graph():
    # Laplacian of K_n has eigenvalues 0 and n (n-1 times); rho's are 1/(n-1) each -> h = log2(n-1)
    for n in (3, 5, 9):
        assert T.vn_entropy(complete(n)) == pytest.approx(np.log2(n - 1))


def test_single_edge_has_zero_entropy_and_density_sums_to_one():
    A = np.zeros((4, 4))
    A[0, 1] = A[1, 0] = 1
    assert T.vn_entropy(A) == pytest.approx(0.0, abs=1e-9)
    assert T.density_eigenvalues(complete(6)).sum() == pytest.approx(1.0)


def test_js_distance_extremes():
    A = np.zeros((4, 4))
    A[0, 1] = A[1, 0] = 1
    B = np.zeros((4, 4))
    B[2, 3] = B[3, 2] = 1
    assert T.js_distance(A, A) == pytest.approx(0.0, abs=1e-6)        # identical layers
    assert T.js_distance(A, B) == pytest.approx(1.0)                  # disjoint support: mixture has two 1/2 eigenvalues
    assert T.js_distance(A, B) == pytest.approx(T.js_distance(B, A))


def test_reducibility_merges_the_identical_layers_first():
    ring = np.zeros((8, 8))
    for k in range(8):
        ring[k, (k + 1) % 8] = ring[(k + 1) % 8, k] = 1
    star = np.zeros((8, 8))
    star[0, 1:] = star[1:, 0] = 1
    r = T.reducibility({"a": ring, "a_copy": ring.copy(), "b": star})
    assert r["steps"][1]["merged"] == [["a"], ["a_copy"]]
    assert r["steps"][1]["distance"] == pytest.approx(0.0, abs=1e-6)
    assert r["js_distance"]["a|b"] > 0.1
    assert r["steps"][-1]["n_layers"] == 1 and r["steps"][-1]["q"] == pytest.approx(0.0, abs=1e-9)
    # merging two copies loses nothing, so the best configuration keeps at most 2 layers and groups the copies
    assert r["best_n_layers"] <= 2 and ["a", "a_copy"] in r["redundant_groups"] or r["best_n_layers"] == 1


def test_age_layers_and_coupling():
    # pairs: (0,1) significant at ages 0 and 1; (0,2) at age 1 only; (3,4) at age 0 only
    i, j = np.array([0, 0, 3]), np.array([1, 2, 4])
    orr = np.array([[np.e, np.e ** 2], [np.nan, np.e ** 4], [np.e ** 3, np.nan]])
    sig = np.array([[True, True], [False, True], [True, False]])
    L = T.age_layers(i, j, orr, sig)
    assert L[0][0].tolist() == [0, 3] and np.allclose(L[0][2], [0.5, 1.5])      # ln OR 1 and 3, scaled to mean 1
    assert L[1][0].tolist() == [0, 0] and np.allclose(L[1][2], [2 / 3, 4 / 3])
    cp = {(c, a): w for c, a, w in T.coupling(L, 5, omega=2.0)}
    # code 0: partners {1} then {1,2} -> Jaccard 1/2; code 1: {0} then {0} -> 1; codes 3, 4 vanish at age 1
    assert cp == {(0, 0): 1.0, (1, 0): 2.0}
    keep = T.age_layers(i, j, orr, sig, keep=np.array([True, False, True]))
    assert keep[1][0].tolist() == [0]


def test_two_cliques_persist_across_ages_and_a_code_switches_community():
    # codes 0-3 and 4-7 are cliques in every one of 3 age layers; code 8 belongs to the first clique at age 0
    # and to the second at age 2 (absent at age 1), so it overlaps both communities. The coupling must be strong
    # enough to hold a clique together across ages (omega = 4 here); with weak coupling modularity splits the layers,
    # with very strong coupling every code becomes its own community, which is why run() reports OMEGA sensitivity
    pairs, sig = [], []
    for grp in (range(4), range(4, 8)):
        g = list(grp)
        for a in range(4):
            for b in range(a + 1, 4):
                pairs.append((g[a], g[b]))
                sig.append([True, True, True])
    for x in range(4):
        pairs.append((x, 8))
        sig.append([True, False, False])
    for x in range(4, 8):
        pairs.append((x, 8))
        sig.append([False, False, True])
    i, j = np.array(pairs).T
    sig = np.array(sig)
    res = T.multilayer(i, j, np.full(sig.shape, 3.0), sig, None, 9, omega=4.0, seeds=3)
    comm = [c for c in res["communities"] if c["n_codes"] >= 3]
    assert len(comm) == 2 and all(c["ages"] == [0, 1, 2] and c["longest_run"] == 3 for c in comm)
    assert sorted(tuple(c["codes"]) for c in comm) == [(0, 1, 2, 3, 8), (4, 5, 6, 7, 8)]
    assert res["stats"]["trajectories"] == 2 and res["stats"]["seed_ari_min"] == pytest.approx(1.0)
    assert res["stats"]["codes_in_more_than_one_community"] == pytest.approx(1 / 9)


def test_genetic_share_counts_only_pairs_with_genes():
    link = {("A", "B"): True, ("A", "C"): False, ("B", "C"): False}
    s = T.genetic_share([("A", "B"), ("A", "C"), ("B", "C"), ("C", "D")], link)
    assert s == {"edges": 4, "edges_with_genes": 3, "non_genetic_share": pytest.approx(2 / 3)}
    assert T.genetic_share([("X", "Y")], link)["non_genetic_share"] is None


def test_mh_test_single_stratum_matches_the_cross_product_ratio():
    # one 2x2 table: a=40, b=10, c=10, d=40 -> OR = 16; a clearly null table -> OR = 1, not significant
    def sums(a, b, c, d):
        n = a + b + c + d
        return a * d / n, b * c / n, a, (a + c) * (a + b) / n, (a + c) * (b + d) * (a + b) * (c + d) / (n ** 2 * (n - 1))
    R, S, A, E, V = (np.array(x, dtype=float) for x in zip(sums(40, 10, 10, 40), sums(25, 25, 25, 25), strict=True))
    orr, sig = T.mh_or_test(R, S, A, E, V, min_both=10, q_max=0.01)
    assert orr[0] == pytest.approx(16.0) and orr[1] == pytest.approx(1.0)
    assert sig.tolist() == [True, False]
