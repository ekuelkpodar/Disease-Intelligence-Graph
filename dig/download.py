"""Cached, resumable HTTP downloads.

Files land in data/raw/<source>/<name>. A file is downloaded once; partial downloads
(<name>.part) resume with an HTTP Range request. A sidecar <name>.meta.json records the URL,
size, sha256 and retrieval time so every artefact's provenance can be traced.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

from .config import RAW, file_url

UA = "disease-intelligence-graph/0.1 (research; python-requests)"
CHUNK = 1 << 20


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def fetch(url: str, dest: Path, retries: int = 5, timeout: int = 120) -> Path:
    """Download url to dest unless it is already complete. Resumes partial downloads."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return dest
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, retries + 1):
        have = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": UA}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with requests.get(url, headers=headers, stream=True, timeout=timeout) as r:
                if r.status_code == 416:  # already complete
                    break
                r.raise_for_status()
                mode = "ab" if have and r.status_code == 206 else "wb"
                with open(part, mode) as fh:
                    fh.writelines(r.iter_content(CHUNK))
            break
        except (requests.RequestException, OSError) as e:
            if attempt == retries:
                raise
            wait = 2 ** attempt
            print(f"  retry {attempt}/{retries} for {url} in {wait}s ({e})")
            time.sleep(wait)
    part.rename(dest)
    meta = {
        "url": url,
        "bytes": dest.stat().st_size,
        "sha256": _sha256(dest),
        "retrieved": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    dest.with_name(dest.name + ".meta.json").write_text(json.dumps(meta, indent=2))
    return dest


def get(source_key: str, name: str) -> Path:
    """Fetch a file registered in sources.yaml into data/raw/<source_key>/<name>."""
    return fetch(file_url(source_key, name), RAW / source_key / name)


def get_json(url: str, cache_path: Path, params: dict | None = None, timeout: int = 120) -> dict:
    """GET a JSON API response, caching it on disk so reruns don't hit the network."""
    if cache_path.exists():
        return json.loads(cache_path.read_text())
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, 6):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": UA}, timeout=timeout)
            r.raise_for_status()
            data = r.json()
            break
        except (requests.RequestException, ValueError):
            if attempt == 5:
                raise
            time.sleep(2 ** attempt)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.rename(cache_path)
    return data
