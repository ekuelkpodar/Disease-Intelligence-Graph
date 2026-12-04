"""Roadmap R2: ingest of the three genetics sources approved on 2026-12-03 (`python -m dig.ingest.genetics_r2`).

  gnomad_constraint   gnomAD v4.1 gene constraint (CC0, shippable)          -> data/processed/gene_constraint.parquet
  tcrd_tdl            Pharos/TCRD target development level (CC BY-SA 4.0,   -> data/processed/gene_tdl.parquet
                      shippable with attribution and share-alike)
  finngen             FinnGen R6, R12 and R13 manifests, SuSiE credible-set     -> data/processed/finngen/*.parquet
                      summaries and LoF burden hits (no named licence:         (LOCAL ONLY: never exported, bundled
                      local analysis only)                                      or committed)

Nothing here adds a graph edge or a predicate. Constraint and development level are gene attributes; the FinnGen
tables are inputs for a later prospective split.

Column names were read from the first lines of the real files on 2026-12-03. Every reader checks the columns it
needs and raises with the names it found, so a changed file fails loudly.

Caveats that must travel with these tables:
- The development level is current (2026), so as a feature on the 2021 time split it is leaky.
- A credible set's gene is `gene_most_severe`: the gene of the lead variant's most severe consequence. It is a
  positional annotation, not a causal assignment.
- FinnGen endpoints are not mapped to MONDO here. Without that mapping the tables cannot yet be used as labels.
- Burden hits are FinnGen's own list at -log10(p) > 3, which is far below exome-wide significance.
"""
from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from ..config import PROCESSED, RAW, source

CONSTRAINT_FILE = RAW / "gnomad_constraint" / "gnomad.v4.1.constraint_metrics.tsv"
TDL_FILE = RAW / "tcrd_tdl" / "pharos400_tdls_canonicals.csv"
FINNGEN_RAW = RAW / "finngen"
FINNGEN_OUT = PROCESSED / "finngen"
RELEASES = ("R6", "R12", "R13")            # R6 (early 2022) is the oldest release whose small files name a gene
LATEST = "R13"
TDL_ORDER = ("Tdark", "Tbio", "Tchem", "Tclin")           # least to most developed
CONSTRAINT_COLS = {"gene": "symbol", "gene_id": "gene", "transcript": "transcript", "lof.oe_ci.upper": "loeuf",
                   "lof.pLI": "pli", "lof.oe": "lof_oe", "mis.z_score": "mis_z", "syn.z_score": "syn_z",
                   "constraint_flags": "flags"}
MANIFEST_ALIASES = {"name": "phenotype", "n_cases": "num_cases", "n_controls": "num_controls"}   # R6 column names
CS_COLS = ("trait", "region", "cs_id", "cs_log10bf", "cs_size", "good_cs", "low_purity", "v", "p", "beta", "prob",
           "most_severe", "gene_most_severe")


def _need(df: pl.DataFrame | pl.LazyFrame, cols, what: str) -> None:
    have = df.collect_schema().names() if isinstance(df, pl.LazyFrame) else df.columns
    missing = [c for c in cols if c not in have]
    if missing:
        raise ValueError(f"{what}: columns {missing} not found; the file has {have[:25]}")


def _flag(col: str) -> pl.Expr:
    return pl.col(col).str.to_lowercase() == "true"


def symbol_map() -> dict[str, str]:
    """Approved gene symbol -> Ensembl gene (Open Targets 26.09 targets); a symbol on several genes is dropped."""
    t = pl.read_parquet(RAW / "open_targets" / "target" / "*.parquet", columns=["id", "approvedSymbol"])
    t = t.group_by("approvedSymbol").agg(pl.col("id").unique()).filter(pl.col("id").list.len() == 1)
    return dict(zip(t["approvedSymbol"], t["id"].list.first(), strict=True))


# ---------------------------------------------------------------- gnomAD constraint
def constraint(raw: pl.DataFrame, version: str) -> pl.DataFrame:
    """One row per Ensembl gene. The file has one row per transcript and lists RefSeq rows under NCBI gene ids; only
    Ensembl rows are kept, and per gene the MANE Select transcript wins, then the canonical one, then the lowest
    transcript id. LOEUF is the upper bound of the loss-of-function observed/expected interval (lower = more
    intolerant)."""
    _need(raw, [*CONSTRAINT_COLS, "canonical", "mane_select"], "gnomAD constraint")
    df = (raw.filter(pl.col("gene_id").str.starts_with("ENSG"))
          .with_columns(_flag("mane_select").alias("_mane"), _flag("canonical").alias("_canon"))
          .sort(["gene_id", "_mane", "_canon", "transcript"], descending=[False, True, True, False])
          .unique("gene_id", keep="first", maintain_order=True))
    num = ["loeuf", "pli", "lof_oe", "mis_z", "syn_z"]
    return (df.select(list(CONSTRAINT_COLS)).rename(CONSTRAINT_COLS)
            .with_columns([pl.col(c).cast(pl.Float64, strict=False) for c in num])
            .with_columns(pl.when(pl.col("flags") == "[]").then(None).otherwise(pl.col("flags")).alias("flags"),
                          pl.lit("gnomAD").alias("source"), pl.lit(version).alias("source_version"))
            .select("gene", "symbol", "transcript", *num, "flags", "source", "source_version").sort("gene"))


def read_constraint(path: Path = CONSTRAINT_FILE) -> pl.DataFrame:
    return pl.read_csv(path, separator="\t", infer_schema=False, null_values=["NA"], quote_char=None)


# ---------------------------------------------------------------- Pharos / TCRD development level
def tdl(raw: pl.DataFrame, accessions: dict[str, str], symbols: dict[str, str], version: str) -> pl.DataFrame:
    """One row per Ensembl gene: the most developed level among its proteins (Tclin > Tchem > Tbio > Tdark).
    The file's `ensembl_id` column holds protein identifiers (ENSP), so the gene comes from the UniProt accession
    (the map dig.ingest.networks_v3 uses) and, failing that, from the symbol. Proteins that map to no gene are
    dropped."""
    _need(raw, ["uniprot_id", "tdl", "symbol"], "TCRD development levels")
    bad = sorted(set(raw["tdl"].drop_nulls().unique().to_list()) - set(TDL_ORDER))
    if bad:
        raise ValueError(f"TCRD development levels: unknown level(s) {bad}")
    df = raw.with_columns(pl.col("uniprot_id").replace_strict(accessions, default=None).alias("_by_acc"),
                          pl.col("symbol").replace_strict(symbols, default=None).alias("_by_symbol"))
    df = df.with_columns(pl.coalesce("_by_acc", "_by_symbol").alias("gene"),
                         pl.col("tdl").replace_strict({t: i for i, t in enumerate(TDL_ORDER)}, default=None)
                         .cast(pl.Int8).alias("level")).drop_nulls(["gene", "level"])
    df = df.sort(["gene", "level", "uniprot_id"], descending=[False, True, False]).unique("gene", keep="first",
                                                                                         maintain_order=True)
    return df.select("gene", "symbol", pl.col("uniprot_id").alias("uniprot"), "tdl", "level",
                     pl.lit("TCRD").alias("source"), pl.lit(version).alias("source_version")).sort("gene")


# ---------------------------------------------------------------- FinnGen (local only)
def endpoints(manifests: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """One row per (release, endpoint) with case and control counts; `first_release` is the earliest of the
    releases read here, so an endpoint first seen in the newer release can be told apart."""
    parts = []
    for rel, m in manifests.items():
        m = m.rename({k: v for k, v in MANIFEST_ALIASES.items() if k in m.columns and v not in m.columns})
        _need(m, ["phenocode", "phenotype", "category", "num_cases", "num_controls"], f"FinnGen {rel} manifest")
        parts.append(m.select(pl.lit(rel).alias("release"), "phenocode", pl.col("phenotype").alias("name"), "category",
                              pl.col("num_cases").cast(pl.Int64), pl.col("num_controls").cast(pl.Int64)))
    df = pl.concat(parts)
    order = {r: i for i, r in enumerate(manifests)}                 # the order given, oldest first ("R6" > "R12" as text)
    first = (df.with_columns(pl.col("release").replace_strict(order).alias("_o")).sort("_o")
             .group_by("phenocode", maintain_order=True).agg(pl.col("release").first().alias("first_release")))
    return (df.join(first, on="phenocode").with_columns(pl.col("release").replace_strict(order).alias("_o"))
            .sort("_o", "phenocode").drop("_o"))


def credible_sets(raw: pl.DataFrame, release: str, symbols: dict[str, str]) -> pl.DataFrame:
    """One row per SuSiE credible set (the file's lead-variant summary). `gene` is the Ensembl id of
    `gene_most_severe` where the symbol maps to exactly one gene. Sets with no gene (the file writes "NA" for
    intergenic lead variants) or with an unmapped symbol (mostly non-coding genes) are kept with a null gene."""
    _need(raw, CS_COLS, f"FinnGen {release} credible sets")
    return (raw.select(pl.lit(release).alias("release"), pl.col("trait").alias("phenocode"), "cs_id", "region",
                       pl.col("cs_log10bf").cast(pl.Float64, strict=False), pl.col("cs_size").cast(pl.Int64, strict=False),
                       _flag("good_cs").alias("good_cs"), _flag("low_purity").alias("low_purity"),
                       pl.col("v").alias("lead_variant"), pl.col("p").cast(pl.Float64, strict=False),
                       pl.col("beta").cast(pl.Float64, strict=False), pl.col("prob").cast(pl.Float64, strict=False),
                       "most_severe", pl.col("gene_most_severe").replace("NA", None).alias("symbol"),
                       pl.col("gene_most_severe").replace_strict(symbols, default=None).alias("gene"))
            .unique(["phenocode", "cs_id"], keep="first", maintain_order=True).sort("phenocode", "cs_id"))


def burden_hits(raw: pl.DataFrame, release: str, symbols: dict[str, str]) -> pl.DataFrame:
    """FinnGen's own list of loss-of-function burden results at -log10(p) > 3. Only the first six columns are
    read; the last field of the file is a variable-length variant list."""
    _need(raw, ["PHENO", "GENE", "GENE_BETA", "GENE_MLOGP"], f"FinnGen {release} burden hits")
    return (raw.select(pl.lit(release).alias("release"), pl.col("PHENO").alias("phenocode"), pl.col("GENE").alias("symbol"),
                       pl.col("GENE").replace_strict(symbols, default=None).alias("gene"),
                       pl.col("GENE_BETA").cast(pl.Float64, strict=False).alias("beta"),
                       pl.col("GENE_MLOGP").cast(pl.Float64, strict=False).alias("mlogp"))
            .sort("phenocode", "symbol"))


def new_pairs(cs: pl.DataFrame, old: str, new: str = LATEST) -> pl.DataFrame:
    """(endpoint, gene) pairs with a good credible set in `new` and none at all in `old`, restricted to endpoints
    that have credible sets in both releases, so a pair is not "new" only because its endpoint was added."""
    ok = cs.filter(pl.col("gene").is_not_null())
    both = set(ok.filter(pl.col("release") == old)["phenocode"]) & set(ok.filter(pl.col("release") == new)["phenocode"])
    a = ok.filter((pl.col("release") == old) & pl.col("phenocode").is_in(sorted(both))).select("phenocode", "gene").unique()
    b = ok.filter((pl.col("release") == new) & pl.col("good_cs") & pl.col("phenocode").is_in(sorted(both))) \
        .select("phenocode", "gene").unique()
    return b.join(a, on=["phenocode", "gene"], how="anti").sort("phenocode", "gene")


def _read_tsv(path: Path, **kw) -> pl.DataFrame:
    return pl.read_csv(path, separator="\t", infer_schema=False, quote_char=None, **kw)


def read_credible_sets(release: str) -> pl.DataFrame:
    files = sorted((FINNGEN_RAW / release / "cred").glob("*.SUSIE.cred.summary.tsv"))
    if not files:
        raise FileNotFoundError(f"no FinnGen {release} credible-set files; run `make fetch-r2`")
    return pl.concat([_read_tsv(f).select(CS_COLS) for f in files])           # R6 repeats the `cs` header; unused


def read_burden(release: str) -> pl.DataFrame | None:
    """The header's last field holds commas and the rows have a ragged tail, so only the leading columns are kept.
    None when the release has no burden hit list (R6)."""
    path = FINNGEN_RAW / release / f"finngen_{release}_sig.txt"
    if not path.exists():
        return None
    rows = []
    with open(path, encoding="utf-8") as fh:
        head = fh.readline().rstrip("\n").split("\t")[:6]
        rows.extend(line.rstrip("\n").split("\t")[:6] for line in fh if line.strip())
    return pl.DataFrame(rows, schema=head, orient="row")


def run() -> dict:
    """Ingest whatever has been fetched; a source whose raw file is missing is reported as skipped."""
    out: dict = {}
    sym = symbol_map()
    if CONSTRAINT_FILE.exists():
        c = constraint(read_constraint(), str(source("gnomad_constraint")["version"]))
        c.write_parquet(PROCESSED / "gene_constraint.parquet")
        out["gnomad_constraint"] = {"genes": c.height, "with_loeuf": int(c["loeuf"].is_not_null().sum())}
    else:
        out["gnomad_constraint"] = "skipped: raw file missing"
    if TDL_FILE.exists():
        from .networks_v3 import _acc_map
        n_raw = pl.read_csv(TDL_FILE, infer_schema=False)
        t = tdl(n_raw, _acc_map(), sym, str(source("tcrd_tdl")["version"]))
        t.write_parquet(PROCESSED / "gene_tdl.parquet")
        out["tcrd_tdl"] = {"proteins_in_file": n_raw.height, "genes": t.height, **{k: int(n) for k, n in t.group_by("tdl").len().sort("tdl").iter_rows()}}
    else:
        out["tcrd_tdl"] = "skipped: raw file missing"
    have = [r for r in RELEASES if (FINNGEN_RAW / r / f"finngen_{r}_manifest.tsv").exists()]
    if have:
        FINNGEN_OUT.mkdir(parents=True, exist_ok=True)
        ep = endpoints({r: _read_tsv(FINNGEN_RAW / r / f"finngen_{r}_manifest.tsv") for r in have})
        cs = pl.concat([credible_sets(read_credible_sets(r), r, sym) for r in have])
        raw_bh = {r: read_burden(r) for r in have}
        bh = pl.concat([burden_hits(b, r, sym) for r, b in raw_bh.items() if b is not None])
        ep.write_parquet(FINNGEN_OUT / "endpoints.parquet")
        cs.write_parquet(FINNGEN_OUT / "credible_sets.parquet")
        bh.write_parquet(FINNGEN_OUT / "burden_hits.parquet")
        out["finngen"] = {"local_only": True, "releases": have,
                          "endpoints": {r: int((ep["release"] == r).sum()) for r in have},
                          "credible_sets": {r: int((cs["release"] == r).sum()) for r in have},
                          "credible_sets_with_gene": int(cs["gene"].is_not_null().sum()),
                          "burden_hits": {r: int((bh["release"] == r).sum()) for r in have if raw_bh[r] is not None}}
        if LATEST in have:
            out["finngen"]["new_endpoint_gene_pairs"] = {}
            for old in have:
                if old != LATEST:
                    npairs = new_pairs(cs, old)
                    npairs.write_parquet(FINNGEN_OUT / f"new_pairs_{old}_{LATEST}.parquet")
                    out["finngen"]["new_endpoint_gene_pairs"][f"{old}_to_{LATEST}"] = npairs.height
    else:
        out["finngen"] = "skipped: raw files missing"
    (PROCESSED / "genetics_r2.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
