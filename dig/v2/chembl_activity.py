"""ChEMBL bioactivities for a list of molecules, via the REST API (sources.yaml: chembl_activity_api).

Kept: human single-protein targets, standard_type in {IC50, Ki, Kd, EC50}, pchembl_value >= the given minimum.
qHTS "Potency" values are dropped (screening data, noisy). Every API page is cached under data/cache/chembl_activity/.
Targets are mapped to Ensembl genes through the target component's gene-symbol synonym and the graph's gene nodes.
"""
from __future__ import annotations

import hashlib

import polars as pl

from ..config import CACHE, PROCESSED
from ..download import get_json

API = "https://www.ebi.ac.uk/chembl/api/data"
TYPES = "IC50,Ki,Kd,EC50"
BATCH = 40
PAGE = 1000


def _pages(resource: str, params: dict, tag: str) -> list[dict]:
    out, offset = [], 0
    key = hashlib.sha1(repr(sorted(params.items())).encode()).hexdigest()[:16]
    while True:
        page = get_json(f"{API}/{resource}.json", CACHE / "chembl_activity" / tag / f"{key}_{offset:07d}.json",
                        params={**params, "limit": PAGE, "offset": offset}, timeout=180)
        recs = page[resource + "s" if not resource.endswith("y") else resource[:-1] + "ies"]
        out.extend(recs)
        offset += PAGE
        if offset >= page["page_meta"]["total_count"] or not recs:
            return out


def activities(molecules: list[str], pchembl_min: float = 6.0) -> pl.DataFrame:
    rows = []
    mols = sorted(set(molecules))
    for i in range(0, len(mols), BATCH):
        part = mols[i:i + BATCH]
        recs = _pages("activity", {"molecule_chembl_id__in": ",".join(part), "pchembl_value__gte": pchembl_min,
                                   "target_organism": "Homo sapiens", "standard_type__in": TYPES,
                                   "only": "molecule_chembl_id,target_chembl_id,pchembl_value,standard_type"}, "activity")
        rows += [(r["molecule_chembl_id"], r["target_chembl_id"], float(r["pchembl_value"]), r["standard_type"])
                 for r in recs if r.get("pchembl_value")]
    return pl.DataFrame(rows, schema=["molecule", "target_chembl", "pchembl", "type"], orient="row")


def target_genes(targets: list[str]) -> pl.DataFrame:
    """target_chembl_id -> Ensembl gene id, single-protein targets only."""
    sym2id = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).select("name", "id").iter_rows())
    rows = []
    ts = sorted(set(targets))
    for i in range(0, len(ts), BATCH):
        recs = _pages("target", {"target_chembl_id__in": ",".join(ts[i:i + BATCH]), "target_type": "SINGLE PROTEIN"},
                      "target")
        for r in recs:
            for comp in r.get("target_components") or []:
                for syn in comp.get("target_component_synonyms") or []:
                    if syn.get("syn_type") == "GENE_SYMBOL" and syn["component_synonym"] in sym2id:
                        rows.append((r["target_chembl_id"], sym2id[syn["component_synonym"]], syn["component_synonym"]))
                        break
    return pl.DataFrame(rows, schema=["target_chembl", "gene", "symbol"], orient="row").unique()


def gene_activities(molecules: list[str], pchembl_min: float = 6.0) -> pl.DataFrame:
    """molecule -> gene with the median pchembl over its measurements."""
    a = activities(molecules, pchembl_min)
    if a.is_empty():
        return pl.DataFrame(schema={"molecule": pl.Utf8, "gene": pl.Utf8, "symbol": pl.Utf8, "pchembl": pl.Float64, "n": pl.UInt32})
    tg = target_genes(a["target_chembl"].unique().to_list())
    return (a.join(tg, on="target_chembl").group_by("molecule", "gene", "symbol")
            .agg(pl.col("pchembl").median(), pl.len().alias("n")))
