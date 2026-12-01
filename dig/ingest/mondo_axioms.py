"""MONDO logical axioms -> HAS_INFECTIOUS_AGENT (NCBITaxon) and LOCATED_IN (UBERON).

MONDO's obo serialises the axioms both as `relationship:` lines (existential restrictions) and
as `intersection_of:` lines (genus-differentia definitions). Both forms are read; the
qualifiers record which form and which relation each edge came from. Labels for the NCBITaxon
and UBERON targets come from the stub stanzas that MONDO ships in the same file.
"""
from __future__ import annotations

from collections import defaultdict

import polars as pl

from ..download import get
from ..obo import parse
from .common import save_report, write_edges, write_nodes

PATHOGEN_RELS = {
    "disease_has_infectious_agent": "has_infectious_agent",
    "MONDO:0100332": "has_primary_infectious_agent",
    "MONDO:0100333": "caused_by_reactivation_of_latent_agent",
}
LOCATION_RELS = {
    "disease_has_location": "has_location",
    "disease_has_inflammation_site": "inflammation_site",
    "disease_arises_from_structure": "arises_from_structure",
    "disease_has_basis_in_dysfunction_of": "basis_in_dysfunction_of",
    "disease_has_basis_in_development_of": "basis_in_development_of",
    "disease_causes_dysfunction_of": "causes_dysfunction_of",
}


def run() -> dict:
    onto = parse(get("mondo", "mondo.obo"))
    v = onto.version
    human = set(pl.read_parquet("data/processed/nodes_disease.parquet", columns=["id"])["id"])

    agg: dict[tuple[str, str, str], dict] = defaultdict(lambda: {"relations": set(), "axiom_forms": set()})
    for mid in human:
        t = onto.terms[mid]
        for form, items in (("relationship", t.relationships), ("intersection_of", t.intersection_of)):
            for rel, tgt in items:
                if rel in PATHOGEN_RELS and tgt.startswith("NCBITaxon:"):
                    a = agg[(mid, "HAS_INFECTIOUS_AGENT", tgt)]
                    a["relations"].add(PATHOGEN_RELS[rel])
                    a["axiom_forms"].add(form)
                elif rel in LOCATION_RELS and tgt.startswith("UBERON:"):
                    a = agg[(mid, "LOCATED_IN", tgt)]
                    a["relations"].add(LOCATION_RELS[rel])
                    a["axiom_forms"].add(form)

    import json
    rows = [{"subject": s, "predicate": p, "object": o, "source": "MONDO", "source_version": v,
             "evidence_type": "curated", "score": None,
             "qualifiers": json.dumps({"relations": sorted(q["relations"]), "axiom_forms": sorted(q["axiom_forms"])})}
            for (s, p, o), q in agg.items()]
    edges = pl.DataFrame(rows)
    pathogen = write_edges(edges.filter(pl.col("predicate") == "HAS_INFECTIOUS_AGENT"), "has_infectious_agent")
    location = write_edges(edges.filter(pl.col("predicate") == "LOCATED_IN"), "located_in")

    def nodes(ids, cat, src_label):
        return pl.DataFrame([{"id": i, "name": onto.terms[i].name if i in onto.terms else None,
                              "category": cat, "source": src_label, "source_version": v} for i in sorted(ids)])
    write_nodes(nodes(set(pathogen["object"]), "biolink:OrganismTaxon", "MONDO (NCBITaxon stub)"), "organism")
    write_nodes(nodes(set(location["object"]), "biolink:AnatomicalEntity", "MONDO (UBERON stub)"), "anatomy")

    stats = {
        "source_version": v,
        "HAS_INFECTIOUS_AGENT": {"edges": pathogen.height, "diseases": pathogen["subject"].n_unique(),
                                 "taxa": pathogen["object"].n_unique()},
        "LOCATED_IN": {"edges": location.height, "diseases": location["subject"].n_unique(),
                       "uberon_terms": location["object"].n_unique()},
        "note": "Explicit relationship: lines and intersection_of: axioms are merged into one edge per pair.",
    }
    save_report("mondo_axioms", stats)
    return stats


if __name__ == "__main__":
    print(run())
