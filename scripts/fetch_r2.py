"""Download the roadmap R2 genetics sources approved on 2026-12-03 (cached; safe to re-run). About 160 MB in total.

  gnomad_constraint   gnomAD v4.1 constraint metrics TSV (CC0), 95.5 MB
  tcrd_tdl            Pharos canonical development-level table (CC BY-SA 4.0), 44.6 MB
  finngen             R6, R12 and R13: manifest, SuSiE credible-set summaries (one small file per endpoint, about 7 MB per
                      release), the LoF burden hit list and the DF6, DF12 and DF13 endpoint definition spreadsheets. R6 (early 2022) is the baseline of the
                      prospective split: R5 (2021) was checked and its small files carry no gene or lead variant. No named licence: LOCAL ONLY.
The FinnGen per-endpoint summary statistics, annotation files and full fine-mapping output are NOT fetched.
eQTLGen and the UK Biobank genetic-correlation set are held, and are not fetched.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

import requests

from dig.config import RAW, source
from dig.download import UA, fetch

GCS = "https://storage.googleapis.com/"
LIST = GCS + "storage/v1/b/{bucket}/o"
SUFFIX = ".SUSIE.cred.summary.tsv"
WORKERS = 8
DEFS = "https://www.finngen.fi/sites/default/files/inline-files/"
# per release: manifest path, credible-set folder, burden hit list (None where the release has none)
LAYOUT = {"R6": ("summary_stats/R6_manifest.tsv", "finemapping/summaries/", None),
          "R12": ("summary_stats/finngen_R12_manifest.tsv", "finemap/summary/", "lof/data/finngen_R12_sig.txt"),
          "R13": ("summary_stats/finngen_R13_manifest.tsv", "finemap/summary/", "lof/data/finngen_R13_sig.txt")}


def listing(bucket: str, prefix: str) -> list[tuple[str, int]]:
    out, token = [], None
    while True:
        params = {"prefix": prefix, "fields": "items(name,size),nextPageToken", "maxResults": 1000}
        if token:
            params["pageToken"] = token
        r = requests.get(LIST.format(bucket=bucket), params=params, headers={"User-Agent": UA}, timeout=120)
        r.raise_for_status()
        d = r.json()
        out += [(i["name"], int(i["size"])) for i in d.get("items", [])]
        token = d.get("nextPageToken")
        if not token:
            return out


def finngen(release: str) -> None:
    bucket = f"finngen-public-data-{release.lower()}"
    d = RAW / "finngen" / release
    manifest, folder, burden = LAYOUT[release]
    fetch(GCS + f"{bucket}/{manifest}", d / f"finngen_{release}_manifest.tsv")
    if burden:
        fetch(GCS + f"{bucket}/{burden}", d / f"finngen_{release}_sig.txt")
    cred = d / "cred"
    cred.mkdir(parents=True, exist_ok=True)
    if (cred / "_COMPLETE").exists():
        return
    files = [(n, z) for n, z in listing(bucket, folder) if n.endswith(SUFFIX)]

    def one(name: str) -> None:
        out = cred / name.rsplit("/", 1)[1]
        if out.exists():
            return
        r = requests.get(GCS + f"{bucket}/{name}", headers={"User-Agent": UA}, timeout=120)
        r.raise_for_status()
        tmp = out.with_name(out.name + ".part")
        tmp.write_bytes(r.content)
        tmp.rename(out)

    with ThreadPoolExecutor(WORKERS) as pool:               # about 1,400 files of a few kB each: latency-bound
        for k, _ in enumerate(pool.map(one, [n for n, _ in files])):
            if k % 200 == 0:
                print(f"finngen {release}: {k}/{len(files)} credible-set files", flush=True)
    (cred / "_COMPLETE").write_text(f"files {len(files)}\nbytes {sum(z for _, z in files)}\n")


def main(which: list[str]) -> None:
    todo = which or ["gnomad_constraint", "tcrd_tdl", "finngen"]
    for key in ("gnomad_constraint", "tcrd_tdl"):
        if key in todo:
            url = source(key)["url"]
            fetch(url, RAW / key / url.rsplit("/", 1)[1])
    if "finngen" in todo:
        from dig.ingest.finngen_map import DEF_DIR, DEFINITIONS
        for name in DEFINITIONS.values():                   # endpoint definitions (ICD-10 patterns), under 1 MB each
            fetch(DEFS + name, DEF_DIR / name)
        for release in LAYOUT:
            finngen(release)


if __name__ == "__main__":
    main(sys.argv[1:])
