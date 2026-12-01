"""Minimal, dependency-free OBO 1.2/1.4 parser that keeps the parts this project needs.

Unlike generic parsers it keeps xref and is_a qualifiers ({source="..."}), and the logical
axioms MONDO serialises as `relationship:` and `intersection_of:` lines. Those carry the
disease -> pathogen (NCBITaxon) and disease -> location (UBERON) links used in Phase 2.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
_SYN = re.compile(r'"((?:[^"\\]|\\.)*)"\s+(\w+)(?:\s+([\w:]+))?')
_QUAL = re.compile(r'\{(.*)\}\s*(?:!.*)?$')
_SRC = re.compile(r'source="([^"]*)"')


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\\\", "\\")


def _qualifier_sources(v: str) -> list[str]:
    m = _QUAL.search(v)
    return _SRC.findall(m.group(1)) if m else []


@dataclass
class Term:
    id: str
    name: str = ""
    definition: str | None = None
    is_obsolete: bool = False
    is_a: list[str] = field(default_factory=list)
    synonyms: list[tuple[str, str]] = field(default_factory=list)  # (text, scope)
    xrefs: list[tuple[str, list[str]]] = field(default_factory=list)  # (curie, qualifier sources)
    subsets: list[str] = field(default_factory=list)
    relationships: list[tuple[str, str]] = field(default_factory=list)  # (relation, target)
    intersection_of: list[tuple[str | None, str]] = field(default_factory=list)  # (relation|None, target)
    replaced_by: list[str] = field(default_factory=list)
    consider: list[str] = field(default_factory=list)
    alt_ids: list[str] = field(default_factory=list)


@dataclass
class Ontology:
    data_version: str
    terms: dict[str, Term]

    @property
    def version(self) -> str:
        """'releases/2026-11-03' or 'hp/releases/2026-09-01/hp.owl' -> '2026-11-03'."""
        m = re.search(r"(\d{4}-\d{2}-\d{2})", self.data_version)
        return m.group(1) if m else self.data_version


def parse(path: str | Path) -> Ontology:
    terms: dict[str, Term] = {}
    data_version = "unknown"
    cur: Term | None = None
    stanza: str | None = None
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if not line or line.startswith("!"):
                continue
            if line.startswith("["):
                if cur is not None and stanza == "Term":
                    terms[cur.id] = cur
                stanza = line.strip().strip("[]")
                cur = None
                continue
            if ": " not in line:
                continue
            k, v = line.split(": ", 1)
            if stanza is None:
                if k == "data-version":
                    data_version = v.strip()
                continue
            if stanza != "Term":
                continue
            if k == "id":
                cur = Term(id=v.strip())
                continue
            if cur is None:
                continue
            if k == "name":
                cur.name = v.strip()
            elif k == "def":
                m = _QUOTED.match(v)
                cur.definition = _unescape(m.group(1)) if m else v
            elif k == "is_a":
                cur.is_a.append(v.split()[0])
            elif k == "synonym":
                m = _SYN.match(v)
                if m:
                    cur.synonyms.append((_unescape(m.group(1)), m.group(2)))
            elif k == "xref":
                cur.xrefs.append((v.split()[0], _qualifier_sources(v)))
            elif k == "subset":
                cur.subsets.append(v.split()[0])
            elif k == "relationship":
                p = v.split()
                if len(p) >= 2:
                    cur.relationships.append((p[0], p[1]))
            elif k == "intersection_of":
                p = v.split("!")[0].split("{")[0].split()
                if len(p) == 1:
                    cur.intersection_of.append((None, p[0]))
                elif len(p) >= 2:
                    cur.intersection_of.append((p[0], p[1]))
            elif k == "is_obsolete":
                cur.is_obsolete = v.strip() == "true"
            elif k == "replaced_by":
                cur.replaced_by.append(v.split()[0])
            elif k == "consider":
                cur.consider.append(v.split()[0])
            elif k == "alt_id":
                cur.alt_ids.append(v.split()[0])
    if cur is not None and stanza == "Term":
        terms[cur.id] = cur
    return Ontology(data_version=data_version, terms=terms)
