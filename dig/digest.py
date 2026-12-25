"""Digests that tie data artifacts to each other.

`ordering_digest(ids)` identifies an ordered list of entity ids. Every file that indexes entities by row position
(similarity layers, pair tables, atlases) carries the digest of the list it was built on, and a reader refuses to
combine two files whose digests differ: the same row number would mean two different diseases.

The definition is fixed, so the browser can compute the same value (web/src/lib/comparison.ts):
SHA-256 of the ids joined with a newline, UTF-8, lower-case hex.
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path


def ordering_digest(ids: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()


def file_sha256(path: Path, block: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(block):
            h.update(chunk)
    return h.hexdigest()
