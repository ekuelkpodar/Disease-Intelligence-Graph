"""Known answers for the Phase 4d MOFA input assembly and category statistic."""
import numpy as np
import polars as pl

import dig.v3.multiomics as MO


def test_eta2_extremes():
    g = np.array(["a"] * 5 + ["b"] * 5)
    assert np.isclose(MO.eta2(np.array([0.0] * 5 + [1.0] * 5), g), 1.0)
    assert np.isclose(MO.eta2(np.array([0, 1, 0, 1, 0, 1, 0, 1, 0, 1.0]), g), 0.04, atol=0.01)


def test_assemble_counts_independent_layers_only(monkeypatch):
    monkeypatch.setattr(MO, "MIN_VIEW_SAMPLES", 1)
    ds = [f"MONDO:{i}" for i in range(4)]

    def b(diseases, feats):
        return pl.DataFrame([(d, f) for d in diseases for f in feats], schema=["disease", "feature"], orient="row")
    binary = {"genes": b(ds, ["g1"]).vstack(b(ds[:1], ["g2"])).vstack(b(ds[1:2], ["g3"])), "phenotypes": b(ds[:3], ["p1"]).vstack(b(ds[:1], ["p2"])),
              "cpgs": b([], []), "proteins": b(ds[:2], ["q1"]).vstack(b(ds[:1], ["q2"])), "metabolites": b([], [])}
    cont = {"tissues": pl.DataFrame({"disease": ds, "t1": [1.0, 2, 3, 4], "t2": [0.0, 0, 0, 0], "t3": [5.0, 1, 0, 0]})}
    diseases, views, info = MO.assemble(binary, cont)
    assert diseases == ["MONDO:0", "MONDO:1"]                      # only these have genes + phenotypes + proteins
    X, feats = views["genes"]
    assert feats == ["g2", "g3"]                                    # g1 is constant (1 everywhere) -> dropped
    assert X.shape == (2, 2) and X[0].tolist() == [1.0, 0.0]
    assert views["tissues"][1] == ["t1", "t3"]                      # constant continuous feature dropped
    assert "cpgs" in info["views_dropped"]
