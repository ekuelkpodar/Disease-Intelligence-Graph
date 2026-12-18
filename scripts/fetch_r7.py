"""Download the roadmap R7 sources approved on 2026-12-07 (cached; safe to re-run). About 17 MB.

  danish_westergaard_2019   Supplementary Data 3 of Westergaard et al., Nat Commun 2019 (CC BY 4.0): comorbidity pairs
                            by sex from the Danish National Patient Registry. Shippable with attribution.
  danish_siggaard_2020      Supplementary Data 1 of Siggaard et al., Nat Commun 2020 (CC BY 4.0): directed disease
                            pairs from the same registry. Shippable with attribution.
  phecode_map_1_2_icd10     Phecode Map 1.2, ICD-10 (WHO, beta) and the phecode definitions. No licence is stated, so
                            LOCAL ONLY: the rows never leave data/, only counts reach a report.

The files have no version beside the article, so each is pinned by its SHA-256 as downloaded on 2026-12-07; a
different file stops the script.
"""
from __future__ import annotations

import hashlib
import sys

from dig.config import RAW
from dig.download import fetch

SPRINGER = "https://static-content.springer.com/esm/art%3A10.1038%2F{doi}/MediaObjects/{name}"
PHEWAS = "https://phewascatalog.org/phewas/data/{name}"
FILES = [   # (folder under data/raw, file name, URL, sha256)
    ("danish_westergaard_2019", "41467_2019_8475_MOESM6_ESM.txt",
     SPRINGER.format(doi="s41467-019-08475-9", name="41467_2019_8475_MOESM6_ESM.txt"), "7e15c6cd108734ee57fbe901ccd9fbdf9729a9a81042662e3ba909abd4f6725e"),
    ("danish_siggaard_2020", "41467_2020_18682_MOESM1_ESM.tsv",
     SPRINGER.format(doi="s41467-020-18682-4", name="41467_2020_18682_MOESM1_ESM.tsv"), "cfd82f69de7c111b9929127bd227f81175882b731b3466ea83acde890dd53c48"),
    ("phecode_map_1_2_icd10", "Phecode_map_v1_2_icd10_WHO_beta.csv.zip",
     PHEWAS.format(name="Phecode_map_v1_2_icd10_WHO_beta.csv.zip"), "b628c992a77739ad33141ea0db4beacfc4a2597f4f7dba00c1d769c742321034"),
    ("phecode_map_1_2_icd10", "phecode_definitions1.2.csv.zip",
     PHEWAS.format(name="phecode_definitions1.2.csv.zip"), "d4965d97f5f0bc7f54e2d0b8f854ac955e88719cf705487a0ca91b87cfc2a805"),
]


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


if __name__ == "__main__":
    bad = []
    for folder, name, url, want in FILES:
        path = fetch(url, RAW / folder / name)
        got = sha256(path)
        print(f"{folder}/{name}: {path.stat().st_size:,} bytes")
        if got != want:
            bad.append(f"{folder}/{name}: sha256 {got}, expected {want}")
    if bad:
        sys.exit("The file is not the one this project was written against; read it before using it:\n  " + "\n  ".join(bad))
