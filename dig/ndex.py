"""Roadmap R8 item 3, first half: disease modules as NDEx CX2 network files (`python -m dig.ndex`, `make ndex`).

One file per disease tested in reports/netsci/disease_modules.parquet, written to data/export/ndex/ (gitignored).
Nothing is uploaded: sending the files to NDEx is a separate, outward step that this module does not take.

What a file holds
  nodes   the disease's genes in the STRING interactome's largest component: curated causal genes (CAUSED_BY_GENE)
          and GWAS loci with L2G >= 0.5 (GWAS_LOCUS), inherited from descendant MONDO classes, the same rule as
          dig/netsci/common.py `disease_genes`. Each node says which evidence types support it, whether the link is
          the disease's own or inherited from a subclass, and whether the gene is in the largest connected piece.
  edges   STRING 12.5 physical interactions (combined score >= 700) among those genes.
  network attributes: the module statistics copied from the report table (genes analysed, largest component, z, FDR),
          sources, licences and the caveats below.

What it does not hold
  * No predicted genes. DIAMOnD additions and link predictions are predictions and are never written here.
  * No gene whose only support comes from a local-only source. Gene links are read through `shippable_edges`
    (dig/web_entities.py), the same filter the web bundle uses, so a file may hold fewer genes than the analysis used.
    The statistics describe the analysed set; `genes_analysed` and `genes_in_file` are both written, and the
    description says so when they differ. The z-score was not recomputed for the smaller set.
  * No layout. Coordinates are optional in CX2 and none are written.

Caveats that travel with every file (in `description`): a significant module means the genes sit closer together in
the interactome than degree-matched random sets, which well-studied genes do more easily; the result depends on the
network (reports/v3/interactomes.md); it is a research hypothesis and not for clinical decisions.

Format. CX2 as read from the specification page on 2026-12-07 (cytoscape.org/cx/cx2/specification): descriptor first,
attribute declarations before data, one status object last; every attribute declared with its type; reserved network
attributes `name`, `description`, `version`; node attributes `name` (gene symbol) and `represents` (identifier). The
specification gives no CURIE form for `represents`; `ensembl:ENSG...` (the Bioregistry prefix) is used. `check_cx2`
tests the structure against those rules. The files were not loaded into Cytoscape or NDEx and not read with the
ndex2 client (not a project dependency), so that check is still owed.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

import polars as pl

from .config import DATA, REPORTS, sources

OUT = DATA / "export" / "ndex"
REPO = "https://github.com/ekuelkpodar/Disease-Intelligence-Graph"
L2G_MIN = 0.5                      # as dig/netsci/common.py
EVIDENCE_OF = {"CAUSED_BY_GENE": "curated", "GWAS_LOCUS": "statistical"}
INTERACTION = "physically interacts with"
CAVEAT = ("Research hypothesis, not for clinical decisions. A significant module means these genes sit closer "
          "together in the interactome than degree-matched random gene sets; well-studied genes have more known "
          "interactions, and the result changes with the network used. Predicted genes are not included.")

DECL = {
    "networkAttributes": {k: {"d": "string"} for k in (
        "name", "description", "version", "disease_id", "reference", "rights", "interactome", "generated_by")},
    "nodes": {"name": {"d": "string"}, "represents": {"d": "string"}, "evidence_types": {"d": "list_of_string"},
              "own_link": {"d": "boolean"}, "in_largest_component": {"d": "boolean"}},
    "edges": {"interaction": {"d": "string", "v": INTERACTION}},
}
DECL["networkAttributes"].update({
    "genes_analysed": {"d": "integer"}, "genes_in_file": {"d": "integer"}, "largest_component_analysed": {"d": "integer"},
    "largest_component_in_file": {"d": "integer"}, "module_z": {"d": "double"}, "module_fdr": {"d": "double"},
    "significant_module": {"d": "boolean"}})
_PY = {"string": str, "integer": int, "double": float, "boolean": bool}


def components(nodes: list[str], edges: list[tuple[str, str]]) -> list[set[str]]:
    """Connected pieces of an undirected graph, largest first (ties by smallest member)."""
    parent = {n: n for n in nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    out: dict[str, set[str]] = defaultdict(set)
    for n in nodes:
        out[find(n)].add(n)
    return sorted(out.values(), key=lambda s: (-len(s), min(s)))


def module_cx2(disease: str, name: str, genes: dict[str, dict], edges: list[tuple[str, str]], stats: dict,
               version: str, string_version: str = "12.5") -> list:
    """One disease module as a CX2 document (a list of aspects).

    genes: gene id -> {"symbol": str, "evidence": set of evidence types, "own": bool}.
    edges: undirected pairs; pairs with an end outside `genes`, self-pairs and repeats are left out.
    stats: the disease's row of the module report (n_genes, lcc, z, fdr), or {} when it was not tested.
    """
    ids = sorted(genes)
    pairs = sorted({(min(a, b), max(a, b)) for a, b in edges if a != b and a in genes and b in genes})
    comp = components(ids, pairs)
    biggest = comp[0] if comp and len(comp[0]) > 1 else set()
    num = {g: i for i, g in enumerate(ids)}
    nodes = [{"id": num[g], "v": {"name": genes[g].get("symbol") or g, "represents": f"ensembl:{g}",
                                  "evidence_types": sorted(genes[g]["evidence"]), "own_link": bool(genes[g]["own"]),
                                  "in_largest_component": g in biggest}} for g in ids]
    cx_edges = [{"id": i, "s": num[a], "t": num[b], "v": {"interaction": INTERACTION}} for i, (a, b) in enumerate(pairs)]
    desc = [f"Genes linked to {name} ({disease}) and the physical interactions among them."]
    net: dict = {"name": f"DIG disease module: {name}", "version": version, "disease_id": disease,
                 "reference": REPO, "interactome": f"STRING {string_version} physical, combined score >= 700",
                 "rights": "Gene links: Open Targets (CC0), OMIM-derived, Orphanet and ClinGen records as listed in "
                           "the project's sources.yaml; interactions: STRING (CC BY 4.0).",
                 "generated_by": "dig.ndex", "genes_in_file": len(ids), "largest_component_in_file": len(biggest)}
    if stats:
        net.update({"genes_analysed": int(stats["n_genes"]), "largest_component_analysed": int(stats["lcc"]),
                    "module_z": float(stats["z"]), "module_fdr": float(stats["fdr"]),
                    "significant_module": bool(stats["fdr"] < 0.05)})
        desc.append(f"In the analysis {int(stats['lcc'])} of {int(stats['n_genes'])} genes formed the largest connected "
                    f"piece (z = {stats['z']:.1f} against degree-matched random sets, FDR = {stats['fdr']:.3g}).")
        if int(stats["n_genes"]) != len(ids):
            desc.append(f"This file holds {len(ids)} genes: genes supported only by sources that may not be "
                        "redistributed are left out, and the statistics were not recomputed without them.")
    else:
        desc.append("This disease was not in the module analysis, so no statistic is given.")
    desc.append(CAVEAT)
    net["description"] = " ".join(desc)
    return [{"CXVersion": "2.0", "hasFragments": False},
            {"metaData": [{"name": "attributeDeclarations", "elementCount": 1},
                          {"name": "networkAttributes", "elementCount": 1},
                          {"name": "nodes", "elementCount": len(nodes)}, {"name": "edges", "elementCount": len(cx_edges)}]},
            {"attributeDeclarations": [DECL]},
            {"networkAttributes": [net]},
            {"nodes": nodes},
            {"edges": cx_edges},
            {"status": [{"error": "", "success": True}]}]


def _typed(value, d: str) -> bool:
    if d.startswith("list_of_"):
        return isinstance(value, list) and all(_typed(x, d[8:]) for x in value)
    if d == "double":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if d == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, _PY[d])


def check_cx2(doc: list) -> dict:
    """Structural check against the CX2 rules named in the module docstring. Raises ValueError; returns counts."""
    if not (isinstance(doc, list) and doc and doc[0].get("CXVersion") == "2.0"):
        raise ValueError("the first element must be the CX descriptor with CXVersion 2.0")
    if list(doc[-1]) != ["status"] or doc[-1]["status"][0].get("success") is not True:
        raise ValueError("the last element must be one successful status object")
    order = [next(iter(x)) for x in doc[1:-1]]
    asp = {k: x[k] for x in doc[1:-1] for k in x}
    if len(asp) != len(order):
        raise ValueError("an aspect appears twice")
    if "attributeDeclarations" not in asp or any(
            order.index(k) < order.index("attributeDeclarations") for k in order if k in ("networkAttributes", "nodes", "edges")):
        raise ValueError("attributeDeclarations must come before the data aspects")
    decl = asp["attributeDeclarations"]
    if len(decl) != 1 or len(asp.get("networkAttributes", [{}])) != 1:
        raise ValueError("attributeDeclarations and networkAttributes must each hold exactly one object")
    if any("a" in v or "v" in v for v in decl[0].get("networkAttributes", {}).values()):
        raise ValueError("network attributes cannot have an alias or a default")

    def values(kind: str, v: dict, where: str) -> None:
        for k, x in v.items():
            d = decl[0].get(kind, {}).get(k)
            if d is None:
                raise ValueError(f"{where}: attribute {k!r} is not declared")
            if not _typed(x, d["d"]):
                raise ValueError(f"{where}: attribute {k!r} is not of type {d['d']}")
    values("networkAttributes", asp.get("networkAttributes", [{}])[0], "network")
    seen: set[int] = set()
    for n in asp.get("nodes", []):
        if not isinstance(n.get("id"), int) or n["id"] in seen:
            raise ValueError(f"node id {n.get('id')!r} is missing, not an integer or repeated")
        seen.add(n["id"])
        if "id" in n.get("v", {}):
            raise ValueError("a node's attributes cannot hold `id`")
        values("nodes", n.get("v", {}), f"node {n['id']}")
    eids: set[int] = set()
    for e in asp.get("edges", []):
        if not isinstance(e.get("id"), int) or e["id"] in eids:
            raise ValueError(f"edge id {e.get('id')!r} is missing, not an integer or repeated")
        eids.add(e["id"])
        if e.get("s") not in seen or e.get("t") not in seen:
            raise ValueError(f"edge {e['id']} points at a node that is not in the file")
        values("edges", e.get("v", {}), f"edge {e['id']}")
    for m in asp.get("metaData", []):
        if "elementCount" in m and m["name"] in asp and m["elementCount"] != len(asp[m["name"]]):
            raise ValueError(f"metaData count for {m['name']} is wrong")
    return {"nodes": len(seen), "edges": len(eids)}


def disease_gene_links(E: pl.DataFrame, in_network: set[str], parents: dict[str, list[str]]) -> tuple[dict, dict]:
    """disease -> gene -> {"evidence": set, "own": bool}, from shippable gene links only, inherited up IS_A.

    E: collapsed graph edges (with `sources` when available). Returns the links and the filter's counts."""
    from .web_entities import shippable_edges
    E = E.filter(pl.col("predicate").is_in(list(EVIDENCE_OF)))
    E, counts = shippable_edges(E)
    E = E.filter((pl.col("predicate") == "CAUSED_BY_GENE") | (pl.col("score") >= L2G_MIN))
    own: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for d, p, g in E.select("subject", "predicate", "object").iter_rows():
        if g in in_network:
            own[d][g].add(EVIDENCE_OF[p])
    memo: dict[str, set[str]] = {}

    def anc(x: str, path: tuple = ()) -> set[str]:
        if x not in memo:
            s: set[str] = set()
            for p in parents.get(x, ()):
                if p not in path:
                    s.add(p)
                    s |= anc(p, (*path, x))
            memo[x] = s
        return memo[x]
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for d, gs in own.items():
        for target, is_own in [(d, True)] + [(a, False) for a in sorted(anc(d))]:
            for g, ev in gs.items():
                cur = out[target].setdefault(g, {"evidence": set(), "own": False})
                cur["evidence"] |= ev
                cur["own"] = cur["own"] or is_own
    return dict(out), counts


def file_name(disease: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", disease) + ".cx2"


def export(diseases: list[str], names: dict[str, str], symbols: dict[str, str], links: dict, ppi: list[tuple[str, str]],
           stats: dict[str, dict], out: Path, version: str, string_version: str = "12.5") -> dict:
    """Write one checked CX2 file per disease and an index. Returns the summary that is also written as export.json."""
    out.mkdir(parents=True, exist_ok=True)
    nbr: dict[str, set[str]] = defaultdict(set)
    for a, b in ppi:
        nbr[a].add(b)
        nbr[b].add(a)
    rows, skipped = [], []
    for d in diseases:
        gl = links.get(d)
        if not gl:
            skipped.append(d)
            continue
        genes = {g: {**v, "symbol": symbols.get(g, g)} for g, v in gl.items()}
        edges = [(a, b) for a in genes for b in nbr.get(a, ()) if a < b and b in genes]
        doc = module_cx2(d, names.get(d, d), genes, edges, stats.get(d, {}), version, string_version)
        n = check_cx2(doc)
        (out / file_name(d)).write_text(json.dumps(doc, separators=(",", ":")))
        net = doc[3]["networkAttributes"][0]
        rows.append({"disease": d, "name": names.get(d, d), "file": file_name(d), "nodes": n["nodes"], "edges": n["edges"],
                     "genes_analysed": net.get("genes_analysed"), "largest_component_in_file": net["largest_component_in_file"],
                     "significant_module": net.get("significant_module")})
    summary = {"version": version, "files": len(rows), "skipped_no_shippable_gene": skipped,
               "files_with_fewer_genes_than_analysed": sum(1 for r in rows if r["genes_analysed"] not in (None, r["nodes"])),
               "uploaded_to_ndex": False, "validated_with_ndex_or_cytoscape": False, "networks": rows}
    (out / "export.json").write_text(json.dumps(summary, indent=2))
    return summary


def run(out: Path = OUT, significant_only: bool = True) -> dict:
    """Export the tested disease modules. Needs the assembled graph (data/graph); says so when it is missing."""
    graph = DATA / "graph"
    if not (graph / "edges.parquet").exists():
        raise SystemExit("dig.ndex needs data/graph/edges.parquet and nodes.parquet (run `make graph` first); "
                         "nothing was written.")
    import datetime as dt
    have = set(pl.read_parquet_schema(graph / "edges.parquet"))
    cols = [c for c in ("subject", "predicate", "object", "evidence_type", "score", "sources", "source_versions",
                        "source_scores", "n_sources", "qualifiers") if c in have]
    E = pl.read_parquet(graph / "edges.parquet", columns=cols).filter(
        pl.col("predicate").is_in([*EVIDENCE_OF, "INTERACTS_WITH", "IS_A"]))
    N = pl.read_parquet(graph / "nodes.parquet", columns=["id", "name"])
    label = dict(zip(N["id"], N["name"], strict=True))
    from .netsci import common as c
    in_network = set(c.interactome().names)              # largest component of the STRING network, as analysed
    ppi = [(a, b) for a, b in E.filter(pl.col("predicate") == "INTERACTS_WITH").select("subject", "object").iter_rows()
           if a in in_network and b in in_network]
    parents: dict[str, list[str]] = defaultdict(list)
    for child, parent in E.filter(pl.col("predicate") == "IS_A").select("subject", "object").iter_rows():
        parents[child].append(parent)
    links, counts = disease_gene_links(E, in_network, parents)
    M = pl.read_parquet(REPORTS / "netsci" / "disease_modules.parquet")
    stats = {r["disease"]: r for r in M.iter_rows(named=True)}
    diseases = sorted(d for d, r in stats.items() if r["fdr"] < 0.05 or not significant_only)
    summary = export(diseases, label, label, links, ppi, stats, out, dt.date.today().isoformat(),
                     str(sources()["string"]["version"]))
    summary["significant_only"] = significant_only
    summary["local_only_filter"] = counts
    (out / "export.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    s = run()
    print(json.dumps({k: v for k, v in s.items() if k != "networks"}, indent=2))
