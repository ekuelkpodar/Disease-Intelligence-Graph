"""ChEMBL REST API pager (approved 2026-12-01 instead of the 5.4 GB SQLite dump).

Pages /drug_indication and /mechanism at 1,000 records per request. Every page is cached under
data/cache/chembl/, so an interrupted run resumes where it stopped.
"""
from __future__ import annotations

import polars as pl

from ..config import CACHE, RAW
from ..download import get_json

API = "https://www.ebi.ac.uk/chembl/api/data"
PAGE = 1000

FIELDS = {
    "drug_indication": ["drugind_id", "molecule_chembl_id", "parent_molecule_chembl_id", "mesh_id", "mesh_heading",
                        "efo_id", "efo_term", "max_phase_for_ind"],
    "mechanism": ["mec_id", "molecule_chembl_id", "parent_molecule_chembl_id", "target_chembl_id",
                  "action_type", "mechanism_of_action", "direct_interaction", "disease_efficacy"],
}


def fetch(resource: str) -> pl.DataFrame:
    out = RAW / "chembl" / f"{resource}.parquet"
    if out.exists():
        return pl.read_parquet(out)
    rows, offset = [], 0
    while True:
        page = get_json(f"{API}/{resource}.json", CACHE / "chembl" / resource / f"{offset:07d}.json",
                        params={"limit": PAGE, "offset": offset})
        recs = page[resource + "s"]
        rows.extend({k: r.get(k) for k in FIELDS[resource]} for r in recs)
        total = page["page_meta"]["total_count"]
        offset += PAGE
        if offset >= total or not recs:
            break
    df = pl.DataFrame(rows, infer_schema_length=None)
    if df.height != total:
        raise RuntimeError(f"{resource}: got {df.height} rows, API reports {total}")
    out.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(out)
    return df


def status() -> dict:
    return get_json(f"{API}/status.json", CACHE / "chembl" / "status.json")


if __name__ == "__main__":
    print(status())
    for r in FIELDS:
        print(r, fetch(r).shape)
