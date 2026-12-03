"""v3 Phase 5f: clinical-trial labels from ClinicalTrials.gov (API v2 bulk JSON export; NLM; local use only).

Streams the zip member by member (one JSON per study) and keeps, for interventional drug/biological trials:
NCT id, max phase, overall status, why_stopped, start year, condition MeSH ids (CT.gov's derived condition browse),
intervention names. Conditions map to MONDO through MONDO's MeSH cross-references (exact id); interventions map to
ChEMBL parent ids through Open Targets 26.09 drug names, synonyms and trade names (exact, case-insensitive).

why_stopped is classified by keyword rules (efficacy, safety, business, enrolment, other; first match in that
order of precedence). A drug-disease pair is a HARD NEGATIVE when a phase >= 2 trial was terminated, suspended or
withdrawn for efficacy and the pair never reached phase >= 3 / approval in Open Targets 26.09 indications. Hard
negatives are used only in evaluation and as counter-evidence on hypothesis cards; they never become graph edges.
Nothing from this module is written to web/public/data or docs/ (licence not yet confirmed for redistribution).
"""
from __future__ import annotations

import json
import re
import time
import zipfile
from collections import Counter

import numpy as np
import polars as pl

from ..config import FIGURES, PROCESSED, RAW
from ..eval.common import write_json
from ..eval.metrics import auroc, rank_percentile

ZIP = RAW / "clinicaltrials_gov" / "ctg-studies.json.zip"
OUT = PROCESSED / "v3_trials.parquet"
PAIRS = PROCESSED / "v3_trial_pairs.parquet"
PHASE = {"EARLY_PHASE1": 0.5, "PHASE1": 1.0, "PHASE2": 2.0, "PHASE3": 3.0, "PHASE4": 4.0}
STOPPED = {"TERMINATED", "SUSPENDED", "WITHDRAWN"}
RULES = [  # (category, regex); precedence = list order
    ("efficacy", (r"futil|lack of (?:efficacy|benefit|response)|no (?:efficacy|benefit)|ineffect|did not meet|not meet (?:the |its )?primary|"
                 r"insufficient (?:efficacy|activity|response)|interim analysis|unlikely to (?:meet|achieve|demonstrate|show)|negative (?:results|outcome)|efficacy|efficien|results did not|no reason to continue")),
    ("safety", r"safety|adverse|toxicit|side effect|death|serious|harm|risk"),
    ("business", r"business|corporate|fund|sponsor|strateg|commercial|financ|company|portfolio|priorit|budget|drug supply|acqui"),
    ("enrolment", r"enrol|enroll|accru|recruit|participants|subjects|patients? (?:were|was) not"),
]


def classify(why: str | None) -> str | None:
    if not why or not why.strip():
        return None
    w = why.lower()
    for cat, rx in RULES:
        if re.search(rx, w):
            return cat
    return "other"


def _study(js: dict) -> dict | None:
    p = js.get("protocolSection", {})
    des = p.get("designModule", {})
    if des.get("studyType") != "INTERVENTIONAL":
        return None
    iv = [x for x in p.get("armsInterventionsModule", {}).get("interventions", []) if x.get("type") in ("DRUG", "BIOLOGICAL")]
    if not iv:
        return None
    st = p.get("statusModule", {})
    phases = [PHASE[x] for x in des.get("phases", []) if x in PHASE]
    cond = js.get("derivedSection", {}).get("conditionBrowseModule", {}).get("meshes", [])
    start = (st.get("startDateStruct") or {}).get("date", "")
    return {"nct": p.get("identificationModule", {}).get("nctId"), "phase": max(phases) if phases else None,
            "status": st.get("overallStatus"), "why_stopped": st.get("whyStopped"),
            "start_year": int(start[:4]) if start[:4].isdigit() else None,
            "condition_mesh": [f"MESH:{c['id']}" for c in cond if c.get("id")],
            "interventions": sorted({n for x in iv for n in [x.get("name"), *(x.get("otherNames") or [])] if n})}


def parse() -> pl.DataFrame:
    """Stream the bulk zip once; cache the trimmed table."""
    if OUT.exists():
        return pl.read_parquet(OUT)
    rows = []
    with zipfile.ZipFile(ZIP) as z:
        for name in z.namelist():
            if name.endswith(".json"):
                s = _study(json.loads(z.read(name)))
                if s:
                    rows.append(s)
    df = pl.DataFrame(rows, schema={"nct": pl.String, "phase": pl.Float64, "status": pl.String, "why_stopped": pl.String,
                                    "start_year": pl.Int32, "condition_mesh": pl.List(pl.String), "interventions": pl.List(pl.String)})
    df = df.with_columns(pl.col("why_stopped").map_elements(classify, return_dtype=pl.String).alias("stop_category"))
    df.write_parquet(OUT)
    return df


def _clean(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\(.*?\)|\[.*?\]", "", name)).strip().lower()


def pairs(df: pl.DataFrame) -> pl.DataFrame:
    """Trial x (MONDO disease, ChEMBL drug) rows."""
    from .perturbation import _chembl_maps
    _, nm = _chembl_maps()
    x = pl.read_parquet(PROCESSED / "xref_index.parquet").filter(pl.col("prefix") == "MESH")
    mesh = {}
    for _, xr, m in x.iter_rows():
        mesh.setdefault(xr, set()).add(m)
    out = []
    for r in df.iter_rows(named=True):
        ds = {m for c in r["condition_mesh"] for m in mesh.get(c, ())}
        dr = {nm.get(_clean(n)) or nm.get(n.lower()) for n in r["interventions"]} - {None}
        for d in ds:
            for g in dr:
                out.append((r["nct"], d, g, r["phase"], r["status"], r["stop_category"], r["start_year"]))
    return pl.DataFrame(out, schema=["nct", "disease", "drug", "phase", "status", "stop_category", "start_year"], orient="row")


def hard_negatives(p: pl.DataFrame | None = None) -> pl.DataFrame:
    """(disease, drug) stopped for efficacy at phase >= 2, never reaching phase >= 3 / approval in OT 26.09."""
    from ..eval.splits import LATE_PHASE, indication_pairs
    p = p if p is not None else pl.read_parquet(PAIRS)
    late = (indication_pairs("26.09").filter(pl.col("phase") >= LATE_PHASE).rename({"mondo": "disease"})
            .select("disease", "drug").unique())
    neg = (p.filter(pl.col("status").is_in(list(STOPPED)) & (pl.col("stop_category") == "efficacy") & (pl.col("phase") >= 2))
             .group_by("disease", "drug").agg(pl.col("nct").unique().alias("trials"), pl.col("phase").max()))
    return neg.join(late, on=["disease", "drug"], how="anti")


def hard_negative_auroc(split, S: np.ndarray, neg: pl.DataFrame) -> dict:
    """Pooled AUROC of held-out positives vs failed-for-efficacy pairs, on per-disease rank percentiles (so the
    disease's own score scale does not matter). Only evaluated diseases and split candidates."""
    col = {c: j for j, c in enumerate(split.candidates)}
    row = {d: i for i, d in enumerate(split.diseases)}
    negs = [(row[d], col[g]) for d, g in neg.select("disease", "drug").iter_rows() if d in row and g in col]
    if len(negs) < 10:
        return {"negatives": len(negs), "auroc": None}
    P = np.vstack([rank_percentile(S[i]) for i in range(len(split.diseases))])
    pos = [(i, j) for d, i in row.items() for j in split.test[d]]
    negs = [x for x in negs if x[1] not in split.test[split.diseases[x[0]]]]
    s = np.r_[[P[i, j] for i, j in pos], [P[i, j] for i, j in negs]]
    y = np.r_[np.ones(len(pos)), np.zeros(len(negs))]
    return {"positives": len(pos), "negatives": len(negs), "auroc": auroc(s, y)}


def run() -> dict:
    t0 = time.time()
    df = parse()
    p = pairs(df)
    p.write_parquet(PAIRS)
    neg = hard_negatives(p)
    stopped = df.filter(pl.col("status").is_in(list(STOPPED)))
    stats = {"studies_interventional_drug": df.height,
             "with_phase": int(df["phase"].is_not_null().sum()),
             "status": dict(Counter(df["status"].to_list()).most_common(8)),
             "stopped": stopped.height, "stopped_with_reason": int(stopped["why_stopped"].is_not_null().sum()),
             "stop_category": {k or "none": v for k, v in Counter(stopped["stop_category"].to_list()).most_common()},
             "mapped": {"trials_with_pair": p["nct"].n_unique(), "pairs": p.select("disease", "drug").unique().height,
                        "diseases": p["disease"].n_unique(), "drugs": p["drug"].n_unique()},
             "hard_negatives": {"pairs": neg.height, "diseases": neg["disease"].n_unique(), "drugs": neg["drug"].n_unique()},
             "seconds": round(time.time() - t0, 1)}
    write_json("trials", stats)
    figure(stats)
    from .index import trials_md
    trials_md(stats)
    return stats


def figure(s: dict) -> None:
    from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
    sc = s["stop_category"]
    ks = [k for k in ("efficacy", "safety", "business", "enrolment", "other", "none") if k in sc]
    fig, ax = new_fig(1, 1, size=(7, 3.2))
    ax.barh(ks[::-1], [sc[k] for k in ks[::-1]], color=[CATEGORICAL[i % 8] for i in range(len(ks))])
    for i, k in enumerate(ks[::-1]):
        ax.text(sc[k], i, f" {sc[k]:,}", va="center", fontsize=8, color=TEXT)
    ax.set_xlabel("stopped interventional drug trials", color=TEXT)
    ax.set_title("Why trials stop (ClinicalTrials.gov why_stopped, keyword rules)", fontsize=10)
    finish(fig, FIGURES / "v3_trials.png", "ClinicalTrials.gov API v2 bulk export (NLM); local use only.")


if __name__ == "__main__":
    print(json.dumps(run(), indent=1, default=str))
