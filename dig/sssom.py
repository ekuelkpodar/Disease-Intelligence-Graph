"""Roadmap R8 item 1: the project's disease cross-reference mappings as SSSOM files (`python -m dig.sssom`).

SSSOM (Simple Standard for Sharing Ontological Mappings) is a TSV table with a commented YAML header. One file is
written per mapping set, under reports/mappings/:

  icd10_mondo.sssom.tsv   3-character ICD-10 codes of the comorbidity data -> MONDO (reports/v2/icd10_mondo_map.parquet,
                          committed, so this file is written on a fresh clone)
  mondo_xref.sssom.tsv    MONDO -> other vocabularies: the one-to-one equivalence index every ingest uses
                          (data/processed/xref_index.parquet; needs the data)
  efo_mondo_ot.sssom.tsv  EFO -> MONDO bridge read from the Open Targets disease index
                          (data/processed/xref_bridge_ot.parquet; needs the data)

What each predicate means here, and what it does not:

  * `mondo_xref`: every row is a MONDO cross-reference tagged MONDO:equivalentTo that is one-to-one in both directions
    after dig/backbone.py's filter. Written as skos:exactMatch. Equivalence xrefs that are one-to-many are NOT in the
    file, so it is a subset of MONDO's own mappings, not a replacement for them.
  * `icd10_mondo`, match "exact": a MONDO class carries this code as a cross-reference. The kind of cross-reference
    (equivalent, related, unqualified) was not kept when the table was made, so the row is written as
    oboInOwl:hasDbXref, not skos:exactMatch. When the equivalence index is available, rows it confirms are upgraded to
    skos:exactMatch and counted.
  * `icd10_mondo`, match "narrower": no MONDO class carries the 3-character code, but classes carry finer codes
    (E11.x for E11). Written as skos:narrowMatch (the MONDO class is narrower than the code). It rests on the same
    unqualified cross-references, so read it as "approximately narrower".
  * `efo_mondo_ot`: route `ot_obsolete_term` (Open Targets retired the EFO id into the MONDO class) is written as
    IAO:0100001 (term replaced by); route `ot_efo_dbxref` as oboInOwl:hasDbXref.

Every row has mapping_justification semapv:UnspecifiedMatching: the mappings come from cross-references curated
upstream, and DIG does not know how each was made. No confidence is given, because none was estimated.

Prefix check. Every CURIE prefix in a file must be in PREFIX_MAP, and `check()` fails otherwise. `bioregistry_check()`
compares PREFIX_MAP with the Bioregistry registry export when it is present (data/raw/bioregistry/registry.json, from
`make fetch-r8`, pinned to a commit); without the file reports/mappings/sssom.json says the check was not run. On
2026-12-04 all 15 identifier prefixes were found. Six URI prefixes first written from the MONDO convention differed
from Bioregistry's (OMIM, OMIMPS, UMLS, MEDGEN, GARD, ICD10CM) and were changed to Bioregistry's, so the check now
reports none. Three DIG spellings are Bioregistry synonyms rather than its own prefixes (ICD10WHO for icd10, OMIMPS for
omim.ps, SCTID for snomedct); they are kept, because every ingest uses them, and are listed in the report. Bioregistry
gives several of these a lookup URL rather than a stable RDF identifier (ICD10CM is a search URL), so a URI built from
this table is a link, not always a term IRI.

Not covered: gene, drug, phenotype and metabolite identifier maps (they come from the sources' own id columns, not from
a mapping table), and the FinnGen endpoint map, which is local only and must never be written here.
sssom-py is not a project dependency. `scripts/validate_sssom.py` runs it in any environment that has it and writes
`reports/mappings/sssom_py.json`; the README quotes that record only while each file's digest still matches.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import polars as pl

from .config import PROCESSED, RAW, REPORTS, sources

OUT = REPORTS / "mappings"
REGISTRY = RAW / "bioregistry" / "registry.json"
REPO = "https://github.com/ekuelkpodar/Disease-Intelligence-Graph"

# CURIE prefix -> URI prefix. Identifier prefixes agree with Bioregistry (commit pinned in scripts/fetch_r8.py).
PREFIX_MAP = {
    "MONDO": "http://purl.obolibrary.org/obo/MONDO_",
    "DOID": "http://purl.obolibrary.org/obo/DOID_",
    "NCIT": "http://purl.obolibrary.org/obo/NCIT_",
    "EFO": "http://www.ebi.ac.uk/efo/EFO_",
    "OMIM": "https://omim.org/MIM:",
    "OMIMPS": "https://omim.org/MIM:PS",
    "ORPHA": "http://www.orpha.net/ORDO/Orphanet_",
    "MESH": "http://id.nlm.nih.gov/mesh/",
    "UMLS": "https://uts.nlm.nih.gov/uts/umls/concept/",
    "MEDGEN": "https://www.ncbi.nlm.nih.gov/medgen/",
    "SCTID": "http://snomed.info/id/",
    "GARD": "https://rarediseases.info.nih.gov/?gard_id=",
    "ICD10CM": "https://www.icd10data.com/search?s=",
    "ICD10WHO": "https://icd.who.int/browse10/2019/en#/",
    "ICD11": "http://id.who.int/icd/entity/",
    # vocabularies used by the files themselves
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "oboInOwl": "http://www.geneontology.org/formats/oboInOwl#",
    "IAO": "http://purl.obolibrary.org/obo/IAO_",
    "semapv": "https://w3id.org/semapv/vocab/",
}
META = {"skos", "oboInOwl", "IAO", "semapv"}            # not identifier prefixes; left out of the registry check
PREDICATES = {"skos:exactMatch", "skos:narrowMatch", "oboInOwl:hasDbXref", "IAO:0100001"}
JUSTIFICATION = "semapv:UnspecifiedMatching"
# Files that could be written but are held until Ekue decides. mondo_xref came to about 18 MB when first built
# (2026-12-31) and lists SNOMED CT and UMLS identifiers; MONDO publishes them under CC BY 4.0, but the project turned
# down another source over SNOMED and UMLS licences, so whether to publish this file in a public repository is not
# this module's call. Remove the entry to write the file.
HELD = {"mondo_xref.sssom.tsv": "about 18 MB, and it lists SNOMED CT and UMLS identifiers; publishing it needs Ekue's decision"}
COLUMNS = ["subject_id", "subject_label", "predicate_id", "object_id", "object_label", "mapping_justification", "comment"]
ROUTE_PREDICATE = {"ot_obsolete_term": "IAO:0100001", "ot_efo_dbxref": "oboInOwl:hasDbXref"}


def prefix(curie: str) -> str:
    return curie.partition(":")[0]


def _frame(rows: list[tuple]) -> pl.DataFrame:
    df = pl.DataFrame(rows, schema={c: pl.Utf8 for c in COLUMNS}, orient="row")
    return df.unique(["subject_id", "predicate_id", "object_id"]).sort("subject_id", "object_id", "predicate_id")


def icd10_mappings(mp: pl.DataFrame, labels: dict[str, str], equivalent: set[tuple[str, str]] | None = None) -> pl.DataFrame:
    """`mp`: columns icd, mondo, match (exact | narrower). `equivalent`: (ICD CURIE, MONDO id) pairs the one-to-one
    equivalence index holds, or None when the index is not available (then no row is called an exact match)."""
    rows = []
    for icd, mondo, match in mp.select("icd", "mondo", "match").iter_rows():
        subj = f"ICD10WHO:{icd}"
        if match == "narrower":
            pred, note = "skos:narrowMatch", "MONDO class carries a finer code of this 3-character code"
        elif match == "exact":
            ok = equivalent is not None and bool({(subj, mondo), (f"ICD10CM:{icd}", mondo)} & equivalent)
            pred = "skos:exactMatch" if ok else "oboInOwl:hasDbXref"
            note = ("one-to-one MONDO equivalence cross-reference" if ok
                    else "MONDO class carries this code as a cross-reference; kind of cross-reference not recorded")
        else:
            raise ValueError(f"unknown match kind {match!r}")
        rows.append((subj, None, pred, mondo, labels.get(mondo), JUSTIFICATION, note))
    return _frame(rows)


def xref_mappings(xidx: pl.DataFrame, labels: dict[str, str]) -> pl.DataFrame:
    """`xidx`: columns xref, mondo_id (the one-to-one equivalence index). Subject MONDO, object the other vocabulary."""
    return _frame([(m, labels.get(m), "skos:exactMatch", x, None, JUSTIFICATION,
                    "MONDO:equivalentTo cross-reference, one-to-one in both directions")
                   for x, m in xidx.select("xref", "mondo_id").iter_rows()])


def bridge_mappings(bridge: pl.DataFrame, labels: dict[str, str]) -> pl.DataFrame:
    """`bridge`: columns xref (EFO), mondo_id, route."""
    rows = []
    for x, m, route in bridge.select("xref", "mondo_id", "route").iter_rows():
        if route not in ROUTE_PREDICATE:
            raise ValueError(f"unknown bridge route {route!r}")
        rows.append((x, None, ROUTE_PREDICATE[route], m, labels.get(m), JUSTIFICATION, f"Open Targets disease index, route {route}"))
    return _frame(rows)


def check(df: pl.DataFrame, prefix_map: dict[str, str] = PREFIX_MAP) -> dict:
    """Structure and prefix check. Raises on any failure; returns the counts written to the report."""
    if df.columns != COLUMNS:
        raise ValueError(f"columns are {df.columns}, expected {COLUMNS}")
    for c in ("subject_id", "predicate_id", "object_id", "mapping_justification"):
        if df[c].null_count():
            raise ValueError(f"{c} has empty values")
        bad = df.filter(~pl.col(c).str.contains(r"^[A-Za-z][A-Za-z0-9.]*:\S+$"))[c].head(3).to_list()
        if bad:
            raise ValueError(f"{c} holds values that are not CURIEs: {bad}")
    unknown = sorted({prefix(v) for c in ("subject_id", "object_id", "predicate_id", "mapping_justification")
                      for v in df[c].unique()} - set(prefix_map))
    if unknown:
        raise ValueError(f"prefixes without an entry in the prefix map: {unknown}")
    preds = set(df["predicate_id"].unique())
    if preds - PREDICATES:
        raise ValueError(f"unexpected predicates: {sorted(preds - PREDICATES)}")
    if df.select("subject_id", "predicate_id", "object_id").is_duplicated().any():
        raise ValueError("duplicate subject, predicate, object rows")
    count = lambda col: {k: int(v) for k, v in sorted(df.group_by(pl.col(col).str.extract(r"^([^:]+):", 1).alias("p")).len().iter_rows())}
    return {"rows": df.height, "subjects": df["subject_id"].n_unique(), "objects": df["object_id"].n_unique(),
            "by_predicate": {k: int(v) for k, v in sorted(df.group_by("predicate_id").len().iter_rows())},
            "subject_prefixes": count("subject_id"), "object_prefixes": count("object_id")}


def write_sssom(df: pl.DataFrame, path: Path, meta: dict, prefix_map: dict[str, str] = PREFIX_MAP) -> dict:
    """Write one SSSOM TSV: '#'-commented YAML header (metadata and the curie_map of the prefixes used), then rows."""
    stats = check(df, prefix_map)
    used = sorted({prefix(v) for c in ("subject_id", "object_id", "predicate_id", "mapping_justification") for v in df[c].unique()})
    head = [f"#{k}: {json.dumps(v)}" for k, v in meta.items()]
    head += ["#curie_map:"] + [f"#  {p}: {json.dumps(prefix_map[p])}" for p in used]
    body = df.write_csv(separator="\t", null_value="")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(head) + "\n" + body, encoding="utf-8")
    return stats


def read_sssom(path: Path) -> tuple[dict, pl.DataFrame]:
    """Read a file written by `write_sssom` back: (header as a dict with `curie_map`, rows). Used by the tests."""
    import io

    import yaml
    lines = Path(path).read_text(encoding="utf-8").splitlines(keepends=True)
    head = yaml.safe_load("".join(ln[1:] for ln in lines if ln.startswith("#")))
    body = "".join(ln for ln in lines if not ln.startswith("#"))
    return head, pl.read_csv(io.StringIO(body), separator="\t", infer_schema_length=0, quote_char=None)


def bioregistry_check(registry: dict, prefix_map: dict[str, str] = PREFIX_MAP) -> dict:
    """Look each identifier prefix up in a Bioregistry registry export (prefix, preferred prefix or synonym, case
    ignored) and compare URI prefixes. `different_spelling` lists prefixes found only through a synonym. Reports; it does not rewrite PREFIX_MAP."""
    index: dict[str, str] = {}
    for key, rec in registry.items():
        for name in [key, rec.get("preferred_prefix"), *(rec.get("synonyms") or [])]:
            if name:
                index.setdefault(str(name).lower(), key)
    out = {}
    for p in sorted(set(prefix_map) - META):
        key = index.get(p.lower())
        if key is None:
            out[p] = {"found": False}
            continue
        rec = registry[key]
        theirs = [u.replace("$1", "") for u in (rec.get("uri_format"), rec.get("rdf_uri_format")) if u]
        out[p] = {"found": True, "bioregistry_prefix": key, "preferred_prefix": rec.get("preferred_prefix"),
                  "same_spelling": p.lower() in (key.lower(), str(rec.get("preferred_prefix") or "").lower()), "uri_prefix_matches": prefix_map[p] in theirs,
                  "bioregistry_uri_prefixes": theirs}
    return {"checked": len(out), "found": sum(v["found"] for v in out.values()),
            "not_found": sorted(p for p, v in out.items() if not v["found"]),
            "different_spelling": sorted(p for p, v in out.items() if v["found"] and not v["same_spelling"]),
            "different_uri_prefix": sorted(p for p, v in out.items() if v["found"] and not v["uri_prefix_matches"]),
            "prefixes": out}


def content_digest(path: Path) -> str:
    """SHA-256 of an SSSOM file without its `#mapping_date` line (which changes on every run)."""
    h = hashlib.sha256()
    for line in path.read_bytes().splitlines(keepends=True):
        if not line.startswith(b"#mapping_date"):
            h.update(line)
    return h.hexdigest()


def sssom_py_status(out: Path, names: list[str]) -> dict:
    """What `scripts/validate_sssom.py` recorded, per written file: `current` only when the digest still matches."""
    f = out / "sssom_py.json"
    if not f.exists():
        return {"record": False, "files": {}}
    rec = json.loads(f.read_text())
    files = {}
    for n in names:
        r = rec.get("files", {}).get(n)
        files[n] = (None if r is None else
                    {"current": (out / n).exists() and r.get("digest") == content_digest(out / n), "checks": r.get("checks", {})})
    return {"record": True, "tool": rec.get("tool"), "version": rec.get("version"), "files": files}


def validation_sentence(v: dict | None) -> str:
    if not v or not v.get("record"):
        return "The files were not validated with sssom-py (`scripts/validate_sssom.py`)."
    parts = []
    for n, r in v["files"].items():
        if r is None:
            parts.append(f"`{n}` was not validated")
        elif not r["current"]:
            parts.append(f"`{n}` changed after it was validated, so it counts as not validated")
        else:
            ran = {k: c for k, c in r["checks"].items() if not c.startswith("not implemented")}
            bad = {k: c for k, c in ran.items() if c != "passed"}
            skipped = [k for k in r["checks"] if k not in ran]
            parts.append(f"`{n}` " + (f"passes {len(ran)} of {len(ran)} checks ({', '.join(ran)})" if not bad else
                                      "fails: " + ", ".join(f"{k} ({c})" for k, c in bad.items()))
                         + (f"; the tool does not implement {', '.join(skipped)}" if skipped else ""))
    return (f"Validation with {v.get('tool')} {v.get('version')} (`scripts/validate_sssom.py`): " + "; ".join(parts) +
            ". That checks the file format and the prefix table, not whether any mapping is right.")


def refresh_readme(out: Path = OUT) -> dict:
    """Rewrite the README from sssom.json and the current validation record, without regenerating the mapping files."""
    s = json.loads((out / "sssom.json").read_text())
    s["sssom_py"] = sssom_py_status(out, [n for n, f in s["files"].items() if "skipped" not in f])
    (out / "sssom.json").write_text(json.dumps(s, indent=2) + "\n")
    (out / "README.md").write_text(readme(s))
    return s


def _labels() -> tuple[dict[str, str], str]:
    nodes = PROCESSED / "nodes_disease.parquet"
    if nodes.exists():
        return dict(pl.read_parquet(nodes, columns=["id", "name"]).iter_rows()), "data/processed/nodes_disease.parquet"
    return dict(pl.read_parquet(REPORTS / "v2" / "attention.parquet", columns=["id", "name"]).iter_rows()), "reports/v2/attention.parquet"


def readme(s: dict) -> str:
    """reports/mappings/README.md, generated from sssom.json (no number is typed by hand)."""
    L = ["# Cross-reference mappings (SSSOM)", "",
         ("Generated by `python -m dig.sssom` (`make sssom`). Method, predicate choices and limits are in the docstring of "
         "`dig/sssom.py`. Each file is a tab-separated table with a commented YAML header."), "",
         "| File | Rows | Subjects | Objects | Predicates |", "|---|---|---|---|---|"]
    for name, f in s["files"].items():
        if f.get("skipped"):
            would = f" It would hold {f['rows_if_written']:,} rows." if f.get("rows_if_written") else ""
            L.append(f"| `{name}` | not written | | | {f['skipped']}.{would} |")
        else:
            preds = ", ".join(f"`{k}` {v:,}" for k, v in f["by_predicate"].items())
            L.append(f"| `{name}` | {f['rows']:,} | {f['subjects']:,} | {f['objects']:,} | {preds} |")
    icd = s["files"]["icd10_mondo.sssom.tsv"]
    L += ["", f"MONDO labels were read from `{s['labels_from']}`.", ""]
    if icd.get("equivalence_index_used"):
        L.append(f"ICD-10 rows confirmed as one-to-one equivalences by the MONDO index: {icd['by_predicate'].get('skos:exactMatch', 0):,}.")
    else:
        L.append("The MONDO equivalence index was not available for this run, so no ICD-10 row is written as `skos:exactMatch`: "
                 "rows where a MONDO class carries the code are `oboInOwl:hasDbXref`.")
    b = s["bioregistry"]
    L.append("")
    if b is None:
        L.append("**Prefix check against Bioregistry: not run.** The registry file is not present (`make fetch-r8`). The files "
                 "only pass the internal check that every prefix used has an entry in the prefix table of `dig/sssom.py`.")
    else:
        L += [f"Prefix check against Bioregistry: {b['found']} of {b['checked']} identifier prefixes found.",
              (f"Not found: {', '.join(b['not_found']) or 'none'}. Known to Bioregistry only as a synonym of another prefix: "
              f"{', '.join(b['different_spelling']) or 'none'}. URI prefix differs: {', '.join(b['different_uri_prefix']) or 'none'}.")]
    L += ["", ("Limits: `mondo_xref` holds only one-to-one equivalences, so it is a subset of MONDO's own mappings. "
          "Every row has justification `semapv:UnspecifiedMatching` and no confidence."), "", validation_sentence(s.get("sssom_py"))]
    return "\n".join(L) + "\n"


def run(out: Path = OUT) -> dict:
    labels, labels_from = _labels()
    today = dt.date.today().isoformat()
    mondo = sources()["mondo"]

    def meta(name: str, title: str, subject: str, obj: str, licence: str, extra: str) -> dict:
        return {"mapping_set_id": f"{REPO}/blob/main/reports/mappings/{name}", "mapping_set_title": title, "mapping_date": today,
                "license": licence, "subject_source": subject, "object_source": obj, "mapping_provider": REPO,
                "comment": f"{extra} MONDO release {mondo['version']}. Research use; not for clinical decisions."}

    cc_by = "https://creativecommons.org/licenses/by/4.0/"
    files: dict[str, dict] = {}
    xpath = PROCESSED / "xref_index.parquet"
    xidx = pl.read_parquet(xpath) if xpath.exists() else None
    equivalent = set(xidx.select("xref", "mondo_id").iter_rows()) if xidx is not None else None

    name = "icd10_mondo.sssom.tsv"
    df = icd10_mappings(pl.read_parquet(REPORTS / "v2" / "icd10_mondo_map.parquet"), labels, equivalent)
    files[name] = write_sssom(df, out / name, meta(
        name, "ICD-10 three-character codes to MONDO (Disease Intelligence Graph)", "ICD10WHO", "MONDO", cc_by,
        "Derived from MONDO's ICD-10 cross-references (dig/v2/comorbidity.py, icd_to_mondo).")) | {"equivalence_index_used": xidx is not None}

    name = "mondo_xref.sssom.tsv"
    if xidx is None:
        files[name] = {"skipped": "needs data/processed/xref_index.parquet (run on the data machine)"}
    elif name in HELD:
        files[name] = {"skipped": f"held, not written: {HELD[name]}", "rows_if_written": xidx.height,
                       "object_prefixes_if_written": dict(sorted(xidx["prefix"].value_counts().iter_rows()))}
    else:
        files[name] = write_sssom(xref_mappings(xidx, labels), out / name, meta(
            name, "MONDO one-to-one equivalence cross-references used by the Disease Intelligence Graph", "MONDO", "several", cc_by,
            "Subset of MONDO's MONDO:equivalentTo cross-references that is one-to-one in both directions (dig/backbone.py)."))

    name = "efo_mondo_ot.sssom.tsv"
    bpath = PROCESSED / "xref_bridge_ot.parquet"
    if not bpath.exists():
        files[name] = {"skipped": "needs data/processed/xref_bridge_ot.parquet (run on the data machine)"}
    else:
        files[name] = write_sssom(bridge_mappings(pl.read_parquet(bpath), labels), out / name, meta(
            name, "EFO to MONDO bridge from the Open Targets disease index (Disease Intelligence Graph)", "EFO", "MONDO",
            "https://creativecommons.org/publicdomain/zero/1.0/", "Read from the Open Targets disease index (dig/idmap.py, build_ot_bridge)."))

    s = {"generated": today, "labels_from": labels_from, "files": files,
         "bioregistry": bioregistry_check(json.loads(REGISTRY.read_text(encoding="utf-8"))) if REGISTRY.exists() else None}
    s["sssom_py"] = sssom_py_status(out, [n for n, f in files.items() if "skipped" not in f])
    (out / "sssom.json").write_text(json.dumps(s, indent=2) + "\n")
    (out / "README.md").write_text(readme(s))
    return s


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
