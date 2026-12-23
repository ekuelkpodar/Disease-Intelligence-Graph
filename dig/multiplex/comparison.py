"""One disease pair, compared layer by layer under an explicit, versioned method.

Two methods exist and both stay reproducible:

  dig-fusion/1       the first published rule (dig/multiplex/fusion.py, `fuse_pair`). A pair of two covered diseases
                     that is in neither top-k list counts as 0, whatever the layer could have said about it.
  dig-comparison/2   this module. A layer enters the weighted mean only when its measurement carries a score:
                     `exact` (stored, recomputed, read from the full table, or a measured zero) and `below_cutoff`
                     (computed, under the source's threshold: it ranks below every retained pair, so its score is 0).
                     Everything else is excluded and listed with its reason: absent input, unknown legacy state, a pair
                     that was never retained and cannot be recomputed, an unmapped id, an incompatible artifact.

      S        = sum(w * s) over included layers / sum(w) over included layers        (None when nothing is included)
      coverage = sum(w) over included layers / sum(w) over requested layers with w > 0

A weight must be a finite number >= 0; anything else is refused. Weights chosen by hand are exploratory. Text,
ontology and biological layers are reported separately (`by_class`): when no biological layer is included, the result
says so and no statement about biology is made; a statement that text and biology disagree is made only when every
requested biological layer was measured.

The same rules are implemented in web/src/lib/comparison.ts; tests/fixtures/comparison_cases.json is read by both.
"""
from __future__ import annotations

import math

from .fusion import fuse_pair
from .layers import ELIGIBLE, Layer, evidence_class

METHOD = "dig-comparison/2"
LEGACY_METHOD = "dig-fusion/1"
EXPORT_SCHEMA = "dig-comparison-export/1"
HIGH = 0.5          # the quadrant threshold of dig/v4/similarity.py, reused; not tuned here
NO_BIOLOGY = "No biological comparison available for these layers."
RESEARCH_ONLY = ("Research use only. A similarity between two diseases is an observation about data, not evidence that "
                 "a treatment for one works for the other, and not a diagnosis or a clinical recommendation.")
SCALE_NOTE = ("A percentile is a rank among the pairs this layer retained. It is not a probability, and not a "
              "percentile among all possible pairs.")
UNITS = {"cosine": "cosine similarity (0 to 1)", "Jaccard": "Jaccard index (0 to 1)"}


def check_weights(weights: dict[str, float]) -> None:
    for k, w in weights.items():
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w < 0:
            raise ValueError(f"weight of {k} must be a finite number >= 0, got {w!r}")


def fuse_measured(parts: dict[str, dict], weights: dict[str, float], classes: dict[str, str] | None = None) -> dict:
    """`parts`: layer key -> {"measurement", "score", ...} (Layer.measure). A layer without a weight entry counts 1."""
    check_weights(weights)
    w = {k: float(weights.get(k, 1.0)) for k in parts}
    requested = sum(v for v in w.values() if v > 0)
    inc = [k for k, p in parts.items() if w[k] > 0 and p["measurement"] in ELIGIBLE and p["score"] is not None]
    den = sum(w[k] for k in inc)
    num = sum(w[k] * parts[k]["score"] for k in inc)
    classes = classes or {}
    by_class = {}
    for c in ("text", "ontology", "biological"):
        ks = [k for k in parts if classes.get(k) == c and w[k] > 0]
        got = [k for k in ks if k in inc]
        d = sum(w[k] for k in got)
        by_class[c] = {"requested": len(ks), "included": len(got),
                       "score": sum(w[k] * parts[k]["score"] for k in got) / d if d > 0 else None}
    return {"method": METHOD, "score": num / den if den > 0 else None,
            "coverage": den / requested if requested > 0 else None,
            "included_weight": den, "requested_weight": requested, "layers_included": len(inc),
            "layers_requested": sum(v > 0 for v in w.values()),
            "contributions": {k: (w[k] * parts[k]["score"] / den if k in inc else None) for k in parts},
            "exclusions": [{"layer": k, "measurement": p["measurement"], "reason": p.get("reason"), "weight": w[k]}
                           for k, p in parts.items() if w[k] > 0 and k not in inc],
            "by_class": by_class}


def statements(fused: dict) -> dict:
    """What may be said in words about the pair, and what may not. The app and the export print these, nothing else."""
    bio, text = fused["by_class"]["biological"], fused["by_class"]["text"]
    out = {"biological": None, "disagreement": None, "research_only": RESEARCH_ONLY}
    if bio["included"] == 0:
        out["biological"] = NO_BIOLOGY
    elif bio["included"] < bio["requested"]:
        out["biological"] = (f"{bio['included']} of {bio['requested']} biological layers were measured for this pair; "
                             "the others are listed under exclusions.")
    else:
        out["biological"] = f"All {bio['requested']} requested biological layers were measured for this pair."
    complete = bio["requested"] > 0 and bio["included"] == bio["requested"] and text["included"] > 0
    if complete and text["score"] is not None and bio["score"] is not None:
        if text["score"] >= HIGH > bio["score"]:
            out["disagreement"] = "The descriptions read alike, and the measured biological layers show little overlap."
        elif bio["score"] >= HIGH > text["score"]:
            out["disagreement"] = "The measured biological layers overlap, and the descriptions do not read alike."
    return out


def describe(la: Layer) -> dict:
    """The fixed facts about a layer that an export must carry so the comparison can be reproduced."""
    p = la.provenance
    measure = p.get("measure")
    return {"key": la.key, "label": la.label, "evidence": la.evidence, "class": evidence_class(la.evidence),
            "measure": measure, "units": p.get("weight") or UNITS.get(measure or "", measure),
            "direction": "higher means more similar",
            "normalisation": {"kind": "percentile", "population": "the pairs this layer retained (top-k lists)",
                              "pairs": len(la.edges())},
            "top_k": la.k, "cutoff": la.cutoff, "outside_table": la.outside_table, "absent_means": la.absent_means,
            "exact_recomputation": la.exact is not None, "full_pair_table": la.table is not None,
            "version": {k: p[k] for k in ("model_id", "revision", "template", "collection", "source") if k in p},
            "provenance": p}


def compare_pair(layers: list[Layer], i: int, j: int, weights: dict[str, float] | None = None, names: dict[str, str] | None = None) -> dict:
    """The full, exportable comparison of diseases at rows i and j: every requested layer with its coverage,
    measurement, raw value, score, weight and contribution; the dig-comparison/2 result; the dig-fusion/1 result on the
    same layers; and the difference between the two."""
    weights = weights or {}
    check_weights(weights)
    ids = layers[0].ids
    for la in layers:
        if la.ids is not ids and la.ids != ids:
            raise ValueError(f"{la.key} was built on a different disease order")
    parts = {la.key: la.measure(i, j) for la in layers}
    fused = fuse_measured(parts, weights, {la.key: evidence_class(la.evidence) for la in layers})
    legacy = fuse_pair({la.key: la.pair(i, j) for la in layers}, weights)
    rows = []
    for la in layers:
        w = float(weights.get(la.key, 1.0))
        rows.append({**describe(la), **parts[la.key], "weight": w,
                     "included": fused["contributions"][la.key] is not None, "contribution": fused["contributions"][la.key]})
    diff = None if fused["score"] is None or legacy["score"] is None else fused["score"] - legacy["score"]
    names = names or {}
    return {"schema": EXPORT_SCHEMA, "method": METHOD,
            "a": {"id": ids[i], "name": names.get(ids[i])}, "b": {"id": ids[j], "name": names.get(ids[j])},
            "weights_are": "exploratory (chosen by hand, not validated)" if any(v != 1 for v in weights.values()) else "equal",
            "layers": rows, "result": fused, "statements": statements(fused),
            "sensitivity": {"legacy_method": LEGACY_METHOD, "legacy_score": legacy["score"], "legacy_coverage": legacy["coverage"],
                            "score": fused["score"], "difference": diff,
                            "note": "dig-fusion/1 counts a pair outside both top-k lists as 0 even where its value was never "
                                    "retained; dig-comparison/2 leaves such a layer out and says so."},
            "scale_note": SCALE_NOTE}
