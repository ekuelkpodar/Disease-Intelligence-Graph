"""Shared paths and helpers for the v2 analyses."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..config import DATA, REPORTS

V2 = REPORTS / "v2"
V2.mkdir(parents=True, exist_ok=True)
CACHE = DATA / "v2_cache"
CACHE.mkdir(parents=True, exist_ok=True)
SEED = 20261202


def _default(o):
    if hasattr(o, "item"):
        return o.item()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def write_json(name: str, data: dict) -> Path:
    p = V2 / f"{name}.json"
    p.write_text(json.dumps(data, indent=2, default=_default))
    return p


def write_md(name: str, text: str) -> Path:
    p = V2 / f"{name}.md"
    p.write_text(text.strip() + "\n")
    return p


def load_json(name: str) -> dict | None:
    p = V2 / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None
