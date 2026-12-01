"""Project paths and the sources registry (sources.yaml)."""
from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw"
CACHE = DATA / "cache"
PROCESSED = DATA / "processed"
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"
PREDICTIONS = ROOT / "predictions"

for _p in (RAW, CACHE, PROCESSED, REPORTS, FIGURES):
    _p.mkdir(parents=True, exist_ok=True)


def _stringify_dates(x):
    """YAML turns 2026-11-11 into datetime.date; versions must stay strings."""
    if isinstance(x, dict):
        return {k: _stringify_dates(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_stringify_dates(v) for v in x]
    if isinstance(x, (date, datetime)):
        return x.isoformat()
    return x


@lru_cache(maxsize=1)
def sources() -> dict:
    with open(ROOT / "sources.yaml", encoding="utf-8") as fh:
        return _stringify_dates(yaml.safe_load(fh))


def source(key: str) -> dict:
    return sources()[key]


def file_url(key: str, name: str) -> str:
    """Resolve a file's URL from sources.yaml (explicit url, or base_url + name)."""
    s = source(key)
    for f in s.get("files", []):
        if f["name"] == name:
            return f.get("url") or s["base_url"] + name
    if "base_url" in s:
        return s["base_url"] + name
    raise KeyError(f"{key}: no file {name!r} in sources.yaml")
