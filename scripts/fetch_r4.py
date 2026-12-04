"""Download the roadmap R4 sources approved on 2026-12-04 (cached; safe to re-run). About 570 MB, of which 481 MB is
one Reactome file that covers every species (only its human gene rows are read).

  human_gem   Human-GEM 2.1.1 model and identifier tables (CC BY 4.0), pinned to the release tag
  chebi       ChEBI lite ontology (CC BY 4.0)
  rhea        Rhea reactions as RDF, the Swiss-Prot enzyme mapping and the pH 7.3 ChEBI mapping (CC BY 4.0)
  reactome    small molecule to reaction, small molecule to pathway, gene to reaction (CC0)
MetaNetX and the metabolome-phenome atlas are held; nothing under `rejected_r4` is fetched.
"""
from __future__ import annotations

import sys

from dig.config import RAW
from dig.download import fetch

HUMAN_GEM = "https://raw.githubusercontent.com/SysBioChalmers/Human-GEM/v2.1.1/model/"
RHEA = "https://ftp.expasy.org/databases/rhea/"
FILES = {
    "human_gem": [(HUMAN_GEM + f, f) for f in ("Human-GEM.yml", "metabolites.tsv", "genes.tsv")],
    "chebi": [("https://ftp.ebi.ac.uk/pub/databases/chebi/ontology/chebi_lite.obo.gz", "chebi_lite.obo.gz")],
    "rhea": [(RHEA + "rdf/rhea.rdf.gz", "rhea.rdf.gz"), (RHEA + "tsv/rhea2uniprot_sprot.tsv", "rhea2uniprot_sprot.tsv"),
             (RHEA + "tsv/chebi_pH7_3_mapping.tsv", "chebi_pH7_3_mapping.tsv"),
             (RHEA + "rhea-release.properties", "rhea-release.properties")],
    "reactome": [("https://reactome.org/download/current/" + f, f)
                 for f in ("ChEBI2Reactome.txt", "ChEBI2ReactomeReactions.txt", "Ensembl2ReactomeReactions.txt")],
}


def main(which: list[str]) -> None:
    for key in which or list(FILES):
        for url, name in FILES[key]:
            fetch(url, RAW / key / name)


if __name__ == "__main__":
    main(sys.argv[1:])
