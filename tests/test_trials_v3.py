"""Known-answer tests for clinical-trial labelling (dig/v3/trials.py)."""
from types import SimpleNamespace

import numpy as np
import polars as pl

from dig.v3 import trials as T


def test_classify_why_stopped():
    assert T.classify("Futility at interim analysis") == "efficacy"
    assert T.classify("Did not meet primary endpoint") == "efficacy"
    assert T.classify("Safety concerns (hepatotoxicity)") == "safety"
    assert T.classify("Sponsor business decision") == "business"
    assert T.classify("stopped prematurely due to a lack of efficiency") == "efficacy"
    assert T.classify("Corporate decision") == "business"
    assert T.classify("Slow enrollment") == "enrolment"
    assert T.classify("PI left the institution") == "other"
    assert T.classify("") is None and T.classify(None) is None


def test_study_filter_and_fields():
    js = {"protocolSection": {"identificationModule": {"nctId": "NCT1"},
                              "designModule": {"studyType": "INTERVENTIONAL", "phases": ["PHASE2", "PHASE3"]},
                              "statusModule": {"overallStatus": "TERMINATED", "whyStopped": "futility",
                                               "startDateStruct": {"date": "2015-03"}},
                              "armsInterventionsModule": {"interventions": [{"type": "DRUG", "name": "Aspirin", "otherNames": ["ASA"]},
                                                                            {"type": "BEHAVIORAL", "name": "Diet"}]}},
          "derivedSection": {"conditionBrowseModule": {"meshes": [{"id": "D003924"}]}}}
    s = T._study(js)
    assert s["phase"] == 3.0 and s["start_year"] == 2015 and s["interventions"] == ["ASA", "Aspirin"]
    assert s["condition_mesh"] == ["MESH:D003924"]
    js["protocolSection"]["designModule"]["studyType"] = "OBSERVATIONAL"
    assert T._study(js) is None


def test_hard_negative_auroc_perfect_and_inverted():
    split = SimpleNamespace(candidates=["a", "b", "c", "d"], diseases=["D1"], test={"D1": {0}})
    neg = pl.DataFrame({"disease": ["D1"] * 1, "drug": ["d"]})
    S = np.array([[4.0, 2.0, 1.0, 3.0]])
    r = T.hard_negative_auroc(split, S, pl.concat([neg] * 10))
    assert r["auroc"] == 1.0
    S2 = np.array([[1.0, 2.0, 3.0, 4.0]])
    assert T.hard_negative_auroc(split, S2, pl.concat([neg] * 10))["auroc"] == 0.0
