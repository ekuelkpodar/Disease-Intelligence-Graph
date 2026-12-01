"""HMDB 5.0 -> METABOLITE_ASSOCIATED / LIPID_ASSOCIATED / ION_ASSOCIATED, plus metabolite-level
HAS_DIAGNOSTIC_SIGNAL from abnormal concentrations.

Needs data/raw/hmdb/hmdb_metabolites.zip (manual browser download: hmdb.ca blocks scripts).
The multi-GB XML inside is stream-parsed straight from the zip (iterparse), never extracted.

Layer by ClassyFire taxonomy:
  super_class == "Lipids and lipid-like molecules"         -> LIPID_ASSOCIATED   (lipidomics)
  kingdom == "Inorganic compounds"                         -> ION_ASSOCIATED     (ionomics)
  everything else                                          -> METABOLITE_ASSOCIATED
Disease names map to MONDO by OMIM id when HMDB gives one, else exact label/synonym match.
Edges are curated (HMDB literature curation). Abnormal concentrations whose subject_condition
maps to a disease become HAS_DIAGNOSTIC_SIGNAL (signal_class 'metabolite_concentration').

Licence: free for non-commercial use with citation (Wishart et al., NAR 2022). HMDB-derived
files are never part of a redistributed bundle.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from xml.etree.ElementTree import iterparse

import polars as pl

from ..config import PROCESSED, RAW, source
from ..idmap import to_mondo
from .common import save_report, write_edges

NS = "{http://www.hmdb.ca}"
LIPID = "Lipids and lipid-like molecules"
INORGANIC = "Inorganic compounds"
ZIP = RAW / "hmdb" / "hmdb_metabolites.zip"


def _find(el, *tags):
    for t in tags:
        el = el.find(NS + t) if el is not None else None
    return el


def parse_xml(stream) -> tuple[list[dict], list[dict], list[dict]]:
    mets, dis, conc = [], [], []
    for _, el in iterparse(stream, events=("end",)):
        if el.tag != NS + "metabolite":
            continue
        acc = (_find(el, "accession").text or "").strip()
        tax = _find(el, "taxonomy")
        kingdom = (_find(tax, "kingdom").text or "").strip() if _find(tax, "kingdom") is not None else ""
        superc = (_find(tax, "super_class").text or "").strip() if _find(tax, "super_class") is not None else ""
        mets.append({"id": f"HMDB:{acc}", "name": (_find(el, "name").text or acc).strip(),
                     "formula": (_find(el, "chemical_formula").text or "").strip()
                     if _find(el, "chemical_formula") is not None else None,
                     "kingdom": kingdom, "super_class": superc})
        ds = _find(el, "diseases")
        for d in (ds if ds is not None else []):
            name = _find(d, "name")
            omim = _find(d, "omim_id")
            refs = _find(d, "references")
            pmids = [r.findtext(NS + "pubmed_id") for r in (refs if refs is not None else [])]
            dis.append({"met": f"HMDB:{acc}", "disease_name": (name.text or "").strip() if name is not None else "",
                        "omim": f"OMIM:{omim.text.strip()}" if omim is not None and omim.text else None,
                        "pmids": [p for p in pmids if p]})
        ab = _find(el, "abnormal_concentrations")
        for c in (ab if ab is not None else []):
            cond = c.findtext(NS + "subject_condition")
            if cond:
                conc.append({"met": f"HMDB:{acc}", "condition": cond.strip(),
                             "biospecimen": c.findtext(NS + "biospecimen"),
                             "value": c.findtext(NS + "concentration_value"),
                             "units": c.findtext(NS + "concentration_units")})
        el.clear()
    return mets, dis, conc


def _label_map() -> dict[str, str]:
    n = pl.read_parquet(PROCESSED / "nodes_disease.parquet", columns=["id", "name", "synonyms"])
    idx: dict[str, set[str]] = {}
    for i, name, syns in n.iter_rows():
        for s in [name, *syns]:
            idx.setdefault(s.lower().strip(), set()).add(i)
    return {k: next(iter(v)) for k, v in idx.items() if len(v) == 1}


def run(zip_path: Path = ZIP) -> dict:
    if not zip_path.exists():
        stats = {"status": "skipped", "reason": f"{zip_path} not found (manual download required)"}
        save_report("hmdb", stats)
        return stats
    v = source("hmdb")["version"]
    with zipfile.ZipFile(zip_path) as z:
        xml = next(n for n in z.namelist() if n.endswith(".xml"))
        with z.open(xml) as fh:
            mets, dis, conc = parse_xml(fh)
    M = pl.DataFrame(mets, infer_schema_length=None)
    layer = (pl.when(pl.col("super_class") == LIPID).then(pl.lit("lipid"))
             .when(pl.col("kingdom") == INORGANIC).then(pl.lit("ion")).otherwise(pl.lit("metabolite")))
    M = M.with_columns(layer.alias("layer"))
    lab = _label_map()
    D = pl.DataFrame(dis, infer_schema_length=None, schema_overrides={"pmids": pl.List(pl.Utf8)})
    D, ms = to_mondo(D, "omim", out="m_omim")
    D = D.with_columns(pl.col("disease_name").str.to_lowercase().replace_strict(lab, default=None).alias("m_lab"),
                       ).with_columns(pl.coalesce("m_omim", "m_lab").alias("mondo_id"),
                                      pl.when(pl.col("m_omim").is_not_null()).then(pl.lit("omim"))
                                      .when(pl.col("m_lab").is_not_null()).then(pl.lit("exact_label"))
                                      .alias("how"))
    unmapped = D.filter(pl.col("mondo_id").is_null()).group_by("disease_name").len().sort("len", descending=True)
    unmapped.write_csv("reports/ingest/hmdb_unmapped_diseases.tsv", separator="\t")
    D = D.filter(pl.col("mondo_id").is_not_null()).join(M.select(pl.col("id").alias("met"), "layer"), on="met")
    agg = D.group_by("mondo_id", "met", "layer").agg(pl.col("pmids").flatten().unique().sort(),
                                                      pl.col("how").first())
    pred = {"lipid": "LIPID_ASSOCIATED", "ion": "ION_ASSOCIATED", "metabolite": "METABOLITE_ASSOCIATED"}
    E = agg.select(
        pl.col("mondo_id").alias("subject"), pl.col("layer").replace_strict(pred).alias("predicate"),
        pl.col("met").alias("object"), pl.lit("HMDB").alias("source"), pl.lit(v).alias("source_version"),
        pl.lit("curated").alias("evidence_type"), pl.lit(None, dtype=pl.Float64).alias("score"),
        pl.struct("pmids", "how").map_elements(lambda r: json.dumps({"pmids": list(r["pmids"])[:25],
                                                                     "disease_mapping": r["how"]}),
                                               return_dtype=pl.Utf8).alias("qualifiers"))
    out = {}
    for p, rel in (("METABOLITE_ASSOCIATED", "metabolite_associated"), ("LIPID_ASSOCIATED", "lipid_associated")):
        e = write_edges(E.filter(pl.col("predicate") == p), rel)
        out[p] = {"edges": e.height, "diseases": e["subject"].n_unique(), "metabolites": e["object"].n_unique()}
    ions = E.filter(pl.col("predicate") == "ION_ASSOCIATED")
    ions.write_parquet(PROCESSED / "_ion_hmdb.parquet")
    out["ION_ASSOCIATED_hmdb"] = {"edges": ions.height, "diseases": ions["subject"].n_unique()}

    C = pl.DataFrame(conc, infer_schema_length=None)
    C = C.with_columns(pl.col("condition").str.to_lowercase().replace_strict(lab, default=None).alias("mondo_id"))
    C = C.filter(pl.col("mondo_id").is_not_null())
    cagg = C.group_by("mondo_id", "met").agg(pl.col("biospecimen").unique().sort(), pl.len().alias("n"))
    diag = cagg.select(
        pl.col("mondo_id").alias("subject"), pl.lit("HAS_DIAGNOSTIC_SIGNAL").alias("predicate"),
        pl.col("met").alias("object"), pl.lit("HMDB").alias("source"), pl.lit(v).alias("source_version"),
        pl.lit("curated").alias("evidence_type"), pl.lit(None, dtype=pl.Float64).alias("score"),
        pl.struct("biospecimen", "n").map_elements(
            lambda r: json.dumps({"signal_class": "metabolite_concentration", "biospecimens": list(r["biospecimen"]),
                                  "n_reported_concentrations": r["n"],
                                  "basis": "HMDB abnormal concentration in this condition"}),
            return_dtype=pl.Utf8).alias("qualifiers"))
    diag.write_parquet(PROCESSED / "_diag_hmdb.parquet")
    used = set(E["object"]) | set(diag["object"])
    M.filter(pl.col("id").is_in(list(used))).with_columns(
        pl.lit("biolink:SmallMolecule").alias("category"), pl.lit("HMDB").alias("source"),
        pl.lit(v).alias("source_version")).write_parquet(PROCESSED / "_nodes_metabolite_hmdb.parquet")
    stats = {"status": "ok", "source_version": v, "metabolites": M.height,
             "metabolites_by_layer": dict(M.group_by("layer").len().iter_rows()),
             "disease_links": len(dis), "disease_links_mapped": D.height, "omim_mapping": ms,
             "unmapped_disease_names": unmapped.height, **out,
             "HAS_DIAGNOSTIC_SIGNAL_hmdb": {"edges": diag.height, "diseases": diag["subject"].n_unique()}}
    save_report("hmdb", stats)
    return stats


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
