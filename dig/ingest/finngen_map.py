"""Roadmap R2: FinnGen endpoint -> MONDO, through ICD-10 (`python -m dig.ingest.finngen_map`). LOCAL ONLY output.

A FinnGen endpoint is defined by ICD-10 patterns in the public definition spreadsheet (one per data freeze). MONDO
classes carry ICD-10 cross-references. The mapping joins the two and records how good each join is, so a benchmark
can choose how strict to be:

  exact      a MONDO class carries exactly the endpoint's code (I21 -> a class with ICD10:I21)
  narrower   MONDO only has finer codes (E11 -> classes with E11.2, E11.9); the highest such classes are kept, the
             same rule as dig.v2.comorbidity.icd_to_mondo
  scheme     who: the cross-reference is ICD10WHO, or the code has three characters (identical in WHO and CM)
             cm_subcode: a longer code matched only an ICD10CM cross-reference. Finland uses WHO ICD-10, and CM
             subcodes can differ, so these are less certain.

How a definition row is read (column names as in the DF12 and DF13 files):
- Codes come from HD_ICD_10 (hospital discharge), else COD_ICD_10 (cause of death). Alternatives are separated by
  "|", a leading "%" is dropped, "$!$" means none, and each alternative is a regular expression matched from the
  start of a code written without the dot (D83[8-9] is D83.8 and D83.9).
- An endpoint with no codes of its own takes the union of the endpoints in INCLUDE (followed to any depth).
- Character classes are written out (A7[0-4] is five codes) and each code is mapped on its own, so an endpoint that
  spans several codes is not mistaken for the one code MONDO happens to carry (`unmapped_alternatives`).
- An alternative shorter than three characters ("I", "K8") is a chapter or block and is not mapped.
- Exclusion columns and CONDITIONS are NOT applied. They are flagged (`has_exclusion`, `conditional`) because the
  endpoint is then narrower than its ICD codes say.
- Registry-only endpoints (drug purchase, reimbursement, operation or cancer-registry criteria with no ICD-10
  code) stay unmapped.

The spreadsheets are read with the standard library (an .xlsx is a zip of XML), so no extra dependency is needed.
"""
from __future__ import annotations

import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

import polars as pl

from ..config import PROCESSED, RAW

DEFINITIONS = {"R6": "FINNGEN_ENDPOINTS_DF6_2020-06-08_public.xlsx",
               "R12": "FINNGEN_ENDPOINTS_DF12_Final_2023-05-17_public.xlsx",
               "R13": "FINNGEN_ENDPOINTS_DF13_Final_2025-08-14_public.xlsx"}
DEF_DIR = RAW / "finngen" / "definitions"
OUT = PROCESSED / "finngen"
CODE_COLS = ("HD_ICD_10", "COD_ICD_10")
EXCL_COLS = ("HD_ICD_10_EXCL", "COD_ICD_10_EXCL")
MIN_CODE = 3
_RANK = {("exact", "who"): 0, ("exact", "cm_subcode"): 1, ("narrower", "who"): 2, ("narrower", "cm_subcode"): 3}
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


# ---------------------------------------------------------------- reading the spreadsheet
def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(path: Path) -> list[dict[str, str]]:
    """First worksheet as a list of {header: text}; empty cells are absent."""
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as fh:
                shared = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in ET.parse(fh).getroot().iter(NS + "si")]
        rows: list[dict[int, str]] = []
        with z.open("xl/worksheets/sheet1.xml") as fh:
            for _, row in ET.iterparse(fh):
                if row.tag != NS + "row":
                    continue
                cells: dict[int, str] = {}
                for c in row.iter(NS + "c"):
                    v, t = c.find(NS + "v"), c.get("t")
                    if t == "inlineStr":
                        cells[_col(c.get("r"))] = "".join(x.text or "" for x in c.iter(NS + "t"))
                    elif v is not None and v.text is not None:
                        cells[_col(c.get("r"))] = shared[int(v.text)] if t == "s" else v.text
                rows.append(cells)
                row.clear()
    if not rows:
        return []
    head = rows[0]
    return [{head[i]: v.strip() for i, v in r.items() if i in head and v.strip()} for r in rows[1:]]


def definitions(rows: list[dict[str, str]]) -> dict[str, dict]:
    """NAME -> the fields the mapping uses. Raises if the sheet lacks the columns."""
    seen = {k for r in rows for k in r}
    if "NAME" not in seen or not (set(CODE_COLS) & seen):
        raise ValueError(f"FinnGen definitions: NAME / {CODE_COLS} not found; the sheet has {sorted(seen)[:30]}")
    out = {}
    for r in rows:
        if "NAME" not in r:
            continue
        col = next((c for c in CODE_COLS if alternatives(r.get(c, ""))), None)
        out[r["NAME"]] = {"pattern": r.get(col, "") if col else "", "code_column": col,
                          "include": [x for x in re.split(r"[|]", r.get("INCLUDE", "")) if x],
                          "conditional": bool(r.get("CONDITIONS") or r.get("PRE_CONDITIONS")),
                          "has_exclusion": any(alternatives(r.get(c, "")) for c in EXCL_COLS),
                          "longname": r.get("LONGNAME")}
    return out


# ---------------------------------------------------------------- patterns
def alternatives(pattern: str) -> list[str]:
    """Split a FinnGen ICD pattern into its alternatives; "$!$" and empty pieces are dropped."""
    out = []
    for a in (pattern or "").replace(" ", "").split("|"):
        a = a.lstrip("%")
        if a and "$!$" not in a:
            out.append(a.upper())
    return out


def is_broad(alt: str) -> bool:
    """True when the alternative fixes fewer than three characters (a chapter or a block, not a disease)."""
    return len(re.sub(r"\[[^\]]*\]", "x", alt).replace(".", "")) < MIN_CODE


def expand(alt: str, limit: int = 200) -> list[str]:
    """Write out the character classes of an alternative: A7[0-4] -> A70 ... A74, so that every code is checked on
    its own. An alternative with other regular-expression syntax, or too many expansions, is returned unchanged."""
    parts, out = re.split(r"(\[[^\]]*\])", alt), [""]
    for part in parts:
        if part.startswith("["):
            body, chars = part[1:-1], []
            if body.startswith("^"):
                return [alt]
            i = 0
            while i < len(body):
                if i + 2 < len(body) and body[i + 1] == "-":
                    chars += [chr(c) for c in range(ord(body[i]), ord(body[i + 2]) + 1)]
                    i += 3
                else:
                    chars.append(body[i])
                    i += 1
            out = [o + c for o in out for c in chars]
        else:
            out = [o + part for o in out]
        if len(out) > limit:
            return [alt]
    return out if all(o.isalnum() for o in out) else [alt]


def own_patterns(name: str, defs: dict[str, dict], _seen: frozenset = frozenset()) -> tuple[list[str], str]:
    """(alternatives, via): the endpoint's own codes, else the union over INCLUDE."""
    d = defs.get(name)
    if d is None or name in _seen:
        return [], "none"
    alts = alternatives(d["pattern"])
    if alts:
        return alts, "own"
    got: list[str] = []
    for inc in d["include"]:
        got += own_patterns(inc, defs, _seen | {name})[0]
    return sorted(set(got)), ("include" if got else "none")


# ---------------------------------------------------------------- the mapping
def code_index(xrefs: pl.DataFrame) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """(WHO codes, CM codes) -> MONDO ids, from a (mondo, xref) table with xrefs like ICD10CM:E11.9. Codes lose
    the dot."""
    who: dict[str, set[str]] = defaultdict(set)
    cm: dict[str, set[str]] = defaultdict(set)
    for m, x in xrefs.select("mondo", "xref").iter_rows():
        scheme, _, code = x.partition(":")
        code = code.replace(".", "").upper()
        if scheme == "ICD10WHO":
            who[code].add(m)
        elif scheme == "ICD10CM":
            cm[code].add(m)
    return who, cm


def map_alternative(alt: str, who: dict[str, set[str]], cm: dict[str, set[str]],
                    ancestors: dict[str, set[str]]) -> list[tuple[str, str, str]]:
    """[(mondo, match, scheme)] for one alternative; empty when MONDO has no class for it."""
    try:
        rx = re.compile(alt)
    except re.error:
        return []
    for index, scheme in ((who, "who"), (cm, "cm")):
        exact = {c for c in index if rx.fullmatch(c)}
        if exact:
            return [(m, "exact", "who" if scheme == "who" or all(len(c) == MIN_CODE for c in exact) else "cm_subcode")
                    for m in sorted(set().union(*(index[c] for c in exact)))]
    for index, scheme in ((who, "who"), (cm, "cm")):
        finer = set().union(*(index[c] for c in index if rx.match(c)), set())
        if finer:
            top = {m for m in finer if not (ancestors.get(m, set()) & finer)}
            return [(m, "narrower", "who" if scheme == "who" else "cm_subcode") for m in sorted(top)]
    return []


def map_endpoints(defs: dict[str, dict], who: dict[str, set[str]], cm: dict[str, set[str]],
                  ancestors: dict[str, set[str]], names: list[str] | None = None) -> tuple[pl.DataFrame, dict]:
    """One row per (endpoint, MONDO class), and the count of endpoints by outcome."""
    rows, why = [], defaultdict(int)
    for name in (names if names is not None else sorted(defs)):
        alts, via = own_patterns(name, defs)
        if name not in defs:
            why["not_in_definitions"] += 1
            continue
        if not alts:
            why["no_icd10_code"] += 1
            continue
        kept = [a for a in alts if not is_broad(a)]
        narrow = sorted({e for a in kept for e in expand(a)})
        dropped = len(kept) < len(alts)
        if not narrow:
            why["chapter_or_block_only"] += 1
            continue
        hits: dict[str, tuple[str, str]] = {}
        unmapped = 0
        for a in narrow:
            got = map_alternative(a, who, cm, ancestors)
            unmapped += not got
            for m, match, scheme in got:
                old = hits.get(m)
                if old is None or _RANK[match, scheme] < _RANK[old]:
                    hits[m] = (match, scheme)
        if not hits:
            why["no_mondo_class"] += 1
            continue
        d = defs[name]
        kind = "exact" if all(v[0] == "exact" for v in hits.values()) else "narrower"
        why[f"mapped_{kind}"] += 1
        rows += [(name, m, match, scheme, via, len(narrow), len(hits), d["conditional"], d["has_exclusion"],
                  dropped, unmapped) for m, (match, scheme) in sorted(hits.items())]
    schema = {"phenocode": pl.Utf8, "mondo": pl.Utf8, "match": pl.Utf8, "scheme": pl.Utf8, "via": pl.Utf8,
              "n_alternatives": pl.Int64, "n_mondo": pl.Int64, "conditional": pl.Boolean, "has_exclusion": pl.Boolean,
              "dropped_broad_alternative": pl.Boolean, "unmapped_alternatives": pl.Int64}
    return pl.DataFrame(rows, schema=schema, orient="row"), dict(sorted(why.items()))


def changed_definitions(old: dict[str, dict], new: dict[str, dict]) -> set[str]:
    """Endpoints in both freezes whose ICD-10 alternatives differ: a gene that looks new for them may only reflect
    the changed definition."""
    return {n for n in set(old) & set(new) if own_patterns(n, old)[0] != own_patterns(n, new)[0]}


def strict(mapping: pl.DataFrame, since: str | None = None) -> pl.DataFrame:
    """The subset fit for labels: one endpoint to one MONDO class, exact code, a WHO-compatible cross-reference,
    its own codes, every alternative mapped, no exclusions or conditions and, with `since`, an ICD-10 definition
    that is the same as in that older release (column `changed_since_<release>`)."""
    ok = ((pl.col("match") == "exact") & (pl.col("scheme") == "who") & (pl.col("via") == "own") & (pl.col("n_mondo") == 1)
          & ~pl.col("conditional") & ~pl.col("has_exclusion") & ~pl.col("dropped_broad_alternative")
          & (pl.col("unmapped_alternatives") == 0))
    if since is not None:
        ok = ok & ~pl.col(f"changed_since_{since}")
    return mapping.filter(ok)


def mondo_icd_xrefs() -> pl.DataFrame:
    return (pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "xrefs"]).explode("xrefs").drop_nulls()
            .filter(pl.col("xrefs").str.contains(r"^ICD10(CM|WHO):")).rename({"id": "mondo", "xrefs": "xref"}))


def run() -> dict:
    from ..netsci import common as nc
    who, cm = code_index(mondo_icd_xrefs())
    anc = nc.ancestors()
    defs = {r: definitions(read_xlsx(DEF_DIR / f)) for r, f in DEFINITIONS.items() if (DEF_DIR / f).exists()}
    if not defs:
        raise FileNotFoundError("no FinnGen definition spreadsheet; run `make fetch-r2`")
    ep = pl.read_parquet(OUT / "endpoints.parquet")
    rels = list(defs)
    latest = rels[-1]
    changed = {r: changed_definitions(defs[r], defs[latest]) for r in rels[:-1]}
    in_old = {r: set(defs[r]) for r in rels[:-1]}
    parts, summary = [], {"local_only": True, "icd10_codes_in_mondo": {"who": len(who), "cm": len(cm)},
                          "definitions_changed": {f"{r}_to_{latest}": len(c) for r, c in changed.items()}}
    for rel, d in defs.items():
        names = sorted(ep.filter(pl.col("release") == rel)["phenocode"].to_list())
        m, why = map_endpoints(d, who, cm, anc, names)
        # an endpoint that did not exist in the older definitions counts as changed
        m = m.with_columns(pl.lit(rel).alias("release"),
                           *[(pl.col("phenocode").is_in(sorted(c)) | ~pl.col("phenocode").is_in(sorted(in_old[r])))
                             .alias(f"changed_since_{r}") for r, c in changed.items()])
        parts.append(m)
        summary[rel] = {"endpoints_in_manifest": len(names), "outcome": why,
                        "endpoint_mondo_rows": m.height, "mondo_classes": m["mondo"].n_unique(),
                        "strict_endpoints": strict(m)["phenocode"].n_unique()}
        if rel == latest:
            summary[rel]["strict_endpoints_unchanged_since"] = {r: strict(m, r)["phenocode"].n_unique() for r in changed}
    out = pl.concat(parts)
    out.write_parquet(OUT / "endpoint_mondo.parquet")
    (PROCESSED / "finngen_map.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
