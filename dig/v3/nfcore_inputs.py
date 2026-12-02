"""Write seed and network files for scripts/run_nfcore_dmd.sh (nf-core/diseasemodulediscovery)."""
from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

from ..config import PROCESSED
from ..netsci import common as nc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("diseases", nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for net in ("string", "huri"):
        pl.read_parquet(PROCESSED / "networks" / f"{net}.parquet", columns=["subject", "object"]) \
            .write_csv(a.out / f"network_{net}.tsv", separator="\t", include_header=False)
    G = nc.disease_genes()
    for d in a.diseases:
        (a.out / f"seeds_{d.replace(':', '_')}.txt").write_text("\n".join(sorted(G.get(d, ()))) + "\n")


if __name__ == "__main__":
    main()
