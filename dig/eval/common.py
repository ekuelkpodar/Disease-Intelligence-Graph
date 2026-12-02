"""Paths and report helpers for v3 (reports/v3/, data/v3_cache/)."""
from __future__ import annotations

import json
from pathlib import Path

from ..config import DATA, REPORTS
from ..v2.common import _default

V3 = REPORTS / "v3"
V3.mkdir(parents=True, exist_ok=True)
CACHE = DATA / "v3_cache"
CACHE.mkdir(parents=True, exist_ok=True)
SEED = 20261203


def write_json(name: str, data: dict) -> Path:
    p = V3 / f"{name}.json"
    p.write_text(json.dumps(data, indent=2, default=_default))
    return p


def write_md(name: str, text: str) -> Path:
    p = V3 / f"{name}.md"
    p.write_text(text.strip() + "\n")
    return p


def load_json(name: str) -> dict | None:
    p = V3 / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None
