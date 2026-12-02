"""Download the v2 Phase 2 sources approved on 2026-12-01 (cached; safe to re-run).

FooDB is a manual browser download (data/raw/foodb/). ChEMBL activities are fetched per drug by the analysis that
needs them. PubTator3 is reduced to per-MeSH paper counts and the 2.2 GB raw file is then deleted.
"""
import gzip
import re
import sys
import time
from collections import defaultdict

import polars as pl
import requests

from dig.config import RAW
from dig.download import UA, fetch, get

FILES = [
    ("austrian_comorbidity", "Data.zip"),
    ("hpa_single_cell", "rna_single_cell_type.tsv.zip"),
    ("gene_ontology", "go-basic.obo"), ("gene_ontology", "goa_human.gaf.gz"),
    ("drugcentral_dti", "drug.target.interaction.tsv.gz"),
    ("onsides", "onsides-v3.1.1.zip"),
    ("ctd_chem_disease", "CTD_chemicals_diseases.tsv.gz"),
]
OT = "https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/"
OT_SETS = [("26.09/output/", "target_safety_event"), ("26.09/output/", "openfda_significant_adverse_drug_reactions"),
           ("21.09/output/etl/parquet/", "associationByDatasourceDirect"), ("21.09/output/etl/parquet/", "indication"),
           ("21.09/output/etl/parquet/", "diseases")]
PUBTATOR = "https://ftp.ncbi.nlm.nih.gov/pub/lu/PubTator3/disease2pubtator3.gz"


def ot(base: str, name: str) -> None:
    rel = "26.09" if base.startswith("26") else "21.09"
    d = RAW / ("open_targets" if rel == "26.09" else "open_targets_2109") / name
    if (d / "_COMPLETE").exists():
        return
    html = requests.get(OT + base + name + "/", headers={"User-Agent": UA}, timeout=60).text
    parts = sorted(set(re.findall(r'href="([^"/?]+\.(?:parquet|json))"', html)))
    if not parts:
        raise RuntimeError(f"no parts listed for {rel}/{name}")
    for p in parts:
        fetch(OT + base + name + "/" + p, d / p)
    (d / "_COMPLETE").write_text("\n".join(parts))


def pubtator() -> None:
    """disease2pubtator3: PMID \\t type \\t concept id \\t mentions \\t resource. Keep papers per concept id."""
    out = RAW / "pubtator3" / "disease_paper_counts.parquet"
    if out.exists():
        return
    raw = fetch(PUBTATOR, RAW / "pubtator3" / "disease2pubtator3.gz", timeout=600)
    counts: dict[str, int] = defaultdict(int)
    years_pmid_max = 0
    with gzip.open(raw, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < 3:
                continue
            for cid in set(f[2].split(";")):
                if cid and cid != "-":
                    counts[cid] += 1
            years_pmid_max = max(years_pmid_max, int(f[0]) if f[0].isdigit() else 0)
    pl.DataFrame({"concept": list(counts), "papers": list(counts.values())}).write_parquet(out)
    meta = raw.with_name(raw.name + ".meta.json")
    meta.rename(out.with_name("disease2pubtator3.gz.meta.json"))
    raw.unlink()  # reduced; the raw file is not kept (sources.yaml)
    print(f"  pubtator3: {len(counts)} concepts, max PMID {years_pmid_max}")


failed = []
for k, n in FILES:
    t = time.time()
    try:
        p = get(k, n)
        print(f"ok   {k}/{n} {p.stat().st_size/1e6:.1f} MB {time.time()-t:.0f}s", flush=True)
    except Exception as e:  # noqa: BLE001 - keep going; report at the end
        failed.append((k, n, str(e)))
        print(f"FAIL {k}/{n}: {e}", flush=True)
for base, name in OT_SETS:
    t = time.time()
    try:
        ot(base, name)
        print(f"ok   open_targets {base[:5]}/{name} {time.time()-t:.0f}s", flush=True)
    except Exception as e:  # noqa: BLE001
        failed.append(("open_targets", name, str(e)))
        print(f"FAIL open_targets {base}/{name}: {e}", flush=True)
t = time.time()
try:
    pubtator()
    print(f"ok   pubtator3 {time.time()-t:.0f}s", flush=True)
except Exception as e:  # noqa: BLE001
    failed.append(("pubtator3", "disease2pubtator3", str(e)))
    print(f"FAIL pubtator3: {e}", flush=True)
print("FAILED:", failed)
sys.exit(1 if failed else 0)
