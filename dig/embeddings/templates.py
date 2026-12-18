"""Text written for each entity before it is embedded. One template = one named, versioned way of describing an entity.

Templates differ in what they let the text "know". That matters for evaluation: a template that lists a disease's genes
will trivially place diseases with shared genes together, so every template declares which evaluations it makes
circular (`circular_for`). The benchmark refuses to report a template on a task it is circular for without saying so.

A template returns None when the record lacks what the template needs (no definition, no phenotypes ...); such
entities are counted as "no input", never embedded from an identifier alone.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Template:
    entity_type: str
    name: str
    version: str
    describe: str
    render: Callable[[dict], str | None]
    needs: tuple[str, ...] = ()                 # record fields beyond the node table (graph or literature data)
    circular_for: tuple[str, ...] = ()          # evaluation tasks this text gives the answer to

    @property
    def key(self) -> str:
        return f"{self.entity_type}/{self.name}@{self.version}"


def _join(*parts: str | None) -> str | None:
    out = " ".join(p.strip().rstrip(".") + "." for p in parts if p and p.strip())
    return out or None


def _list(label: str, items, cap: int = 40) -> str | None:
    items = [i for i in (items or []) if i]
    return f"{label}: {', '.join(sorted(items)[:cap])}" if items else None


# ---------------------------------------------------------------- diseases
def _d_name(r):
    return _join(r.get("name"))


def _d_definition(r):
    return _join(r.get("name"), r.get("definition")) if r.get("definition") else None


def _d_def_syn(r):
    return _join(r.get("name"), _list("Also called", r.get("synonyms"), 12), r.get("definition")) if r.get("name") else None


def _d_phenotype(r):
    return _join(_d_def_syn(r), _list("Clinical features", r.get("phenotypes"))) if r.get("phenotypes") else None


def _d_literature(r):
    return _join(_d_def_syn(r), *(r.get("abstracts") or [])[:5]) if r.get("abstracts") else None


def _d_graph(r):
    ctx = [_list("Genes", r.get("genes")), _list("Pathways", r.get("pathways"), 20), _list("Tissues", r.get("tissues"), 10)]
    return _join(_d_def_syn(r), *ctx) if any(ctx) else None


# ---------------------------------------------------------------- other entity types
def _gene_names(r):
    return _join(f"{r['symbol']} ({r['name']})" if r.get("name") else r.get("symbol"),
                 _list("Also known as", r.get("synonyms"), 12)) if r.get("symbol") else None


def _gene_summary(r):
    body = [r.get("summary"), r.get("function"), _list("Gene Ontology", r.get("go_terms"), 25),
            _list("Expressed in", r.get("tissues"), 10)]
    return _join(_gene_names(r), *body) if any(body) else None


def _protein(r):
    body = [r.get("function"), _list("Located in", r.get("localisation"), 10), _list("Domains", r.get("domains"), 15),
            _list("Pathways", r.get("pathways"), 20)]
    return _join(f"{r.get('name')} ({r.get('uniprot')})" if r.get("uniprot") else r.get("name"), *body) if any(body) else None


def _phenotype(r):
    return _join(r.get("name"), _list("Also called", r.get("synonyms"), 12), r.get("definition"),
                 _list("A kind of", r.get("parents"), 5)) if r.get("name") else None


def _drug_mechanism(r):
    body = [r.get("mechanism"), _list("Targets", r.get("targets"), 20), _list("Class", r.get("classes"), 8)]
    return _join(r.get("name"), _list("Also called", r.get("synonyms"), 8), *body) if r.get("name") and any(body) else None


def _drug_indications(r):
    return _join(_drug_mechanism(r) or r.get("name"), _list("Used for", r.get("indications"), 30)) if r.get("indications") else None


def _pathway(r):
    return _join(r.get("name"), r.get("description"), _list("Genes", r.get("genes"), 40)) if r.get("name") else None


def _generic(r):
    return _join(r.get("name"), _list("Also called", r.get("synonyms"), 12), r.get("definition")) if r.get("name") else None


TEMPLATES: dict[tuple[str, str], Template] = {(t.entity_type, t.name): t for t in [
    Template("disease", "name", "1", "preferred name only", _d_name),
    Template("disease", "definition", "1", "name and MONDO definition", _d_definition),
    Template("disease", "definition_synonyms", "1", "name, exact synonyms and definition (the Phase 5a text)", _d_def_syn),
    Template("disease", "phenotype", "1", "definition text plus the disease's HPO phenotype names", _d_phenotype,
             needs=("phenotypes",), circular_for=("shared_phenotypes",)),
    Template("disease", "literature", "1", "definition text plus up to five linked abstracts", _d_literature,
             needs=("abstracts",), circular_for=("time_split",)),
    Template("disease", "graph_context", "1", "definition text plus the names of linked genes, pathways and tissues",
             _d_graph, needs=("genes", "pathways", "tissues"),
             circular_for=("shared_genes", "shared_pathways", "disease_gene", "time_split", "network_similarity")),
    Template("gene", "names", "1", "symbol, full name and synonyms", _gene_names),
    Template("gene", "summary", "1", "names plus NCBI summary, UniProt function, GO terms and tissues", _gene_summary,
             needs=("summary",), circular_for=("time_split", "disease_gene")),
    Template("protein", "function", "1", "name, function, localisation, domains and pathways", _protein, needs=("function",)),
    Template("phenotype", "definition", "1", "HPO name, synonyms, definition and parent terms", _phenotype),
    Template("drug", "mechanism", "1", "name, mechanism, targets and class; no indications", _drug_mechanism,
             needs=("mechanism",)),
    Template("drug", "with_indications", "1", "mechanism text plus approved indications", _drug_indications,
             needs=("indications",), circular_for=("drug_indication", "time_split", "zero_shot")),
    Template("pathway", "description", "1", "Reactome name, description and member genes", _pathway),
    *(Template(t, "definition", "1", "name, synonyms and definition", _generic)
      for t in ("tissue", "cell_type", "metabolite", "anatomy", "biological_process", "molecular_function", "publication")),
]}
DEFAULT = {"disease": "definition_synonyms", "gene": "names", "phenotype": "definition", "drug": "mechanism",
           "pathway": "description", "protein": "function"}


def get(entity_type: str, name: str | None = None) -> Template:
    name = name or DEFAULT.get(entity_type, "definition")
    try:
        return TEMPLATES[(entity_type, name)]
    except KeyError:
        known = sorted(n for t, n in TEMPLATES if t == entity_type)
        raise KeyError(f"no template {name!r} for {entity_type!r}; known: {known or 'none for this entity type'}") from None


def render_all(template: Template, records: list[dict]) -> tuple[dict[str, str], int]:
    """({entity id: text}, number of records the template could not describe)."""
    out = {r["id"]: t for r in records if (t := template.render(r))}
    return out, len(records) - len(out)
