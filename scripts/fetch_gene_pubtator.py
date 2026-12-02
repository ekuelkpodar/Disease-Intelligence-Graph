"""PubTator3 gene mentions -> papers per human gene (NCBI Gene id). Streams the 760 MB file, keeps only counts."""
import gzip
from collections import defaultdict

import polars as pl

from dig.config import RAW
from dig.download import fetch

URL = "https://ftp.ncbi.nlm.nih.gov/pub/lu/PubTator3/gene2pubtator3.gz"
out = RAW / "pubtator3" / "gene_paper_counts.parquet"
if not out.exists():
    raw = fetch(URL, RAW / "pubtator3" / "gene2pubtator3.gz", timeout=600)
    counts: dict[str, int] = defaultdict(int)
    with gzip.open(raw, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) >= 3:
                for g in set(f[2].split(";")):
                    if g and g != "-":
                        counts[g] += 1
    pl.DataFrame({"ncbi_gene": list(counts), "papers": list(counts.values())}).write_parquet(out)
    raw.with_name(raw.name + ".meta.json").rename(out.with_name("gene2pubtator3.gz.meta.json"))
    raw.unlink()
print(pl.read_parquet(out).height, "genes")
