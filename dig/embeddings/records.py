"""Entity records for the templates, read from the tables that exist on this machine.

Each loader returns (records, source) where source = {"table", "source", "source_version", "license_status"}. A loader
raises FileNotFoundError naming the missing table, so the CLI can report "pending data" instead of guessing.
"""
from __future__ import annotations

import gzip
from pathlib import Path

import polars as pl

from ..config import PROCESSED, RAW


def _need(path: Path, hint: str) -> Path:
    if not path.exists():
        raise FileNotFoundError(f"{path.relative_to(PROCESSED.parent.parent)} is missing ({hint})")
    return path


def _grouped(edges: pl.DataFrame, predicate: str, names: dict[str, str]) -> dict[str, list[str]]:
    e = edges.filter(pl.col("predicate") == predicate).select("subject", "object")
    out: dict[str, list[str]] = {}
    for s, o in e.iter_rows():
        if o in names:
            out.setdefault(s, []).append(names[o])
    return out


def diseases(context: bool = False) -> tuple[list[dict], dict]:
    """MONDO diseases. With `context`, phenotype, gene and pathway names are attached from the assembled graph
    (curated and statistical links only: text-mined and predicted links never enter an entity's text)."""
    f = _need(PROCESSED / "nodes_disease.parquet", "run `make backbone`")
    nd = pl.read_parquet(f, columns=["id", "name", "definition", "synonyms", "top_category", "rare", "source_version"])
    recs = nd.drop("source_version").to_dicts()
    src = {"table": "nodes_disease.parquet", "source": "MONDO", "source_version": nd["source_version"][0],
           "license_status": "shippable (CC BY 4.0)"}
    if context:
        from ..web_entities import shippable_edges
        g = _need(PROCESSED.parent / "graph" / "edges.parquet", "run `make graph`")
        nodes = pl.read_parquet(g.parent / "nodes.parquet", columns=["id", "name"])
        names = dict(nodes.iter_rows())
        e = shippable_edges(pl.read_parquet(g)).filter(pl.col("evidence_type").is_in(["curated", "statistical"]))
        ph, ge = _grouped(e, "HAS_PHENOTYPE", names), _grouped(e, "CAUSED_BY_GENE", names)
        gene_ids: dict[str, list[str]] = {}
        for s, o in e.filter(pl.col("predicate") == "CAUSED_BY_GENE").select("subject", "object").iter_rows():
            gene_ids.setdefault(s, []).append(o)
        g2p = _grouped(e, "PARTICIPATES_IN", names)                     # gene -> pathway names
        for r in recs:
            pw = sorted({p for g in gene_ids.get(r["id"], ()) for p in g2p.get(g, ())})
            r["phenotypes"], r["genes"], r["pathways"] = ph.get(r["id"]), ge.get(r["id"]), pw or None
        src["context"] = "graph edges, curated and statistical, shippable sources only"
    return recs, src


def genes() -> tuple[list[dict], dict]:
    """Protein-coding human genes from NCBI gene_info, keyed by Ensembl id. NCBI summaries are attached when
    data/raw/ncbi_gene/summaries.jsonl.gz is present (scripts/fetch_v3.py)."""
    f = _need(RAW / "ncbi_gene" / "Homo_sapiens.gene_info.gz", "run `python -m scripts.fetch_v3 ncbi_gene`")
    with gzip.open(f, "rt") as fh:
        info = pl.read_csv(fh.read().encode(), separator="\t", infer_schema=False,
                           columns=["GeneID", "Symbol", "Synonyms", "dbXrefs", "description", "type_of_gene"])
    info = (info.filter(pl.col("type_of_gene") == "protein-coding")
                .with_columns(pl.col("dbXrefs").str.extract(r"Ensembl:(ENSG\d+)").alias("id")).drop_nulls("id").unique("id").sort("id"))
    summ: dict[str, str] = {}
    sf = RAW / "ncbi_gene" / "summaries.jsonl.gz"
    if sf.exists():
        import json
        with gzip.open(sf, "rt") as fh:
            for line in fh:
                r = json.loads(line)
                if r.get("summary"):
                    summ[str(r.get("uid") or r.get("GeneID"))] = r["summary"]
    recs = [{"id": r["id"], "symbol": r["Symbol"], "name": None if r["description"] in ("-", None) else r["description"],
             "synonyms": [] if r["Synonyms"] in ("-", None) else r["Synonyms"].split("|"), "summary": summ.get(r["GeneID"])}
            for r in info.iter_rows(named=True)]
    return recs, {"table": "ncbi_gene/Homo_sapiens.gene_info.gz", "source": "NCBI Gene", "source_version": "snapshot",
                  "license_status": "shippable (public domain)", "summaries": len(summ)}


def nodes(entity_type: str) -> tuple[list[dict], dict]:
    """Any other entity type from the graph's node table (name, synonyms, definition where the table has them)."""
    f = _need(PROCESSED / f"nodes_{entity_type}.parquet", "this entity type needs the ingested graph tables: `make data`")
    df = pl.read_parquet(f)
    keep = [c for c in ("id", "name", "synonyms", "definition", "description", "mechanism") if c in df.columns]
    ver = df["source_version"][0] if "source_version" in df.columns and df.height else None
    return df.select(keep).to_dicts(), {"table": f.name, "source": df["source"][0] if "source" in df.columns and df.height else None,
                                        "source_version": ver, "license_status": "see sources.yaml"}


def load(entity_type: str, template_needs: tuple[str, ...] = ()) -> tuple[list[dict], dict]:
    if entity_type == "disease":
        return diseases(context=bool(set(template_needs) & {"phenotypes", "genes", "pathways", "tissues"}))
    if entity_type == "gene":
        return genes()
    return nodes(entity_type)
