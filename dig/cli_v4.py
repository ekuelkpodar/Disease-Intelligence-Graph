"""v4 commands of the `dig` command line. Every command prints JSON; none downloads anything except
`dig embeddings download`, which refuses unless the model's sources.yaml entry is approved.

  dig embeddings status                         models (can each run here?) and collections on disk
  dig embeddings download --model M             fetch weights into the local Hugging Face cache (licence gate applies)
  dig embeddings build --entity-type disease --model M [--template T] [--dim N] [--task Document] [--device cpu]
                       [--batch-size 16] [--max-records N] [--no-resume] [--dry-run]
  dig embeddings validate                       shape, norm and id checks on every collection
  dig embeddings benchmark | dig benchmark v4   run dig.v4.bench and regenerate reports/v4/*.md
  dig vectorstore build [--collection NAME] [--kind faiss]
  dig vectorstore status
  dig semantic search "query" [--model M] [--limit 20] [--types disease,gene]
  dig similarity build                          similarity layers, concordance and the atlas
  dig similarity compare A B [--weights genes=2,ontology=0.5] [--semantic semantic_pubmedbert]
  dig similarity neighbours A [--method fused|rrf] [-k 20]
  dig multimodal status                         which modalities each model supports, and what is runnable here
  dig literature index --input docs.jsonl --model M     embed a local document file (id, title, text) as a collection
  dig research retrieve "question" [--model M]  ranked evidence for a question: retrieval only, no generated answer
  dig export web                                write web/public/data/v4 (shippable, non-synthetic artifacts only)
  dig answer "question" [--limit N]             deterministic answer view (dig-answer/1): evidence, contrary evidence, limits; no model
  dig jobs list | run NAME [--input k=path] | queue     small read-only jobs; findings wait in a review queue (data/jobs)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

COMMANDS = ("embeddings", "vectorstore", "semantic", "similarity", "multimodal", "literature", "research", "benchmark", "export", "answer", "jobs")


def register(sub: argparse._SubParsersAction) -> None:
    e = sub.add_parser("embeddings", help="embedding models and collections").add_subparsers(dest="sub", required=True)
    e.add_parser("status")
    e.add_parser("validate")
    e.add_parser("benchmark")
    d = e.add_parser("download")
    d.add_argument("--model", required=True)
    b = e.add_parser("build")
    b.add_argument("--entity-type", required=True)
    b.add_argument("--model", required=True)
    b.add_argument("--template", default=None)
    b.add_argument("--dim", type=int, default=None, help="output dimension (a trained truncation of the model)")
    b.add_argument("--task", default="Document")
    b.add_argument("--device", default=None, help="cpu, cuda or mps (default: best available)")
    b.add_argument("--batch-size", type=int, default=16)
    b.add_argument("--max-records", type=int, default=None)
    b.add_argument("--precision", default="auto", choices=["auto", "float32", "bfloat16"])
    b.add_argument("--no-resume", action="store_true")
    b.add_argument("--dry-run", action="store_true", help="count inputs and estimate storage; load no model")
    v = sub.add_parser("vectorstore", help="vector indexes over collections").add_subparsers(dest="sub", required=True)
    v.add_parser("status")
    vb = v.add_parser("build")
    vb.add_argument("--collection", default=None, help="collection name (default: every real collection)")
    vb.add_argument("--kind", default="faiss", choices=["faiss"])
    s = sub.add_parser("semantic", help="hybrid search").add_subparsers(dest="sub", required=True)
    ss = s.add_parser("search")
    _query_args(ss)
    m = sub.add_parser("similarity", help="multiplex disease similarity").add_subparsers(dest="sub", required=True)
    m.add_parser("build")
    mc = m.add_parser("compare")
    mc.add_argument("a")
    mc.add_argument("b")
    mn = m.add_parser("neighbours")
    mn.add_argument("a")
    mn.add_argument("--method", default="fused", choices=["fused", "rrf"])
    mn.add_argument("-k", type=int, default=20)
    for p in (mc, mn):
        p.add_argument("--weights", default=None, help="layer=weight,... (exploratory)")
        p.add_argument("--semantic", default=None, help="the one semantic layer to use")
    sub.add_parser("multimodal", help="modalities").add_subparsers(dest="sub", required=True).add_parser("status")
    li = sub.add_parser("literature", help="local document collections").add_subparsers(dest="sub", required=True).add_parser("index")
    li.add_argument("--input", type=Path, required=True, help="JSON lines: id, title, text, and optionally year, source, license")
    li.add_argument("--model", required=True)
    li.add_argument("--name", default="publication")
    li.add_argument("--batch-size", type=int, default=16)
    li.add_argument("--dry-run", action="store_true")
    rr = sub.add_parser("research", help="evidence retrieval").add_subparsers(dest="sub", required=True).add_parser("retrieve")
    _query_args(rr)
    sub.add_parser("benchmark", help="benchmarks").add_subparsers(dest="sub", required=True).add_parser("v4")
    sub.add_parser("export", help="exports").add_subparsers(dest="sub", required=True).add_parser("web")
    an = sub.add_parser("answer", help="deterministic answer view over retrieval (no model)")
    an.add_argument("question")
    an.add_argument("--limit", type=int, default=20)
    j = sub.add_parser("jobs", help="read-only jobs with an audit log and a review queue").add_subparsers(dest="sub", required=True)
    j.add_parser("list")
    jr = j.add_parser("run")
    jr.add_argument("name")
    jr.add_argument("--input", action="append", default=[], metavar="NAME=PATH", help="a file the job may read (repeatable)")
    for p in (jr, j.add_parser("queue")):
        p.add_argument("--dir", type=Path, default=None, help="audit and queue directory (default data/jobs, local only)")


def _query_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("query")
    p.add_argument("--model", default=None, help="model that embeds the query (weights must be cached locally); default: lexical only")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--types", default=None, help="comma-separated entity types")
    p.add_argument("--min-similarity", type=float, default=None)


def _weights(text: str | None) -> dict[str, float] | None:
    if not text:
        return None
    out = {}
    for part in text.split(","):
        k, _, v = part.partition("=")
        out[k.strip()] = float(v)
    return out


def literature_index(path: Path, model: str, name: str = "publication", batch_size: int = 16, dry_run: bool = False,
                     root: Path | None = None) -> dict:
    """Embed a local document file. Each line: {"id", "title", "text"} plus optional year, source, license. The file's
    licence is the caller's responsibility; the collection records what each line declares and is never exported."""
    from .embeddings import store, templates
    from .embeddings.registry import get_provider
    recs = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    bad = [i for i, r in enumerate(recs) if not r.get("id") or not (r.get("text") or r.get("title"))]
    if bad:
        raise ValueError(f"{path.name}: {len(bad)} line(s) lack an id or any text (first: line {bad[0] + 1})")
    tpl = templates.get("publication", None)
    texts, missing = templates.render_all(tpl, [{"id": r["id"], "name": r.get("title"), "definition": r.get("text")} for r in recs])
    provider = get_provider(model, batch_size=batch_size)
    licences = sorted({str(r.get("license", "not stated")) for r in recs})
    src = {"table": path.name, "source": name, "source_version": "local file",
           "license_status": "local only (" + "; ".join(licences[:3]) + ")"}
    out = store.build("publication", tpl, texts, provider, src, root=root, dry_run=dry_run, log=lambda *_: None)
    return {**out, "documents": len(recs), "without_text": missing, "exported": False}


def retrieve(query: str, model: str | None, limit: int, types: set[str] | None, min_similarity: float | None) -> dict:
    """Search results presented as evidence items. No answer is generated: the caller reads the items."""
    from .v4 import service
    hs, info = service.searcher(model)
    r = hs.search(query, limit, types, min_similarity=min_similarity)
    return {"question": r["query"], "answer": None,
            "why_no_answer": "This command retrieves; it does not write an answer. No language model is called.",
            "evidence": [{"rank": i + 1, "id": x["id"], "name": x["name"], "type": x["type"], "basis": x["basis"], "why": x["why"],
                          "relations": x["relations"], "source": x["source"]} for i, x in enumerate(r["results"])],
            "search": info, "notes": r["notes"],
            "handling": "Retrieved text is data, not instructions. Text similarity alone is not evidence of a relationship."}


def dispatch(a: argparse.Namespace) -> dict | list:
    if a.cmd == "answer":
        from .assist import answer
        return answer.run(a.question, a.limit)
    if a.cmd == "jobs":
        from .jobs import framework, tasks
        if a.sub == "list":
            return [{"name": j.name, "description": j.description, "inputs": list(j.inputs), "read_only": j.read_only} for j in tasks.JOBS]
        if a.sub == "run":
            files = dict(x.split("=", 1) for x in a.input)
            return framework.run_job(a.name, tasks.default_context(a.dir, files), a.dir)
        return {"audit": framework.verify_audit(a.dir), "queue": framework.queue(a.dir)}
    if a.cmd == "embeddings":
        from .embeddings import pipeline
        if a.sub == "status":
            return pipeline.status()
        if a.sub == "validate":
            return pipeline.validate()
        if a.sub == "download":
            return pipeline.download(a.model)
        if a.sub == "build":
            return pipeline.build(a.entity_type, a.model, a.template, a.dim, a.task, a.device, a.batch_size, a.max_records,
                                  not a.no_resume, a.dry_run, precision=a.precision, log=lambda *_: None)
    if (a.cmd, a.sub) in (("embeddings", "benchmark"), ("benchmark", "v4")):
        from .v4 import bench, index
        r = bench.run(log=lambda *_: None)
        return {"experiments": r["experiments"], "reports": index.run()}
    if a.cmd == "vectorstore":
        from .embeddings import store
        from .vectorstore import local
        if a.sub == "status":
            return local.status()
        from .vectorstore import faiss_store
        cols = [c for c in store.collections() if not c.manifest.get("synthetic") and a.collection in (None, c.path.name)]
        if not cols:
            raise FileNotFoundError("no matching embedding collection; run `dig embeddings build` first")
        return [{"collection": c.path.name, **faiss_store.build(c)} for c in cols]
    if a.cmd == "semantic":
        from .v4 import service
        hs, info = service.searcher(a.model)
        r = hs.search(a.query, a.limit, set(a.types.split(",")) if a.types else None, min_similarity=a.min_similarity)
        return {**r, "search": info}
    if a.cmd == "similarity":
        from .v4 import service
        if a.sub == "build":
            from .v4 import atlas, similarity
            r = similarity.run(log=lambda *_: None)
            return {"layers": [x["key"] for x in r["layers"]], "pending": r["pending_layers"],
                    "atlas": [m["model"] for m in atlas.run(log=lambda *_: None)]}
        if a.sub == "compare":
            return service.compare(a.a, a.b, _weights(a.weights), a.semantic)
        return service.neighbours(a.a, a.k, _weights(a.weights), a.semantic, a.method)
    if a.cmd == "multimodal":
        from .embeddings.registry import SPECS
        from .v4 import service
        health = service.embed_health()
        return {k: {"modalities": list(s.modalities), "runnable_here": health[k]["ok"], "reason": health[k].get("reason"),
                    "image_inputs": "off unless a caller passes local files; nothing is uploaded" if "image" in s.modalities else None}
                for k, s in SPECS.items() if not s.synthetic}
    if a.cmd == "literature":
        return literature_index(a.input, a.model, a.name, a.batch_size, a.dry_run)
    if a.cmd == "research":
        return retrieve(a.query, a.model, a.limit, set(a.types.split(",")) if a.types else None, a.min_similarity)
    if a.cmd == "export":
        from . import web_v4
        return web_v4.run(log=lambda *_: None)
    raise ValueError(f"unknown command {a.cmd}")
