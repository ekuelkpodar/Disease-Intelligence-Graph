"""Network-science primitives on hand-built graphs with known answers."""
import networkx as nx
import numpy as np
import pytest

from dig.netsci.separation import separation_matrix


def _dist_rows(G: nx.Graph, n: int) -> dict[int, np.ndarray]:
    rows = {}
    for s in range(n):
        d = nx.single_source_shortest_path_length(G, s)
        rows[s] = np.array([d.get(v, 127) for v in range(n)], dtype=np.int8)
    return rows


def _DS(rows, sets, n):
    return np.stack([np.min(np.stack([rows[g] for g in s]), axis=0) for s in sets])


def test_sab_on_path_graph_known_answer():
    """Path 0-1-2-3-4-5-6-7. A={0,1}, B={6,7}, C={1,2}.
    d_AA = d_BB = 1. d_AB: each a's nearest b: 0->6 (6), 1->6 (5); each b: 6->1 (5), 7->1 (6) -> 22/4 = 5.5.
    s_AB = 5.5 - 1 = 4.5 (far apart). A,C overlap on gene 1: d(0,C)=1, d(1,C)=0, d(1,A)=0, d(2,A)=1 -> 2/4 = 0.5;
    d_CC = 1 -> s_AC = 0.5 - 1 = -0.5 (overlapping modules)."""
    G = nx.path_graph(8)
    rows = _dist_rows(G, 8)
    sets = [np.array([0, 1]), np.array([6, 7]), np.array([1, 2])]
    dAA, S = separation_matrix(sets, rows, _DS(rows, sets, 8))
    assert np.allclose(dAA, [1, 1, 1])
    assert S[0, 1] == pytest.approx(4.5) and S[1, 0] == pytest.approx(4.5)
    assert S[0, 2] == pytest.approx(-0.5)


def test_sab_identical_sets_is_negative_of_daa():
    G = nx.cycle_graph(10)
    rows = _dist_rows(G, 10)
    s = np.array([0, 3, 6])
    dAA, S = separation_matrix([s, s], rows, _DS(rows, [s, s], 10))
    assert dAA[0] == pytest.approx(3.0)
    assert S[0, 1] == pytest.approx(-3.0)  # d_AB = 0, so s_AB = -d_AA


def test_lcc_zscore_fixed_seed_is_reproducible_and_detects_a_module(monkeypatch):
    """Toy interactome: a 10-clique (the 'module') embedded in a sparse random graph."""
    import scipy.sparse as sp

    from dig.netsci import common as c
    from dig.netsci import modules

    rng = np.random.default_rng(0)
    G = nx.gnm_random_graph(400, 800, seed=1)
    clique = list(range(10))
    G.add_edges_from((a, b) for i, a in enumerate(clique) for b in clique[i + 1:])
    A = nx.to_scipy_sparse_array(G, nodelist=range(400), format="csr").astype(np.float32)
    fake = c.Interactome(g=None, names=[str(i) for i in range(400)], index={}, A=sp.csr_matrix(A),
                         degree=np.asarray(A.sum(1)).ravel().astype(int))
    monkeypatch.setattr(c, "interactome", lambda: fake)
    monkeypatch.setattr(c, "MIN_BIN", 20)
    c.degree_bins.cache_clear()
    try:
        r1 = modules.lcc_zscore(np.array(clique), 200, np.random.default_rng(42))
        r2 = modules.lcc_zscore(np.array(clique), 200, np.random.default_rng(42))
        assert r1 == r2                       # fixed seed -> identical result
        obs, mu, z, p = r1
        assert obs == 10 and mu < 10 and z > 3 and p < 0.01
        scattered = rng.choice(np.arange(50, 400), 10, replace=False)
        assert modules.lcc_zscore(scattered, 200, np.random.default_rng(42))[2] < 3
    finally:
        c.degree_bins.cache_clear()


def test_diamond_recovers_planted_module(monkeypatch):
    """A 12-node dense module in a sparse random graph: seeded with 8 members, DIAMOnD's first
    4 additions should be the 4 hidden members."""
    import scipy.sparse as sp

    from dig.netsci import common as c
    from dig.netsci.diamond import diamond

    G = nx.gnm_random_graph(300, 600, seed=3)
    module = list(range(12))
    G.add_edges_from((a, b) for i, a in enumerate(module) for b in module[i + 1:])
    A = sp.csr_matrix(nx.to_scipy_sparse_array(G, nodelist=range(300), format="csr").astype(np.float32))
    fake = c.Interactome(g=None, names=[str(i) for i in range(300)], index={}, A=A,
                         degree=np.asarray(A.sum(1)).ravel().astype(int))
    monkeypatch.setattr(c, "interactome", lambda: fake)
    added, pvals = diamond(np.array(module[:8]), 4)
    assert set(added) == set(module[8:])
    assert all(p < 1e-3 for p in pvals)
