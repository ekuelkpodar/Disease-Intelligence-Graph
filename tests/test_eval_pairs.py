"""Known-answer tests for the pair-level evaluation and the edge prior. Synthetic only."""
import numpy as np
from scipy.stats import spearmanr

from dig.eval import pairs as pv
from dig.eval.splits import Split


def test_xswap_keeps_every_degree_and_never_duplicates():
    rng = np.random.default_rng(0)
    A = (rng.random((12, 15)) < 0.25).astype(int)
    edges = [(int(a), int(b)) for a, b in zip(*np.nonzero(A))]
    new = pv.xswap(edges, np.random.default_rng(1))
    B = np.zeros_like(A)
    for a, b in new:
        B[a, b] += 1
    assert B.max() == 1 and len(set(new)) == len(edges)
    assert (B.sum(0) == A.sum(0)).all() and (B.sum(1) == A.sum(1)).all()
    assert (B != A).any()                                          # and it did rewire something


def test_permutation_prior_known_answers():
    # 2 x 2 with one link per node: two perfect matchings, equally likely -> 0.5 everywhere.
    P = pv.edge_prior_xswap(np.eye(2), n_perm=4000, seed=0)
    assert np.allclose(P, 0.5, atol=0.03)
    # a row linked to every column, and column 0 with two links: only one graph has these degrees, so the prior is A.
    A = np.array([[1, 1, 1], [1, 0, 0]])
    assert np.array_equal(pv.edge_prior_xswap(A, n_perm=50, seed=0), A)
    # two rows with one link each over three columns of which column 0 has none: by symmetry each of the two
    # reachable wirings ((0,1),(1,2) and (0,2),(1,1)) is equally likely -> 0.5 on columns 1 and 2, 0 on column 0.
    B = np.array([[0, 1, 0], [0, 0, 1]])
    P = pv.edge_prior_xswap(B, n_perm=4000, seed=0)
    assert (P[:, 0] == 0).all() and np.allclose(P[:, 1:], 0.5, atol=0.03)
    assert np.allclose(P.sum(1), B.sum(1)) and np.allclose(P.sum(0), B.sum(0))    # expected degrees are the degrees


def test_closed_form_limits_and_agreement_with_permutations():
    assert pv.edge_prior_approx([1], [1], 1)[0, 0] == 1.0          # the only link there is
    assert pv.edge_prior_approx([0, 2], [3], 10)[0, 0] == 0.0      # a node with no link has prior 0
    big = pv.edge_prior_approx([3], [4], 1e6)[0, 0]
    assert np.isclose(big, 12 / 1e6, rtol=1e-3)                    # sparse limit: u * v / m
    rng = np.random.default_rng(2)
    row_p, col_p = rng.uniform(0.05, 0.6, 14), rng.uniform(0.05, 0.6, 18)        # uneven degrees
    A = (rng.random((14, 18)) < np.outer(row_p, col_p) * 2.5).astype(int)
    exact = pv.edge_prior_xswap(A, n_perm=1500, seed=0)
    approx = pv.edge_prior_approx(A.sum(1), A.sum(0), A.sum())
    live = np.outer(A.sum(1), A.sum(0)) > 0
    assert spearmanr(exact[live], approx[live])[0] > 0.9           # the ordering is what the evaluation uses
    assert (exact[~live] == 0).all() and (approx[~live] == 0).all()


def toy_split():
    """Three diseases, eight candidates, one fold. d0 has two training labels, d1 one, d2 none."""
    train = {"d0": {0, 1}, "d1": {0}, "d2": set(), "other": {0, 1, 2}}
    return Split(name="toy", task="gene", candidates=[f"c{i}" for i in range(8)], diseases=["d0", "d1", "d2"],
                 seeds={}, test={"d0": {2, 3}, "d1": {1, 4}, "d2": {5}}, exclude={"d0": {0, 1}, "d1": {0}, "d2": set()},
                 folds={"d0": "f", "d1": "f", "d2": "f"}, fold_train={"f": train})


def test_split_prior_uses_training_degrees_only():
    sp_ = toy_split()
    P = pv.split_prior(sp_)
    assert P.shape == (3, 8)
    assert (P[2] == 0).all()                                       # a disease with no training label: prior 0
    assert (P[:, 3:] == 0).all()                                   # candidates nobody has in training: prior 0
    assert P[0, 0] > P[1, 0] > 0 and P[0, 0] > P[0, 2] > 0         # more labels on either side, higher prior
    m = 6.0                                                        # 2 + 1 + 0 + 3 training links in the fold
    assert np.isclose(P[1, 2], pv.edge_prior_approx([1], [1], m)[0, 0])


def test_centred_percentile_gives_a_tied_list_one_half_whatever_its_length():
    assert np.allclose(pv.centred_percentile(np.zeros(3)), 0.5) and np.allclose(pv.centred_percentile(np.zeros(8)), 0.5)
    assert np.allclose(pv.centred_percentile(np.array([10.0, 30.0, 20.0, 40.0])), [0.125, 0.625, 0.375, 0.875])


def test_stratified_auroc_ignores_what_the_prior_explains():
    rng = np.random.default_rng(0)
    n = 4000
    prior = rng.random(n)
    y = rng.random(n) < prior                                      # labels depend on the prior only
    echo = pv.stratified_auroc(prior, y, prior, n_bins=20)
    assert echo["bins_used"] >= 10 and abs(echo["auroc"] - 0.5) < 0.06           # re-stating the prior adds little
    oracle = pv.stratified_auroc(y.astype(float), y, prior, n_bins=20)
    assert oracle["auroc"] == 1.0                                  # a perfect scorer is perfect inside every bin
    none = pv.stratified_auroc(prior, y, prior, n_bins=20, min_pos=10 ** 6)
    assert none["auroc"] is None and none["bins_used"] == 0        # no usable bin: no number, not 0.5


def test_pair_level_block_on_the_toy_split():
    sp_ = toy_split()
    perfect = np.zeros((3, 8))
    for i, d in enumerate(sp_.diseases):
        perfect[i, list(sp_.test[d])] = 1
    covered = perfect.copy()
    covered[2] = np.nan                                            # a scorer that does not cover d2
    out = pv.pair_level(sp_, {"perfect": perfect, "partly": covered, "flat": np.zeros((3, 8))})
    assert out["pairs"] == 24 - 3 and out["positives"] == 5        # 3 excluded training pairs; 5 held-out links
    assert 0 <= out["prior_auroc"] <= 1 and out["share_of_positives_with_zero_prior"] == 3 / 5
    assert out["scorers"]["perfect"]["pooled_auroc"] == 1.0 and out["scorers"]["perfect"]["coverage"] == 1.0
    assert out["scorers"]["flat"]["pooled_auroc"] == 0.5           # all tied within every disease
    assert out["scorers"]["partly"]["pairs"] == 13 and out["scorers"]["partly"]["positives"] == 4
    assert out["scorers"]["perfect"]["auroc_at_equal_prior"] is None             # too few pairs for any bin: no number
    empty = Split(name="e", task="gene", candidates=["c0", "c1"], diseases=["d0"], seeds={}, test={"d0": set()},
                  exclude={"d0": set()}, folds={"d0": "f"}, fold_train={"f": {"d0": set()}})
    assert pv.pair_level(empty, {})["status"].startswith("not available")


def test_report_section_prints_the_block_and_says_when_a_number_is_missing():
    from dig.eval import report
    sp_ = toy_split()
    perfect = np.zeros((3, 8))
    for i, d in enumerate(sp_.diseases):
        perfect[i, list(sp_.test[d])] = 1
    text = report.pair_level({"task": "gene", "pair_level": pv.pair_level(sp_, {"perfect": perfect})})
    assert "21 ranked disease-gene pairs" in text and "60% of the held-out links have a prior of 0" in text
    assert "| perfect | 100% | 1.000 |" in text and "not available" in text          # no usable prior bin on a toy
    assert "only its ordering is used" in text
    assert "not available" in report.pair_level({"task": "drug", "pair_level": {"status": "not available: one class"}})


def test_stratified_auroc_weights_bins_by_their_positives():
    """Two prior bins of 20 pairs. Low bin: 5 positives ranked perfectly (AUROC 1). High bin: 10 positives ranked
    exactly backwards (AUROC 0). Weighted by positives the answer is 5/15; an unweighted mean would be 1/2."""
    prior = np.r_[np.zeros(20), np.ones(20)]
    y = np.r_[np.ones(5), np.zeros(15), np.ones(10), np.zeros(10)].astype(bool)
    s = np.r_[np.ones(5), np.zeros(15), np.zeros(10), np.ones(10)]
    out = pv.stratified_auroc(s, y, prior, n_bins=2, min_pos=5)
    assert out["bins_used"] == 2 and out["positives_in_used_bins"] == 15
    assert abs(out["auroc"] - 5 / 15) < 1e-12

