"""v4 milestone M4: retrieval evaluation. Free-text disease search, every system on the same queries, exact search only.

`python -m dig.v4.retrieval_eval` reads `tests/fixtures/retrieval_queries.json` (schema dig-retrieval-set/1), checks it
against the disease table, runs every system that can run on this machine and writes
`reports/v4/retrieval_eval.json` and, generated from that JSON alone, `reports/v4/retrieval_eval.md`.

Everything below was fixed before the first run. Do not change a rule or a constant after seeing results.

The query set
  It was drafted by an AI assistant and has NOT been reviewed by a domain expert; its `review_status` says so and is
  copied into every result. Only the list `queries` (split "eval") is scored. The list `tuning` (at most MAX_TUNING
  queries) is the only place a setting may be chosen; this module chooses nothing, so it does not read it beyond
  checking that no query is in both lists.

Systems (all rank the same 22,890 MONDO diseases; nothing is downloaded, weights must already be in the local cache)
  name_match          entity identifier, else exact name or synonym (case-insensitive). No fuzzy matching.
  lexical             the search the app has without a model: identifier, exact name or synonym, BM25 over names,
                      synonyms and definitions, merged by reciprocal rank fusion (dig.semantic.HybridSearch with no
                      model). THE BASELINE every other system is compared with.
  tfidf_sparse        plain TF-IDF cosine over the embedded texts (1-2 grams; the v4 benchmark's baseline).
  tfidf               the stored 64-dimension TF-IDF + SVD collection (the v2 Map's baseline).
  pubmedbert, sapbert cosine between the query's embedding and the stored collection (template TEMPLATE).
  hybrid_<model>      what the app serves with that model loaded: the lexical lists plus the semantic list, fused.
  embeddinggemma-biomed  never run here: "Pending model access" until access, output rights and an actual run are
                      verified, whatever is in the local cache. It never gets a number from this module.
Vector search is exact (dig.vectorstore.local.ExactIndex). Its time per query is recorded; an approximate index is
only worth discussing if the median exceeds BOTTLENECK_MS.

Metrics, per system and category, over queries that have a `relevant` disease
  Recall@k   |relevant in the top k| / min(|relevant|, k), for k in KS
  MRR        1 / rank of the first relevant disease within the top DEPTH results, 0 beyond that or when nothing is
             returned
  each with a percentile bootstrap interval over queries (N_BOOT resamples, SEED), and the paired difference against
  `lexical` on the same resamples. `acceptable` diseases never count for Recall or MRR; "acceptable hit @10" (any
  relevant or acceptable disease in the top 10) is reported beside them.
  The pooled row "all" mixes categories of unequal size and difficulty; read the categories.

Negation
  Plain word search and plain embedding search do not model negation. For real exclusions the report counts how
  often an excluded disease is ranked first or within the top 10. Nothing here tries to fix that.

Unsupported questions and abstention (rules fixed here, no threshold fitted)
  name_match          abstains when the query is no identifier and equals no name or synonym.
  lexical             abstains when it returns nothing (no identifier, no exact match, no query word in the index).
  tfidf_sparse, tfidf abstain when the query has no term in the fitted vocabulary (a zero vector).
  dense and hybrid    NO abstention rule: they always return something. Their top-1 score distribution is reported
                      for unsupported and for answerable queries as context only. No threshold is chosen from it:
                      choosing one on these queries would be tuning on the evaluation split.
"""
from __future__ import annotations

import gc
import hashlib
import json
import os
import platform
import re
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from ..config import REPORTS, ROOT

SCHEMA_SET = "dig-retrieval-set/1"
SCHEMA_RESULT = "dig-retrieval-eval/1"
CATEGORIES = ("synonym", "abbreviation", "paraphrase", "identifier", "negation", "unsupported")
SPLITS = ("eval", "tuning")
MIN_QUERIES, MIN_PER_CATEGORY, MAX_TUNING = 60, 8, 10
KS = (1, 5, 10)
DEPTH = 50
N_BOOT, SEED = 2000, 20261223
BASELINE = "lexical"
TEMPLATE = "definition_synonyms"
ENCODERS = ("pubmedbert", "sapbert")
BOTTLENECK_MS = 100.0
METRICS = (*(f"recall@{k}" for k in KS), "mrr")
SET_PATH = ROOT / "tests" / "fixtures" / "retrieval_queries.json"
OUT = REPORTS / "v4" / "retrieval_eval.json"
COMMAND = ".venv/bin/python -m dig.v4.retrieval_eval"

RAN = "Completed on real data"
PENDING_ACCESS = "Pending model access"
BLOCKED_ENCODER = "blocked: query encoder not available offline"
BLOCKED_COLLECTION = "blocked: no embedding collection on this machine"
BLOCKED_SPACE = "blocked: the stored TF-IDF space could not be reproduced"
NO_RULE = "no abstention rule"

LEAKAGE = [
    ("The embedded text of a disease holds its MONDO name, up to 12 synonyms and its definition, and the lexical index "
    "holds every synonym. A query that is itself a MONDO synonym is therefore answered by reading it back; the set "
    "flags this per query (`in_template`, `exact_label`) and the results are split on it."),
    ("PubMedBERT and SapBERT publish no training cutoff. SapBERT was trained on UMLS synonym pairs, which overlap MONDO "
    "synonyms, so its synonym and abbreviation results are not a test on unseen names."),
    ("The queries were drafted by an AI assistant whose training data includes MONDO and the public literature; the "
    "paraphrases may echo wording of MONDO definitions even though none was copied."),
    "Nothing was tuned on the evaluated queries: every constant and abstention rule is fixed in the module docstring.",
]
CAVEATS = [
    ("The query set has not been reviewed by a domain expert. Every relevance judgement, and the choice of the usual "
    "reading of an ambiguous abbreviation, is one drafter's judgement."),
    "The queries are about well-known diseases. Results say little about rare diseases, which are most of MONDO.",
    "Only disease search is evaluated. Gene, drug, phenotype and pathway search need the graph tables (pending data).",
    ("A relevant disease is one MONDO class; a parent, child or sibling returned instead counts as a miss unless it is "
    "listed as acceptable."),
    "Search results are not biological evidence, and text similarity is not a relationship between diseases.",
]


class SetError(ValueError):
    """The query set breaks one of its own rules. The message lists every problem found."""


# ------------------------------------------------------------------------------------------------ the query set
def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_set(path: Path = SET_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def in_text(query: str, text: str) -> bool:
    """The query occurs in `text` as whole words (case-insensitive), so "MS" does not match "symptoms"."""
    return re.search(r"(?<![a-z0-9])" + re.escape(_norm(query)) + r"(?![a-z0-9])", _norm(text)) is not None


def flags(query: str, relevant: list[str], diseases: dict[str, dict]) -> tuple[bool | None, bool | None]:
    """(in_template, exact_label) of a query, computed from the disease records; (None, None) with no relevant id."""
    if not relevant:
        return None, None
    from ..embeddings import templates
    tpl = templates.get("disease", TEMPLATE)
    recs = [diseases[i] for i in relevant]
    in_tpl = any(in_text(query, tpl.render(r) or "") for r in recs)
    exact = any(_norm(query) == _norm(s) for r in recs for s in [r.get("name") or "", *(r.get("synonyms") or [])])
    return in_tpl, exact


def validate(qset: dict, diseases: dict[str, dict] | None = None, min_queries: int = MIN_QUERIES,
             min_per_category: int = MIN_PER_CATEGORY) -> dict:
    """Check the set; raise SetError naming every problem. `diseases` ({id: record with name, synonyms, definition})
    adds the checks that need the table: every id exists, names match, the computed flags are right.
    Returns counts: {"eval": n, "tuning": n, "by_category": {...}}."""
    bad: list[str] = []
    if qset.get("schema") != SCHEMA_SET:
        bad.append(f"schema is {qset.get('schema')!r}, expected {SCHEMA_SET!r}")
    if not str(qset.get("review_status") or "").strip():
        bad.append("review_status is missing")
    ev, tu = qset.get("queries") or [], qset.get("tuning") or []
    if len(tu) > MAX_TUNING:
        bad.append(f"the tuning list has {len(tu)} queries; at most {MAX_TUNING} are allowed")
    seen_id: dict[str, str] = {}
    seen_text: dict[str, tuple[str, str]] = {}
    for want, rows in (("eval", ev), ("tuning", tu)):
        for q in rows:
            qid = q.get("id") or "<no id>"
            if qid in seen_id:
                bad.append(f"{qid}: id used twice")
            seen_id[qid] = want
            if q.get("split") != want:
                bad.append(f"{qid}: split is {q.get('split')!r} but the query is in the {want} list")
            if q.get("category") not in CATEGORIES:
                bad.append(f"{qid}: unknown category {q.get('category')!r}")
            text = q.get("text")
            if not isinstance(text, str) or not text.strip():
                bad.append(f"{qid}: empty text")
                continue
            key = _norm(text)
            if key in seen_text:
                other, where = seen_text[key]
                bad.append(f"{qid}: the same query text is in both splits (also {other})" if where != want
                           else f"{qid}: duplicate query text (also {other})")
            seen_text[key] = (qid, want)
            rel, acc, exc = (list(q.get(k) or []) for k in ("relevant", "acceptable", "excluded"))
            if not isinstance(q.get("expect_abstain"), bool):
                bad.append(f"{qid}: expect_abstain must be true or false")
            elif q["expect_abstain"] and (rel or exc):
                bad.append(f"{qid}: a query that expects abstention cannot list relevant or excluded diseases")
            elif not q["expect_abstain"] and not (rel or acc or exc):
                bad.append(f"{qid}: no relevant, acceptable or excluded disease and no expected abstention")
            if set(rel) & set(exc) or set(acc) & set(exc):
                bad.append(f"{qid}: a disease is both wanted and excluded")
            if diseases is None:
                continue
            missing = [i for i in (*rel, *acc, *exc) if i not in diseases]
            if missing:
                bad.append(f"{qid}: not in the disease table: {', '.join(missing)}")
                continue
            for k, ids in (("relevant", rel), ("acceptable", acc), ("excluded", exc)):
                names = q.get(f"{k}_names")
                if names is not None and names != [diseases[i].get("name") for i in ids]:
                    bad.append(f"{qid}: {k}_names do not match the disease table")
            want_flags = flags(text, rel, diseases)
            for k, v in zip(("in_template", "exact_label"), want_flags, strict=True):
                if k in q and q[k] != v:
                    bad.append(f"{qid}: {k} is {q[k]!r} but the disease table gives {v!r}")
    by_cat = {c: sum(q.get("category") == c for q in ev) for c in CATEGORIES}
    if len(ev) < min_queries:
        bad.append(f"{len(ev)} evaluation queries; at least {min_queries} are required")
    bad += [f"category {c} has {n} evaluation queries; at least {min_per_category} are required"
            for c, n in by_cat.items() if n < min_per_category]
    if bad:
        raise SetError("the retrieval set is not valid:\n  " + "\n  ".join(bad))
    return {"eval": len(ev), "tuning": len(tu), "by_category": by_cat}


# ------------------------------------------------------------------------------------------------ metrics
def recall_at(ids: list[str], relevant: list[str], k: int) -> float:
    """|relevant in the top k| / min(|relevant|, k)."""
    rel = set(relevant)
    return len(rel & set(ids[:k])) / min(len(rel), k)


def reciprocal_rank(ids: list[str], relevant: list[str], depth: int = DEPTH) -> float:
    rel = set(relevant)
    return next((1.0 / r for r, i in enumerate(ids[:depth], start=1) if i in rel), 0.0)


def first_rank(ids: list[str], relevant: list[str], depth: int = DEPTH) -> int | None:
    rel = set(relevant)
    return next((r for r, i in enumerate(ids[:depth], start=1) if i in rel), None)


def _resamples(n: int) -> np.ndarray:
    """The same rows for every system and metric with n queries, so differences are paired."""
    return np.random.default_rng(SEED).integers(0, n, size=(N_BOOT, n))


def summarise(values: list[float]) -> dict:
    """Mean with a percentile bootstrap 95% interval over queries. No queries: all None."""
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "lo": None, "hi": None}
    v = np.asarray(values, dtype=float)
    means = v[_resamples(n)].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"n": n, "mean": round(float(v.mean()), 4), "lo": round(float(lo), 4), "hi": round(float(hi), 4)}


def distribution(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "min": None, "q25": None, "median": None, "q75": None, "max": None}
    v = np.asarray(values, dtype=float)
    q = np.percentile(v, [0, 25, 50, 75, 100])
    return {"n": len(values), **{k: round(float(x), 4) for k, x in zip(("min", "q25", "median", "q75", "max"), q, strict=True)}}


def _share(count: int | None, n: int) -> float | None:
    return None if count is None or n == 0 else round(count / n, 4)


def score_query(q: dict, r: dict) -> dict:
    """One query against one system's ranking ({"ids", "scores", "abstained"})."""
    ids = [] if r.get("abstained") else list(r["ids"])
    rel, acc, exc = (list(q.get(k) or []) for k in ("relevant", "acceptable", "excluded"))
    out: dict = {"abstained": bool(r.get("abstained")), "top1": ids[0] if ids else None,
                 "top1_score": round(float(r["scores"][0]), 4) if ids and r.get("scores") else None}
    if rel:
        out.update({f"recall@{k}": recall_at(ids, rel, k) for k in KS})
        out["mrr"], out["rank"] = reciprocal_rank(ids, rel), first_rank(ids, rel)
    if (rel or acc) and not q.get("expect_abstain"):
        out["acceptable_hit@10"] = float(bool(set(rel + acc) & set(ids[:10])))
    if exc:
        out["excluded_at_1"], out["excluded_in_top10"] = bool(ids and ids[0] in exc), bool(set(exc) & set(ids[:10]))
    if q.get("expect_abstain") and acc:
        out["named_disease_at_1"] = bool(ids and ids[0] in acc)
    return out


def _block(rows: list[dict]) -> dict:
    rel = [r for r in rows if "mrr" in r]
    acc = [r["acceptable_hit@10"] for r in rows if "acceptable_hit@10" in r]
    return {"n": len(rel), **{m: summarise([r[m] for r in rel]) for m in METRICS}, "acceptable_hit@10": summarise(acc)}


def _paired(rows: list[dict], base: list[dict]) -> dict:
    pairs = [(a, b) for a, b in zip(rows, base, strict=True) if "mrr" in a]
    return {"n": len(pairs), **{m: summarise([a[m] - b[m] for a, b in pairs]) for m in METRICS}}


def evaluate(queries: list[dict], ran: dict[str, dict], not_run: dict[str, dict] | None = None,
             names: dict[str, str] | None = None) -> dict:
    """Score rankings. `ran`: {system: {"info": {...}, "rankings": {query id: {"ids", "scores", "abstained"}}}};
    `not_run`: {system: {"status", "reason", ...}}, reported as they are, with no numbers.
    Returns {"systems": {...}, "per_query": [...]}; a system that did not run has no metric keys at all."""
    names = names or {}
    scored = {s: [score_query(q, d["rankings"][q["id"]]) for q in queries] for s, d in ran.items()}
    cats = {c: [i for i, q in enumerate(queries) if q["category"] == c] for c in CATEGORIES}
    cats["all"] = list(range(len(queries)))
    strata = {f"{flag}={str(val).lower()}": [i for i, q in enumerate(queries)
                                              if q["category"] in ("synonym", "abbreviation") and q.get(flag) is val]
              for flag in ("exact_label", "in_template") for val in (True, False)}
    systems: dict = {}
    for s, d in ran.items():
        rows, info = scored[s], dict(d.get("info") or {})
        has_rule = info.get("abstention_rule") not in (None, NO_RULE)
        unsup = [r for q, r in zip(queries, rows, strict=True) if q.get("expect_abstain")]
        answer = [r for q, r in zip(queries, rows, strict=True) if not q.get("expect_abstain")]
        naming = [r for r in unsup if "named_disease_at_1" in r]
        excl = [r for r in rows if "excluded_at_1" in r]
        n1, n10 = sum(r["excluded_at_1"] for r in excl), sum(r["excluded_in_top10"] for r in excl)
        ab_u = sum(r["abstained"] for r in unsup) if has_rule else None
        ab_a = sum(r["abstained"] for r in answer) if has_rule else None
        nd = sum(r["named_disease_at_1"] for r in naming)
        systems[s] = {
            "status": info.pop("status", RAN), **info,
            "metrics": {c: _block([rows[i] for i in ix]) for c, ix in cats.items()},
            "strata": {k: _block([rows[i] for i in ix]) for k, ix in strata.items()},
            "vs_baseline": None if s == BASELINE or BASELINE not in scored else
                           {c: _paired([rows[i] for i in ix], [scored[BASELINE][i] for i in ix]) for c, ix in cats.items()},
            "exclusion": {"n": len(excl), "excluded_at_1": n1, "excluded_at_1_share": _share(n1, len(excl)),
                          "excluded_in_top10": n10, "excluded_in_top10_share": _share(n10, len(excl))},
            "abstention": {
                "rule": info.get("abstention_rule") or NO_RULE, "threshold": "none chosen",
                "unsupported": {"n": len(unsup), "abstained": ab_u, "abstained_share": _share(ab_u, len(unsup)),
                                "naming_a_disease": len(naming), "named_disease_at_1": nd,
                                "top1_score": distribution([r["top1_score"] for r in unsup if r["top1_score"] is not None])},
                "answerable": {"n": len(answer), "wrongly_abstained": ab_a, "wrongly_abstained_share": _share(ab_a, len(answer)),
                               "top1_score": distribution([r["top1_score"] for r in answer if r["top1_score"] is not None])}},
        }
    for s, d in (not_run or {}).items():
        systems[s] = dict(d)
    per_query = [{"id": q["id"], "category": q["category"], "kind": q.get("kind"), "text": q["text"],
                  "systems": {s: {"rank": scored[s][i].get("rank"), "top1": scored[s][i]["top1"],
                                  "top1_name": names.get(scored[s][i]["top1"]), "top1_score": scored[s][i]["top1_score"],
                                  "abstained": scored[s][i]["abstained"]} for s in ran}}
                 for i, q in enumerate(queries)]
    return {"systems": systems, "per_query": per_query}


# ------------------------------------------------------------------------------------------------ systems
def _ranking(hits: list[tuple[str, float]], abstained: bool = False) -> dict:
    return {"ids": [i for i, _ in hits], "scores": [float(s) for _, s in hits], "abstained": abstained or not hits}


def rank_name_match(lex, texts: list[str]) -> list[dict]:
    out = []
    for t in texts:
        ident = lex.identifier(t)
        ids = list(dict.fromkeys(([ident] if ident else []) + [i for i, _ in lex.exact(t)]))
        out.append(_ranking([(i, 1.0) for i in ids[:DEPTH]]))
    return out


def rank_hybrid(search, texts: list[str]) -> list[dict]:
    """The app's search path (dig.semantic.HybridSearch), with or without a model."""
    return [_ranking([(r["id"], r["score"]) for r in search.search(t, limit=DEPTH, types={"disease"})["results"]])
            for t in texts]


def rank_dense(index, Q: np.ndarray, zero: np.ndarray | None = None) -> list[dict]:
    hits = index.search(Q, DEPTH)
    return [_ranking(h, abstained=bool(zero is not None and zero[i])) for i, h in enumerate(hits)]


def _info(kind: str, rule: str, score: str, **more) -> dict:
    return {"status": RAN, "kind": kind, "abstention_rule": rule, "score": score, "search": "exact", **more}


def _model(key: str) -> dict:
    from ..embeddings.registry import SPECS
    s = SPECS[key]
    return {"model_id": s.model_id, "revision": s.revision, "license": s.license, "knowledge_cutoff": s.knowledge_cutoff}


def machine() -> dict:
    try:
        mem = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (ValueError, OSError):
        mem = None
    try:
        load = round(os.getloadavg()[0], 2)
    except (AttributeError, OSError):
        load = None
    return {"cpus": os.cpu_count(), "memory_gb": mem, "platform": platform.machine(), "gpu": False, "load_average_1m": load}


def _ms(xs: list[float]) -> dict:
    return {"median": round(float(np.median(xs)) * 1e3, 2), "p95": round(float(np.percentile(xs, 95)) * 1e3, 2)}


def run(set_path: Path = SET_PATH, out: Path | None = OUT, root: Path | None = None, log=print) -> dict:
    """Run every system that can run here. Needs data/processed/nodes_disease.parquet; loads one model at a time."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")                    # nothing is ever downloaded from here
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    from ..embeddings import records, store, templates
    from ..embeddings.registry import SPECS, get_provider
    from ..semantic.search import HybridSearch
    from ..vectorstore.local import ExactIndex, open_index

    t0 = time.perf_counter()
    recs, src = records.load("disease", ())
    diseases = {r["id"]: r for r in recs}
    qset = load_set(set_path)
    counts = validate(qset, diseases)
    queries = qset["queries"]
    texts = [q["text"] for q in queries]
    tpl = templates.get("disease", TEMPLATE)
    doc_text, _ = templates.render_all(tpl, recs)
    ents = [{"id": r["id"], "type": "disease", "name": r.get("name"), "synonyms": r.get("synonyms") or [],
             "definition": r.get("definition"), "source": src["source"]} for r in recs]
    ran: dict[str, dict] = {}
    not_run: dict[str, dict] = {}
    timing: dict[str, dict] = {}

    def add(name: str, info: dict, rankings: list[dict]) -> None:
        ran[name] = {"info": info, "rankings": {q["id"]: r for q, r in zip(queries, rankings, strict=True)}}
        log(f"  {name}: ranked {len(rankings)} queries")

    lexical = HybridSearch(ents)
    add("name_match", _info("lexical", "abstains when the query is no identifier and equals no name or synonym",
                            "1 for every match", index="names and all synonyms of the disease table"),
        rank_name_match(lexical.lex, texts))
    add("lexical", _info("lexical", "abstains when it returns nothing (no identifier, exact match or query word in the index)",
                         "reciprocal rank fusion of the identifier, exact and BM25 lists",
                         index="names, all synonyms and definitions of the disease table", baseline=True),
        rank_hybrid(lexical, texts))

    ids = sorted(doc_text)
    from sklearn.feature_extraction.text import TfidfVectorizer
    tf = TfidfVectorizer(ngram_range=(1, 2), min_df=2 if len(ids) > 50 else 1, sublinear_tf=True, stop_words="english")
    X = tf.fit_transform([doc_text[i] for i in ids]).tocsr().astype(np.float32)
    Qs = tf.transform(texts).astype(np.float32)
    S = np.asarray((Qs @ X.T).todense(), dtype=np.float32)
    order = np.argsort(-S, axis=1, kind="stable")[:, :DEPTH]
    add("tfidf_sparse", _info("sparse", "abstains when the query has no term in the fitted vocabulary", "cosine",
                              template=tpl.key, model={"model_id": "plain TF-IDF, 1-2 grams, no reduction", "revision": None}),
        [_ranking([(ids[j], S[i, j]) for j in order[i]], abstained=Qs[i].nnz == 0) for i in range(len(texts))])
    del X, S, tf

    try:
        col = store.find("disease", "tfidf", TEMPLATE, root=root)
        prov = get_provider("tfidf")
        cids = col.ids()
        prov.embed_documents([doc_text[i] for i in cids])
        if prov.get_metadata()["corpus"] != col.manifest["space"].get("corpus"):
            not_run["tfidf"] = {"status": BLOCKED_SPACE, "collection": col.path.name,
                                "reason": "the texts on this machine are not the ones the collection was fitted on",
                                "command": f"dig embeddings build --model tfidf, then {COMMAND}"}
        else:
            zero = np.asarray(prov._tf.transform(texts).getnnz(axis=1) == 0)
            index = ExactIndex(col.vectors(), cids, col.manifest["space"])
            add("tfidf", _info("dense", "abstains when the query has no term in the fitted vocabulary", "cosine",
                               template=col.manifest["template"], collection=col.path.name, model=_model("tfidf"),
                               rows=len(cids), dim=int(col.manifest["space"]["dim"])),
                rank_dense(index, prov.embed_queries(texts), zero))
        del prov
    except FileNotFoundError as e:
        not_run["tfidf"] = {"status": BLOCKED_COLLECTION, "reason": str(e), "command": f"dig embeddings build --model tfidf, then {COMMAND}"}

    for key in ENCODERS:
        base = {"model": _model(key), "template": tpl.key}
        try:
            col = store.find("disease", key, TEMPLATE, root=root)
        except FileNotFoundError as e:
            for name in (key, f"hybrid_{key}"):
                not_run[name] = {"status": BLOCKED_COLLECTION, "reason": str(e), **base,
                                 "command": f"dig embeddings build --model {key}, then {COMMAND}"}
            continue
        prov = get_provider(key)
        health = prov.health_check()
        if not health["ok"]:
            for name in (key, f"hybrid_{key}"):
                not_run[name] = {"status": BLOCKED_ENCODER, "reason": health["reason"], **base, "collection": col.path.name,
                                 "command": f"{COMMAND}  (on a machine where `dig embeddings download --model {key}` has been run)"}
            continue
        index = open_index(col, kind="exact")
        prov.embed_queries(["warm up"])                              # the model loads on first use; not timed
        enc, sea, rows_q = [], [], []
        for t in texts:                                              # one query at a time: the app's path
            a = time.perf_counter()
            q = prov.embed_queries([t])
            b = time.perf_counter()
            hits = index.search(q, DEPTH, query_space=prov.get_metadata("Document"))[0]
            sea.append(time.perf_counter() - b)
            enc.append(b - a)
            rows_q.append(_ranking(hits))
        info = {**base, "collection": col.path.name, "rows": len(index.ids), "dim": int(col.manifest["space"]["dim"]),
                "pooling": col.manifest["space"].get("pooling"), "generated_collection": col.manifest.get("generated")}
        add(key, _info("dense", NO_RULE, "cosine", **info), rows_q)
        timing[key] = {"rows": len(index.ids), "dim": info["dim"], "queries": len(texts),
                       "exact_search_ms": _ms(sea), "query_encoding_ms": _ms(enc)}
        add(f"hybrid_{key}", _info("hybrid", NO_RULE, "reciprocal rank fusion of the lexical lists and the semantic list",
                                   **info, fusion="reciprocal rank fusion, exact matches pinned first"),
            rank_hybrid(HybridSearch(ents, {"disease": index}, prov), texts))
        del prov, index
        gc.collect()

    gemma = SPECS["embeddinggemma-biomed"]
    not_run["embeddinggemma-biomed"] = {
        "status": PENDING_ACCESS, "model": _model("embeddinggemma-biomed"),
        "reason": f"{gemma.model_id} is gated ({gemma.license}); access, the right to publish its outputs and an actual "
                  "run have not been verified (sources.yaml entry embeddinggemma_biomed is a candidate). It is not run "
                  "from this module whatever is in the local cache, and it has no number.",
        "command": "none until Ekue has decided on access and output rights"}

    res = evaluate(queries, ran, not_run, {i: r.get("name") for i, r in diseases.items()})
    slow = [k for k, v in timing.items() if v["exact_search_ms"]["median"] > BOTTLENECK_MS]
    result = {
        "schema": SCHEMA_RESULT, "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": f"{RAN} for {len(ran)} of {len(ran) + len(not_run)} systems",
        "command": COMMAND,
        "query_set": {"path": str(Path(set_path).resolve().relative_to(ROOT)) if Path(set_path).resolve().is_relative_to(ROOT) else str(set_path),
                      "sha256": digest(set_path), "schema": qset["schema"], "review_status": qset["review_status"],
                      "evaluated_split": "eval", "queries": counts["eval"], "by_category": counts["by_category"],
                      "tuning_queries": counts["tuning"],
                      "tuning_use": "not used: this run chose no setting, so the tuning list was only checked for overlap",
                      "kinds": _kinds(queries),
                      "flags": {c: {f: sum(q.get(f) is True for q in queries if q["category"] == c) for f in ("in_template", "exact_label")}
                                for c in CATEGORIES}},
        "constants": {"ks": list(KS), "depth": DEPTH, "bootstrap": N_BOOT, "seed": SEED, "baseline": BASELINE,
                      "template": tpl.key, "bottleneck_ms": BOTTLENECK_MS, "interval": "percentile bootstrap over queries, 95%"},
        "disease_table": {**src, "diseases": len(recs)},
        "systems": res["systems"],
        "exact_search": {"rule": f"an approximate index is only worth discussing if the median exact search time per query exceeds {BOTTLENECK_MS:g} ms",
                         "systems": timing, "over_threshold": slow, "measured_bottleneck": bool(slow) if timing else None},
        "leakage": LEAKAGE, "caveats": [*CAVEATS, small_note(queries)],
        "per_query": res["per_query"],
        "machine": machine(), "seconds": round(time.perf_counter() - t0, 1),
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        out.with_suffix(".md").write_text(retrieval_md(result), encoding="utf-8")
    return result


def small_note(queries: list[dict]) -> str:
    """How small the set is, from the set itself."""
    ns = sorted(n for c in CATEGORIES if (n := sum(q["category"] == c and bool(q.get("relevant")) for q in queries)))
    if not ns:
        return "The set has no query with a relevant disease."
    return (f"The set is small: a category has {ns[0]} to {ns[-1]} queries with a relevant disease, so a single query "
            f"moves a rate by {100 / ns[-1]:.0f} to {100 / ns[0]:.0f} points and the intervals are wide. A difference whose "
            "interval includes zero is not a measured difference.")


def _kinds(queries: list[dict]) -> dict:
    out: dict[str, dict[str, int]] = {}
    for q in queries:
        if q.get("kind"):
            c = out.setdefault(q["category"], {})
            c[q["kind"]] = c.get(q["kind"], 0) + 1
    return out


# ------------------------------------------------------------------------------------------------ markdown
def _ci(v: dict | None, signed: bool = False) -> str:
    if not v or v.get("mean") is None:
        return "not measured"
    f = "+.2f" if signed else ".2f"
    return f"{v['mean']:{f}} ({v['lo']:{f}} to {v['hi']:{f}})"


def _table(head: list[str], rows: list[list]) -> str:
    if not rows:
        return "_No rows._\n"
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
                     + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]) + "\n"


def _num(v, d: int = 2) -> str:
    return "not measured" if v is None else f"{v:.{d}f}"


def _count(count, n) -> str:
    return "no rule" if count is None else f"{count} of {n}"


def retrieval_md(result: dict) -> str:
    """The report, from the result JSON alone. A system that did not run is listed with its status and has no number."""
    qs, sysm, const = result["query_set"], result["systems"], result.get("constants", {})
    ran = [s for s, d in sysm.items() if "metrics" in d]
    missing = [s for s in sysm if s not in ran]
    cats = [c for c in CATEGORIES if any(sysm[s]["metrics"].get(c, {}).get("n") for s in ran)]
    L = ["# Retrieval evaluation (v4, milestone M4)\n",
         (f"Generated by `{result.get('command', COMMAND)}` from `reports/v4/retrieval_eval.json` ({result.get('generated')}). "
         "Research tool: a search result is not clinical or biological evidence.\n"),
         f"**Status: {result.get('status')}.**\n",
         (f"**The query set is not yet reviewed.** Its review status is: \"{qs['review_status']}\". The specification asks "
         "for a reviewed set, so review by a domain expert is still open, and every number below is provisional until "
         "then. The set is also small, so the intervals are wide.\n"),
         "## What was run\n",
         f"- Query set: `{qs.get('path')}` (schema `{qs.get('schema')}`, sha256 `{str(qs.get('sha256'))[:16]}`), "
         f"{qs.get('queries')} evaluation queries: "
         + ", ".join(f"{c} {n}" for c, n in (qs.get("by_category") or {}).items()) + ".",
         (f"- A separate tuning list of {qs.get('tuning_queries')} queries exists. {str(qs.get('tuning_use', '')).capitalize()}. "
         "Nothing may be tuned on the evaluation queries."),
         (f"- Every system ranked the same queries over {result.get('disease_table', {}).get('diseases')} diseases "
         f"(MONDO {result.get('disease_table', {}).get('source_version')}). Vector search is exact."),
         (f"- Intervals: {const.get('interval')}, {const.get('bootstrap')} resamples, seed {const.get('seed')}. "
         f"MRR looks at the top {const.get('depth')} results.\n"),
         "## Systems\n",
         _table(["System", "Status", "Model and revision", "Collection", "Abstention rule"],
                [[s, d.get("status"),
                  _model_cell(d.get("model")),
                  d.get("collection") or "none", d.get("abstention_rule") or "not applicable"] for s, d in sysm.items()])]
    if missing:
        L.append("Systems without numbers:\n")
        L += [f"- **{s}**: {sysm[s].get('status')}. {sysm[s].get('reason')} To run: {sysm[s].get('command')}." for s in missing]
        L.append("")
    L.append("## Results by category\n")
    L.append(f"Recall@k and MRR count only the diseases listed as relevant. The baseline is `{const.get('baseline', BASELINE)}`.\n")
    for c in [*cats, "all"]:
        n = next((sysm[s]["metrics"][c]["n"] for s in ran), 0)
        L.append(f"### {c} ({n} queries with a relevant disease)\n")
        if c == "all":
            L.append("Pooled over categories of unequal size and difficulty. Read the categories, not this row.\n")
        L.append(_table(["System", *(f"Recall@{k}" for k in const.get("ks", KS)), "MRR", "Acceptable hit @10"],
                        [[s, *(_ci(sysm[s]["metrics"][c].get(m)) for m in METRICS), _ci(sysm[s]["metrics"][c].get("acceptable_hit@10"))]
                         for s in ran]
                        + [[s, *(["not run"] * (len(METRICS) + 1))] for s in missing]))
    L.append("## Difference from the lexical baseline\n")
    L.append("Paired over the same queries (system minus baseline). An interval that includes zero is no measured difference.\n")
    for c in [*cats, "all"]:
        rows = [[s, *(_ci(sysm[s]["vs_baseline"][c].get(m), signed=True) for m in METRICS)]
                for s in ran if sysm[s].get("vs_baseline")]
        L.append(f"### {c}\n")
        L.append(_table(["System", *(f"Recall@{k}" for k in const.get("ks", KS)), "MRR"], rows))
    L.append("## Names the systems could read back\n")
    L.append("Synonym and abbreviation queries only, split on two computed flags: `exact_label` (the query equals a MONDO "
             "name or synonym of the relevant disease, so the exact-match step finds it by construction) and "
             "`in_template` (the query occurs in the text that was embedded). The `false` rows are the harder test, and "
             "they are few.\n")
    for k in ("exact_label=true", "exact_label=false", "in_template=true", "in_template=false"):
        n = next((sysm[s]["strata"][k]["n"] for s in ran), 0)
        L.append(f"### {k} ({n} queries)\n")
        L.append(_table(["System", "Recall@1", "Recall@10", "MRR"],
                        [[s, _ci(sysm[s]["strata"][k].get("recall@1")), _ci(sysm[s]["strata"][k].get("recall@10")),
                          _ci(sysm[s]["strata"][k].get("mrr"))] for s in ran]))
    L.append("## Negation\n")
    kinds = (qs.get("kinds") or {}).get("negation") or {}
    L.append("No system here models negation: word search and embedding search both treat \"not\" as one more word. "
             f"The set has {kinds.get('name_internal', 'no')} queries where \"non\" is part of the disease name and "
             f"{kinds.get('exclusion', 'no')} real exclusions. For the real exclusions, the table counts how often a "
             "disease the query ruled out was ranked first or within the top 10. This is a known gap, reported as one; "
             "nothing was done to close it.\n")
    L.append(_table(["System", "Exclusion queries", "Excluded disease ranked first", "Excluded disease in the top 10"],
                    [[s, sysm[s]["exclusion"]["n"], _count(sysm[s]["exclusion"]["excluded_at_1"], sysm[s]["exclusion"]["n"]),
                      _count(sysm[s]["exclusion"]["excluded_in_top10"], sysm[s]["exclusion"]["n"])] for s in ran]))
    L.append("## Unsupported questions\n")
    L.append("Expected behaviour: abstain. The rules were fixed before the run (module docstring). Dense and hybrid "
             "systems have no abstention rule and always return something; their top-1 scores are shown as context only. "
             "**No threshold was chosen**: picking one from these queries would be tuning on the evaluation split, and the "
             "tuning list is too small to support one.\n")
    L.append(_table(["System", "Rule", "Abstained on unsupported", "Wrongly abstained on answerable",
                     "Top-1 score, unsupported: median (min to max)", "Top-1 score, answerable: median (min to max)"],
                    [[s, a["rule"], _count(a["unsupported"]["abstained"], a["unsupported"]["n"]),
                      _count(a["answerable"]["wrongly_abstained"], a["answerable"]["n"]), _dist(a["unsupported"]["top1_score"]),
                      _dist(a["answerable"]["top1_score"])] for s in ran for a in [sysm[s]["abstention"]]]))
    L.append("Scores of different systems are on different scales (cosine, or a fused rank score) and must not be compared "
             "across rows. Some unsupported questions name a disease; returning it first is tolerable as an entity hit, "
             "not as an answer: "
             + "; ".join(f"{s} {sysm[s]['abstention']['unsupported']['named_disease_at_1']} of "
                         f"{sysm[s]['abstention']['unsupported']['naming_a_disease']}" for s in ran) + ".\n")
    ex = result.get("exact_search") or {}
    L.append("## Exact search\n")
    if ex.get("systems"):
        L.append(_table(["Collection of", "Vectors", "Dimensions", "Exact search per query, ms: median (p95)",
                         "Query encoding per query, ms: median (p95)"],
                        [[s, t["rows"], t["dim"], f"{_num(t['exact_search_ms']['median'])} ({_num(t['exact_search_ms']['p95'])})",
                          f"{_num(t['query_encoding_ms']['median'])} ({_num(t['query_encoding_ms']['p95'])})"]
                         for s, t in ex["systems"].items()]))
        L.append(f"Rule, fixed before the run: {ex.get('rule')}. "
                 + ("Measured bottleneck: yes, for " + ", ".join(ex.get("over_threshold") or []) + "."
                    if ex.get("measured_bottleneck") else
                    "No system exceeded it, so there is no measured bottleneck and exact search is kept.")
                 + f" Timed on {result.get('machine', {}).get('cpus')} CPU cores, no GPU, one query at a time, "
                 f"{next(iter(ex['systems'].values()))['queries']} queries; a small sample on one machine "
                 f"(1-minute load average at the end of the run: {_num(result.get('machine', {}).get('load_average_1m'))}). "
                 "Times depend on what else the machine is running and can differ several-fold between runs; the ranks do not.\n")
    else:
        L.append("No dense system ran, so exact search was not timed. Exact search stays the default: there is no "
                 "measured bottleneck.\n")
    L.append("## Leakage and caveats\n")
    L += [f"- {t}" for t in [*result.get("leakage", []), *result.get("caveats", [])]]
    L.append("\n## Not done\n")
    L += ["- Review of the query set by a domain expert (open; needed before any of this is called a result).",
          "- Any attempt to handle negation, to resolve cross-reference identifiers or to choose an abstention threshold.",
          "- EmbeddingGemma for Biomedicine: pending model access; it has no number.",
          "- Gene, drug, phenotype and pathway queries (pending data)."]
    L.append(f"\nPer-query ranks are in `reports/v4/retrieval_eval.json` under `per_query`. Run time: {result.get('seconds')} s.\n")
    return "\n".join(L)


def _model_cell(m: dict | None) -> str:
    if not m:
        return "none"
    return f"{m.get('model_id')} @ {str(m['revision'])[:12]}" if m.get("revision") else str(m.get("model_id"))


def _dist(d: dict) -> str:
    return "nothing returned" if not d or d.get("median") is None else f"{d['median']:.2f} ({d['min']:.2f} to {d['max']:.2f})"


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", type=Path, default=SET_PATH)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    res = run(a.set, a.out)
    print(f"{res['status']}; wrote {a.out} and {a.out.with_suffix('.md')} in {res['seconds']} s")


if __name__ == "__main__":
    main()
