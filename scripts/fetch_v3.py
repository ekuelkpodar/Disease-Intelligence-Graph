"""Download the v3 Phase 1 interactome sources approved on 2026-12-02 (cached; safe to re-run).

  ppi_predicted_2025   Dryad doi:10.5061/dryad.15dv41p84, final_predictions.tar.gz + README only (CC0)
  huri                 HuRI (Luck et al. 2020, PMID 32296183) as curated by IntAct, PSICQUIC MITAB 2.5, paged (CC BY 4.0)
  bioplex              BioPlex 3.0 293T and HCT116 networks (no stated licence: local analysis only, never bundled)
  signor               SIGNOR human causal interactions (CC BY 4.0), approved 2026-12-02 (Phase 2)
  ot_study             Open Targets 26.09 `study` (CC0): study -> trait / QTL gene, for direction of effect (Phase 2)
  ot_regulatory        Open Targets 26.09 `biosample` + `enhancer_to_gene` (ENCODE-rE2G, CC0, 1.7 GB) (Phase 3a)
  pinnacle             PINNACLE embeddings, figshare 22708126 (CC BY 4.0, 1.2 GB) (Phase 3c)
  lincs                LINCS L1000 consensus signatures, figshare 3085426: genes.tsv + consensi-drugbank (CC BY 4.0) (Phase 4c)
  metabolights         MetaboLights EB-eye study dump + metabolite list (EBI terms / CC0 since 2025-04) (Phase 4b, report only)
  ncbi_gene            NCBI Homo_sapiens.gene_info + E-utilities gene summaries (Phase 5a; NCBI, no restrictions)
  ctgov                ClinicalTrials.gov API v2 bulk JSON export (Phase 5f; NLM, local only)
Tahoe-100M (Phase 4c) is not fetched: dig/v3/perturbation.py streams its shards and keeps only derived values.
OmniPath was not approved; it is not fetched. OT colocalisation (15.8 GB) is not fetched: direction of effect is
derived from the local credible sets instead (dig/v3/direction.py).
"""
from __future__ import annotations

import re
import sys

import requests

from dig.config import RAW
from dig.download import UA, fetch

OT = "https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/26.09/output/"
SIGNOR = "https://signor.uniroma2.it/getData.php?organism=9606"
DRYAD = "https://datadryad.org/api/v2/files/{}/download"
DRYAD_FILES = {"final_predictions.tar.gz": 4357020, "README.md": 4357029}
PSICQUIC = "https://www.ebi.ac.uk/Tools/webservices/psicquic/intact/webservices/current/search/query/pubid:32296183"
PAGE = 25_000
FIGSHARE = "https://ndownloader.figshare.com/files/{}"
PINNACLE = {"pinnacle_embeds.zip": 48005749}
MTBLS = "https://ftp.ebi.ac.uk/pub/databases/metabolights/eb-eye/"
MTBLS_FILES = ("eb_eye_metabolights_studies.xml", "metabolites_complete.json")
LINCS = {"genes.tsv": 4797604, "consensi-drugbank.tsv.bz2": 4797607}
BIOPLEX = {"BioPlex_293T_Network_10K_Dec_2019.tsv": "https://bioplex.hms.harvard.edu/data/BioPlex_293T_Network_10K_Dec_2019.tsv",
           "BioPlex_HCT116_Network_5.5K_Dec_2019.tsv": "https://bioplex.hms.harvard.edu/data/BioPlex_HCT116_Network_5.5K_Dec_2019.tsv"}


def huri() -> None:
    d = RAW / "huri"
    d.mkdir(parents=True, exist_ok=True)
    if (d / "_COMPLETE").exists():
        return
    n = int(requests.get(PSICQUIC, params={"format": "count"}, headers={"User-Agent": UA}, timeout=120).text)
    for k, first in enumerate(range(0, n, PAGE)):
        out = d / f"huri_intact_mitab25_{k:02d}.txt"
        if out.exists():
            continue
        r = requests.get(PSICQUIC, params={"format": "tab25", "firstResult": first, "maxResults": PAGE},
                         headers={"User-Agent": UA}, timeout=600)
        r.raise_for_status()
        tmp = out.with_suffix(".part")
        tmp.write_text(r.text)
        tmp.rename(out)
        print(f"huri page {k}: {r.text.count(chr(10))} rows", flush=True)
    (d / "_COMPLETE").write_text(f"records {n}\n")


def ot_dataset(name: str) -> None:
    d = RAW / "open_targets" / name
    if (d / "_COMPLETE").exists():
        return
    html = requests.get(OT + name + "/", headers={"User-Agent": UA}, timeout=60).text
    parts = sorted(set(re.findall(r'href="([^"/?]+\.parquet)"', html)))
    if not parts:
        raise RuntimeError(f"no parts listed for {name}")
    for p in parts:
        fetch(OT + name + "/" + p, d / p)
    (d / "_COMPLETE").write_text("\n".join(parts))

GENE_INFO = "https://ftp.ncbi.nlm.nih.gov/gene/DATA/GENE_INFO/Mammalia/Homo_sapiens.gene_info.gz"
ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
CTGOV = "https://clinicaltrials.gov/api/v2/studies/download?format=json.zip"


def ncbi_gene_summaries(batch: int = 400) -> None:
    """GeneID -> summary for protein-coding human genes (E-utilities esummary, POST, <= 3 requests/s). Resumable."""
    import gzip
    import json
    import time

    import polars as pl
    info = fetch(GENE_INFO, RAW / "ncbi_gene" / "Homo_sapiens.gene_info.gz")
    out = RAW / "ncbi_gene" / "gene_summaries.jsonl"
    with gzip.open(info, "rt") as fh:
        df = pl.read_csv(fh.read().encode(), separator="\t", columns=["GeneID", "type_of_gene"], infer_schema=False)
    ids = df.filter(pl.col("type_of_gene") == "protein-coding")["GeneID"].to_list()
    done = set()
    if out.exists():
        done = {json.loads(x)["GeneID"] for x in out.read_text().splitlines()}
    todo = [i for i in ids if i not in done]
    with open(out, "a") as fh:
        for k in range(0, len(todo), batch):
            chunk = todo[k:k + batch]
            r = requests.post(ESUMMARY, data={"db": "gene", "id": ",".join(chunk), "retmode": "json"},
                              headers={"User-Agent": UA}, timeout=120)
            r.raise_for_status()
            res = r.json()["result"]
            for i in chunk:
                x = res.get(i, {})
                fh.write(json.dumps({"GeneID": i, "symbol": x.get("name"), "summary": x.get("summary") or ""}) + "\n")
            time.sleep(0.4)
            print(f"  {min(k + batch, len(todo))}/{len(todo)} gene summaries", flush=True)


def main(which: set[str]) -> None:
    if not which or "ppi_predicted_2025" in which:
        for name, fid in DRYAD_FILES.items():
            fetch(DRYAD.format(fid), RAW / "ppi_predicted_2025" / name)
    if not which or "huri" in which:
        huri()
    if not which or "signor" in which:
        fetch(SIGNOR, RAW / "signor" / "signor_human_2026-12-02.tsv")
    if not which or "ot_study" in which:
        ot_dataset("study")
        ot_dataset("evidence_gene_burden")
    if not which or "ot_regulatory" in which:      # Phase 3a
        ot_dataset("biosample")
        ot_dataset("enhancer_to_gene")
    if not which or "pinnacle" in which:
        for name, fid in PINNACLE.items():
            fetch(FIGSHARE.format(fid), RAW / "pinnacle" / name)
    if not which or "lincs" in which:
        for name, fid in LINCS.items():
            fetch(FIGSHARE.format(fid), RAW / "lincs" / name)
    if not which or "metabolights" in which:
        for name in MTBLS_FILES:
            fetch(MTBLS + name, RAW / "metabolights" / name)
    if "ncbi_gene" in which:                      # Phase 5a (explicit only)
        ncbi_gene_summaries()
    if "ctgov" in which:                          # Phase 5f (explicit only)
        fetch(CTGOV, RAW / "clinicaltrials_gov" / "ctg-studies.json.zip", timeout=600)
    if not which or "bioplex" in which:
        for name, url in BIOPLEX.items():
            fetch(url, RAW / "bioplex" / name)


if __name__ == "__main__":
    main(set(sys.argv[1:]))
