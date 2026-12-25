"""Hypothesis dossiers for the app: web/public/data/v3/hypotheses_dossier.json.gz (schema dig-dossier/1).

One compact row per drug-disease hypothesis, built by `dig.provenance.dossier` with `local=False`, so nothing derived
from a trial record is read or written: the trials block is the same fixed note for every hypothesis. Sentences that
repeat (assumptions, limitations, notes) are stored once and referred to by index.

Inputs are committed tables only, so this runs on a fresh clone:
  predictions/drug_repurposing_hypotheses_v3_signed.parquet        proximity z on up to four networks, direction label
  predictions/drug_repurposing_hypotheses_fulltargets.parquet      the larger set the hypotheses page lists
  predictions/drug_repurposing_hypotheses_v3_ensemble.parquet      optional (Phase 5e; absent until it has run)

The two sets hold different hypotheses. `reconciliation` gives the counts by id (`drug|disease`), and each row says
which table it came from. A hypothesis only in the full-targets table was never run on the four networks: its network
line reads "not assessed", which is different from "assessed and not supported". Never divide a count from one set by
the size of the other (dig.provenance.ratio_across_sets refuses to).

Prior attention is not repeated here: the page reads it from v3/hypotheses_novelty.json.gz.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from . import provenance as pv
from .config import PREDICTIONS
from .web_entities import OUT, _w

SCHEMA = "dig-dossier/1"
SIGNED = PREDICTIONS / "drug_repurposing_hypotheses_v3_signed.parquet"
FULL = PREDICTIONS / "drug_repurposing_hypotheses_fulltargets.parquet"
ENSEMBLE = PREDICTIONS / "drug_repurposing_hypotheses_v3_ensemble.parquet"
COLS = ["drug", "disease", "claim", "set", "method", "assumptions", "for", "against", "counter", "nets", "netText", "limits"]
STATUS_CODE = {"found": "f", "none_found": "n", "unassessed": "u"}
NET_CODE = {"assessed": "a", "unavailable": "x", "unknown": "?"}


def _val(v):
    return None if pv.is_unknown(v) else (round(v, 3) if isinstance(v, float) else v)


def _intern(table: list, item) -> int:
    key = json.dumps(item, sort_keys=True)
    for i, x in enumerate(table):
        if json.dumps(x, sort_keys=True) == key:
            return i
    table.append(item)
    return len(table) - 1


def dossier_payload(tables: list[tuple[str, list[dict]]], synthetic: bool = False, generated: str | None = None,
                    change_history: list[dict] | None = None) -> dict:
    """`tables`: (set name, hypothesis rows) in order of preference; a hypothesis in several sets takes the first."""
    methods, assumption_sets, limits = [], [], []
    notes = {"for": {}, "against": {}}
    rows, seen, trials, label = [], set(), None, pv.LABEL
    sets = {name: {pv.hypothesis_id(r) for r in rs} for name, rs in tables}
    for name, rs in tables:
        for r in rs:
            hid = pv.hypothesis_id(r)
            if hid in seen:
                continue
            seen.add(hid)
            d = pv.dossier(r, local=False, change_history=change_history)
            if not d["shippable"] or d["trials"].get("shown"):
                raise ValueError(f"{hid}: a dossier for the web must be shippable and show no trial record")
            trials = trials or d["trials"]
            if d["trials"] != trials:
                raise ValueError(f"{hid}: the trials block differs between hypotheses, so it could reveal a trial")
            ev_for, ev_against = {}, {}
            for e in d["evidence_for"]:
                notes["for"][e["kind"]] = e["note"]
                if e["kind"] != "supporting_paths":
                    ev_for[e["kind"]] = _val(e["value"])
                else:
                    ev_for[e["kind"]] = e["status"] == "available"        # shown on the card, not repeated here
            for e in d["evidence_against"]:
                notes["against"][e["kind"]] = e["note"]
                det = e["detail"] if isinstance(e["detail"], str) and not pv.is_unknown(e["detail"]) else None
                ev_against[e["kind"]] = [STATUS_CODE[e["status"]], det]
            n = d["networks"]
            rows.append([d["drug"], d["disease"], d["claim"]["id"], name, _intern(methods, d["method"]),
                         _intern(assumption_sets, d["assumptions"]), ev_for, ev_against, d["counter_evidence"]["text"],
                         [[NET_CODE[p["status"]], _val(p["z"])] for p in n["per_network"]], n["text"],
                         [_intern(limits, s) for s in d["limitations"]]])
    names = [name for name, _ in tables]
    rec = None
    if len(names) >= 2:
        r = pv.reconcile_sets(sets[names[0]], sets[names[1]])
        rec = {"sets": names[:2], "sizes": [r["original"], r["expanded"]], "in_both": r["matched"],
               "only_first": r["only_original"], "only_second": r["only_expanded"],
               "note": "The two sets hold different hypotheses. Counts from one are not shares of the other."}
    return {"schema": SCHEMA, "claim_schema": pv.SCHEMA, "synthetic": synthetic,
            "generated": generated or datetime.now(UTC).isoformat(timespec="seconds"), "label": label,
            "networks": list(pv.NETWORKS), "methods": methods, "assumption_sets": assumption_sets, "limitations": limits,
            "notes": notes, "trials": trials, "sets": {n: len(sets[n]) for n in names}, "reconciliation": rec,
            "change_history": change_history or "unknown",
            "status_codes": {v: k for k, v in STATUS_CODE.items()}, "network_codes": {v: k for k, v in NET_CODE.items()},
            "cols": COLS, "rows": rows}


def _rows(p: Path, extra: pl.DataFrame | None = None) -> list[dict]:
    df = pl.read_parquet(p)
    if extra is not None:
        keep = [c for c in extra.columns if c in ("drug", "disease") or c not in df.columns]
        df = df.join(extra.select(keep), on=["drug", "disease"], how="left")
    return df.to_dicts()


def run(log=print) -> dict:
    if not SIGNED.exists() and not FULL.exists():
        raise FileNotFoundError("no hypothesis table under predictions/")
    ens = pl.read_parquet(ENSEMBLE) if ENSEMBLE.exists() else None
    tables = [(n, _rows(p, ens)) for n, p in (("networks", SIGNED), ("full_targets", FULL)) if p.exists()]
    payload = dossier_payload(tables)
    size = _w(OUT / "v3" / "hypotheses_dossier.json.gz", payload)
    log(f"dossiers: {len(payload['rows']):,} hypotheses, {size:,} bytes, reconciliation {payload['reconciliation']}")
    return payload


def fixture(out: Path) -> dict:
    """Synthetic dossiers for the four hypotheses of web/e2e/fixtures/v2__hypotheses_full.json. Not results."""
    base = {"method": "Guney 2016 network proximity (closest, z vs degree-matched null)", "approved_in_lineage": False}
    a = [{**base, "drug": "CHEMBL9990001", "disease": "MONDO:9990001", "z": -3.1, "n_targets": 3, "in_trials": False,
          "z_string": -3.1, "z_huri": None, "z_bioplex": -2.2, "z_consensus": None, "n_networks_tested": 2, "n_networks_supporting": 2,
          "direction_label": "direction_unknown", "contraindicated_in_lineage": False},
         {**base, "drug": "CHEMBL9990002", "disease": "MONDO:9990001", "z": -2.6, "n_targets": 2, "in_trials": True,
          "z_string": -2.6, "z_huri": -0.4, "z_bioplex": -2.1, "z_consensus": -0.2, "n_networks_tested": 4, "n_networks_supporting": 2,
          "direction_label": "likely_harmful", "contraindicated_in_lineage": True}]
    b = [{**base, "drug": "CHEMBL9990002", "disease": "MONDO:9990001", "z": -3.5, "n_targets": 4, "in_trials": True},
         {**base, "drug": "CHEMBL9990003", "disease": "MONDO:9990002", "z": -3.0, "n_targets": 3, "in_trials": False}]
    p = dossier_payload([("networks", a), ("full_targets", b)], synthetic=True, generated="2026-01-01T00:00:00+00:00")
    (out / "v3__hypotheses_dossier.json").write_text(json.dumps(p, indent=1))
    return p


if __name__ == "__main__":
    run()


EVIDENCE_SCHEMA = "dig-evidence-set/1"


def evidence_payload(items: list[tuple[pv.Claim, list[pv.Evidence]]], synthetic: bool = False, generated: str | None = None,
                     titles: dict[str, str] | None = None) -> dict:
    """Claim-level evidence summaries for the evidence drawer (v3/evidence.json.gz). Each is `provenance.summarise`
    with `shippable_only=True`, so a local-only record contributes a withheld count and nothing else. A summary that
    is still not shippable is refused."""
    out = []
    for claim, ev in items:
        s = pv.summarise(claim, ev, shippable_only=True)
        if not s["shippable"]:
            raise ValueError(f"{claim.id}: the summary holds a local-only record and cannot be exported")
        out.append({"title": (titles or {}).get(claim.id), **s})
    return {"schema": EVIDENCE_SCHEMA, "claim_schema": pv.SCHEMA, "synthetic": synthetic,
            "generated": generated or datetime.now(UTC).isoformat(timespec="seconds"), "claims": out}


def evidence_fixture(out: Path, cases: Path) -> dict:
    """Synthetic evidence summaries from tests/fixtures/provenance_cases.json, one claim per case. Not results."""
    fix = json.loads(cases.read_text(encoding="utf-8"))
    items, titles = [], {}
    for name, c in fix["cases"].items():
        base = fix["claims"][c["claim"]]
        claim = pv.Claim(**{**base, "context": {**(base.get("context") or {}), "case": name}}, version="synthetic-1")
        ev = [pv.Evidence(claim_id=claim.id, **e) for e in c["evidence"]]
        items.append((pv.with_evidence(claim, ev), ev))
        titles[claim.id] = name.replace("_", " ")
    p = evidence_payload(items, synthetic=True, generated="2026-01-01T00:00:00+00:00", titles=titles)
    (out / "v3__evidence.json").write_text(json.dumps(p, indent=1))
    return p
