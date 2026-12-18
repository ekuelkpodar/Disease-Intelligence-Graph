"""`dig` command line (v3 Phase 7).

  dig store                      build data/store (partitioned parquet + dig.duckdb) from data/graph
  dig query "<SQL>" [--format table|csv|json] [--limit N]
                                 read-only SQL over the store, e.g.
                                 dig query "SELECT predicate, evidence_type, edges FROM evidence_counts"
  dig tables                     list tables and views with their columns
  dig release <out.tar.gz>       tarball of the shippable graph with checksums
  dig mcp                        start the read-only MCP server on stdio (see dig/mcp_server.py)

v4 commands (embeddings, vectorstore, semantic, similarity, multimodal, literature, research, benchmark, export) are
described in dig/cli_v4.py.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path


def _print(cols: list[str], rows: list[tuple], fmt: str) -> None:
    if fmt == "json":
        print(json.dumps([dict(zip(cols, r, strict=True)) for r in rows], indent=1, default=str))
    elif fmt == "csv":
        w = csv.writer(sys.stdout)
        w.writerow(cols)
        w.writerows(rows)
    else:
        cells = [[("" if v is None else str(v))[:60] for v in r] for r in rows]
        width = [max(len(c), *(len(r[i]) for r in cells)) if cells else len(c) for i, c in enumerate(cols)]
        print("  ".join(c.ljust(w) for c, w in zip(cols, width, strict=True)))
        print("  ".join("-" * w for w in width))
        for r in cells:
            print("  ".join(v.ljust(w) for v, w in zip(r, width, strict=True)))
        print(f"({len(rows)} row{'s' if len(rows) != 1 else ''})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dig", description="Disease Intelligence Graph: store, query, release, MCP server")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("store", help="build data/store from data/graph")
    q = sub.add_parser("query", help="read-only SQL over the store")
    q.add_argument("sql")
    q.add_argument("--format", choices=["table", "csv", "json"], default="table")
    q.add_argument("--limit", type=int, default=None, help="return at most N rows")
    q.add_argument("--db", type=Path, default=None, help="DuckDB file (default data/store/dig.duckdb)")
    t = sub.add_parser("tables", help="list tables and views")
    t.add_argument("--db", type=Path, default=None)
    r = sub.add_parser("release", help="tarball of the shippable graph with checksums")
    r.add_argument("out", type=Path)
    sub.add_parser("mcp", help="read-only MCP server on stdio")
    from . import cli_v4
    cli_v4.register(sub)
    a = ap.parse_args(argv)
    from . import store
    try:
        if a.cmd in cli_v4.COMMANDS:
            print(json.dumps(cli_v4.dispatch(a), indent=1, default=str))
        elif a.cmd == "store":
            print(json.dumps(store.build(), indent=1))
        elif a.cmd == "query":
            _print(*store.query(a.sql, a.db, a.limit), a.format)
        elif a.cmd == "tables":
            _print(*store.query("SELECT table_name, string_agg(column_name, ', ' ORDER BY ordinal_position) AS columns "
                                "FROM information_schema.columns GROUP BY table_name ORDER BY table_name", a.db), "table")
        elif a.cmd == "release":
            from .config import REPORTS
            card = REPORTS / "v3" / "data_card.md"
            print(json.dumps(store.release(a.out, extra=[card] if card.exists() else None), indent=1))
        elif a.cmd == "mcp":
            from . import mcp_server
            mcp_server.main()
    except (FileNotFoundError, KeyError) as e:
        print(f"dig: {e.args[0] if e.args else e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001  DuckDB raises its own hierarchy; show the message, not a traceback
        print(f"dig: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
