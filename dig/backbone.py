"""Phase 1: the MONDO disease backbone and the xref index.

Selection logic is ported from build_disease_layer.py (biokg_mondo_disease_layer.zip):
  * human diseases = non-obsolete descendants of MONDO:0700096 ("human disease")
  * MONDO obsoletion candidates are dropped; their children are re-parented to the
    candidate's own (non-dropped) parents so the tree stays connected
  * core tier = has a text definition AND an xref to a major source, plus every ancestor
    needed to keep the IS_A tree connected up to the root
  * full tier = every human disease
Both tiers are written in one table with a `tier` column ('core' rows are a subset of 'full').

Outputs (data/processed/):
  nodes_disease.parquet   one row per human disease
  edges_isa.parquet       subject IS_A object, with provenance
  xref_index.parquet      (prefix, xref) -> MONDO, one-to-one equivalence mappings only
  mondo_alt_ids.parquet   obsolete / alt MONDO ids -> current MONDO id
reports/id_mapping.json, reports/backbone_stats.json
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict, deque

import polars as pl

from . import download
from .config import PROCESSED, REPORTS
from .obo import Ontology, Term, parse

HUMAN_ROOT = "MONDO:0700096"
MAJOR = {"OMIM", "Orphanet", "DOID", "NCIT", "ICD10CM", "MESH", "UMLS", "EFO", "GARD", "SCTID", "MEDGEN"}

# MONDO prefixes -> the canonical prefixes used across this project (HPO uses ORPHA, OT uses EFO/MONDO ...)
PREFIX_CANON = {
    "OMIM": "OMIM", "OMIMPS": "OMIMPS", "Orphanet": "ORPHA", "DOID": "DOID", "EFO": "EFO",
    "MESH": "MESH", "UMLS": "UMLS", "ICD10CM": "ICD10CM", "ICD10WHO": "ICD10WHO",
    "NCIT": "NCIT", "GARD": "GARD", "MEDGEN": "MEDGEN", "SCTID": "SCTID", "icd11.foundation": "ICD11",
}
INDEXED = ["OMIM", "ORPHA", "DOID", "EFO", "MESH", "UMLS", "ICD10CM", "ICD10WHO", "NCIT", "GARD", "MEDGEN",
           "SCTID", "OMIMPS", "ICD11"]

# Ordered category roots. MONDO classifies one disease along several axes (body system, process,
# etiology), so a single label needs a priority rule: the first root a disease falls under wins.
# Etiologic classes that are clinically distinctive come first (cancer, infection), then
# neurodegeneration, mental health, organ systems (endocrine/metabolic ahead of digestive, so
# diabetes isn't labelled by 'pancreas disorder'), then the broad process/structural classes. `categories` keeps them all.
CATEGORY_ROOTS: list[tuple[str, str]] = [
    ("cancer_or_benign_tumor", "MONDO:0045024"),
    ("infectious", "MONDO:0005550"),
    ("nervous_system", "MONDO:0005559"),  # neurodegenerative first, so dementias aren't labelled psychiatric
    ("psychiatric", "MONDO:0002025"),
    ("nervous_system", "MONDO:0005071"),
    ("cardiovascular", "MONDO:0004995"),
    ("endocrine", "MONDO:0005151"),
    ("metabolic", "MONDO:0005066"),
    ("immune", "MONDO:0005046"),
    ("hematologic", "MONDO:0005570"),
    ("respiratory", "MONDO:0005087"),
    ("digestive", "MONDO:0004335"),
    ("urinary", "MONDO:0002118"),
    ("reproductive", "MONDO:0005039"),
    ("musculoskeletal", "MONDO:0002081"),
    ("connective_tissue", "MONDO:0003900"),
    ("integumentary", "MONDO:0002051"),
    ("visual", "MONDO:0024458"),
    ("auditory_ent", "MONDO:0002409"),
    ("auditory_ent", "MONDO:0024623"),
    ("mouth", "MONDO:0006858"),
    ("breast", "MONDO:0002657"),
    ("developmental", "MONDO:0021147"),
    ("syndromic", "MONDO:0002254"),
    ("nutritional", "MONDO:0005137"),
    ("genetic_other", "MONDO:7770009"),
]
CATEGORY_ORDER = list(dict.fromkeys(c for c, _ in CATEGORY_ROOTS)) + ["other"]

EQUIV = "MONDO:equivalentTo"
NON_EQUIV = {"MONDO:relatedTo", "MONDO:obsoleteEquivalent", "MONDO:equivalentObsolete",
             "MONDO:obsoleteEquivalentObsolete", "MONDO:otherHierarchy"}


def _descendants(children: dict[str, list[str]], root: str) -> set[str]:
    out, stack = set(), [root]
    while stack:
        for c in children.get(stack.pop(), ()):
            if c not in out:
                out.add(c)
                stack.append(c)
    return out


def select(onto: Ontology) -> dict:
    """Port of build_disease_layer.py selection. Returns human set, tiers and effective parents."""
    T: dict[str, Term] = {i: t for i, t in onto.terms.items() if i.startswith("MONDO:") and not t.is_obsolete}
    parents = {i: [p for p in t.is_a if p in T] for i, t in T.items()}
    children: dict[str, list[str]] = defaultdict(list)
    for i, ps in parents.items():
        for p in ps:
            children[p].append(i)

    human = _descendants(children, HUMAN_ROOT)
    dropped = {i for i in human if "obsoletion_candidate" in T[i].subsets}
    human -= dropped

    def eff_parents(mid: str, seen: set[str] | None = None) -> list[str]:
        out: list[str] = []
        for p in parents[mid]:
            if p in dropped:
                seen = seen if seen is not None else set()
                if p not in seen:
                    seen.add(p)
                    out.extend(eff_parents(p, seen))
            else:
                out.append(p)
        return list(dict.fromkeys(out))

    eff = {i: eff_parents(i) for i in human}
    # keep only parents inside the human set (edges into the root itself are dropped)
    eff = {i: [p for p in ps if p in human] for i, ps in eff.items()}

    core = {i for i in human if T[i].definition
            and any(x.split(":")[0] in MAJOR for x, _ in T[i].xrefs)}
    stack = list(core)
    while stack:
        for p in eff[stack.pop()]:
            if p not in core:
                core.add(p)
                stack.append(p)
    return {"T": T, "human": human, "dropped": dropped, "core": core, "parents": eff,
            "n_non_obsolete": len(T)}


def _depths(human: set[str], parents: dict[str, list[str]]) -> dict[str, int]:
    """Shortest IS_A path length from the human-disease root (direct children = 1)."""
    kids: dict[str, list[str]] = defaultdict(list)
    tops = []
    for i in human:
        if not parents[i]:
            tops.append(i)
        for p in parents[i]:
            kids[p].append(i)
    depth = {i: 1 for i in tops}
    q = deque(tops)
    while q:
        n = q.popleft()
        for c in kids[n]:
            if c not in depth:
                depth[c] = depth[n] + 1
                q.append(c)
    return depth


def _categories(human: set[str], parents: dict[str, list[str]]) -> dict[str, list[str]]:
    kids: dict[str, list[str]] = defaultdict(list)
    for i in human:
        for p in parents[i]:
            kids[p].append(i)
    # CATEGORY_ROOTS is walked in priority order, so each disease's list comes out ordered by the
    # first *root* it matched (a category can appear under several roots, e.g. nervous_system).
    member: dict[str, list[str]] = defaultdict(list)
    for cat, root in CATEGORY_ROOTS:
        if root not in human:
            continue
        for d in _descendants(kids, root) | {root}:
            if cat not in member[d]:
                member[d].append(cat)
    return dict(member)


def _xref_index(T: dict[str, Term], human: set[str]) -> tuple[pl.DataFrame, dict]:
    """(prefix, xref) -> MONDO. Equivalence mappings only, then one-to-one in both directions."""
    rows = []
    for mid in human:
        for curie, srcs in T[mid].xrefs:
            pre, _, local = curie.partition(":")
            canon = PREFIX_CANON.get(pre)
            if canon is None or canon not in INDEXED:
                continue
            if EQUIV in srcs:
                kind = "equivalent"
            elif NON_EQUIV.intersection(srcs):
                kind = "non_equivalent"
            else:
                kind = "unqualified"
            rows.append((canon, f"{canon}:{local}", mid, kind))
    df = pl.DataFrame(rows, schema=["prefix", "xref", "mondo_id", "kind"], orient="row")
    eq = df.filter(pl.col("kind") == "equivalent").unique(["xref", "mondo_id"])
    eq = eq.with_columns(
        pl.col("mondo_id").n_unique().over("xref").alias("n_mondo_per_xref"),
        pl.col("xref").n_unique().over(["mondo_id", "prefix"]).alias("n_xref_per_mondo"),
    )
    one2one = eq.filter((pl.col("n_mondo_per_xref") == 1) & (pl.col("n_xref_per_mondo") == 1))

    report = {}
    for pre in INDEXED:
        allx = df.filter(pl.col("prefix") == pre)
        e = eq.filter(pl.col("prefix") == pre)
        o = one2one.filter(pl.col("prefix") == pre)
        n_x = allx["xref"].n_unique()
        n_eq = e["xref"].n_unique()
        report[pre] = {
            "xrefs_in_mondo": n_x,
            "equivalence_xrefs": n_eq,
            "one_to_many_dropped": e.filter(pl.col("n_mondo_per_xref") > 1)["xref"].n_unique(),
            "many_to_one_dropped": e.filter((pl.col("n_mondo_per_xref") == 1)
                                            & (pl.col("n_xref_per_mondo") > 1))["xref"].n_unique(),
            "one_to_one_kept": o["xref"].n_unique(),
            "kept_rate_of_equivalence": round(o["xref"].n_unique() / n_eq, 4) if n_eq else None,
            "kept_rate_of_all_xrefs": round(o["xref"].n_unique() / n_x, 4) if n_x else None,
            "mondo_diseases_reachable": o["mondo_id"].n_unique(),
        }
    return one2one.select("prefix", "xref", "mondo_id").sort("xref"), report


def build(write: bool = True) -> dict:
    t0 = time.time()
    obo_path = download.get("mondo", "mondo.obo")
    onto = parse(obo_path)
    version = onto.version
    sel = select(onto)
    T, human, core, parents = sel["T"], sel["human"], sel["core"], sel["parents"]

    kids_in = defaultdict(int)
    for i in human:
        for p in parents[i]:
            kids_in[p] += 1
    depth = _depths(human, parents)
    cats = _categories(human, parents)

    node_rows = []
    for mid in sorted(human):
        t = T[mid]
        cs = cats.get(mid, [])
        node_rows.append({
            "id": mid,
            "name": t.name,
            "definition": t.definition,
            "synonyms": sorted({s for s, sc in t.synonyms if sc == "EXACT" and s.lower() != t.name.lower()}),
            "xrefs": sorted({f"{PREFIX_CANON[x.split(':')[0]]}:{x.split(':', 1)[1]}" for x, _ in t.xrefs
                             if x.split(":")[0] in PREFIX_CANON}),
            "is_class": kids_in[mid] > 0,
            "rare": "rare" in t.subsets,
            "depth": depth.get(mid),
            "top_category": cs[0] if cs else "other",
            "categories": cs or ["other"],
            "tier": "core" if mid in core else "full_only",
            "category": "biolink:Disease",
            "source": "MONDO",
            "source_version": version,
        })
    nodes = pl.DataFrame(node_rows)

    edge_rows = [{"subject": c, "predicate": "IS_A", "object": p} for c in sorted(human) for p in parents[c]]
    edges = pl.DataFrame(edge_rows).with_columns(
        pl.lit("MONDO").alias("source"),
        pl.lit(version).alias("source_version"),
        pl.lit("curated").alias("evidence_type"),
        pl.lit(None, dtype=pl.Float64).alias("score"),
        pl.lit(None, dtype=pl.Utf8).alias("qualifiers"),
    )
    core_edges = edges.filter(pl.col("subject").is_in(list(core)) & pl.col("object").is_in(list(core)))

    xidx, xreport = _xref_index(T, human)

    # obsolete / alternative MONDO ids -> current id (Open Targets etc. can lag a release)
    alt = []
    for i, t in onto.terms.items():
        if not i.startswith("MONDO:"):
            continue
        if t.is_obsolete and len(t.replaced_by) == 1 and t.replaced_by[0] in human:
            alt.append((i, t.replaced_by[0], "replaced_by"))
        if not t.is_obsolete and i in human:
            alt.extend((a, i, "alt_id") for a in t.alt_ids)
    alt_df = pl.DataFrame(alt, schema=["old_id", "mondo_id", "kind"], orient="row")

    stats = {
        "mondo_release": version,
        "mondo_non_obsolete": sel["n_non_obsolete"],
        "human_disease_non_obsolete": len(human),
        "obsoletion_candidates_dropped": len(sel["dropped"]),
        "tiers": {
            "full": {"diseases": len(human), "is_a_edges": edges.height,
                     "with_definition": int(nodes["definition"].is_not_null().sum()),
                     "rare": int(nodes["rare"].sum()), "grouping_classes": int(nodes["is_class"].sum())},
            "core": {"diseases": len(core), "is_a_edges": core_edges.height,
                     "with_definition": int(nodes.filter(pl.col("tier") == "core")["definition"].is_not_null().sum()),
                     "rare": int(nodes.filter(pl.col("tier") == "core")["rare"].sum()),
                     "grouping_classes": len({p for _, p in core_edges.select("subject", "object").iter_rows()})},
        },
        "max_depth": int(nodes["depth"].max()),
        "top_category_counts": {
            tier: dict(Counter(nodes.filter(pl.col("tier").is_in(tiers))["top_category"].to_list()).most_common())
            for tier, tiers in (("core", ["core"]), ("full", ["core", "full_only"]))
        },
        "category_root_order": [f"{c}={r}" for c, r in CATEGORY_ROOTS],
        "seconds": round(time.time() - t0, 1),
    }
    id_mapping = {
        "description": "MONDO xref index: (prefix, xref) -> MONDO over all non-obsolete human diseases. "
                       "Only xrefs MONDO marks as MONDO:equivalentTo are used, then kept only when the "
                       "mapping is one-to-one in both directions. Rates per source against the actual "
                       "ingested data are in reports/ingest_summary.json (Phase 2).",
        "mondo_release": version,
        "index_rows": xidx.height,
        "alt_or_obsolete_mondo_ids": alt_df.height,
        "per_prefix": xreport,
    }
    if write:
        nodes.write_parquet(PROCESSED / "nodes_disease.parquet")
        edges.write_parquet(PROCESSED / "edges_isa.parquet")
        xidx.write_parquet(PROCESSED / "xref_index.parquet")
        alt_df.write_parquet(PROCESSED / "mondo_alt_ids.parquet")
        (REPORTS / "id_mapping.json").write_text(json.dumps(id_mapping, indent=2))
        (REPORTS / "backbone_stats.json").write_text(json.dumps(stats, indent=2))
    return {"nodes": nodes, "edges": edges, "xref_index": xidx, "stats": stats, "id_mapping": id_mapping}


if __name__ == "__main__":
    out = build()
    print(json.dumps(out["stats"], indent=2))
