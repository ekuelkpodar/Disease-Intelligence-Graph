"""Milestone M3 provenance model (dig-claim/1): known answers on synthetic records. No project data needed.

Every record comes from tests/fixtures/provenance_cases.json, which is marked synthetic: no identifier, source,
effect or trial in it is real."""
import dataclasses
import json
from pathlib import Path

import polars as pl
import pytest

from dig import provenance as P
from dig.graph.assemble import collapse

FIX = json.loads((Path(__file__).parent / "fixtures" / "provenance_cases.json").read_text(encoding="utf-8"))


def _case(name):
    c = FIX["cases"][name]
    claim = P.Claim(**FIX["claims"][c["claim"]], version="synthetic-1")
    ev = [P.Evidence(claim_id=claim.id, **e) for e in c["evidence"]]
    return P.with_evidence(claim, ev), ev, c["expect"]


def _sub(d, keys):
    return {k: d[k] for k in keys}


def _no_none(x):
    """No None anywhere in a JSON-ready value: an unavailable field must be the string "unknown"."""
    if isinstance(x, dict):
        return all(_no_none(v) for v in x.values())
    if isinstance(x, list):
        return all(_no_none(v) for v in x)
    return x is not None


def test_fixture_is_marked_synthetic():
    assert FIX["synthetic"] is True


# ------------------------------------------------------------------ independence
def test_two_aggregators_citing_one_study_are_one_independent_group():
    claim, ev, want = _case("two_aggregators_one_study")
    s = P.summarise(claim, ev)
    assert _sub(s, want) == want
    assert len(s["groups"]) == 1
    g = s["groups"][0]
    assert g["basis"] == "identifier" and g["identifiers"] == ["PMID:99990001"]
    assert g["repeated_citation"] is True and g["sources"] == ["Synthetic DB A", "Synthetic DB B"]
    assert len({e["independence_group"] for e in s["evidence"]}) == 1


def test_records_groups_and_unknown_basis_are_three_different_counts():
    claim, ev, want = _case("five_records_two_studies_one_unknown")
    s = P.summarise(claim, ev)
    assert _sub(s, want) == want
    # the PMID record and the DOI record are linked through the record that carries both
    assert sorted(g["n_records"] for g in s["groups"]) == [1, 1, 3]
    unknown = [g for g in s["groups"] if g["basis"] == "unknown"]
    assert len(unknown) == 1 and unknown[0]["identifiers"] == "unknown" and unknown[0]["id"].startswith("ig:unknown:")


def test_a_record_without_identifiers_is_never_an_independent_replication():
    claim, _, _ = _case("two_aggregators_one_study")
    ev = [P.Evidence(claim_id=claim.id, evidence_type="curated", aggregator_chain=[f"Synthetic DB {x}"], record_id=x)
          for x in "ABC"]
    s = P.summarise(claim, ev)
    assert (s["records"], s["independent_groups"], s["groups_with_unknown_basis"]) == (3, 0, 3)


def test_identifier_spellings_and_declared_groups():
    assert P.normalise_identifier("pmid 0012") == "PMID:12"
    assert P.normalise_identifier(12) == "PMID:12"
    assert P.normalise_identifier("12", "study") == "12"          # bare digits in a study list are not a PubMed id
    assert P.normalise_identifier("http://dx.doi.org/10.0000/AbC") == "DOI:10.0000/abc"
    assert P.normalise_identifier("pmc77") == "PMCID:PMC77"
    assert P.normalise_identifier(" nct99999001 ", "study") == "NCT99999001"
    with pytest.raises(ValueError):
        P.normalise_identifier("unknown")
    claim, _, _ = _case("two_aggregators_one_study")
    ev = [P.Evidence(claim_id=claim.id, evidence_type="curated", aggregator_chain=[f"Synthetic DB {x}"],
                     independence_group="same synthetic cohort") for x in "AB"]
    recs, groups = P.independence_groups(ev)
    assert len(groups) == 1 and groups[0]["basis"] == "declared" and groups[0]["identifiers"] == "unknown"
    _again, groups2 = P.independence_groups(recs)                   # a computed id is not read as a declaration
    assert [g["basis"] for g in groups2] == ["unknown", "unknown"]


# ------------------------------------------------------------------ conflicts
@pytest.mark.parametrize("name", ["disagree_different_populations", "disagree_same_population", "disagree_context_unknown"])
def test_disagreement_is_reported_with_its_context(name):
    claim, ev, want = _case(name)
    s = P.summarise(claim, ev)
    assert len(s["conflicts"]) == 1
    c = s["conflicts"][0]
    assert _sub(c, want) == want
    assert {c["a"]["direction"], c["b"]["direction"]} == {"increase", "decrease"}
    assert set(c["a"]) == {"group", "direction", "population", "tissue", "measurement", "evidence_ids", "sources"}
    assert s["conflict_counts"][want["kind"]] == 1 and sum(s["conflict_counts"].values()) == 1
    assert s["conflict_counts"]["contradiction"] == (1 if name == "disagree_same_population" else 0)


def test_two_relays_of_one_study_with_opposite_directions_is_a_relay_disagreement():
    claim, ev, _ = _case("disagree_same_population")
    ev = [dataclasses.replace(e, publications=["PMID:99990003"], id="") for e in ev]
    s = P.summarise(claim, ev)
    assert s["independent_groups"] == 1
    assert [c["kind"] for c in s["conflicts"]] == ["relay_disagreement"] and s["conflicts"][0]["same_study"] is True


def test_agreeing_studies_make_no_conflict():
    claim, ev, _ = _case("disagree_same_population")
    ev = [dataclasses.replace(e, effect={"direction": "increase"}, id="") for e in ev]
    assert P.summarise(claim, ev)["conflicts"] == []


# ------------------------------------------------------------------ retraction, mapping, url
def test_retraction_is_listed_and_excluded_from_support():
    claim, ev, want = _case("retraction")
    s = P.summarise(claim, ev)
    assert (s["records_listed"], s["records"], s["independent_groups"]) == (4, 1, 1)
    assert {r["record_id"]: r["reason"] for r in s["retracted"]} == want["retracted_reasons"]
    assert s["support_excludes_retracted"] is True
    assert s["by_evidence_type"]["curated"] == {"records": 1, "independent_groups": 1, "groups_with_unknown_basis": 0}
    assert sorted(g["status"] for g in s["groups"]) == ["retracted", "supporting", "withdrawn"]
    assert len(s["evidence"]) == 4                                   # still shown, never silently dropped


def test_a_retracted_record_is_not_a_side_of_a_conflict():
    claim, ev, _ = _case("disagree_same_population")
    ev[1] = dataclasses.replace(ev[1], review_status="retracted", id="")
    s = P.summarise(claim, ev)
    assert s["conflicts"] == [] and s["records"] == 1


def test_ambiguous_mapping_and_missing_source_url_are_counted():
    claim, ev, want = _case("ambiguous_mapping_and_missing_url")
    s = P.summarise(claim, ev)
    assert _sub(s, want) == want
    assert [e["mapping_ambiguous"] for e in s["evidence"]] == [True, False, "unknown"]
    assert [e["source_url"] for e in s["evidence"]][1:] == ["unknown", "unknown"]


# ------------------------------------------------------------------ unknown stays unknown
def test_unknown_fields_survive_a_json_round_trip():
    claim, _, _ = _case("two_aggregators_one_study")
    e = P.Evidence(claim_id=claim.id, evidence_type="statistical", aggregator_chain=["Synthetic DB A"],
                   population=None, tissue="", publications=[], effect={"value": float("nan"), "direction": "increase"})
    d = e.to_json()
    assert tuple(d) == P.EVIDENCE_FIELDS
    for k in ("original_source", "record_id", "source_version", "source_score", "publications", "study_ids",
              "mapping_justification", "mapping_ambiguous", "population", "tissue", "measurement", "observation_date",
              "public_date", "ingestion_date", "review_status", "license", "source_url", "independence_group"):
        assert d[k] == "unknown", k
    assert d["effect"] == {"value": "unknown", "unit": "unknown", "direction": "increase"}
    assert d["uncertainty"] == {"kind": "unknown", "lo": "unknown", "hi": "unknown", "se": "unknown"}
    text = json.dumps(d)
    assert _no_none(d) and "NaN" not in text
    back = P.normalise(json.loads(text))
    assert back == e and back.to_json() == d
    c = P.normalise(json.loads(json.dumps(claim.to_json())))
    assert c == claim and P.Claim(subject="MONDO:9990001", predicate="digx:SYNTHETIC", object="X:1").to_json()["version"] == "unknown"
    assert P.Claim(subject="MONDO:9990001", predicate="digx:SYNTHETIC", object="X:1").to_json()["evidence_types"] == "unknown"


@pytest.mark.parametrize("bad", [
    {"evidence_type": "curated+statistical"}, {"evidence_type": ["curated", "statistical"]},
    {"evidence_type": "curated", "review_status": "peer reviewed"},
    {"evidence_type": "curated", "effect": {"direction": "up"}},
    {"evidence_type": "curated", "effect": {"value": "big"}},
    {"evidence_type": "curated", "uncertainty": {"lo": 2, "hi": 1}},
    {"evidence_type": "curated", "mapping_justification": "exact"},
    {"evidence_type": "curated", "mapping_ambiguous": "maybe"},
    {"evidence_type": "curated", "public_date": "03/12/2026"},
    {"evidence_type": "curated", "public_date": "2026-02-31"},
    {"evidence_type": "curated", "aggregator_chain": "Synthetic DB A"},
    {"evidence_type": "curated", "aggregator_chain": ["CTD"], "shippable": True},
    {"evidence_type": "curated", "shippable": True},                 # no source named: cannot be cleared to ship
    {"evidence_type": "curated", "made_up_field": 1},
])
def test_invalid_values_raise(bad):
    claim, _, _ = _case("two_aggregators_one_study")
    with pytest.raises(ValueError):
        P.normalise({"claim_id": claim.id, **bad})


def test_invalid_claims_raise():
    ok = FIX["claims"]["gene"]
    with pytest.raises(ValueError, match="neither"):
        P.Claim(**{**ok, "predicate": "MADE_UP"})
    with pytest.raises(ValueError, match="expected one of"):
        P.Claim(**{**ok, "subject": "ENSG99900000001"})             # a gene cannot be the subject of this predicate
    with pytest.raises(ValueError, match="not a CURIE"):
        P.Claim(**{**ok, "object": "no prefix"})
    with pytest.raises(ValueError, match="does not match"):
        P.Claim(**ok, id="claim:" + "0" * 24)
    with pytest.raises(ValueError, match="never one merged label"):
        P.Claim(**ok, evidence_types="curated")


# ------------------------------------------------------------------ evidence types
def test_evidence_types_are_never_merged():
    claim, ev, _ = _case("five_records_two_studies_one_unknown")
    assert claim.evidence_types == ["curated", "statistical", "text_mined"]
    s = P.summarise(claim, ev)
    assert set(s["by_evidence_type"]) == {"curated", "statistical", "text_mined", "predicted"}
    assert {t: v["records"] for t, v in s["by_evidence_type"].items()} == {"curated": 2, "statistical": 2, "text_mined": 1, "predicted": 0}
    # the curated and the text-mined records share one study: it is counted under each type, not as two studies overall
    assert s["by_evidence_type"]["curated"]["independent_groups"] == 1
    assert s["by_evidence_type"]["text_mined"]["independent_groups"] == 1
    assert s["by_evidence_type"]["statistical"] == {"records": 2, "independent_groups": 1, "groups_with_unknown_basis": 1}
    assert s["independent_groups"] == 2
    assert all(e["evidence_type"] in P.EVIDENCE_ORDER for e in s["evidence"])
    mixed = next(g for g in s["groups"] if g["n_records"] == 3)
    assert mixed["evidence_types"] == ["curated", "text_mined"]


def test_predicted_evidence_cannot_attach_to_a_curated_only_predicate():
    c = P.Claim(subject="MONDO:9990001", predicate="CAUSED_BY_GENE", object="ENSG99900000001")
    e = P.Evidence(claim_id=c.id, evidence_type="predicted", aggregator_chain=["Synthetic model"])
    with pytest.raises(ValueError, match="does not accept predicted"):
        P.summarise(c, [e])
    _other, ev, _ = _case("two_aggregators_one_study")
    with pytest.raises(ValueError, match="belongs to"):
        P.summarise(c, ev)


# ------------------------------------------------------------------ local-only
def test_local_only_evidence_is_withheld_with_only_a_count():
    claim, ev, want = _case("local_only")
    assert [e.shippable for e in ev] == [True, False, False]
    s = P.summarise(claim, ev)
    assert s["local_only_withheld"] == 2 and s["records"] == 1 and s["records_listed"] == 1
    assert s["shippable"] is True and s["local_only_included"] == 0
    text = json.dumps({k: v for k, v in s.items() if k != "notes"})
    for token in want["must_not_appear"]:
        assert token not in text, token
    assert not any(t in " ".join(s["notes"]) for t in want["must_not_appear"])
    assert s["evidence_types"] == ["curated"] and s["by_evidence_type"]["statistical"]["records"] == 0
    local = P.summarise(claim, ev, shippable_only=False)
    assert local["records"] == 3 and local["local_only_withheld"] == 0
    assert local["local_only_included"] == 2 and local["shippable"] is False


@pytest.mark.parametrize("name", ["CTD", "FooDB", "HMDB", "Deng plasma proteome atlas", "ClinicalTrials.gov", "FinnGen R13",
                                  "OmniPath", "CollecTRI", "Repurposing Hub", "RepurposingHub", "Phecode Map 1.2"])
def test_every_named_local_only_source_is_not_shippable(name):
    claim, _, _ = _case("local_only")
    assert P.local_only(name)
    assert P.Evidence(claim_id=claim.id, evidence_type="curated", aggregator_chain=[name]).shippable is False
    assert P.Evidence(claim_id=claim.id, evidence_type="curated", aggregator_chain=["Synthetic DB A"],
                      original_source=name).shippable is False


# ------------------------------------------------------------------ claim id
def test_claim_id_is_stable_across_evidence_and_version_and_changes_with_context():
    a = P.Claim(**FIX["claims"]["gene"], version="synthetic-1")
    claim, ev, _ = _case("two_aggregators_one_study")
    assert claim.id == a.id                                          # evidence types attached, same id
    assert P.Claim(**FIX["claims"]["gene"], version="synthetic-2", evidence_types=["predicted"]).id == a.id
    assert P.with_evidence(a, ev[:1]).id == P.with_evidence(a, ev).id
    b = P.Claim(**FIX["claims"]["gene_tissue"])
    assert b.id != a.id
    assert P.Claim(**{**FIX["claims"]["gene"], "context": {"tissue": "unknown", "population": None}}).id == a.id
    assert P.Claim(**{**FIX["claims"]["gene"], "context": {"tissue": "UBERON:9990001"}}).id == b.id
    assert P.Claim(**{**FIX["claims"]["gene"], "predicate": "GWAS_LOCUS"}).id != a.id
    # the documented recipe, written out
    import hashlib
    text = json.dumps(["dig-claim-id/1", "MONDO:9990001", "ASSOCIATED_WITH_GENE", "ENSG99900000001", {}],
                      sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert a.id == "claim:" + hashlib.sha256(text.encode()).hexdigest()[:24]
    assert a.to_json()["subject_type"] == "disease" and a.to_json()["biolink_predicate"] == "biolink:associated_with"


# ------------------------------------------------------------------ from_edge
def _edges():
    q = json.dumps
    return pl.DataFrame({
        "subject": ["MONDO:9990001"] * 4, "predicate": ["ASSOCIATED_WITH_GENE"] * 4, "object": ["ENSG99900000001"] * 4,
        "source": ["Monarch:omim", "HMDB", "EWAS Catalog", "Synthetic DB A"],
        "source_version": ["synthetic-v1", "synthetic-v2", "synthetic-v3", None],
        "evidence_type": ["curated", "curated", "statistical", "curated"], "score": [None, 0.5, 7.0, 0.9],
        "qualifiers": [None, q({"pmids": ["99990020"], "how": "synthetic"}), q({"min_p": 1e-9, "studies": ["synth_study_21"]}),
                       q({"note": "synthetic"})]},
        schema_overrides={"score": pl.Float64, "source_version": pl.Utf8})


def test_from_edge_on_a_synthetic_collapsed_edge():
    rows = {r["evidence_type"]: r for r in collapse(_edges()).iter_rows(named=True)}
    claim, ev = P.from_edge(rows["curated"], "synthetic-graph-1")
    assert claim.version == "synthetic-graph-1" and claim.context == {} and claim.evidence_types == ["curated"]
    by = {e.aggregator_chain[0]: e for e in ev}
    assert set(by) == {"HMDB", "Monarch:omim", "Synthetic DB A"}
    assert by["HMDB"].shippable is False and by["HMDB"].publications == ["PMID:99990020"]
    assert by["HMDB"].source_score == 0.5 and by["HMDB"].source_version == "synthetic-v2"
    assert by["Monarch:omim"].original_source == "infores:omim" and by["Monarch:omim"].source_score == "unknown"
    a = by["Synthetic DB A"]
    assert a.shippable is True and a.original_source == "unknown" and a.source_version == "unknown"
    d = a.to_json()
    for k in ("record_id", "publications", "study_ids", "mapping_justification", "mapping_ambiguous", "population",
              "tissue", "measurement", "observation_date", "public_date", "ingestion_date", "review_status", "license",
              "source_url"):
        assert d[k] == "unknown", k
    assert d["effect"]["value"] == "unknown" and d["effect"]["direction"] == "unknown"   # a score is not an effect
    s = P.summarise(claim, ev)
    assert s["local_only_withheld"] == 1 and s["records"] == 2 and s["groups_with_unknown_basis"] == 2
    assert "99990020" not in json.dumps(s)

    claim2, ev2 = P.from_edge(rows["statistical"], "synthetic-graph-1", licenses={"EWAS Catalog": "synthetic licence"})
    assert claim2.id == claim.id                                     # same statement, other evidence type
    assert ev2[0].study_ids == ["SYNTH_STUDY_21"] and ev2[0].license == "synthetic licence"
    both = P.with_evidence(claim, ev + ev2)
    assert both.evidence_types == ["curated", "statistical"] and both.id == claim.id


def test_from_edge_uncollapsed_row_and_bad_rows():
    row = _edges().row(2, named=True)
    _claim, ev = P.from_edge(row, "synthetic-graph-1", origins={"EWAS Catalog": "Synthetic study group"})
    assert len(ev) == 1 and ev[0].original_source == "Synthetic study group" and ev[0].source_score == 7.0
    rows = {r["evidence_type"]: r for r in collapse(_edges()).iter_rows(named=True)}
    broken = {**rows["curated"], "source_versions": ["only one"], "qualifiers": "not json"}
    _, ev = P.from_edge(broken, "synthetic-graph-1")                 # lists not parallel: nothing is paired by position
    assert {e.source_version for e in ev} == {"unknown"} and {str(e.publications) for e in ev} == {"unknown"}
    with pytest.raises(ValueError, match="no source"):
        P.from_edge({**rows["curated"], "sources": []}, "v")


# ------------------------------------------------------------------ dossier
def test_dossier_network_text_keeps_the_two_denominators_apart():
    a = P.dossier(FIX["hypotheses"]["two_of_two_two_unavailable"])
    b = P.dossier(FIX["hypotheses"]["two_of_four"])
    assert _sub(a["networks"], ["assessed", "supporting", "unavailable", "total", "text"]) == {
        "assessed": 2, "supporting": 2, "unavailable": 2, "total": 4, "text": "2 of 2 assessed, 2 unavailable"}
    assert _sub(b["networks"], ["assessed", "supporting", "unavailable", "total", "text"]) == {
        "assessed": 4, "supporting": 2, "unavailable": 0, "total": 4, "text": "2 of 4 assessed"}
    assert a["networks"]["text"] != b["networks"]["text"]
    assert [n["status"] for n in a["networks"]["per_network"]] == ["assessed", "unavailable", "assessed", "unavailable"]
    assert any("could not test" in x for x in a["limitations"]) and not any("could not test" in x for x in b["limitations"])
    assert P.network_support(None, None)["text"] == "not assessed on any of 4 networks"
    assert P.network_support(None, None)["assessed"] == "unknown"
    with pytest.raises(ValueError):
        P.network_support(2, 3)
    with pytest.raises(ValueError):
        P.network_support(5, 2)


def test_dossier_shape_and_label():
    d = P.dossier(FIX["hypotheses"]["two_of_two_two_unavailable"], novelty=FIX["novelty"]["two_of_two_two_unavailable"],
                  change_history=[{"date": "2026-12-23", "change": "synthetic first version", "version": "synthetic-1"}])
    assert set(d) == {"schema", "label", "id", "claim", "drug", "disease", "drug_name", "disease_name", "method",
                      "assumptions", "evidence_for", "evidence_against", "counter_evidence", "prior_attention",
                      "networks", "trials", "limitations", "change_history", "local", "shippable"}
    assert d["label"] == "Hypothesis, not a recommendation" and d["schema"] == "dig-claim/1"
    assert d["id"] == "CHEMBL99900001|MONDO:9990002"
    assert d["claim"]["predicate"] == "digx:PREDICTED_TO_TREAT" and d["claim"]["evidence_types"] == ["predicted"]
    assert d["method"].startswith("Guney 2016") and len(d["assumptions"]) == 5
    assert [x["kind"] for x in d["evidence_for"]] == ["network_proximity_z", "n_targets", "approved_in_lineage", "in_trials",
                                                      "calibrated_score", "methods_agreeing", "supporting_paths"]
    ef = {x["kind"]: x for x in d["evidence_for"]}
    assert ef["network_proximity_z"]["value"] == -4.2 and ef["approved_in_lineage"]["value"] is True
    assert ef["in_trials"] == {**ef["in_trials"], "status": "available", "value": False}
    assert ef["calibrated_score"]["status"] == "unknown" and ef["calibrated_score"]["value"] == "unknown"
    pa = d["prior_attention"]
    assert pa["status"] == "available" and pa["least_studied_target"] == "ENSG99900000002"
    assert pa["disease_papers"] == "unknown" and pa["disease_pct"] == "unknown"      # 0 papers is a mapping gap
    assert d["change_history"] == [{"date": "2026-12-23", "change": "synthetic first version", "version": "synthetic-1"}]
    assert "SYNTHETIC-SHOULD-NOT-BE-ECHOED" not in json.dumps(d)
    bare = P.dossier({"drug": "CHEMBL99900003", "disease": "MONDO:9990004"})
    assert bare["method"] == "unknown" and bare["assumptions"] == "unknown" and bare["change_history"] == "unknown"
    assert bare["prior_attention"]["status"] == "unknown" and bare["networks"]["assessed"] == "unknown"
    assert _no_none(bare)
    with pytest.raises(ValueError):
        P.dossier({"drug": "CHEMBL99900003"})


def test_unavailable_counter_evidence_is_unassessed_never_none():
    a = P.dossier(FIX["hypotheses"]["two_of_two_two_unavailable"])       # no counter-evidence columns at all
    assert a["counter_evidence"]["kinds"] == {"contraindication": "unassessed", "harmful_direction": "unassessed",
                                              "target_safety": "unassessed", "failed_trials": "unassessed"}
    assert a["counter_evidence"]["text"] == "0 found, 0 none found, 4 unassessed"
    assert [x["kind"] for x in a["evidence_against"]] == list(P.COUNTER_KINDS)
    assert all(x["status"] in P.COUNTER_STATUSES for x in a["evidence_against"])
    b = P.dossier(FIX["hypotheses"]["two_of_four"])
    assert b["counter_evidence"]["kinds"] == {"contraindication": "none_found", "harmful_direction": "found",
                                              "target_safety": "none_found", "failed_trials": "unassessed"}
    assert (b["counter_evidence"]["found"], b["counter_evidence"]["none_found"], b["counter_evidence"]["unassessed"]) == (1, 2, 1)
    assert any("unassessed" in x for x in a["limitations"])


def test_trial_stop_reasons_are_hidden_unless_local():
    h, t = FIX["hypotheses"]["two_of_two_two_unavailable"], FIX["trials"]["two_of_two_two_unavailable"]
    public = P.dossier(h, trials=t)
    assert public["shippable"] is True and public["local"] is False
    assert public["trials"] == {"caveat": "A failed trial does not establish general ineffectiveness.", "shown": False,
                                "note": P.TRIALS_LOCAL_NOTE}
    text = json.dumps(public)
    for token in ("NCT99999001", "SYNTHETIC STOP REASON", "futility", "synthetic adults", "MONDO:9990009"):
        assert token not in text, token
    assert not any(ch.isdigit() for ch in public["trials"]["note"])   # count-free
    # the public view is the same whether or not a trial exists: nothing can be inferred from it
    no_trial = {k: v for k, v in h.items() if k not in P.TRIAL_KEYS}
    assert P.dossier(no_trial)["trials"] == public["trials"]
    assert P.dossier(no_trial)["evidence_against"] == public["evidence_against"]
    assert P.dossier(no_trial)["limitations"] == public["limitations"]

    local = P.dossier(h, trials=t, local=True)
    assert local["shippable"] is False and local["local"] is True
    assert local["trials"]["shown"] is True and local["trials"]["failed_efficacy"] == 1
    assert local["trials"]["stop_reasons"] == [{"trial_id": "NCT99999001", "category": "efficacy",
                                                "reason": "SYNTHETIC STOP REASON: futility at interim analysis", "phase": 2,
                                                "condition": "MONDO:9990009", "population": "synthetic adults"}]
    assert local["counter_evidence"]["kinds"]["failed_trials"] == "found"
    for d in (public, local):
        assert d["trials"]["caveat"] == "A failed trial does not establish general ineffectiveness."
        assert "A failed trial does not establish general ineffectiveness." in d["limitations"]
    none_local = P.dossier(no_trial, local=True)                     # local view, no trial table row
    assert none_local["counter_evidence"]["kinds"]["failed_trials"] == "unassessed"
    assert none_local["trials"]["stop_reasons"] == "unknown"
    zero = P.dossier(no_trial, trials={"trials_failed_efficacy": 0, "trials_stopped_safety": 0}, local=True)
    assert zero["counter_evidence"]["kinds"]["failed_trials"] == "none_found"


def test_reconcile_sets_and_the_refusal_to_mix_denominators():
    original = ["d1|m1", "d2|m1", "d3|m2", "d4|m2"]
    expanded = ["d2|m1", "d3|m2", "d5|m3", "d6|m3", "d7|m3"]
    r = P.reconcile_sets(original, expanded)
    assert _sub(r, ["original", "expanded", "matched", "only_original", "only_expanded"]) == {
        "original": 4, "expanded": 5, "matched": 2, "only_original": 2, "only_expanded": 3}
    with pytest.raises(ValueError, match="refusing"):
        P.ratio_across_sets(["d1|m1", "d2|m1"], expanded)
    with pytest.raises(ValueError, match="refusing"):
        P.ratio_across_sets(["d1|m1", "d2|m1"], expanded, reconciled={"matched": 2})
    out = P.ratio_across_sets(["d1|m1", "d2|m1"], expanded, reconciled=r)
    assert out == {"numerator": 1, "denominator": 2, "ratio": 0.5, "dropped_numerator": 1, "dropped_denominator": 3,
                   "restricted_to_matched": True}
    assert P.ratio_across_sets(["d1|m1"], ["d9|m9"], reconciled=r)["ratio"] == "unknown"
    with pytest.raises(ValueError, match="repeated"):
        P.reconcile_sets(["d1|m1", "d1|m1"], expanded)
    assert P.hypothesis_id({"drug": "d1", "disease": "m1"}) == "d1|m1"


# ------------------------------------------------------------------ KGX
def test_kgx_edges_keep_one_edge_per_evidence_type_and_no_local_or_retracted_record():
    claim, ev, _ = _case("five_records_two_studies_one_unknown")
    edges = P.to_kgx_edge(claim, ev)
    assert [e["evidence_type"] for e in edges] == ["curated", "statistical", "text_mined"]
    cur = edges[0]
    assert cur["predicate"] == "biolink:associated_with" and cur["original_predicate"] == "ASSOCIATED_WITH_GENE"
    assert (cur["knowledge_level"], cur["agent_type"]) == ("knowledge_assertion", "manual_agent")
    assert cur["publications"] == ["DOI:10.0000/synthetic.1", "PMID:99990001"] and cur["dig_independent_groups"] == 1
    assert cur["aggregator_knowledge_source"] == ["infores:disease-intelligence-graph"]
    assert edges[1]["agent_type"] == "data_analysis_pipeline" and edges[2]["agent_type"] == "text_mining_agent"
    assert len({e["id"] for e in edges}) == 3 and all(e["dig_claim_id"] == claim.id for e in edges)
    claim, ev, want = _case("local_only")
    text = json.dumps(P.to_kgx_edge(claim, ev))
    assert all(t not in text for t in want["must_not_appear"])
    claim, ev, _ = _case("retraction")
    (only,) = P.to_kgx_edge(claim, ev)
    assert only["publications"] == ["PMID:99990008"]
    hyp = P.Claim(subject="CHEMBL99900001", predicate=P.HYPOTHESIS_PREDICATE, object="MONDO:9990002")
    with pytest.raises(ValueError, match="no Biolink mapping"):
        P.to_kgx_edge(hyp, [])
