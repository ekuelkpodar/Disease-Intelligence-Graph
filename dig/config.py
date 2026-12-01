"""Project paths and the sources registry (sources.yaml)."""
from __future__ import annotations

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


@lru_cache(maxsize=1)
def sources() -> dict:
    with open(ROOT / "sources.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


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
