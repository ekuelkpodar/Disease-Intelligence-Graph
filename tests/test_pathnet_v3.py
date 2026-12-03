"""Known-answer tests for the NBFNet re-implementation (dig/v3/pathnet.py) on tiny synthetic graphs."""
import itertools

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from dig.v3 import pathnet as P

P.DEVICE = "cpu"  # deterministic and fast for tiny graphs


def toy(edges, rels, n, cand, target):
    src = torch.tensor([a for a, _, _ in edges] + [b for _, b, _ in edges])
    dst = torch.tensor([b for _, b, _ in edges] + [a for a, _, _ in edges])
    rel = torch.tensor([2 * r for _, _, r in edges] + [2 * r + 1 for _, _, r in edges])
    relations = [f"{x}{s}" for x in rels for s in ("", "^-1")]
    return P.KG([f"n{i}" for i in range(n)], {f"n{i}": i for i in range(n)}, src, dst, rel, relations,
                np.array(cand), 2 * target)


def test_unreachable_nodes_get_the_constant_score():
    # 0-1-2-3 chain and two isolated nodes 4, 5: neither is reachable from node 0, so they get identical scores
    kg = toy([(0, 1, 0), (1, 2, 0), (2, 3, 0)], ["r"], 6, [1, 2, 3, 4, 5], 0)
    torch.manual_seed(0)
    m = P.NBFNet(len(kg.relations), d=8, layers=3)
    s = m(kg, torch.tensor([0]), torch.tensor([0]))[0].detach().numpy()
    assert s[4] == pytest.approx(s[5])
    assert s[1] != pytest.approx(s[4])           # the boundary condition reaches node 1


def test_paths_exist_in_graph():
    kg = toy([(0, 1, 0), (1, 2, 1), (0, 3, 0), (3, 2, 1)], ["a", "b"], 4, [2], 1)
    torch.manual_seed(1)
    m = P.NBFNet(len(kg.relations), d=8, layers=3)
    E = {(int(a), int(b)) for a, b in zip(kg.src, kg.dst)}
    for p in P.top_paths(m, kg, 0, 2, k=2):
        ids = [int(x[1:]) for x in p["nodes"]]
        assert ids[0] == 0 and ids[-1] == 2
        assert all((a, b) in E for a, b in itertools.pairwise(ids))


def test_learns_a_two_hop_rule():
    # diseases 0..5, genes 6..17. Rule: disease d "targets" gene g iff d -> (rel 0) -> hub -> (rel 1) -> g.
    # Diseases 0-2 use hub 18, diseases 3-5 hub 19. Hub 18 links genes 6-11, hub 19 genes 12-17.
    edges = []
    for d in range(6):
        edges.append((d, 18 if d < 3 else 19, 0))
    for g in range(6, 12):
        edges.append((18, g, 1))
    for g in range(12, 18):
        edges.append((19, g, 1))
    train = [(d, g) for d in range(6) for g in (range(6, 11) if d < 3 else range(12, 17)) if not (d in (0, 3))]
    for d, g in train:
        edges.append((d, g, 2))
    kg = toy(edges, ["link", "member", "target"], 20, list(range(6, 18)), 2)
    old = P.BATCH, P.NEG
    P.BATCH, P.NEG = 4, 6
    try:
        m = P.train(kg, train, steps=300, seed=0)
    finally:
        P.BATCH, P.NEG = old
    s = P.predict(m, kg, [0, 3])
    # disease 0 had no training labels; it must still prefer its hub's genes (columns 0-5) over the other hub's
    assert s[0, :6].mean() > s[0, 6:].mean()
    assert s[1, 6:].mean() > s[1, :6].mean()


def test_lineage_edges_drop_the_whole_family():
    # diseases 0 (parent), 1 (child of 0), 2 (unrelated); drugs 3, 4. Indications: 0-3, 1-4, 2-3.
    kg = toy([(0, 3, 0), (1, 4, 0), (2, 3, 0), (1, 0, 1)], ["target", "isa"], 5, [3, 4], 0)
    drop = P.lineage_edges(kg, {0: {1}, 1: {0}})
    pairs = lambda idx: {(int(kg.src[i]), int(kg.dst[i])) for i in idx}
    # querying disease 1 hides its own and its parent's indications, in both directions; disease 2's edge stays
    assert pairs(drop[1]) == {(0, 3), (3, 0), (1, 4), (4, 1)}
    assert pairs(drop[0]) == pairs(drop[1])
    assert pairs(drop[2]) == {(2, 3), (3, 2)}
    assert all(int(kg.rel[i]) in (kg.target, kg.target + 1) for i in drop[1])      # never an is-a edge


def test_zero_shot_training_does_not_use_sibling_indications():
    # Two diseases share one drug-gene route (disease -> gene -> drug) and each has a second, route-free drug.
    # With head edges dropped during training the score of an unseen disease can only come from the gene route.
    edges = [(0, 4, 0), (1, 4, 0), (2, 5, 0), (3, 5, 0),          # disease -> gene
             (6, 4, 1), (7, 5, 1)]                                # drug -> gene (drug 6 hits gene 4, drug 7 gene 5)
    train = [(0, 6), (2, 7), (1, 6)]
    edges += [(d, x, 2) for d, x in train]
    kg = toy(edges, ["dg", "tg", "target"], 8, [6, 7], 2)
    old = P.BATCH, P.NEG
    P.BATCH, P.NEG = 3, 2
    try:
        m = P.train(kg, train, steps=250, seed=0, head_drop=P.lineage_edges(kg, {}))
    finally:
        P.BATCH, P.NEG = old
    s = P.predict(m, kg, [3])[0]                                  # disease 3: no indication edge, gene 5
    assert s[1] > s[0]


def test_cache_tag_follows_graph_labels_and_training_mode():
    # The fingerprint must not depend on edge order, and must change with an edge, a label or the training mode,
    # so a model trained the old way (or on another graph) is never loaded as if it were the current one.
    edges = [(0, 2, 0), (1, 2, 0), (3, 2, 1), (0, 3, 2)]
    kg = toy(edges, ["dg", "tg", "target"], 4, [3], 2)
    tr = {"n0": {0}}
    tag = P.cache_tag(kg, tr, 10)
    assert tag == P.cache_tag(toy(edges[::-1], ["dg", "tg", "target"], 4, [3], 2), tr, 10)
    assert tag != P.cache_tag(toy(edges[:-1], ["dg", "tg", "target"], 4, [3], 2), tr, 10)
    assert tag != P.cache_tag(kg, {"n0": {0}, "n1": {0}}, 10)
    assert tag != P.cache_tag(kg, tr, 11)
    assert tag != P.cache_tag(kg, tr, 10, zero_shot=True)
