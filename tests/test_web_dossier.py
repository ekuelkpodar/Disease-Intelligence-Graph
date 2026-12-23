"""Dossier export: compact rows, reconciled sets, and no trial-derived content."""
import json

import pytest

from dig import provenance as pv
from dig import web_dossier as wd

BASE = {"method": "Guney 2016 network proximity (closest, z vs degree-matched null)", "z": -3.0, "n_targets": 2}


def _row(p, drug, disease):
    return dict(zip(p["cols"], next(r for r in p["rows"] if r[0] == drug and r[1] == disease), strict=True))


def test_fixture_rows_and_reconciliation(tmp_path):
    p = wd.fixture(tmp_path)
    assert p["schema"] == "dig-dossier/1" and p["synthetic"] is True and p["label"] == "Hypothesis, not a recommendation"
    assert json.loads((tmp_path / "v3__hypotheses_dossier.json").read_text()) == p
    assert p["reconciliation"]["sizes"] == [2, 2] and p["reconciliation"]["in_both"] == 1
    assert p["reconciliation"]["only_first"] == 1 and p["reconciliation"]["only_second"] == 1 and len(p["rows"]) == 3
    a = _row(p, "CHEMBL9990001", "MONDO:9990001")
    assert a["netText"] == "2 of 2 assessed, 2 unavailable" and a["set"] == "networks"
    assert a["nets"] == [["a", -3.1], ["x", None], ["a", -2.2], ["x", None]]
    assert a["against"]["contraindication"] == ["n", None] and a["against"]["failed_trials"] == ["u", None]
    assert a["against"]["harmful_direction"][0] == "u"            # an unknown direction is unassessed, not safe
    b = _row(p, "CHEMBL9990002", "MONDO:9990001")
    assert b["netText"] == "2 of 4 assessed" and b["set"] == "networks"          # the first table wins for a shared id
    assert b["against"]["contraindication"][0] == "f" and b["against"]["harmful_direction"] == ["f", "likely_harmful"]
    c = _row(p, "CHEMBL9990003", "MONDO:9990002")
    assert c["set"] == "full_targets" and c["netText"] == "not assessed on any of 4 networks" and all(n[0] == "?" for n in c["nets"])
    assert a["claim"] == pv.claim_id("CHEMBL9990001", pv.HYPOTHESIS_PREDICATE, "MONDO:9990001")
    assert pv.FAILED_TRIAL_SENTENCE in [p["limitations"][i] for i in a["limits"]]


def test_trial_columns_never_reach_the_payload():
    planted = {**BASE, "drug": "CHEMBL1", "disease": "MONDO:1", "trials_failed_efficacy": 3, "trials_stopped_safety": 1,
               "trial_ids": ["NCT00000001"], "stop_reasons": [{"trial_id": "NCT00000001", "reason": "PLANTED-REASON"}],
               "why_stopped": "PLANTED-REASON", "unexpected_column": "PLANTED-VALUE"}
    clean = {**BASE, "drug": "CHEMBL2", "disease": "MONDO:1"}
    p = wd.dossier_payload([("networks", [planted, clean])], generated="2026-01-01T00:00:00+00:00")
    text = json.dumps(p)
    assert "NCT0" not in text and "PLANTED" not in text
    assert p["trials"] == {"caveat": pv.FAILED_TRIAL_SENTENCE, "shown": False, "note": pv.TRIALS_LOCAL_NOTE}
    x, y = (dict(zip(p["cols"], r, strict=True)) for r in p["rows"])
    assert x["against"] == y["against"] and x["counter"] == y["counter"] and x["limits"] == y["limits"]
    assert x["against"]["failed_trials"] == ["u", None]


def test_a_dossier_that_shows_a_trial_is_refused(monkeypatch):
    real = pv.dossier
    monkeypatch.setattr(wd.pv, "dossier", lambda r, **kw: real(r, **{**kw, "local": True}, trials={"trials_failed_efficacy": 1}))
    with pytest.raises(ValueError, match="shippable"):
        wd.dossier_payload([("networks", [{**BASE, "drug": "CHEMBL1", "disease": "MONDO:1"}])])


def test_one_set_has_no_reconciliation():
    p = wd.dossier_payload([("networks", [{**BASE, "drug": "CHEMBL1", "disease": "MONDO:1"}])])
    assert p["reconciliation"] is None and p["sets"] == {"networks": 1} and p["change_history"] == "unknown"


def test_evidence_fixture_withholds_local_only_records(tmp_path):
    from pathlib import Path
    cases = Path(__file__).parent / "fixtures" / "provenance_cases.json"
    p = wd.evidence_fixture(tmp_path, cases)
    assert p["schema"] == "dig-evidence-set/1" and p["synthetic"] is True and len(p["claims"]) == 8
    by = {c["title"]: c for c in p["claims"]}
    two = by["two aggregators one study"]
    assert two["records"] == 2 and two["independent_groups"] == 1 and two["repeated_citations"] == 1
    assert by["retraction"]["retracted"] and by["retraction"]["support_excludes_retracted"] is True
    assert by["disagree different populations"]["conflicts"][0]["kind"] == "different_contexts"
    loc = by["local only"]
    assert loc["local_only_withheld"] >= 1 and loc["shippable"] is True and all(e["shippable"] for e in loc["evidence"])
    from dig.web_audit import audit
    (tmp_path / "v3").mkdir()
    (tmp_path / "v3" / "evidence.json").write_text((tmp_path / "v3__evidence.json").read_text())
    (tmp_path / "v3__evidence.json").unlink()
    res = audit(tmp_path)
    assert res["clean"] and res["files_scanned"] == 1 and res["failing_findings"] == 0, res["findings"]
    # negative: the same case written WITHOUT the shippable filter is caught by the audit, and the exporter refuses it
    fix = json.loads(cases.read_text())
    c = fix["cases"]["local_only"]
    claim = pv.Claim(**fix["claims"][c["claim"]], version="synthetic-1")
    ev = [pv.Evidence(claim_id=claim.id, **e) for e in c["evidence"]]
    leaked = pv.summarise(pv.with_evidence(claim, ev), ev, shippable_only=False)
    assert leaked["shippable"] is False
    (tmp_path / "v3" / "evidence.json").write_text(json.dumps({"claims": [leaked]}))
    bad = audit(tmp_path)
    assert not bad["clean"] and bad["failing_findings"] >= 1
    real = pv.summarise
    with pytest.raises(ValueError, match="local-only"):
        try:
            wd.pv.summarise = lambda cl, e, shippable_only=True: real(cl, e, shippable_only=False)
            wd.evidence_payload([(pv.with_evidence(claim, ev), ev)])
        finally:
            wd.pv.summarise = real
