"""Trial records along the MONDO hierarchy, for the status shown on a repurposing hypothesis.

`in_trials` in the proximity tables is an exact match: the drug has an INVESTIGATED_FOR edge to that very
disease term. A hypothesis on "focal epilepsy" therefore reads as having no trial when the record sits on
"epilepsy" (an ancestor) or on a named subtype (a descendant). This module finds those cases so the app can say
"in trials for a related disease" instead of implying that nobody has looked.

Rule (fixed): a drug counts for a disease when it has a trial record for one of the disease's ancestors or
descendants. The disease's own record is the existing `in_trials` flag and is not repeated here. Siblings do not
count: two children of one parent can be unrelated conditions. A record on a very general ancestor still counts,
so this is a prompt to look, not evidence that the pair itself was tested. A trial record is not a result.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping


def trials_in_lineage(trial_pairs: Iterable[tuple[str, str]],
                      ancestors: Mapping[str, Iterable[str]]) -> dict[str, set[str]]:
    """disease -> drugs with a trial record on an ancestor or a descendant of it (never the disease itself).

    trial_pairs: (drug, disease) rows, the INVESTIGATED_FOR edges. ancestors: disease -> all its ancestors
    (transitive), as dig.netsci.common.ancestors() returns."""
    direct: dict[str, set[str]] = defaultdict(set)
    for drug, dis in trial_pairs:
        direct[dis].add(drug)
    out: dict[str, set[str]] = defaultdict(set)
    for dis, anc in ancestors.items():
        for a in anc:
            if a == dis:
                continue
            if a in direct:            # a record on an ancestor reaches the descendant
                out[dis] |= direct[a]
            if dis in direct:          # a record on a descendant reaches the ancestor
                out[a] |= direct[dis]
    return {d: s for d, s in out.items() if s}


def related_trial(lineage: Mapping[str, set[str]], drug: str, disease: str, in_trials: bool) -> bool:
    """True when the pair has no record of its own and the drug has one on a related disease."""
    return (not in_trials) and drug in lineage.get(disease, ())
