"""Download the roadmap R3 sources approved on 2026-12-04 (cached; safe to re-run). About 450 MB, almost all DepMap.

  omnipath, collectri   interactions with their resources, and the per-resource licence records (LOCAL ONLY until the
                        per-edge licence filter has been reviewed)
  depmap                24Q4 CRISPR gene effect (429 MB) and the common-essential list (CC BY 4.0)
  synlethdb             3.0 curated human synthetic-lethal pairs (CC BY 4.0); the predicted pairs are NOT fetched
  repurposing_hub       drug annotations (non-commercial: LOCAL ONLY)
ClinPGx and GRAND are held; INDRA, Pathway Commons and SignaLink are rejected. None of them is fetched.
"""
from __future__ import annotations

import sys

from dig.config import RAW, source
from dig.download import fetch

OMNI = "https://omnipathdb.org/"
FIELDS = "fields=sources,references,curation_effort,type&genesymbols=1&format=tsv"


def main(which: list[str]) -> None:
    todo = which or ["omnipath", "depmap", "synlethdb", "repurposing_hub"]
    if "omnipath" in todo:
        d = RAW / "omnipath"
        fetch(OMNI + "resources?format=json", d / "resources.json")
        for ds in ("omnipath", "collectri"):
            fetch(OMNI + f"interactions?datasets={ds}&{FIELDS}", d / f"interactions_{ds}.tsv")
    for key in ("depmap", "synlethdb", "repurposing_hub"):
        if key in todo:
            url = source(key)["url"]
            name = {"depmap": "CRISPRGeneEffect.csv"}.get(key, url.rsplit("/", 1)[1])
            fetch(url, RAW / key / name)


if __name__ == "__main__":
    main(sys.argv[1:])
