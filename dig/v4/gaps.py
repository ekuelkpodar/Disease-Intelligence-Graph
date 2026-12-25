"""Research gaps: where the layers have data, where they do not, and how much has been published, disease by disease.

This is a description of coverage, not a ranking and not a score. Two things are kept apart on purpose:

  research attention   papers that mention the disease (PubTator3, from reports/v2/attention.parquet)
  evidence coverage    which similarity layers hold any input for the disease, by evidence class

A disease with few papers is not thereby novel, and a disease with no mapped paper count is not thereby unstudied:
a count of 0 here means that no PubTator concept was mapped to the MONDO class (a mapping gap), and the file says so
with a separate "no mapped count" group. Coverage "unknown" is kept apart from "absent" (dig/multiplex/layers.py).

What this build cannot say is listed under `not_available` with the reason, never filled in:
  source diversity by database   needs the assembled graph's per-edge sources (data/graph)
  age of evidence                the layers carry no observation or publication dates

Output: `gaps_payload()` is the web file (v4/gaps.json.gz, schema dig-gaps/1): one row per disease in the bundle's
disease order, so every aggregate the page shows can be opened into the diseases behind it. `summary()` is the
report (reports/v4/gaps.json), from which `gaps_md` writes reports/v4/gaps.md.

Constants are fixed here and not tuned: PAPER_BINS are powers of ten.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np
import polars as pl

from ..config import REPORTS
from ..digest import ordering_digest
from ..multiplex.layers import Layer, evidence_class

SCHEMA = "dig-gaps/1"
PAPER_BINS = (1, 10, 100, 1000, 10000)          # lower edges; a count of 0 is its own group ("no mapped count")
ATTENTION = REPORTS / "v2" / "attention.parquet"
NOT_AVAILABLE = [
    {"what": "source diversity by database",
     "reason": "needs the per-edge sources of the assembled graph, which this build did not have; the number of "
               "biological layers with data is shown instead and is a weaker thing"},
    {"what": "age of evidence",
     "reason": "the similarity layers carry no observation or publication dates, so nothing can be said about how old "
               "the evidence is"},
]
READING = ("Attention and coverage are different things. Few papers is not proof of novelty, no mapped paper count is "
           "not proof that a disease is unstudied, and a layer with data is not evidence strength.")


def paper_bin(n: int) -> int:
    """0 = no mapped count; k >= 1 = at least PAPER_BINS[k - 1] papers and fewer than the next edge."""
    return int(np.searchsorted(PAPER_BINS, n, side="right")) if n > 0 else 0


def bin_labels() -> list[str]:
    out = ["no mapped count"]
    for i, lo in enumerate(PAPER_BINS):
        out.append(f"{lo:,} to {PAPER_BINS[i + 1] - 1:,}" if i + 1 < len(PAPER_BINS) else f"{lo:,} or more")
    return out


def gaps_payload(ids: list[str], family: list[str | None], layers: list[Layer], attention: pl.DataFrame | None,
                 synthetic: bool = False, generated: str | None = None) -> dict:
    """`attention`: columns id, papers, genes, concept_shared (others ignored), or None when the table is missing: the
    attention part is then "not available" and no count is invented."""
    for la in layers:
        if la.ids != ids:
            raise ValueError(f"{la.key} was built on a different disease order")
    out = {"schema": SCHEMA, "ids_digest": ordering_digest(ids), "synthetic": synthetic,
           "generated": generated or datetime.now(UTC).isoformat(timespec="seconds"), "diseases": len(ids),
           "layers": [{"key": la.key, "label": la.label, "evidence": la.evidence, "class": evidence_class(la.evidence),
                       "absent_means": la.absent_means, "has": "".join("1" if h else "0" for h in la.has),
                       "with_data": int(la.has.sum())} for la in layers],
           "paper_bins": bin_labels(), "not_available": NOT_AVAILABLE, "reading": READING}
    out["family"] = family
    if attention is None:
        out["attention"] = {"status": "not available", "reason": "reports/v2/attention.parquet is not part of this build"}
        return out
    a = attention.select("id", "papers", "genes", "concept_shared").unique("id")
    t = pl.DataFrame({"id": ids}).join(a, on="id", how="left")
    unmatched = int(t["papers"].is_null().sum())
    papers = t["papers"].fill_null(0).to_list()
    out["attention"] = {
        "status": "available", "source": "PubTator3 disease annotations (NCBI), MeSH/OMIM mapped to MONDO",
        "papers": papers, "bin": [paper_bin(int(p)) for p in papers],
        "genes": t["genes"].fill_null(0).to_list(),
        "shared": "".join("1" if x else "0" for x in t["concept_shared"].fill_null(False).to_list()),
        "denominators": {"diseases": len(ids), "with_a_mapped_count": int(sum(p > 0 for p in papers)),
                         "no_mapped_count": int(sum(p == 0 for p in papers)), "not_in_attention_table": unmatched,
                         "count_shared_with_another_disease": int(t["concept_shared"].fill_null(False).sum())},
        "notes": ["A count of 0 means no PubTator concept is mapped to this MONDO class: a mapping gap, not a measured zero.",
                  "A shared count belongs to a concept that several MONDO classes map to, so it over-counts each of them.",
                  "Gene counts are curated causal and GWAS (L2G >= 0.5) genes from the v2 attention analysis."]}
    return out


def summary(payload: dict) -> dict:
    """Aggregates by disease family, with every denominator: the report's numbers."""
    fam = payload.get("family") or [None] * payload["diseases"]
    att = payload["attention"]
    bio = [la for la in payload["layers"] if la["class"] == "biological"]
    n_bio = np.zeros(payload["diseases"], dtype=int)
    for la in bio:
        n_bio += np.frombuffer(la["has"].encode(), dtype=np.uint8) - 48
    rows = []
    for f in sorted({x or "uncategorised" for x in fam}):
        idx = np.array([i for i, x in enumerate(fam) if (x or "uncategorised") == f])
        r = {"family": f, "diseases": len(idx), "with_no_biological_layer": int((n_bio[idx] == 0).sum()),
             "with_all_biological_layers": int((n_bio[idx] == len(bio)).sum()) if bio else 0,
             "by_layer": {la["key"]: int(sum(la["has"][i] == "1" for i in idx)) for la in payload["layers"]}}
        if att["status"] == "available":
            p = np.array(att["papers"])[idx]
            r |= {"no_mapped_paper_count": int((p == 0).sum()),
                  "median_papers_among_counted": float(np.median(p[p > 0])) if (p > 0).any() else None}
        rows.append(r)
    return {"schema": SCHEMA, "generated": payload["generated"], "synthetic": payload["synthetic"], "diseases": payload["diseases"],
            "biological_layers": [la["key"] for la in bio],
            "layers": [{k: la[k] for k in ("key", "label", "evidence", "class", "absent_means", "with_data")} for la in payload["layers"]],
            "attention": {k: v for k, v in att.items() if k in ("status", "reason", "source", "denominators", "notes")},
            "by_number_of_biological_layers": {str(k): int((n_bio == k).sum()) for k in range(len(bio) + 1)},
            "families": rows, "not_available": payload["not_available"], "reading": payload["reading"]}


def gaps_md(s: dict) -> str:
    """Generated from reports/v4/gaps.json only."""
    att = s["attention"]
    head = ["Family", "Diseases", "No biological layer", "All biological layers"] + (
        ["No mapped paper count", "Median papers (counted only)"] if att["status"] == "available" else [])
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in s["families"]:
        row = [r["family"].replace("_", " "), f"{r['diseases']:,}", f"{r['with_no_biological_layer']:,}", f"{r['with_all_biological_layers']:,}"]
        if att["status"] == "available":
            m = r["median_papers_among_counted"]
            row += [f"{r['no_mapped_paper_count']:,}", "none counted" if m is None else f"{m:,.0f}"]
        lines.append("| " + " | ".join(row) + " |")
    lay = ["| Layer | Class | Diseases with data | A disease without data means |", "|---|---|---|---|"] + [
        f"| {la['key']} | {la['class']} | {la['with_data']:,} | {'no input' if la['absent_means'] == 'absent' else 'not known (no input, or nothing above the table threshold)'} |"
        for la in s["layers"]]
    dist = ", ".join(f"{k} layers: {v:,}" for k, v in s["by_number_of_biological_layers"].items())
    den = att.get("denominators") or {}
    a = (f"Of {den['diseases']:,} diseases, {den['with_a_mapped_count']:,} have a mapped paper count and "
         f"{den['no_mapped_count']:,} have none; {den['count_shared_with_another_disease']:,} share their count with another "
         f"MONDO class. " + " ".join(att["notes"])) if att["status"] == "available" else f"Not available: {att['reason']}."
    na = "\n".join(f"- **{x['what']}**: {x['reason']}." for x in s["not_available"])
    syn = "\n**Synthetic fixture data: not a result.**\n" if s["synthetic"] else ""
    return f"""# Research gaps: coverage and attention by disease family

Generated from `reports/v4/gaps.json` ({s["generated"]}) by `dig/v4/gaps.py`. Do not edit by hand.
{syn}
{s["reading"]}

## Layers

{chr(10).join(lay)}

Diseases by number of biological layers with data ({len(s["biological_layers"])} biological layers: {", ".join(s["biological_layers"]) or "none"}): {dist}.

## Publication attention

{a}

## By disease family

Each row's denominator is the number of diseases in the family. The median counts only diseases that have a mapped
paper count.

{chr(10).join(lines)}

## Not available in this build

{na}
"""


def run(log=print) -> dict:
    """Real run on this machine's layers and the committed attention table; writes reports/v4/gaps.json and gaps.md."""
    from . import similarity as sim
    from . import truth
    d = truth.diseases()
    ids, layers = sim.load_all()
    if d["id"].to_list() != ids:
        raise ValueError("the disease table and the layers disagree on the disease order")
    att = pl.read_parquet(ATTENTION) if ATTENTION.exists() else None
    payload = gaps_payload(ids, d["top_category"].to_list(), layers, att)
    s = summary(payload)
    out = REPORTS / "v4"
    (out / "gaps.json").write_text(json.dumps(s, indent=1))
    (out / "gaps.md").write_text(gaps_md(s))
    log(f"gaps: {s['diseases']:,} diseases, {len(s['families'])} families, attention {s['attention']['status']}")
    return payload


if __name__ == "__main__":
    run()
