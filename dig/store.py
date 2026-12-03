"""v3 Phase 7a: the analytics store. The assembled graph as partitioned parquet plus one DuckDB file, and a
read-only SQL entry point (`dig query "<SQL>"`).

Layout (data/store/, gitignored like the rest of data/):
  nodes/node_type=<type>/*.parquet     hive-partitioned copy of data/graph/nodes.parquet
  edges/predicate=<PRED>/*.parquet     hive-partitioned copy of data/graph/edges.parquet
  dig.duckdb                           tables: nodes, edges, edges_shippable, sources, and one table per
                                       predictions/*.parquet (prefixed pred_, every row labelled a hypothesis)
                                       views: evidence_counts, source_counts, edge_sources_shippable
Everything is written by DuckDB itself (COPY ... PARTITION_BY, CREATE TABLE AS SELECT FROM read_parquet), which
streams, so the 7.2 M-edge graph never has to fit in memory (memory_limit is set for the 8 GB build machine).
The KGX and Neo4j exports are unchanged.

Edge schema. data/graph/edges.parquet is the collapsed graph (dig/graph/assemble.py `collapse`): one row per
(subject, predicate, object, evidence_type) with the parallel lists `sources`, `source_versions`, `source_scores`
(one entry per source), `n_sources`, `score` (the best source score) and `qualifiers` (a JSON object keyed by source
name). There is no scalar `source` column. `edges` is a plain copy; build() refuses a file without these columns.

Local-only data. `edges_shippable` applies the same rule as the web exporter (`shippable_edges` in
dig/web_entities.py) to sources that are local-only (LOCAL_ONLY_EDGE_SOURCES: non-commercial, no-redistribution or
unconfirmed licences):
  * an edge whose every source is local-only is dropped;
  * an edge with both kinds is kept with its shippable sources only: the local-only entries leave `sources`,
    `source_versions`, `source_scores` and the keys of `qualifiers`, `n_sources` is recounted and `score` becomes the
    best score among the sources that remain;
  * where that cannot be done safely the store fails closed: a list that is not parallel to `sources` and
    qualifiers that are not a JSON object become NULL on a stripped edge, a missing source name counts as
    local-only, and an edge with no source list is dropped.
It is a table, written once at build time, so the rule is not re-evaluated per query and build() can check the
result: it reads back every source name and qualifier key in `edges_shippable` and raises if `is_local_only` matches
one. The MCP server and the release tarball read that table (and `edge_sources_shippable`, one row per edge and
source), never `edges`. `edges` and data/store/edges/ keep everything and stay on the machine.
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

# Edge source names (entries of `sources`; case-insensitive prefix match) that must never leave the machine.
LOCAL_ONLY_EDGE_SOURCES = ("HMDB", "CTD", "FooDB", "DisGeNET", "LOINC", "HuRI", "BioPlex", "Deng", "ClinicalTrials",
                           "Nightingale", "OmniPath")
# sources.yaml keys with a restrictive or unconfirmed licence -> the pattern above that covers their edges, or None
# when the source never produces a graph edge (used for validation, features or report statistics only).
RESTRICTED = {"hmdb": "HMDB", "ctd_chem_disease": "CTD", "foodb": "FooDB", "disgenet": "DisGeNET", "loinc": "LOINC",
              "huri": "HuRI", "bioplex": "BioPlex", "deng_plasma_proteome_atlas": "Deng",
              "clinicaltrials_gov": "ClinicalTrials", "nightingale_nmr_atlas": "Nightingale", "omnipath": "OmniPath",
              "igv_reference_tracks": None}                         # candidate, app view only: never a graph edge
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
    """SQL predicate that is true for ONE source name that may be redistributed (`col` is a scalar expression, e.g.
    an element of `sources`). The SQL form of `not is_local_only(...)`; NULL for a NULL name."""
    return " AND ".join(f"NOT starts_with(lower({col}), '{p.lower()}')" for p in LOCAL_ONLY_EDGE_SOURCES)


# columns of the collapsed graph that the shippable filter reads or rewrites
EDGE_COLUMNS = ("subject", "predicate", "object", "evidence_type", "score", "sources", "source_versions",
                "source_scores", "qualifiers", "n_sources")


def _keep_sql() -> str:
    """1-based positions in `sources` of the sources that may ship (a missing name does not ship)."""
    return f"[i for i in range(1, len(sources) + 1) if sources[i] IS NOT NULL AND {shippable_sql('sources[i]')}]"


def shippable_edges_sql(table: str = "edges") -> str:
    """SELECT that returns the shippable form of a collapsed edge table (the rule is in the module docstring; it is
    the SQL counterpart of `shippable_edges` in dig/web_entities.py, and a test compares the two). `_keep` holds the
    1-based positions of the sources that may ship. List comprehensions are used instead of lambdas because the
    lambda syntax differs between DuckDB 1.x releases."""
    keep = _keep_sql()
    whole = "len(_keep) = len(sources)"                               # nothing to remove: the row is copied as it is

    def trimmed(col: str) -> str:
        return f"CASE WHEN {whole} THEN {col} WHEN len({col}) = len(sources) THEN list_select({col}, _keep) END"
    quals = ("CASE WHEN json_valid(qualifiers) AND json_type(qualifiers) = 'OBJECT' THEN CAST(to_json(map_from_entries("
             "[en for en in map_entries(json_transform(qualifiers, '\"MAP(VARCHAR, JSON)\"')) "
             f"if {shippable_sql('en.key')}])) AS VARCHAR) END")
    return (f"SELECT * EXCLUDE (_keep) REPLACE ("
            f"CASE WHEN {whole} THEN score WHEN len(source_scores) = len(sources) "
            f"THEN list_max(list_select(source_scores, _keep)) END AS score, "
            f"CASE WHEN {whole} THEN sources ELSE list_select(sources, _keep) END AS sources, "
            f"{trimmed('source_versions')} AS source_versions, {trimmed('source_scores')} AS source_scores, "
            f"CASE WHEN {whole} THEN qualifiers ELSE {quals} END AS qualifiers, "
            f"CAST(len(_keep) AS UINTEGER) AS n_sources) "
            f"FROM (SELECT *, {keep} AS _keep FROM {table}) WHERE len(_keep) > 0")


def _check_shippable(con: duckdb.DuckDBPyConnection) -> None:
    """Read `edges_shippable` back and raise if anything local-only is left. Uses the Python rule (`is_local_only`),
    not the SQL that built the table, so a mistake in the SQL cannot hide itself."""
    names = [r[0] for r in con.execute("SELECT DISTINCT unnest(sources) FROM edges_shippable").fetchall()]
    keys = [r[0] for r in con.execute(
        "SELECT DISTINCT unnest(json_keys(qualifiers)) FROM edges_shippable "
        "WHERE json_valid(qualifiers) AND json_type(qualifiers) = 'OBJECT'").fetchall()]
    bad = sorted({str(x) for x in names + keys if x is None or is_local_only(x)})
    ragged = con.execute(
        "SELECT count(*) FROM edges_shippable WHERE n_sources <> len(sources) OR len(sources) = 0 "
        "OR len(source_versions) <> len(sources) OR len(source_scores) <> len(sources)").fetchone()[0]
    if bad or ragged:
        raise RuntimeError(f"edges_shippable is not clean: local-only names {bad}, {ragged} rows with lists that are "
                           "not parallel. Nothing may be released from this store; fix dig/store.py.")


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
    have = set(duckdb.execute(f"SELECT * FROM read_parquet('{_q(edges)}') LIMIT 0").fetchnumpy())
    if missing := [c for c in EDGE_COLUMNS if c not in have]:
        raise ValueError(f"{edges} lacks {missing}: the store needs the collapsed graph that `make graph` writes "
                         "(dig/graph/assemble.py collapse), not a raw per-source edge table")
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
    con.execute(f"CREATE TABLE edges_shippable AS {shippable_edges_sql('edges')}")
    _check_shippable(con)
    con.execute("CREATE VIEW evidence_counts AS SELECT predicate, evidence_type, count(*) AS edges FROM edges GROUP BY ALL ORDER BY ALL")
    # one row per (edge, source): an edge with three sources is counted three times, once under each
    con.execute(f"CREATE VIEW source_counts AS SELECT source, source_version, evidence_type, count(*) AS edges, "
                f"coalesce({shippable_sql()}, false) AS shippable FROM (SELECT unnest(sources) AS source, "
                f"unnest(source_versions) AS source_version, evidence_type FROM edges) GROUP BY ALL ORDER BY edges DESC, source, source_version, evidence_type")
    con.execute("CREATE VIEW edge_sources_shippable AS SELECT subject, predicate, object, evidence_type, "
                "unnest(sources) AS source, unnest(source_versions) AS source_version, unnest(source_scores) AS source_score "
                "FROM edges_shippable")
    pred = []
    for f in sorted(predictions.glob("*.parquet")) if predictions.exists() else []:
        name = "pred_" + re.sub(r"\W+", "_", f.stem)
        con.execute(f"CREATE TABLE {name} AS SELECT *, 'predicted' AS evidence_type_, '{HYPOTHESIS_LABEL}' AS disclaimer "
                    f"FROM read_parquet('{_q(f)}')")
        pred.append(name)
    stats = {"nodes": con.execute("SELECT count(*) FROM nodes").fetchone()[0],
             "edges": con.execute("SELECT count(*) FROM edges").fetchone()[0],
             "edges_shippable": con.execute("SELECT count(*) FROM edges_shippable").fetchone()[0],
             "prediction_tables": pred}
    # same keys as the exporter's report (`local_only_filter` in reports/web_export.json), so the two can be compared
    stripped = con.execute(f"SELECT count(*) FROM (SELECT len({_keep_sql()}) AS k, len(sources) AS n FROM edges) "
                           "WHERE k > 0 AND k < n").fetchone()[0]
    stats["local_only_filter"] = {
        "edges_in": stats["edges"], "edges_dropped": stats["edges"] - stats["edges_shippable"], "edges_stripped": stripped,
        "by_source": dict(con.execute("SELECT source, sum(edges)::BIGINT FROM source_counts WHERE NOT shippable AND source IS NOT NULL "
                                      "GROUP BY source ORDER BY source").fetchall())}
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
    """Versioned release tarball of the SHIPPABLE graph only: nodes, edges_shippable (partitioned parquet, collapsed
    schema with local-only sources removed), sources, any extra files (e.g. the data card), and SHA256SUMS. The
    table is checked again before anything is written. Returns the manifest."""
    store = store or STORE
    con = connect(store / "dig.duckdb")
    try:
        _check_shippable(con)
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
