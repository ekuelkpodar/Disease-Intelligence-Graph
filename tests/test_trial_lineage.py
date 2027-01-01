"""Known-answer test for trial records along the hierarchy (dig/trial_lineage.py). No data needed."""
from dig.trial_lineage import related_trial, trials_in_lineage

#   root
#   ├── epilepsy ── focal epilepsy ── temporal lobe epilepsy
#   └── asthma
ANC = {
    "epilepsy": {"root"},
    "focal": {"epilepsy", "root"},
    "temporal": {"focal", "epilepsy", "root"},
    "asthma": {"root"},
}


def test_ancestor_and_descendant_records_count_siblings_do_not():
    pairs = [("drugA", "epilepsy"), ("drugB", "temporal"), ("drugC", "asthma")]
    lin = trials_in_lineage(pairs, ANC)
    assert lin["focal"] == {"drugA", "drugB"}          # ancestor's record and descendant's record
    assert lin["temporal"] == {"drugA"}                # from its ancestor
    assert lin["epilepsy"] == {"drugB"}                # from its descendant; its own drugA is not repeated
    assert lin["root"] == {"drugA", "drugB", "drugC"}  # everything below the root
    assert "asthma" not in lin                         # drugA and drugB sit on a sibling branch


def test_own_record_is_never_reported_as_related():
    lin = trials_in_lineage([("drugA", "focal"), ("drugA", "epilepsy")], ANC)
    assert related_trial(lin, "drugA", "focal", in_trials=True) is False
    assert related_trial(lin, "drugA", "temporal", in_trials=False) is True
    assert related_trial(lin, "drugZ", "temporal", in_trials=False) is False
    assert related_trial({}, "drugA", "unknown disease", in_trials=False) is False


def test_no_records_gives_an_empty_result():
    assert trials_in_lineage([], ANC) == {}
