"""Download the roadmap R8 source approved on 2026-12-04 (cached; safe to re-run). About 4 MB.

  bioregistry   the Bioregistry registry export (CC0 1.0 for the curated parts), pinned to a commit. Read once by
                dig/sssom.py to check the identifier prefixes of the SSSOM mapping files. Nothing from it ships.
"""
from __future__ import annotations

from dig.config import RAW
from dig.download import fetch

COMMIT = "5a99724eb9918e043e6d2b2ad877b2a0d8d02a52"      # main on 2026-12-04
URL = f"https://raw.githubusercontent.com/biopragmatics/bioregistry/{COMMIT}/exports/registry/registry.json"


if __name__ == "__main__":
    fetch(URL, RAW / "bioregistry" / "registry.json")
