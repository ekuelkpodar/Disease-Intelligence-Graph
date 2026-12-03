"""Audit the web data bundle for local-only sources before it is published.

    python -m dig.web_audit [web/public/data]        exit 0 = clean, 1 = findings, 2 = no bundle

The bundle becomes public when it is deployed (docs/deploy.md), so nothing from a source that may not be
redistributed may be in it. The list of such sources is `LOCAL_ONLY_EDGE_SOURCES` in dig/store.py, the same list the
store's `edges_shippable` table and the MCP server use. Every .json and .json.gz file is parsed and walked.

What fails the audit (each finding names the source, the kind and the file; values are printed, never written):

  edge_source   an edge row [id, name, predicate, evidence, score, [sources], ...] whose source list holds a
                local-only source, e.g. "HMDB" or "HMDB:5.0"
  source_field  a local-only source as a value under a key named source(s) / source_versions
  identifier    an identifier from a local-only namespace anywhere in the file: a CURIE such as "HMDB:..." or
                "LOINC:...", or an HMDB accession (HMDB0000123)
  field         a non-empty field named after a local-only source, e.g. "loinc": ["1234-5"]
  flag          foodsIncluded / noncommercial_included set to true (FooDB food names were exported)
  file_name     a file or folder named after a local-only source

What does not fail it, but is counted and shown so a person can look:

  label         a bare source name used as a label outside an edge row (a network called "huri", for example)
  mention       prose that names a source ("FooDB and CTD are used on the build machine only")

Limits, stated so nobody over-trusts a clean result: binary files (.bin) are listed but not inspected; rows that
came from a local-only source but carry no source name, identifier or flag cannot be seen (aggregates computed from
local-only data, for example, which the licence gate allows as report statistics); and the audit knows only the
sources in the list above.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
from collections import Counter
from pathlib import Path

EVIDENCE = {"curated", "statistical", "text_mined", "predicted"}
SOURCE_KEYS = {"source", "sources", "source_versions", "sourceversions"}
FLAGS = {"foodsIncluded", "noncommercial_included"}
FAILING = ("edge_source", "source_field", "identifier", "field", "flag", "file_name")
# identifier namespaces that belong to a local-only source but are not spelled like its edge-source name
EXTRA_NAMESPACES = {"FOODB": "FooDB", "NCT": "ClinicalTrials"}


def local_only() -> tuple[str, ...]:
    from .store import LOCAL_ONLY_EDGE_SOURCES
    return tuple(LOCAL_ONLY_EDGE_SOURCES)


class Matcher:
    def __init__(self, names: tuple[str, ...]):
        self.names = {n.lower(): n for n in names}
        alt = "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True))
        # a source token: the name alone, or the name followed by a separator and a version/qualifier, no spaces
        self.token = re.compile(rf"^({alt})(?:$|[:_\-/.@#|]\S*$)", re.IGNORECASE)
        ns = "|".join(sorted([re.escape(n) for n in names] + list(EXTRA_NAMESPACES), key=len, reverse=True))
        self.curie = re.compile(rf"^({ns}):\S+$", re.IGNORECASE)
        self.hmdb = re.compile(r"\bHMDB\d{5,}\b")
        self.nct = re.compile(r"\bNCT\d{8}\b")
        self.word = re.compile(rf"(?<![A-Za-z0-9])({alt})(?![A-Za-z0-9])", re.IGNORECASE)

    def canon(self, s: str) -> str:
        return self.names.get(s.lower()) or EXTRA_NAMESPACES.get(s.upper(), s)

    def source(self, s: str) -> str | None:
        m = self.token.match(s)
        return self.canon(m.group(1)) if m else None

    def identifier(self, s: str) -> str | None:
        if self.hmdb.search(s):
            return "HMDB"
        if self.nct.search(s):
            return "ClinicalTrials"
        m = self.curie.match(s)
        return self.canon(m.group(1)) if m else None


def _is_edge_row(x) -> bool:
    return isinstance(x, list) and len(x) >= 6 and isinstance(x[3], str) and x[3] in EVIDENCE and isinstance(x[5], list)


def audit_obj(obj, m: Matcher, add) -> None:
    """Walk one parsed JSON document. `add(kind, source, value)` records a finding."""
    def walk(x, key: str | None, in_sources: bool):
        if isinstance(x, dict):
            for k, v in x.items():
                kl = str(k).lower()
                if k in FLAGS and v is True:
                    add("flag", "FooDB", f"{k}: true")
                if kl in m.names and v not in (None, "", [], {}, False, 0):
                    add("field", m.canon(kl), f"{k}: {json.dumps(v)[:60]}")
                if (src := m.identifier(str(k))) or (in_sources or kl in SOURCE_KEYS) and (src := m.source(str(k))):
                    add("identifier" if m.identifier(str(k)) else "source_field", src, str(k))
                walk(v, kl, in_sources or kl in SOURCE_KEYS)
        elif isinstance(x, list):
            if _is_edge_row(x):
                for s in x[5]:
                    if isinstance(s, str) and (src := m.source(s)):
                        add("edge_source", src, f"{x[0]} | {x[2]} | {s}")
                for j, v in enumerate(x):
                    if j != 5:
                        walk(v, key, False)
                return
            for v in x:
                walk(v, key, in_sources)
        elif isinstance(x, str):
            if src := m.identifier(x):
                add("identifier", src, x[:80])
            elif src := m.source(x):
                add("source_field" if in_sources else "label", src, x[:80])
            elif " " in x and (hit := m.word.search(x)):
                add("mention", m.canon(hit.group(1)), x[:100])
    walk(obj, None, False)


def audit(root: Path, names: tuple[str, ...] | None = None, examples: int = 5) -> dict:
    """Audit every file under `root`. Returns counts, the files with failing findings and a few example values."""
    m = Matcher(names if names is not None else local_only())
    counts: Counter = Counter()                    # (kind, source) -> n
    files: dict[str, Counter] = {}                 # file -> failing kinds
    shown: dict[tuple[str, str], list[str]] = {}
    scanned = binary = unreadable = 0
    skipped: list[str] = []
    for p in sorted(q for q in root.rglob("*") if q.is_file()):
        rel = p.relative_to(root).as_posix()

        def add(kind: str, source: str, value: str, rel=rel):
            counts[(kind, source)] += 1
            if kind in FAILING:
                files.setdefault(rel, Counter())[kind] += 1
            ex = shown.setdefault((kind, source), [])
            if len(ex) < examples:
                ex.append(f"{rel}: {value}")

        for part in rel.split("/"):
            stem = part.split(".")[0]
            if src := (m.source(stem) or m.identifier(stem)):
                add("file_name", src, part)
        if rel.endswith((".json", ".json.gz")):
            try:
                raw = gzip.decompress(p.read_bytes()) if rel.endswith(".gz") else p.read_bytes()
                audit_obj(json.loads(raw), m, add)
                scanned += 1
            except (OSError, ValueError, EOFError) as e:
                unreadable += 1
                skipped.append(f"{rel} (could not be read: {type(e).__name__})")
        else:
            binary += 1
            if len(skipped) < 50:
                skipped.append(f"{rel} (not JSON, not inspected)")
    by_kind = {k: {s: n for (kk, s), n in sorted(counts.items()) if kk == k} for k in sorted({k for k, _ in counts})}
    failing = sum(n for (k, _), n in counts.items() if k in FAILING)
    return {"root": str(root), "sources_checked": list(m.names.values()), "files_scanned": scanned,
            "files_not_inspected": binary, "files_unreadable": unreadable, "not_inspected": skipped,
            "findings": by_kind, "failing_findings": failing, "files_with_failing_findings": len(files),
            "failing_files": {f: dict(c) for f, c in list(files.items())[:200]},
            "clean": failing == 0 and unreadable == 0,
            "_examples": {f"{k} / {s}": v for (k, s), v in sorted(shown.items())}}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0]) if argv else Path(__file__).resolve().parent.parent / "web" / "public" / "data"
    if not root.is_dir() or not any(root.iterdir()):
        print(f"No data bundle at {root}. Run `make web` first.", file=sys.stderr)
        return 2
    r = audit(root)
    print(f"Audited {root}")
    print(f"  sources checked: {', '.join(r['sources_checked'])}")
    print(f"  JSON files parsed: {r['files_scanned']:,}   not inspected (binary or other): {r['files_not_inspected']:,}"
          f"   unreadable: {r['files_unreadable']:,}")
    for line in r["not_inspected"][:12]:
        print(f"    - {line}")
    for kind in list(FAILING) + ["label", "mention"]:
        for src, n in r["findings"].get(kind, {}).items():
            tag = "FAIL" if kind in FAILING else "info"
            print(f"  [{tag}] {kind:<12} {src:<15} {n:,}")
            for ex in r["_examples"].get(f"{kind} / {src}", []):
                print(f"           {ex}")
    if r["clean"]:
        print("CLEAN: no local-only source name, identifier, field or flag found. Read the limits in dig/web_audit.py.")
        return 0
    print(f"NOT CLEAN: {r['failing_findings']:,} failing finding(s) in {r['files_with_failing_findings']:,} file(s)"
          + (f"; {r['files_unreadable']} unreadable file(s)" if r["files_unreadable"] else "") + ". Do not publish this bundle.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
