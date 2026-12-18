"""Reference labels for the v4 embedding benchmark, taken from MONDO alone (CC BY 4.0), so the benchmark runs with
only the backbone tables and the MONDO file.

  category    the disease's top MONDO category (dig/backbone.py)
  siblings    diseases that share a direct IS_A parent
  relatives   ancestors, descendants and siblings (used to mark the easy pairs)
  genes       MONDO's own `has_material_basis_in_germline_mutation_in` axioms to HGNC genes: a curated statement that
              a germline change in the gene is the basis of the disease

These labels are NOT independent of the text being embedded: MONDO names of siblings share words, and many monogenic
diseases carry the gene symbol in a name or synonym. `mentions` measures the second; the benchmark reports the strata.
"""
from __future__ import annotations

import gzip
import re
from collections import defaultdict

import polars as pl

from ..config import PROCESSED, RAW

GERMLINE = "has_material_basis_in_germline_mutation_in"


def diseases() -> pl.DataFrame:
    p = PROCESSED / "nodes_disease.parquet"
    if not p.exists():
        raise FileNotFoundError("data/processed/nodes_disease.parquet is missing (make backbone)")
    return pl.read_parquet(p)


def parents() -> dict[str, set[str]]:
    e = pl.read_parquet(PROCESSED / "edges_isa.parquet")
    out: dict[str, set[str]] = defaultdict(set)
    for s, o in e.select("subject", "object").iter_rows():
        out[s].add(o)
    return dict(out)


def ancestors(par: dict[str, set[str]]) -> dict[str, set[str]]:
    memo: dict[str, set[str]] = {}

    def up(d: str) -> set[str]:
        if d not in memo:
            memo[d] = set()          # guards against a cycle
            acc = set()
            for p in par.get(d, ()):
                acc.add(p)
                acc |= up(p)
            memo[d] = acc
        return memo[d]
    import sys
    lim = sys.getrecursionlimit()
    sys.setrecursionlimit(max(lim, 10000))
    try:
        for d in list(par):
            up(d)
    finally:
        sys.setrecursionlimit(lim)
    return memo


def siblings(par: dict[str, set[str]], max_family: int = 50) -> dict[str, set[str]]:
    """Diseases sharing a direct parent. Parents with more than `max_family` children are skipped: such a parent is a
    broad grouping, and its children are not a retrieval target."""
    kids: dict[str, set[str]] = defaultdict(set)
    for c, ps in par.items():
        for p in ps:
            kids[p].add(c)
    out: dict[str, set[str]] = defaultdict(set)
    for ks in kids.values():
        if 2 <= len(ks) <= max_family:
            for c in ks:
                out[c] |= ks - {c}
    return dict(out)


def hgnc_symbols() -> dict[str, str]:
    """HGNC:n -> symbol from the NCBI gene table (public domain)."""
    p = RAW / "ncbi_gene" / "Homo_sapiens.gene_info.gz"
    if not p.exists():
        return {}
    out = {}
    with gzip.open(p, "rt") as f:
        head = f.readline().lstrip("#").rstrip("\n").split("\t")
        i_sym, i_x = head.index("Symbol"), head.index("dbXrefs")
        for line in f:
            c = line.rstrip("\n").split("\t")
            m = re.search(r"HGNC:HGNC:(\d+)", c[i_x])
            if m:
                out[f"HGNC:{m.group(1)}"] = c[i_sym]
    return out


def germline_genes(ids: set[str]) -> dict[str, set[str]]:
    """disease -> HGNC ids, from the MONDO file's germline-basis axioms."""
    from .. import obo
    p = RAW / "mondo" / "mondo.obo"
    if not p.exists():
        raise FileNotFoundError("data/raw/mondo/mondo.obo is missing (make backbone)")
    out: dict[str, set[str]] = {}
    for t in obo.parse(p).terms.values():
        if t.id in ids and not t.is_obsolete:
            g = {f"HGNC:{m.group(1)}" for r, o in t.relationships if r == GERMLINE
                 and (m := re.search(r"(?:hgnc/|HGNC:)(\d+)$", o))}
            if g:
                out[t.id] = g
    return out


def mentions(text: str, symbol: str) -> bool:
    """Whether the gene symbol appears in the text as a whole token (case-insensitive)."""
    return bool(symbol) and re.search(rf"(?<![A-Za-z0-9]){re.escape(symbol)}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None
