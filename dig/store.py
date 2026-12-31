"""v3 Phase 7a: the analytics store. The assembled graph as partitioned parquet plus one DuckDB file, and a
read-only SQL entry point (`dig query "<SQL>"`).

Layout (data/store/, gitignored like the rest of data/):
  nodes/node_type=<type>/*.parquet     hive-partitioned copy of data/graph/nodes.parquet
  edges/predicate=<PRED>/*.parquet     hive-partitioned copy of data/graph/edges.parquet
  dig.duckdb                           tables: nodes, edges, sources, and one table per predictions/*.parquet
                                       (prefixed pred_, every row labelled a hypothesis)
                                       views: edges_shippable, evidence_counts, source_counts
Everything is written by DuckDB itself (COPY ... PARTITION_BY, CREATE TABLE AS SELECT FROM read_parquet), which
streams, so the 7.2 M-edge graph never has to fit in memory (memory_limit is set for the 8 GB build machine).
The KGX and Neo4j exports are unchanged.

Local-only data. `edges` is the assembled graph as it is: one row per (subject, predicate, object, evidence_type) with
list columns `sources`, `source_versions`, `source_scores`, a per-source `qualifiers` JSON object and `score` = the
maximum over sources (dig/graph/assemble.py collapse). `edges_shippable` has the same rows and columns with every
local-only source (LOCAL_ONLY_EDGE_SOURCES: non-commercial, no-redistribution or unconfirmed licences) removed:
an edge whose every source is local-only is dropped; an edge with mixed sources keeps its shippable sources, and its
versions, scores, qualifiers, `n_sources` and `score` are recomputed from those alone (the same rule as
dig/web_entities.py shippable_edges). It adds `source` and `source_version`, the kept values joined by '; '.
The MCP server and the release tarball read that view, never `edges`. An uncollapsed edge table (scalar `source`
column) is filtered row by row. build() and release() read the view back (`check_shippable`) and raise if
`is_local_only` matches any source name or qualifier key in it, or if its per-source lists are not parallel, so a
mistake in the view's SQL or a malformed edge stops the build instead of shipping.
A test checks that every sources.yaml entry that may not be redistributed is either matched by a pattern here or
listed in NO_GRAPH_EDGES (sources that never produce a graph edge).
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tarfile
import time
from pathlib import Path

import duckdb

from .config import DATA, PREDICTIONS, sources

STORE = DATA / "store"
DB = STORE / "dig.duckdb"
GRAPH = DATA / "graph"
MEMORY_LIMIT = "2GB"
HYPOTHESIS_LABEL = "computational hypothesis, not a finding; not medical advice"

# Edge `source` values (case-insensitive prefix match) that must never leave the machine.
LOCAL_ONLY_EDGE_SOURCES = ("HMDB", "CTD", "FooDB", "DisGeNET", "LOINC", "HuRI", "BioPlex", "Deng", "ClinicalTrials",
                           "Nightingale", "OmniPath", "FinnGen", "eQTLGen", "UKBB-rg", "CollecTRI", "ClinPGx",
                           "RepurposingHub", "GRAND")
# sources.yaml keys with a restrictive or unconfirmed licence -> the pattern above that covers their edges, or None
# when the source never produces a graph edge (used for validation, features or report statistics only).
RESTRICTED = {"hmdb": "HMDB", "ctd_chem_disease": "CTD", "foodb": "FooDB", "disgenet": "DisGeNET", "loinc": "LOINC",
              "huri": "HuRI", "bioplex": "BioPlex", "deng_plasma_proteome_atlas": "Deng",
              "clinicaltrials_gov": "ClinicalTrials", "nightingale_nmr_atlas": "Nightingale", "omnipath": "OmniPath",
              "finngen": "FinnGen", "eqtlgen": "eQTLGen", "ukbb_genetic_correlation": "UKBB-rg",
              "collectri": "CollecTRI", "clinpgx": "ClinPGx", "repurposing_hub": "RepurposingHub", "grand": "GRAND",
              "metabolome_phenome_atlas": None,                     # R4 candidate, held: nothing downloaded
              "igv_reference_tracks": None,                         # candidate, app view only: never a graph edge
              "phecode_map_1_2_icd10": None, "phecodex_1_0_who": None,
              # R5 candidates whose terms were not found or not read (2026-12-31); nothing ingested, so no edge pattern.
              # An ingest for any of them must add its edge-source pattern here first.
              "humannet_v3": None, "iid_tissue_ppi": None, "corum_5": None, "interactome_insider": None}   # R7 candidates, no terms stated: a code map, never an edge
_NOT_SHIPPABLE = re.compile(r"^\s*(false|no\b|unknown|none|treat as local-only|only edges)", re.IGNORECASE)


def restricted_sources() -> list[str]:
    """sources.yaml keys whose `redistribute` field says no, unknown, or conditional."""
    out = []
    for k, v in sources().items():
        if isinstance(v, dict) and "redistribute" in v and _NOT_SHIPPABLE.match(str(v["redistribute"])):
            out.append(k)
    return out


def is_local_only(source: str) -> bool:
    """True for an edge source that must not leave the machine (same prefix rule as shippable_sql)."""
    s = str(source).lower()
    return any(s.startswith(p.lower()) for p in LOCAL_ONLY_EDGE_SOURCES)


def shippable_sql(col: str = "source") -> str:
    """SQL predicate that is true for edges that may be redistributed."""
    return " AND ".join(f"NOT starts_with(lower({col}), '{p.lower()}')" for p in LOCAL_ONLY_EDGE_SOURCES)


def _shippable_view(cols: set[str]) -> str:
    """SELECT for `edges_shippable`, for the collapsed edge table (list column `sources`) or an uncollapsed one."""
    if "sources" not in cols:
        return f"SELECT * FROM edges WHERE {shippable_sql()}"
    ok = shippable_sql("sources[i]")                       # i is the 1-based position in the parallel lists
    gone = f"list_filter(sources, lambda x: NOT ({shippable_sql('x')}))"
    patch = f"'{{' || array_to_string(list_transform({gone}, lambda x: to_json(x) || ': null'), ', ') || '}}'"
    out = {"sources": f"list_filter(sources, lambda x, i: {ok})"}
    for c in ("source_versions", "source_scores"):
        if c in cols:
            out[c] = f"list_filter({c}, lambda x, i: {ok})"
    if "source_scores" in cols:
        out["score"] = f"list_max(list_filter(source_scores, lambda x, i: {ok}))"
    if "qualifiers" in cols:                               # merge-patching a key with null removes it (RFC 7396)
        out["qualifiers"] = (f"CASE WHEN qualifiers IS NULL OR NOT json_valid(qualifiers) THEN NULL "
                             f"ELSE CAST(json_merge_patch(qualifiers, {patch}) AS VARCHAR) END")
    if "n_sources" in cols:
        out["n_sources"] = f"len(list_filter(sources, lambda x, i: {ok}))"
    replace = ", ".join(f"{expr} AS {c}" for c, expr in out.items())
    extra = "array_to_string(sources, '; ') AS source"
    if "source_versions" in cols:
        extra += ", array_to_string(source_versions, '; ') AS source_version"
    return (f"SELECT *, {extra} FROM (SELECT * REPLACE ({replace}) FROM edges "
            f"WHERE len(list_filter(sources, lambda x: {shippable_sql('x')})) > 0)")


def check_shippable(con: duckdb.DuckDBPyConnection) -> None:
    """Read `edges_shippable` back and raise if anything local-only is left. Uses the Python rule (`is_local_only`),
    not the SQL that defines the view, so a mistake in that SQL cannot hide itself. Also raises when the lists of a
    row are not parallel to `sources`: the view trims them by position, so it cannot be shown whose entries stayed."""
    cols = {r[0] for r in con.execute("DESCRIBE edges_shippable").fetchall()}
    if "sources" not in cols:                                        # uncollapsed table: one source per row
        names, keys, ragged = [r[0] for r in con.execute("SELECT DISTINCT source FROM edges_shippable").fetchall()], [], 0
    else:
        names = [r[0] for r in con.execute("SELECT DISTINCT unnest(sources) FROM edges_shippable").fetchall()]
        keys = [r[0] for r in con.execute(
            "SELECT DISTINCT unnest(json_keys(qualifiers)) FROM edges_shippable "
            "WHERE json_valid(qualifiers) AND json_type(qualifiers) = 'OBJECT'").fetchall()] if "qualifiers" in cols else []
        par = [f"len({c}) <> len(sources)" for c in ("source_versions", "source_scores") if c in cols]
        # counted on `edges` too: the view trims by position, which makes a ragged input row look parallel afterwards
        ragged = sum(con.execute(f"SELECT count(*) FROM {t} WHERE {' OR '.join(['len(sources) = 0', *par])}").fetchone()[0]
                     for t in ("edges", "edges_shippable"))
    bad = sorted({str(x) for x in names + keys if x is None or is_local_only(x)})
    if bad or ragged:
        raise RuntimeError(f"edges_shippable is not clean: local-only or missing source names {bad}, {ragged} rows whose "
                           "per-source lists are not parallel. Nothing may be released from this store.")


def _filter_report(con: duckdb.DuckDBPyConnection, cols: set[str]) -> dict:
    """What the shippable filter removed, with the keys of the exporter's report (`local_only_filter` in
    reports/web_export.json), so the two can be compared on the real graph."""
    n_in, n_out = (con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("edges", "edges_shippable"))
    stripped = 0
    if "sources" in cols:
        stripped = con.execute(f"SELECT count(*) FROM (SELECT len(list_filter(sources, lambda x: {shippable_sql('x')})) AS k, "
                               "len(sources) AS n FROM edges) WHERE k > 0 AND k < n").fetchone()[0]
    by = dict(con.execute("SELECT source, CAST(sum(edges) AS BIGINT) FROM source_counts WHERE NOT shippable GROUP BY source "
                          "ORDER BY source").fetchall())
    return {"edges_in": n_in, "edges_dropped": n_in - n_out, "edges_stripped": stripped, "by_source": by}


def _q(p: Path) -> str:
    return str(p).replace("'", "''")


def build(nodes: Path | None = None, edges: Path | None = None, out: Path | None = None,
          predictions: Path | None = None) -> dict:
    """Write the partitioned parquet and the DuckDB file. Returns counts and sizes."""
    t0 = time.time()
    nodes, edges, out = nodes or GRAPH / "nodes.parquet", edges or GRAPH / "edges.parquet", out or STORE
    predictions = PREDICTIONS if predictions is None else predictions
    for p in (nodes, edges):
        if not p.exists():
            raise FileNotFoundError(f"{p} not found: run `make graph` first")
    out.mkdir(parents=True, exist_ok=True)
    db = out / "dig.duckdb"
    for stale in (out / "nodes", out / "edges"):
        shutil.rmtree(stale, ignore_errors=True)
    db.unlink(missing_ok=True)
    con = duckdb.connect(str(db))
    con.execute(f"SET memory_limit='{MEMORY_LIMIT}'")
    con.execute(f"CREATE TABLE nodes AS SELECT * FROM read_parquet('{_q(nodes)}')")
    con.execute(f"CREATE TABLE edges AS SELECT * FROM read_parquet('{_q(edges)}') ORDER BY predicate, subject")
    con.execute(f"COPY nodes TO '{_q(out / 'nodes')}' (FORMAT parquet, PARTITION_BY (node_type))")
    con.execute(f"COPY edges TO '{_q(out / 'edges')}' (FORMAT parquet, PARTITION_BY (predicate))")
    con.execute("CREATE TABLE sources (key VARCHAR, name VARCHAR, version VARCHAR, license VARCHAR, redistribute VARCHAR, status VARCHAR)")
    con.executemany("INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?)",
                    [(k, str(v.get("name")), str(v.get("version", "")), str(v.get("license")),
                      str(v.get("redistribute", "")), str(v.get("status"))) for k, v in sources().items() if isinstance(v, dict)])
    cols = {r[0] for r in con.execute("DESCRIBE edges").fetchall()}
    con.execute(f"CREATE VIEW edges_shippable AS {_shippable_view(cols)}")
    check_shippable(con)
    con.execute("CREATE VIEW evidence_counts AS SELECT predicate, evidence_type, count(*) AS edges FROM edges GROUP BY ALL ORDER BY ALL")
    per_source = ("(SELECT unnest(sources) AS source, unnest(source_versions) AS source_version, evidence_type FROM edges)"
                  if "sources" in cols else "edges")
    con.execute(f"CREATE VIEW source_counts AS SELECT source, source_version, evidence_type, count(*) AS edges, "
                f"({shippable_sql()}) AS shippable FROM {per_source} GROUP BY ALL ORDER BY edges DESC")
    pred = []
    for f in sorted(predictions.glob("*.parquet")) if predictions.exists() else []:
        name = "pred_" + re.sub(r"\W+", "_", f.stem)
        con.execute(f"CREATE TABLE {name} AS SELECT *, 'predicted' AS evidence_type_, '{HYPOTHESIS_LABEL}' AS disclaimer "
                    f"FROM read_parquet('{_q(f)}')")
        pred.append(name)
    stats = {"nodes": con.execute("SELECT count(*) FROM nodes").fetchone()[0],
             "edges": con.execute("SELECT count(*) FROM edges").fetchone()[0],
             "edges_shippable": con.execute("SELECT count(*) FROM edges_shippable").fetchone()[0],
             "prediction_tables": pred, "local_only_filter": _filter_report(con, cols)}
    con.close()
    stats |= {"duckdb_bytes": db.stat().st_size,
              "parquet_bytes": sum(p.stat().st_size for p in out.rglob("*.parquet")),
              "seconds": round(time.time() - t0, 1)}
    (out / "store.json").write_text(json.dumps(stats, indent=1))
    return stats


def connect(db: Path | None = None) -> duckdb.DuckDBPyConnection:
    """Read-only connection to the store."""
    db = db or DB
    if not db.exists():
        raise FileNotFoundError(f"{db} not found: run `dig store` (needs data/graph) first")
    return duckdb.connect(str(db), read_only=True)


def query(sql: str, db: Path | None = None, limit: int | None = None) -> tuple[list[str], list[tuple]]:
    """Run one read-only statement. The connection is opened read-only, so writes fail in DuckDB itself."""
    con = connect(db)
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(limit) if limit else cur.fetchall()
        return cols, rows
    finally:
        con.close()


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def release(out: Path, store: Path | None = None, extra: list[Path] | None = None) -> dict:
    """Versioned release tarball of the SHIPPABLE graph only: nodes, edges_shippable (partitioned parquet), sources,
    any extra files (e.g. the data card), and SHA256SUMS. Returns the manifest."""
    store = store or STORE
    con = connect(store / "dig.duckdb")
    try:
        check_shippable(con)                    # again, on the store as it is now, before anything is written
    except Exception:
        con.close()
        raise
    stage = out.parent / (out.name + ".stage")
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    try:
        con.execute(f"COPY nodes TO '{_q(stage / 'nodes.parquet')}' (FORMAT parquet)")
        con.execute(f"COPY (SELECT * FROM edges_shippable) TO '{_q(stage / 'edges')}' (FORMAT parquet, PARTITION_BY (predicate))")
        con.execute(f"COPY sources TO '{_q(stage / 'sources.csv')}' (HEADER)")
        n_edges = con.execute("SELECT count(*) FROM edges_shippable").fetchone()[0]
    finally:
        con.close()
    for f in extra or []:
        shutil.copy(f, stage / f.name)
    files = sorted(p for p in stage.rglob("*") if p.is_file())
    sums = {str(p.relative_to(stage)): _sha256(p) for p in files}
    (stage / "SHA256SUMS").write_text("".join(f"{h}  {n}\n" for n, h in sums.items()))
    with tarfile.open(out, "w:gz") as tar:
        tar.add(stage, arcname=out.name.removesuffix(".tar.gz"))
    shutil.rmtree(stage)
    return {"tarball": str(out), "bytes": out.stat().st_size, "edges": n_edges, "files": len(sums),
            "sha256": _sha256(out)}
