"""v3 additions to the web bundle, written under web/public/data/v3/.

  v3/disease/<ID>.json.gz   "where does the genetics act": genetics-weighted cell types (Tabula Sapiens, Phase 3b),
                            enhancer biosamples enriched for the disease's GWAS loci and the top enhancer-linked
                            genes with the biosample of their strongest link (ENCODE-rE2G, Phase 3a)
Only derived statistics ship (Tabula Sapiens and Census CC BY 4.0, OT CC0). Run on its own with `python -m dig.web_v3`.
"""
from __future__ import annotations

import json
import time

import polars as pl

from .config import PROCESSED, RAW
from .netsci import common as nc
from .v3 import celltype_genetic as CG
from .v3 import regulatory as RG
from .web_entities import OUT, _r, _w, fname

V3OUT = OUT / "v3"
TOP_CELLS, TOP_BIOSAMPLES, TOP_GENES = 8, 6, 8


def gene_links() -> pl.DataFrame:
    """(disease, gene, support, biosample) with MONDO propagation, keeping the biosample of the strongest link."""
    lg = RG._by_disease(pl.read_parquet(RG.OUT / "locus_gene.parquet"))
    direct = lg.sort("support", descending=True).group_by("disease", "geneId").first().select("disease", "geneId", "support", "biosample")
    anc = nc.ancestors()
    best: dict[tuple[str, str], tuple[float, str]] = {}
    for d, g, s, b in direct.iter_rows():
        for a in (d, *anc.get(d, ())):
            if s > best.get((a, g), (-1.0, ""))[0]:
                best[(a, g)] = (s, b)
    return pl.DataFrame([(d, g, s, b) for (d, g), (s, b) in best.items()],
                        schema={"disease": pl.String, "gene": pl.String, "support": pl.Float64, "biosample": pl.String}, orient="row")


def run() -> dict:
    t0 = time.time()
    names = dict(pl.read_parquet(RAW / "open_targets" / "biosample" / "*.parquet", columns=["biosampleId", "biosampleName"]).iter_rows())
    sym = dict(pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).drop_nulls().iter_rows())
    rec: dict[str, dict] = {}
    if CG.OUT.exists():
        ct = pl.read_parquet(CG.OUT).sort("z", descending=True)
        for (d,), x in ct.group_by("disease"):
            top = x.sort("z", descending=True).head(TOP_CELLS)
            rec.setdefault(d, {})["cells"] = [[c, _r(z, 2), _r(q, 4)] for c, z, q in top.select("cell_type", "z", "q").iter_rows()]
            rec[d]["cellGenes"] = int(x["n_genes"][0])
    enr_p = RG.OUT / "disease_biosample_enrichment.parquet"
    if enr_p.exists():
        enr = pl.read_parquet(enr_p)
        for (d,), x in enr.group_by("disease"):
            top = x.sort("z", descending=True).head(TOP_BIOSAMPLES)
            rec.setdefault(d, {})["biosamples"] = [[n or b, _r(z, 1), _r(e, 2)] for b, n, z, e in
                                                   top.select("biosampleId", "biosampleName", "z", "enrichment").iter_rows()]
            rec[d]["loci"] = int(x["n_loci"][0])
    if (RG.OUT / "locus_gene.parquet").exists():
        gl = gene_links()
        for (d,), x in gl.group_by("disease"):
            top = x.sort("support", descending=True).head(TOP_GENES)
            rec.setdefault(d, {})["genes"] = [[g, sym.get(g, g), _r(s, 3), names.get(b, b)] for g, s, b in
                                              top.select("gene", "support", "biosample").iter_rows()]
    size = 0
    for d, r in rec.items():
        size += _w(V3OUT / "disease" / f"{fname(d)}.json.gz", r)
    out = {"v3_disease_files": len(rec), "v3_disease_bytes": size, "seconds": round(time.time() - t0, 1)}
    print(json.dumps(out))
    return out


if __name__ == "__main__":
    run()
