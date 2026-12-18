"""Optional backend for the v4 pages: read-only, local files only.

    pip install '.[api]'
    DIG_API_MODEL=pubmedbert uvicorn dig.api.app:app --port 8000 --no-access-log     (then build the app with VITE_API_BASE)

What it is for: the static site cannot embed a query, so free-text semantic search needs a process that holds a model.
Everything else the pages show comes from the static files and works without this.

Defaults that matter:
  - no model is loaded unless DIG_API_MODEL names one, and only if its weights are already cached (nothing is downloaded);
  - no uploads, no writes, no telemetry, no call to any outside service; the code logs no query (start the server with
    --no-access-log, as `make v4-api` does, or its access log will hold query strings);
  - CORS allows only the origins in DIG_API_ORIGINS (comma-separated; default: none, same-origin only);
  - requests are bounded (query length, limit) and each route validates its input;
  - results carry their basis. Text similarity is never returned as a relationship.
It is a research tool on a private machine: there is no authentication, so do not expose it to the internet as is.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from ..config import REPORTS

MAX_QUERY, MAX_LIMIT = 500, 100
app = FastAPI(title="Disease Intelligence Graph v4 API", version="4.0", docs_url="/api/v4/docs", openapi_url="/api/v4/openapi.json",
              redoc_url=None)
_origins = [o.strip() for o in os.environ.get("DIG_API_ORIGINS", "").split(",") if o.strip()]
if _origins:
    app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET"], allow_headers=[])


@lru_cache(maxsize=1)
def _searcher():
    from ..v4 import service
    return service.searcher(os.environ.get("DIG_API_MODEL") or None)


def _json(name: str) -> dict:
    p = REPORTS / "v4" / name
    if not p.exists():
        raise HTTPException(404, f"reports/v4/{name} has not been generated on this machine")
    return json.loads(p.read_text())


@app.get("/api/v4/status")
def status() -> dict:
    _hs, info = _searcher()
    return {"mode": "backend", "search": info, "writes": False, "external_calls": False,
            "disclaimer": "Research tool. Not for clinical decisions. Text similarity is not evidence of a relationship."}


@app.get("/api/v4/models")
def models() -> dict:
    from ..embeddings import pipeline
    return pipeline.status()["models"]


@app.get("/api/v4/datasets")
def datasets() -> list[dict]:
    from ..embeddings import pipeline
    return pipeline.status()["collections"]


@app.get("/api/v4/search")
def search(q: str = Query(min_length=1, max_length=MAX_QUERY), limit: int = Query(20, ge=1, le=MAX_LIMIT),
           types: str | None = Query(None, max_length=100), min_similarity: float | None = Query(None, ge=-1, le=1)) -> dict:
    hs, info = _searcher()
    r = hs.search(q, limit, set(types.split(",")) if types else None, min_similarity=min_similarity)
    return {**r, "search": info}


@app.get("/api/v4/entities/{entity_id}/neighbors")
def neighbors(entity_id: str, k: int = Query(20, ge=1, le=MAX_LIMIT), method: str = Query("fused", pattern="^(fused|rrf)$"),
              semantic: str | None = Query(None, max_length=80)) -> dict:
    from ..v4 import service
    try:
        return service.neighbours(entity_id, k, None, semantic, method)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from None
    except FileNotFoundError as e:
        raise HTTPException(503, str(e)) from None


@app.get("/api/v4/similarity/compare")
def compare(a: str = Query(max_length=40), b: str = Query(max_length=40), semantic: str | None = Query(None, max_length=80),
            weights: str | None = Query(None, max_length=300, description="layer=weight,... (exploratory)")) -> dict:
    from ..cli_v4 import _weights
    from ..v4 import service
    try:
        return service.compare(a, b, _weights(weights), semantic)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except FileNotFoundError as e:
        raise HTTPException(503, str(e)) from None


@app.get("/api/v4/benchmarks")
def benchmarks() -> dict:
    return _json("benchmark.json")


@app.get("/api/v4/similarity/layers")
def layers() -> dict:
    return _json("similarity.json")
