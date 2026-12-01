"""Helpers shared by every ingest module."""
from __future__ import annotations

import json
import re
from pathlib import Path

import polars as pl
import requests

from ..config import PROCESSED, RAW, REPORTS, source
from ..download import UA, fetch
from ..schema import conform

OT_VERSION = source("open_targets")["version"]
OT_BASE = source("open_targets")["base_url"]


def ot_dataset(name: str) -> Path:
    """Download every parquet part of an Open Targets dataset; return its local directory."""
    d = RAW / "open_targets" / name
    done = d / "_COMPLETE"
    if done.exists():
        return d
    html = requests.get(OT_BASE + name + "/", headers={"User-Agent": UA}, timeout=60).text
    parts = sorted(set(re.findall(r'href="([^"/?]+\.parquet)"', html)))
    if not parts:
        raise RuntimeError(f"no parquet parts listed for OT dataset {name}")
    for p in parts:
        fetch(OT_BASE + name + "/" + p, d / p)
    done.write_text("\n".join(parts))
    return d


def ot_scan(name: str) -> pl.LazyFrame:
    return pl.scan_parquet(str(ot_dataset(name) / "*.parquet"))


def write_edges(df: pl.DataFrame, relation: str) -> pl.DataFrame:
    df = conform(df).unique(subset=["subject", "predicate", "object", "source"], keep="first")
    df.write_parquet(PROCESSED / f"edges_{relation}.parquet")
    return df


def write_nodes(df: pl.DataFrame, node_type: str) -> pl.DataFrame:
    for c in ("id", "name", "category", "source", "source_version"):
        if c not in df.columns:
            raise ValueError(f"nodes_{node_type}: missing column {c}")
    df = df.unique(subset=["id"], keep="first")
    df.write_parquet(PROCESSED / f"nodes_{node_type}.parquet")
    return df


def qualifiers(*cols: str) -> pl.Expr:
    """JSON-encode the named columns into a single `qualifiers` string (nulls dropped)."""
    return pl.struct(list(cols)).map_elements(
        lambda r: json.dumps({k: v for k, v in r.items() if v is not None and v != []}, default=str) or None,
        return_dtype=pl.Utf8,
    ).alias("qualifiers")


def save_report(name: str, data: dict) -> None:
    """Merge a module's stats into reports/ingest/<name>.json."""
    out = REPORTS / "ingest"
    out.mkdir(exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(data, indent=2, default=str))
