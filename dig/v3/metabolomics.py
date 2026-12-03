"""v3 Phase 4b: metabolomics without HMDB (evaluation; report only, nothing ships).

1. GWAS Catalog metabolite-measurement studies (via the Open Targets 26.09 study table; descendants of EFO_0004725
   "metabolite measurement" and EFO_0004529 "lipid measurement", plus urate, glucose, bilirubin, serum creatinine) colocalised with disease GWAS credible sets (eCAVIAR CLPP >= 0.01, as in 4a). A
   colocalising pair says the metabolite level and the disease share a causal variant.
2. ChEBI mappability: Open Targets' EFO export carries no ChEBI cross-references, so metabolite traits cannot be
   keyed to ChEBI from it; counted, not worked around.
3. MetaboLights (EB-eye dump): study counts by organism, ChEBI coverage, and how many human studies name a MONDO
   disease in their title (exact label/synonym match). The dump's `disease` field is empty for every study.
Only aggregate counts are read from MetaboLights; submitter names/e-mails in the dump are never parsed.
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from collections import Counter

import polars as pl

from ..config import FIGURES, RAW
from ..eval.common import CACHE, write_json
from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
from . import direction as D
from . import regulatory as R

METABOLITE_MEASUREMENT = "EFO_0004725"
LIPID_MEASUREMENT = "EFO_0004529"
# clinical-chemistry small molecules that EFO files directly under "measurement", not under metabolite measurement
CLINICAL = {"EFO_0004531": "urate", "EFO_0004468": "glucose", "EFO_0004570": "bilirubin", "OBA_2050096": "serum creatinine"}
MTBLS = RAW / "metabolights" / "eb_eye_metabolights_studies.xml"
# (metabolite trait label in EFO, MONDO disease id, disease name): Mendelian-randomisation / clinical textbook pairs
TEXTBOOK = [("urate measurement", "MONDO:0005393", "gout"),
            ("glucose measurement", "MONDO:0005148", "type 2 diabetes mellitus"),
            ("bilirubin measurement", "MONDO:0012672", "cholelithiasis"),
            ("serum creatinine amount", "MONDO:0005300", "chronic kidney disease"),
            ("total cholesterol measurement", "MONDO:0005010", "coronary artery disorder")]


def metabolite_studies() -> pl.DataFrame:
    """(studyId, trait id, trait name) for GWAS studies of metabolite measurements."""
    d = pl.read_parquet(RAW / "open_targets" / "disease" / "*.parquet", columns=["id", "name", "ancestors", "dbXRefs"])
    mm = d.filter(pl.col("ancestors").list.contains(METABOLITE_MEASUREMENT) | pl.col("ancestors").list.contains(LIPID_MEASUREMENT)
                  | pl.col("id").is_in([METABOLITE_MEASUREMENT, LIPID_MEASUREMENT, *CLINICAL]))
    st = pl.read_parquet(RAW / "open_targets" / "study" / "*.parquet", columns=["studyId", "studyType", "traitFromSourceMappedIds"])
    st = (st.filter(pl.col("studyType") == "gwas").explode("traitFromSourceMappedIds")
            .rename({"traitFromSourceMappedIds": "trait"}).join(mm.select(pl.col("id").alias("trait"), pl.col("name").alias("trait_name")), on="trait"))
    return st.select("studyId", "trait", "trait_name")


def chebi_xrefs() -> dict:
    d = pl.read_parquet(RAW / "open_targets" / "disease" / "*.parquet", columns=["id", "ancestors", "dbXRefs"])
    mm = d.filter(pl.col("ancestors").list.contains(METABOLITE_MEASUREMENT) | pl.col("ancestors").list.contains(LIPID_MEASUREMENT)
                  | pl.col("id").is_in(list(CLINICAL)))
    n = mm.filter(pl.col("dbXRefs").list.eval(pl.element().str.to_uppercase().str.starts_with("CHEBI")).list.any()).height
    return {"metabolite_traits": mm.height, "with_chebi_xref": n}


def coloc(ms: pl.DataFrame) -> pl.DataFrame:
    """(trait, disease, clpp, vote) for metabolite-GWAS x disease-GWAS credible-set pairs (cached)."""
    f = CACHE / "coloc_metabolite_gwas.parquet"
    if f.exists():
        return pl.read_parquet(f)
    gw, _ = D._study_maps()
    cs = pl.scan_parquet(R.CS)

    def rows(lf: pl.LazyFrame) -> pl.LazyFrame:
        return (lf.select("studyLocusId", "studyId", "locus").explode("locus").unnest("locus")
                  .filter(pl.col("is95CredibleSet") & pl.col("beta").is_not_null() & (pl.col("beta") != 0))
                  .select("studyLocusId", "studyId", "variantId", "posteriorProbability", pl.col("beta").sign().cast(pl.Int8).alias("s")))
    m = rows(cs.filter(pl.col("studyId").is_in(ms["studyId"].unique().to_list()))).collect(engine="streaming")
    dis = [s for s in gw if s not in set(ms["studyId"])]
    g = (rows(cs.filter((pl.col("studyType") == "gwas") & pl.col("studyId").is_in(dis)))
         .filter(pl.col("variantId").is_in(m["variantId"].unique().implode())).collect(engine="streaming"))
    w = pl.col("posteriorProbability") * pl.col("posteriorProbability_m")
    pair = (g.join(m, on="variantId", suffix="_m")
              .group_by("studyLocusId", "studyLocusId_m", "studyId", "studyId_m")
              .agg(w.sum().alias("clpp"), (w * pl.col("s") * pl.col("s_m")).sum().alias("signed"))
              .filter(pl.col("clpp") >= D.CLPP_MIN))
    out = (pair.with_columns(pl.col("signed").sign().cast(pl.Int8).alias("vote"),
                             pl.col("studyId").replace_strict(gw, default=None, return_dtype=pl.List(pl.String)).alias("disease"))
              .explode("disease").drop_nulls("disease")
              .join(ms.rename({"studyId": "studyId_m"}), on="studyId_m")
              .select("trait", "trait_name", "disease", "clpp", "vote", "studyLocusId", "studyLocusId_m"))
    out.write_parquet(f)
    return out


def textbook(pairs: pl.DataFrame) -> list[dict]:
    """Specificity, not just presence: rank of the expected disease among all diseases the trait colocalises with,
    by the number of distinct disease GWAS loci colocalising (dense traits like glucose reach hundreds of diseases)."""
    out = []
    for tn, d, dn in TEXTBOOK:
        x = (pairs.filter(pl.col("trait_name") == tn).group_by("disease")
                  .agg(pl.col("studyLocusId").n_unique().alias("loci"), pl.col("clpp").max())
                  .sort(["loci", "clpp"], descending=True).with_row_index("rank", offset=1))
        hit = x.filter(pl.col("disease") == d)
        out.append({"trait": tn, "disease": dn, "found": hit.height > 0, "diseases_reached": x.height,
                    "rank": int(hit["rank"][0]) if hit.height else None, "loci": int(hit["loci"][0]) if hit.height else 0,
                    "clpp": float(hit["clpp"][0]) if hit.height else None})
    return out


def _text(e: ET.Element, tag: str) -> str:
    x = e.find(tag)
    return (x.text or "") if x is not None else ""


def metabolights(labels: dict[str, str]) -> dict:
    """Aggregate counts from the EB-eye dump (streamed; personal fields are skipped, never stored)."""
    if not MTBLS.exists():
        return {"available": False}
    pat = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(labels, key=len, reverse=True)) + r")\b") if labels else None
    org, n, chebi_studies, chebi_ids, human, human_disease, diseases = Counter(), 0, 0, set(), 0, 0, Counter()
    for _, e in ET.iterparse(MTBLS, events=("end",)):
        if e.tag != "entry":
            continue
        n += 1
        fields = {}
        for f in e.iter("field"):
            k = f.get("name")
            if k in ("organism", "disease"):
                fields.setdefault(k, []).append(f.text or "")
        orgs = set(fields.get("organism", []))
        for o in orgs:
            org[o] += 1
        ch = {r.get("dbkey") for r in e.iter("ref") if r.get("dbname") == "ChEBI"}
        chebi_studies += bool(ch)
        chebi_ids |= ch
        if "Homo sapiens" in orgs:
            human += 1
            title = _text(e, "name").lower()
            hits = {labels[m] for m in pat.findall(title)} if pat else set()
            if hits:
                human_disease += 1
                diseases.update(hits)
        e.clear()
    return {"available": True, "studies": n, "organisms": dict(org.most_common(4)), "studies_with_chebi": chebi_studies,
            "distinct_chebi": len(chebi_ids), "human_studies": human, "human_studies_title_names_mondo_disease": human_disease,
            "distinct_mondo_diseases_in_titles": len(diseases),
            "disease_field_filled": 0}


def _mondo_labels() -> dict[str, str]:
    """lower-case exact labels of MONDO diseases with >= 2 words or >= 6 letters (avoids 'cold', 'ra')."""
    from ..config import PROCESSED
    n = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name"]).drop_nulls()
    return {nm.lower(): i for i, nm in n.iter_rows() if i.startswith("MONDO:") and (" " in nm or len(nm) >= 6)}


def run() -> dict:
    t0 = time.time()
    ms = metabolite_studies()
    pairs = coloc(ms)
    by = pairs.group_by("trait", "disease").agg(pl.col("clpp").max(), pl.len().alias("loci"))
    named = ms.filter(~pl.col("trait_name").str.contains(r"(?i)\bratio\b|unknown|X-\d"))
    stats = {"gwas": {"studies": ms["studyId"].n_unique(), "traits": ms["trait"].n_unique(),
                      "traits_single_named_metabolite": named["trait"].n_unique()},
             "chebi": chebi_xrefs(),
             "coloc": {"locus_pairs": pairs.height, "trait_disease_pairs": by.height, "traits": by["trait"].n_unique(),
                       "diseases": by["disease"].n_unique(), "clpp_ge_0_5": by.filter(pl.col("clpp") >= 0.5).height},
             "textbook": textbook(pairs), "metabolights": metabolights(_mondo_labels()),
             "seconds": round(time.time() - t0, 1)}
    write_json("metabolomics", stats)
    figure(stats)
    from .index import metabolomics_md
    metabolomics_md(stats)
    return stats


def figure(s: dict) -> None:
    fig, ax = new_fig(1, 1, size=(7, 3.2))
    labels = ["metabolite GWAS\ntraits", "traits with a\nChEBI xref", "traits colocalising\nwith a disease", "diseases reached"]
    v = [s["gwas"]["traits"], s["chebi"]["with_chebi_xref"], s["coloc"]["traits"], s["coloc"]["diseases"]]
    ax.bar(range(4), v, color=[CATEGORICAL[i] for i in range(4)])
    for i, x in enumerate(v):
        ax.text(i, x, f"{x:,}", ha="center", va="bottom", fontsize=8, color=TEXT)
    ax.set_xticks(range(4), labels, fontsize=8)
    ax.set_ylabel("count", color=TEXT)
    ax.set_title("Metabolomics from open GWAS: what reaches diseases", fontsize=10)
    finish(fig, FIGURES / "v3_metabolomics.png", "GWAS Catalog metabolite studies and credible sets via Open Targets 26.09 (CC0); EFO xrefs.")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=1, default=str))
