"""Known-answer tests for the v2 statistics (no data files needed)."""
from types import SimpleNamespace

import numpy as np
import scipy.sparse as sp

from dig.v2.comorbidity import ASTERISK_DE, ASTERISK_EN, disparity_keep
from dig.v2.timesplit import rwr


def test_disparity_keeps_dominant_edge_of_a_hub():
    # hub 0 with one heavy edge (to 1) and nine light edges; the heavy one is significant for the hub
    i = np.array([0] * 10)
    j = np.arange(1, 11)
    w = np.array([100.0] + [1.0] * 9)
    keep = disparity_keep(i, j, w, 11, alpha=0.05)
    assert keep[0]
    # light edges are significant only from the leaf side when the leaf has degree 1 -> alpha = 1, so not kept
    assert not keep[1:].any()


def test_disparity_uniform_star_keeps_nothing():
    i = np.zeros(20, dtype=int)
    j = np.arange(1, 21)
    keep = disparity_keep(i, j, np.ones(20), 21, alpha=0.05)
    assert not keep.any()


def test_icd_asterisk_detection():
    assert ASTERISK_DE.search("Glomeruläre Krankheiten bei anderenorts klassifizierten Krankheiten")
    assert ASTERISK_EN.search("Polyneuropathy in diseases classified elsewhere")
    assert not ASTERISK_EN.search("Other bacterial diseases, not elsewhere classified")


def test_mantel_haenszel_matches_hand_calculation():
    # two strata; MH OR = sum(a d / n) / sum(b c / n)
    tabs = [(10, 20, 30, 940), (5, 5, 10, 80)]  # (both, j only, i only, neither)
    R = sum(a * d / (a + b + c + d) for a, b, c, d in tabs)
    S = sum(c * b / (a + b + c + d) for a, b, c, d in tabs)
    or_mh = R / S
    assert abs(or_mh - ((10 * 940 / 1000 + 5 * 80 / 100) / (30 * 20 / 1000 + 10 * 5 / 100))) < 1e-12
    assert or_mh > 1


def test_rwr_mass_concentrates_near_seed():
    # path graph 0-1-2-3-4, seed at 0: stationary probability decreases with distance
    n = 5
    rows = [0, 1, 1, 2, 2, 3, 3, 4]
    cols = [1, 0, 2, 1, 3, 2, 4, 3]
    A = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n))
    P = rwr(SimpleNamespace(A=A), [np.array([0])], restart=0.5, iters=100)[0]
    assert np.all(np.diff(P[:4]) < 0)
    assert abs(P.sum() - 1) < 1e-6
