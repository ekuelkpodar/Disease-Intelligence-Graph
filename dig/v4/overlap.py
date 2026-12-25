"""How much the similarity layers overlap, and how much a ranking moves when one layer is removed.

Four descriptions, none of them a validation of any layer:

  co_coverage          diseases with data in both layers, for every pair of layers
  neighbour_overlap    for diseases with data in both layers, the Jaccard overlap of their stored neighbour lists,
                       counting only neighbours that also have data in both layers (a matched population: a neighbour
                       that one layer could never return is not counted as a disagreement)
  leave_one_out        the fused ranking (dig-comparison/2, biological layers, equal weights) of a fixed sample of
                       diseases, with all biological layers and with one removed. Each row compares the same diseases
                       under both settings: those with data in the removed layer and in at least one other
  threshold            for layers built from a retained table, how many pairs and diseases remain as the table's own
                       threshold is raised. A layer whose table was not kept is "not available"

Shared inputs are declared, not discovered: SHARED_INPUT lists layers that are built from the same records, so their
agreement is not independent support. The pathway layer is computed from the disease's curated and GWAS genes
(dig/netsci/diseasome.py), so it repeats the gene layers by construction.

Constants are fixed and must not be tuned after reading the output.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np

from ..config import REPORTS
from ..digest import ordering_digest
from ..multiplex.comparison import METHOD, fuse_measured
from ..multiplex.layers import Layer, evidence_class

SCHEMA = "dig-overlap/1"
K_TOP = 10
SAMPLE = 300
SEED = 0
COSINE_THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7)
COUNT_THRESHOLDS = (1, 2, 3, 5)
SHARED_INPUT = [
    {"layers": ["pathways", "genes"], "why": "the pathway layer is the Reactome pathways of the disease's curated genes"},
    {"layers": ["pathways", "gwas"], "why": "the pathway layer also uses the disease's GWAS genes"},
]


def co_coverage(layers: list[Layer]) -> dict:
    keys = [la.key for la in layers]
    return {"keys": keys, "counts": [[int((a.has & b.has).sum()) for b in layers] for a in layers]}


def _lists(la: Layer) -> list[np.ndarray]:
    return [row[row >= 0] for row in la.nbr]


def neighbour_overlap(layers: list[Layer]) -> list[dict]:
    lists = {la.key: _lists(la) for la in layers}
    out = []
    for x, a in enumerate(layers):
        for b in layers[x + 1:]:
            both = a.has & b.has
            vals, empty = [], 0
            for i in np.flatnonzero(both):
                sa = {int(j) for j in lists[a.key][i] if both[j]}
                sb = {int(j) for j in lists[b.key][i] if both[j]}
                u = sa | sb
                if not u:
                    empty += 1
                    continue
                vals.append(len(sa & sb) / len(u))
            out.append({"a": a.key, "b": b.key, "diseases_in_both": int(both.sum()), "diseases_compared": len(vals),
                        "no_matched_neighbour": empty, "mean_jaccard": float(np.mean(vals)) if vals else None,
                        "median_jaccard": float(np.median(vals)) if vals else None})
    return out


def ranked(layers: list[Layer], i: int) -> list[int]:
    """Rows ranked by the dig-comparison/2 score with equal weights, among diseases stored as a neighbour of `i` in any
    of `layers`. A candidate with no eligible layer has no score and is not ranked. Equal scores are ordered by
    coverage (more of the layers measured first), then by row: the rule `fusion.fused_neighbours` and the app's
    `fusedNeighboursV2` use, so this report and the sensitivity page rank the same way."""
    cand = sorted({int(j) for la in layers for j in la.nbr[i] if j >= 0 and j != i})
    classes = {la.key: evidence_class(la.evidence) for la in layers}
    scored = []
    for j in cand:
        f = fuse_measured({la.key: la.measure(i, j) for la in layers}, {}, classes)
        if f["score"] is not None:
            scored.append((-f["score"], -f["coverage"], j))
    return [j for *_, j in sorted(scored)]


def leave_one_out(layers: list[Layer], sample: int = SAMPLE, seed: int = SEED) -> dict:
    bio = [la for la in layers if evidence_class(la.evidence) == "biological"]
    if len(bio) < 2:
        return {"status": "not available", "reason": "fewer than two biological layers in this build"}
    n_bio = np.sum([la.has for la in bio], axis=0)
    pool = np.flatnonzero(n_bio >= 2)
    rng = np.random.default_rng(seed)
    rows = np.sort(rng.choice(pool, size=min(sample, len(pool)), replace=False)) if len(pool) else pool
    base = {int(i): ranked(bio, int(i)) for i in rows}
    out = []
    for la in bio:
        rest = [x for x in bio if x.key != la.key]
        jac, top1, moved, left, n = [], 0, [], 0, 0
        for i in rows:
            i = int(i)
            if not la.has[i] or not base[i]:
                continue
            alt = ranked(rest, i)
            n += 1
            b10, a10 = base[i][:K_TOP], alt[:K_TOP]
            u = set(b10) | set(a10)
            jac.append(len(set(b10) & set(a10)) / len(u))
            top1 += int(not alt or alt[0] != b10[0])
            pos = {j: r for r, j in enumerate(alt)}
            for r, j in enumerate(b10):
                if j in pos:
                    moved.append(abs(pos[j] - r))
                else:
                    left += 1
        out.append({"removed": la.key, "diseases": n, "mean_top_overlap": float(np.mean(jac)) if jac else None,
                    "share_top1_changed": top1 / n if n else None,
                    "median_rank_move": float(np.median(moved)) if moved else None,
                    "top_entries_no_longer_ranked": left, "top_entries_followed": len(moved) + left})
    return {"status": "computed", "method": METHOD, "weights": "equal", "k": K_TOP, "seed": seed,
            "eligible_diseases": len(pool), "sampled": len(rows), "layers": [la.key for la in bio], "rows": out,
            "population": "a row counts the sampled diseases that have data in the removed layer and in at least one "
                          "other biological layer; the same diseases are ranked with and without it"}


def threshold(layers: list[Layer]) -> list[dict]:
    out = []
    for la in layers:
        if la.table is None:
            if evidence_class(la.evidence) == "biological":
                out.append({"layer": la.key, "status": "not available", "reason": "the layer keeps no pair table, only neighbour lists"})
            continue
        cuts = COSINE_THRESHOLDS if la.outside_table == "below_cutoff" else COUNT_THRESHOLDS
        ij = np.array(list(la.table), dtype=np.int64).reshape(-1, 2)
        w = np.array(list(la.table.values()), dtype=np.float64)
        rows = []
        for t in cuts:
            keep = w >= t
            rows.append({"threshold": t, "pairs": int(keep.sum()), "diseases": len(np.unique(ij[keep]))})
        out.append({"layer": la.key, "status": "computed", "measure": "IDF-cosine" if la.outside_table == "below_cutoff" else "shared items",
                    "source_cutoff": la.cutoff, "rows": rows})
    return out


def overlap(layers: list[Layer], synthetic: bool = False, generated: str | None = None, sample: int = SAMPLE) -> dict:
    present = {la.key for la in layers}
    return {"schema": SCHEMA, "ids_digest": ordering_digest(layers[0].ids) if layers else None, "synthetic": synthetic,
            "generated": generated or datetime.now(UTC).isoformat(timespec="seconds"),
            "diseases": len(layers[0].ids) if layers else 0,
            "layers": [{"key": la.key, "label": la.label, "class": evidence_class(la.evidence), "with_data": int(la.has.sum()), "k": la.k}
                       for la in layers],
            "co_coverage": co_coverage(layers), "neighbour_overlap": neighbour_overlap(layers),
            "leave_one_out": leave_one_out(layers, sample), "threshold": threshold(layers),
            "shared_input": [s for s in SHARED_INPUT if set(s["layers"]) <= present],
            "reading": "Overlap between layers is not validation: two layers built from the same records agree by "
                       "construction, and a ranking that does not move when a layer is removed may only mean that the "
                       "layer covers few of these diseases."}


def _f(v, d=2):
    return "n/a" if v is None else f"{v:.{d}f}"


def overlap_md(s: dict) -> str:
    keys = s["co_coverage"]["keys"]
    cc = ["| | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)] + [
        f"| **{k}** | " + " | ".join(f"{v:,}" for v in row) + " |" for k, row in zip(keys, s["co_coverage"]["counts"], strict=True)]
    no = ["| Layer A | Layer B | Diseases in both | Compared | Mean Jaccard | Median Jaccard |", "|---|---|---|---|---|---|"] + [
        f"| {r['a']} | {r['b']} | {r['diseases_in_both']:,} | {r['diseases_compared']:,} | {_f(r['mean_jaccard'])} | {_f(r['median_jaccard'])} |"
        for r in s["neighbour_overlap"]]
    lo = s["leave_one_out"]
    if lo["status"] == "computed":
        lo_t = [(f"Method `{lo['method']}`, equal weights, biological layers only ({', '.join(lo['layers'])}). {lo['sampled']:,} diseases "
                f"sampled (seed {lo['seed']}) from the {lo['eligible_diseases']:,} with at least two biological layers. Top {lo['k']}. "
                f"{lo['population'][0].upper() + lo['population'][1:]}."), "",
                "| Layer removed | Diseases | Mean top-list overlap | Top result changed | Median rank move | Top entries no longer ranked |",
                "|---|---|---|---|---|---|"] + [
            f"| {r['removed']} | {r['diseases']:,} | {_f(r['mean_top_overlap'])} | "
            f"{'n/a' if r['share_top1_changed'] is None else format(r['share_top1_changed'], '.0%')} | {_f(r['median_rank_move'], 1)} | "
            f"{r['top_entries_no_longer_ranked']:,} of {r['top_entries_followed']:,} |" for r in lo["rows"]]
    else:
        lo_t = [f"Not available: {lo['reason']}."]
    th = []
    for t in s["threshold"]:
        if t["status"] != "computed":
            th.append(f"- **{t['layer']}**: not available ({t['reason']}).")
            continue
        th.append(f"- **{t['layer']}** ({t['measure']}, source threshold {t['source_cutoff']}): " + "; ".join(
            f"at {r['threshold']}: {r['pairs']:,} pairs, {r['diseases']:,} diseases" for r in t["rows"]) + ".")
    sh = "\n".join(f"- **{x['layers'][0]}** and **{x['layers'][1]}**: {x['why']}." for x in s["shared_input"]) or "None declared for the layers in this build."
    syn = "\n**Synthetic fixture data: not a result.**\n" if s["synthetic"] else ""
    nl = chr(10)
    return f"""# Layer overlap and leave-one-layer-out

Generated from `reports/v4/overlap.json` ({s["generated"]}) by `dig/v4/overlap.py`. Do not edit by hand.
{syn}
{s["reading"]}

## Layers built from the same records

{sh}

## Diseases with data in both layers

{nl.join(cc)}

## Overlap of neighbour lists, matched diseases only

For each disease with data in both layers, the Jaccard overlap of its two stored neighbour lists, counting only
neighbours that also have data in both layers. "Compared" leaves out diseases with no such neighbour in either list.
Lists hold each layer's top neighbours only, so a low overlap can also come from truncation.

{nl.join(no)}

## Removing one layer

{nl.join(lo_t)}

## Raising a table's threshold

{nl.join(th) or "No layer in this build keeps a pair table."}
"""


def run(log=print) -> dict:
    from . import similarity as sim
    _, layers = sim.load_all()
    s = overlap(layers)
    (REPORTS / "v4" / "overlap.json").write_text(json.dumps(s, indent=1))
    (REPORTS / "v4" / "overlap.md").write_text(overlap_md(s))
    log(f"overlap: {len(layers)} layers, leave-one-out {s['leave_one_out']['status']}")
    return s


if __name__ == "__main__":
    run()
