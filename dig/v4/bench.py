"""v4 benchmark: what do the embedding spaces recover about diseases, compared with simple baselines?

Everything is measured on MONDO diseases with the collections under data/embeddings. A model without a collection is
reported with the reason (pending model access, pending data); nothing is filled in for it.

Tasks (per disease, from its K_NN nearest neighbours by cosine):
  category          share of the 10 nearest neighbours in the same top MONDO category
  sibling           retrieval of the diseases sharing a direct MONDO parent
  causal_gene       retrieval of the diseases MONDO says have a germline basis in the same gene
  causal_gene_hard  the same, after removing every relevant disease that is an ontology relative of the query or whose
                    pair mentions the shared gene's symbol in either text
  graph_genes, graph_phenotypes, graph_drugs
                    retrieval of the query's partners in the committed v1 diseasome projections

Read these as agreement between a text space and a reference, not as discovery: every label here is older than every
model, the labels and the texts come from the same ontology, and a language model may have read the sources of the
labels. The leakage block states this per task. The parameters below were fixed before any result was computed.

Outputs: reports/v4/benchmark.json. `python -m dig.v4.bench`; markdown by `python -m dig.v4.index`.
"""
from __future__ import annotations

import json
import platform
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl

from ..config import REPORTS
from ..embeddings import store, templates
from ..embeddings.registry import SPECS
from ..eval import embedding_benchmarks as eb
from ..vectorstore.local import ExactIndex, measure
from . import truth

K_NN, K_EVAL = 50, 10
TEMPLATE = "definition_synonyms"
MODELS = ("tfidf", "pubmedbert", "sapbert", "embeddinggemma-biomed")
# The word-overlap baseline every encoder is compared with: plain TF-IDF cosine over the same texts, no reduction.
# `tfidf` (the v2 Map's 64-dimension SVD of it) is kept as a second, weaker baseline. The sparse baseline was added
# on 2026-12-18 after the first run showed that the 64-dimension one is easy to beat; a stronger baseline can only
# make the encoders look less good.
BASELINE = "tfidf_sparse"
ABLATION = (("tfidf", "name"), ("tfidf", "definition"), ("tfidf", TEMPLATE),
            ("pubmedbert", "name"), ("pubmedbert", "definition"), ("pubmedbert", TEMPLATE),
            ("sapbert", "name"), ("sapbert", TEMPLATE))
RETRIEVAL_METRICS = ("precision", "recall", "mrr", "ndcg", "ap")
PROJECTION_TASKS = {"graph_genes": "genes", "graph_phenotypes": "symptoms", "graph_drugs": "drugs"}
OUT = REPORTS / "v4" / "benchmark.json"

STATUS = ("Completed on real data", "Completed on synthetic fixtures", "Partially completed", "Pending data",
          "Pending model access", "Failed", "Inconclusive")

TASK_NOTES = {
    "category": ("Share of the 10 nearest neighbours in the same top MONDO category.",
                 "The category is derived from the ontology the text comes from, and category words appear in names."),
    "sibling": ("Diseases sharing a direct MONDO parent (families of 2 to 50).",
                "Siblings usually share most of their name, so word overlap alone does well."),
    "causal_gene": ("Diseases with a germline basis in the same gene (MONDO axioms; genes with 2 to 50 diseases).",
                    "Many of these diseases are ontology relatives or carry the gene symbol in a name or synonym."),
    "causal_gene_hard": (("As causal_gene, keeping only relevant diseases that are not ontology relatives of the query "
                          "and where neither text mentions the shared gene's symbol."),
                         "The closest this benchmark gets to a relation the text does not state. Still not prospective."),
    "graph_genes": ("Partners in the v1 shared-causal-gene projection (reports/netsci/projection_genes.parquet).",
                    "Built from the full graph's curated gene links; overlaps with causal_gene."),
    "graph_phenotypes": ("Partners in the v1 phenotype-profile projection (HPO cosine of 0.3 or more).",
                         "Phenotype links partly come from the same disease descriptions the text holds."),
    "graph_drugs": ("Partners in the v1 shared-approved-drug projection.",
                    "Diseases treated by the same drug are often relatives; only 1,137 diseases have a partner."),
}


def knn(V: np.ndarray, k: int = K_NN) -> np.ndarray:
    ix = ExactIndex(np.asarray(V), [str(i) for i in range(len(V))], {})
    return ix.knn_graph(k)[0]


def lexical_matrix(texts: list[str]):
    """Row-normalised TF-IDF (1-2 grams, the same settings as the `tfidf` provider), kept sparse."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    return TfidfVectorizer(ngram_range=(1, 2), min_df=2 if len(texts) > 50 else 1, sublinear_tf=True,
                           stop_words="english").fit_transform(texts).tocsr().astype(np.float32)


def sparse_knn(X, k: int = K_NN, block: int = 1024) -> np.ndarray:
    n = X.shape[0]
    k = min(k, n - 1)
    out = np.empty((n, k), dtype=np.int32)
    XT = X.T.tocsr()
    for s in range(0, n, block):
        S = (X[s:s + block] @ XT).toarray()
        S[np.arange(S.shape[0]), np.arange(s, s + S.shape[0])] = -np.inf
        part = np.argpartition(-S, k - 1, axis=1)[:, :k]
        order = np.argsort(-np.take_along_axis(S, part, 1), axis=1, kind="stable")
        out[s:s + block] = np.take_along_axis(part, order, 1)
    return out


def sparse_pair_cosine(X, pairs: np.ndarray) -> np.ndarray:
    return np.asarray(X[pairs[:, 0]].multiply(X[pairs[:, 1]]).sum(1)).ravel() if len(pairs) else np.empty(0)


def drop(nbr: np.ndarray, banned: list[set[int]]) -> np.ndarray:
    """Remove banned rows from each neighbour list, keeping order; lists are padded with -1."""
    out = np.full_like(nbr, -1)
    for i, row in enumerate(nbr):
        keep = [j for j in row if j >= 0 and j not in banned[i]] if banned[i] else row
        out[i, :len(keep)] = keep
    return out


class Reference:
    """Row-indexed labels over one fixed list of diseases."""

    def __init__(self, ids: list[str], texts: dict[str, str] | None = None):
        d = truth.diseases().filter(pl.col("id").is_in(ids))
        info = {r["id"]: r for r in d.select("id", "top_category", "rare").iter_rows(named=True)}
        self.ids, self.pos = ids, {x: i for i, x in enumerate(ids)}
        self.category = [info[x]["top_category"] if x in info else None for x in ids]
        self.rare = np.array([bool(info[x]["rare"]) if x in info else False for x in ids])
        par = truth.parents()
        anc = truth.ancestors(par)
        sib = truth.siblings(par)
        self.siblings = [{self.pos[s] for s in sib.get(x, ()) if s in self.pos} for x in ids]
        self.relatives = []
        for i, x in enumerate(ids):
            rel = set(self.siblings[i]) | {self.pos[a] for a in anc.get(x, ()) if a in self.pos}
            self.relatives.append(rel)
        for i, x in enumerate(ids):                       # descendants: the reverse of ancestors
            for a in anc.get(x, ()):
                if a in self.pos:
                    self.relatives[self.pos[a]].add(i)
        genes = truth.germline_genes(set(ids))
        sym = truth.hgnc_symbols()
        self.by_gene: dict[str, list[int]] = {}
        for x, gs in genes.items():
            for g in gs:
                self.by_gene.setdefault(g, []).append(self.pos[x])
        self.gene_rel: list[set[int]] = [set() for _ in ids]
        self.gene_hard: list[set[int]] = [set() for _ in ids]
        self.n_gene_pairs = self.n_pairs_mention = self.n_pairs_relative = self.n_pairs_hard = 0
        texts = texts or {}
        for g, rows in self.by_gene.items():
            rows = sorted(set(rows))
            if not 2 <= len(rows) <= 50:
                continue
            says = {r: truth.mentions(texts.get(ids[r], ""), sym.get(g, "")) for r in rows}
            for a_i, a in enumerate(rows):
                for b in rows[a_i + 1:]:
                    self.gene_rel[a].add(b)
                    self.gene_rel[b].add(a)
                    self.n_gene_pairs += 1
                    mention, relative = says[a] or says[b], b in self.relatives[a]
                    self.n_pairs_mention += mention
                    self.n_pairs_relative += relative
                    if not mention and not relative:
                        self.gene_hard[a].add(b)
                        self.gene_hard[b].add(a)
                        self.n_pairs_hard += 1
        self.genes_with_symbol = sum(g in sym for g in self.by_gene)
        self.projection: dict[str, list[set[int]]] = {}
        for task, stem in PROJECTION_TASKS.items():
            p = REPORTS / "netsci" / f"projection_{stem}.parquet"
            if p.exists():
                rel: list[set[int]] = [set() for _ in ids]
                for a, b in pl.read_parquet(p).select("a", "b").iter_rows():
                    if a in self.pos and b in self.pos:
                        rel[self.pos[a]].add(self.pos[b])
                        rel[self.pos[b]].add(self.pos[a])
                self.projection[task] = rel

    def counts(self) -> dict:
        return {"diseases": len(self.ids), "with_category": sum(c is not None for c in self.category),
                "rare": int(self.rare.sum()), "with_sibling": sum(bool(s) for s in self.siblings),
                "with_germline_gene": len({r for rows in self.by_gene.values() for r in rows}),
                "germline_genes": len(self.by_gene), "germline_genes_with_symbol": self.genes_with_symbol,
                "causal_gene_pairs": self.n_gene_pairs, "pairs_mentioning_the_gene_symbol": self.n_pairs_mention,
                "pairs_between_ontology_relatives": self.n_pairs_relative, "hard_pairs": self.n_pairs_hard,
                "queries_causal_gene": sum(bool(s) for s in self.gene_rel),
                "queries_causal_gene_hard": sum(bool(s) for s in self.gene_hard),
                **{f"queries_{t}": sum(bool(s) for s in rel) for t, rel in self.projection.items()}}

    def per_query(self, nbr: np.ndarray) -> dict[str, np.ndarray]:
        """metric name -> per-disease values (NaN where the task does not apply)."""
        out = {"category/purity": eb.neighbour_purity(nbr, self.category, K_EVAL)}
        tasks = {"sibling": (nbr, self.siblings), "causal_gene": (nbr, self.gene_rel)}
        easy = [self.gene_rel[i] - self.gene_hard[i] for i in range(len(self.ids))]
        tasks["causal_gene_hard"] = (drop(nbr, easy), self.gene_hard)
        for t, rel in self.projection.items():
            tasks[t] = (nbr, rel)
        for t, (nb, rel) in tasks.items():
            for m, v in eb.retrieval(nb, rel, K_EVAL).items():
                out[f"{t}/{m}"] = v
        return out


def summarise(pq: dict[str, np.ndarray], mask: np.ndarray | None = None) -> dict:
    return {m: eb.bootstrap_ci(v if mask is None else v[mask]) for m, v in pq.items()}


def hubness(nbr: np.ndarray) -> dict:
    """How unevenly diseases appear in others' top-10 lists."""
    top = nbr[:, :K_EVAL]
    indeg = np.bincount(top[top >= 0].ravel(), minlength=len(nbr))
    return {"k": K_EVAL, "never_a_neighbour": float((indeg == 0).mean()), "max_in_degree": int(indeg.max()),
            "p99_in_degree": float(np.quantile(indeg, 0.99)),
            "skewness": float(((indeg - indeg.mean()) ** 3).mean() / max(indeg.std(), 1e-12) ** 3)}


def pair_auroc(V, ref: Reference, cosine=eb.pair_cosine) -> dict:
    pos, neg = eb.sharing_pairs(ref.by_gene, len(ref.ids))
    if not len(pos) or not len(neg):
        return {"n_pos": 0}
    hard = np.array([b in ref.gene_hard[a] for a, b in pos])
    sp, sn = cosine(V, pos), cosine(V, neg)
    return {"n_pos": len(pos), "n_neg": len(neg), "auroc": eb.auroc(sp, sn),
            "n_pos_hard": int(hard.sum()), "auroc_hard": eb.auroc(sp[hard], sn) if hard.any() else None}


def _collection(model: str, template: str, root: Path | None):
    try:
        col = store.find("disease", model, template, root=root)
    except FileNotFoundError:
        return None
    return None if col.manifest.get("synthetic") else col


def _aligned(col, ids: list[str]) -> np.ndarray:
    row = {x: i for i, x in enumerate(col.ids())}
    return np.asarray(col.vectors())[[row[x] for x in ids]]


def model_status(model: str) -> dict:
    spec = SPECS[model]
    if spec.gated:
        return {"status": "Pending model access",
                "reason": f"{spec.model_id} is gated on Hugging Face: its terms ({spec.license}) must be accepted by the "
                          "account holder and a token provided (HF_TOKEN). No weights were available, so no number exists."}
    return {"status": "Pending data", "reason": "no embedding collection has been built (dig embeddings build)"}


def run(root: Path | None = None, out: Path | None = OUT, log=print) -> dict:
    t_start = time.perf_counter()
    tpl = templates.get("disease", TEMPLATE)
    from ..embeddings import records
    recs, _src = records.load("disease", tpl.needs)
    texts, _ = templates.render_all(tpl, recs)
    cols = {m: _collection(m, TEMPLATE, root) for m in MODELS}
    built = [m for m in MODELS if cols[m] is not None]
    res: dict = {"generated": datetime.now(UTC).isoformat(timespec="seconds"), "status_labels": list(STATUS),
                 "parameters": {"k_neighbours": K_NN, "k_eval": K_EVAL, "template": tpl.key, "bootstrap": eb.N_BOOT,
                                "seed": eb.SEED, "baseline": BASELINE},
                 "models": {}, "tasks": {}, "paired": [], "experiments": []}
    for m in MODELS:
        spec = SPECS[m]
        res["models"][m] = {"model_id": spec.model_id, "revision": spec.revision, "license": spec.license,
                            "knowledge_cutoff": spec.knowledge_cutoff, "gated": spec.gated,
                            **({"status": "Completed on real data", "collection": cols[m].path.name,
                                "dim": cols[m].manifest["space"]["dim"], "rows": cols[m].manifest["entities"]}
                               if cols[m] is not None else model_status(m))}
    if not built:
        res["experiments"].append({"name": "disease benchmark", "status": "Pending data",
                                   "reason": "no real embedding collection exists on this machine"})
        if out:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(res, indent=1))
        return res

    ids = sorted(set.intersection(*(set(cols[m].ids()) for m in built)) & set(texts))
    ref = Reference(ids, texts)
    res["dataset"] = {"source": "MONDO " + str(truth.diseases()["source_version"][0]), **ref.counts()}
    log(f"benchmark on {len(ids):,} diseases, models: {', '.join(built)}")
    pq: dict[str, dict[str, np.ndarray]] = {"random": ref.per_query(eb.random_neighbours(len(ids), K_NN))}
    res["hubness"], res["pair_auroc"], res["cluster"] = {}, {}, {}
    X = lexical_matrix([texts[i] for i in ids])
    nbr = sparse_knn(X)
    pq[BASELINE] = ref.per_query(nbr)
    res["hubness"][BASELINE] = hubness(nbr)
    res["pair_auroc"][BASELINE] = pair_auroc(X, ref, sparse_pair_cosine)
    res["models"] = {BASELINE: {"model_id": "dig/tfidf-sparse", "revision": "1", "license": "n/a (computed from the corpus)",
                                "knowledge_cutoff": "the corpus itself", "gated": False, "status": "Completed on real data",
                                "rows": len(ids), "dim": int(X.shape[1]),
                                "note": "word-overlap baseline: TF-IDF cosine, 1-2 grams, not reduced"}, **res["models"]}
    built = [BASELINE, *built]
    for m in built[1:]:
        V = _aligned(cols[m], ids)
        nbr = knn(V)
        pq[m] = ref.per_query(nbr)
        res["hubness"][m] = hubness(nbr)
        res["pair_auroc"][m] = pair_auroc(V, ref)
        res["cluster"][m] = eb.cluster_agreement(V, ref.category)
        log(f"  {m}: done")
    names = sorted(pq["random"])
    for name in names:
        task, metric = name.split("/")
        t = res["tasks"].setdefault(task, {"description": TASK_NOTES[task][0], "caveat": TASK_NOTES[task][1],
                                           "status": "Completed on real data", "metrics": {}})
        t["metrics"][metric] = {m: eb.bootstrap_ci(v[name]) for m, v in pq.items()}
        t["queries"] = t["metrics"][metric]["random"]["n"]
    # rare diseases only
    res["rare"] = {name: {m: eb.bootstrap_ci(v[name][ref.rare]) for m, v in pq.items()}
                   for name in ("category/purity", "causal_gene/precision", "causal_gene_hard/precision", "sibling/precision")}
    # paired comparisons: every model against the word-overlap baseline, and the models against each other
    pairs = [(m, BASELINE) for m in built if m != BASELINE] + [(a, b) for i, a in enumerate(built) for b in built[i + 1:]
                                                                 if BASELINE not in (a, b)]
    for a, b in pairs:
        for name in names:
            res["paired"].append({"metric": name, "a": a, "b": b, **eb.paired_bootstrap(pq[a][name], pq[b][name])})
    res["experiments"].append({"name": "disease neighbour benchmark", "status": "Completed on real data",
                               "models": built, "diseases": len(ids)})
    res["baseline_note"] = ("The baseline is plain TF-IDF cosine over the same texts (tfidf_sparse). It was added after the "
                            "first run, when the 64-dimension TF-IDF (tfidf, kept in the tables) proved easy to beat.")

    # template ablation on the diseases every template can describe (those with a definition)
    abl_cols = {(m, t): _collection(m, t, root) for m, t in ABLATION}
    have = {k: c for k, c in abl_cols.items() if c is not None}
    res["ablation"] = {"status": "Pending data", "missing": [f"{m}/{t}" for (m, t), c in abl_cols.items() if c is None]}
    if len(have) >= 2:
        sub = sorted(set.intersection(*(set(c.ids()) for c in have.values())))
        r2 = Reference(sub, texts)
        rows = {}
        for (m, t), c in have.items():
            p = r2.per_query(knn(_aligned(c, sub)))
            rows[f"{m}/{t}"] = {k: eb.bootstrap_ci(p[k]) for k in ("category/purity", "sibling/precision",
                                                                    "causal_gene/precision", "causal_gene_hard/precision")}
        res["ablation"] = {"status": "Completed on real data" if not res["ablation"]["missing"] else "Partially completed",
                           "diseases": len(sub), "missing": res["ablation"]["missing"], "rows": rows,
                           "note": "All templates are compared on the diseases that have a definition, with neighbours "
                                   "searched among those diseases only, so the numbers differ from the main table."}
    res["experiments"].append({"name": "template ablation", "status": res["ablation"]["status"]})

    # reproduction of the v2 Map check (reports/v2/map.json) on the Map's own disease list
    res["reproduction"] = reproduction(cols, built[1:])
    res["experiments"].append({"name": "reproduction of the v2 Map neighbour check", "status": res["reproduction"]["status"]})

    res["index"] = index_benchmark(cols, built[1:])
    res["experiments"].append({"name": "vector index benchmark", "status": res["index"]["status"]})
    res["leakage"] = leakage(ref, built)
    res["resources"] = resources(root)
    res["experiments"] += pending_experiments(built)
    res["seconds"] = round(time.perf_counter() - t_start, 1)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, indent=1))
    return res


def reproduction(cols: dict, built: list[str]) -> dict:
    p_map, p_ids = REPORTS / "v2" / "map.json", REPORTS / "netsci" / "umap_diseases.parquet"
    if not (p_map.exists() and p_ids.exists()):
        return {"status": "Pending data", "reason": "reports/v2/map.json or reports/netsci/umap_diseases.parquet is missing"}
    reported = json.loads(p_map.read_text())["evaluation"]
    want = {"tfidf": "text_tfidf", "pubmedbert": "text"}
    table = pl.read_parquet(p_ids)
    out: dict = {"status": "Partially completed", "metric": "share of the 10 nearest neighbours in the same top category",
                 "map_diseases": table.height, "rows": {},
                 "differences": "The v2 run embedded the Map's own text block and reduced it to 64 dimensions before "
                                "the neighbour search; this run uses the v4 template and each collection's own dimension. The disease "
                                "list is the Map's, where every listed disease still exists in MONDO. So this checks "
                                "that the earlier result holds up, not that the numbers match."}
    for m, key in want.items():
        if m not in built:
            continue
        have = set(cols[m].ids())
        ids = [x for x in table["id"].to_list() if x in have]
        cat = dict(zip(table["id"], table["top_category"], strict=True))
        nbr = knn(_aligned(cols[m], ids), K_EVAL)
        pur = eb.neighbour_purity(nbr, [cat[x] for x in ids], K_EVAL)
        out["rows"][m] = {"reported": reported[key]["knn10_same_category"], "now": eb.bootstrap_ci(pur), "diseases": len(ids)}
    return out


def index_benchmark(cols: dict, built: list[str]) -> dict:
    model = next((m for m in ("pubmedbert", "sapbert") if m in built), built[0])
    col = cols[model]
    exact = ExactIndex(col.vectors(), col.ids(), col.manifest["space"])
    out = {"status": "Completed on real data", "collection": col.path.name, "rows": len(exact.ids),
           "dim": int(exact.V.shape[1]), "vectors_megabytes": exact.stats()["megabytes"],
           "exact": measure(exact, exact), "machine": machine()}
    try:
        from ..vectorstore import faiss_store
        info = faiss_store.build(col)
        out["faiss_hnsw"] = {**info, **measure(faiss_store.FaissIndex.load(col), exact)}
    except ImportError:
        out["faiss_hnsw"] = {"status": "Pending data", "reason": "faiss is not installed (pip install '.[vector]')"}
        out["status"] = "Partially completed"
    return out


def machine() -> dict:
    import os
    mem = None
    try:
        mem = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (ValueError, OSError):
        pass
    return {"cpus": os.cpu_count(), "memory_gb": mem, "platform": platform.machine(), "gpu": False}


def leakage(ref: Reference, built: list[str]) -> dict:
    c = ref.counts()
    return {
        "models": {m: ({"knowledge_cutoff": SPECS[m].knowledge_cutoff or "not published",
                        "treated_as": "has seen everything public before its release"} if m in SPECS and SPECS[m].key != "tfidf"
                       else {"knowledge_cutoff": "none: fitted on the benchmark's own texts", "treated_as": "knows only the corpus"})
                   for m in built},
        "time_split": "No prospective (time-split) task was run in v4. A language-model embedding used as a feature on "
                      "the dig.eval time split would be leaky unless the model's training cutoff is before the split "
                      "date; no model here publishes one, so any such run must be labelled contaminated.",
        "tasks": {
            "category": "Labels and text both come from MONDO. Not independent.",
            "sibling": "Labels and text both come from MONDO. Not independent.",
            "causal_gene": "The gene symbol or a relative's name often states the answer; see the shares below.",
            "causal_gene_hard": "Symbol mentions and ontology relatives removed. The model may still have read the "
                                "papers behind the axioms, so this is recall of public knowledge, not prediction.",
            "graph_genes": "Curated links older than every model.",
            "graph_phenotypes": "Curated and text-mined links older than every model.",
            "graph_drugs": "Approvals older than every model.",
        },
        "causal_gene_pairs": c["causal_gene_pairs"],
        "share_of_pairs_mentioning_the_gene_symbol": c["pairs_mentioning_the_gene_symbol"] / max(c["causal_gene_pairs"], 1),
        "share_of_pairs_between_ontology_relatives": c["pairs_between_ontology_relatives"] / max(c["causal_gene_pairs"], 1),
        "share_of_pairs_kept_as_hard": c["hard_pairs"] / max(c["causal_gene_pairs"], 1),
        "templates": {t.key: list(t.circular_for) for t in templates.TEMPLATES.values() if t.circular_for},
    }


def resources(root: Path | None = None) -> dict:
    rows = []
    for c in store.collections(root):
        m = c.manifest
        if m.get("synthetic"):
            continue
        rows.append({"collection": c.path.name, "model": m["space"]["model_key"], "entities": m["entities"],
                     "dim": m["space"]["dim"], "seconds": m.get("seconds"), "per_second": m.get("per_second"),
                     "peak_rss_mb": m.get("peak_rss_mb"), "megabytes": m["storage"]["megabytes"], "device": m.get("device", "cpu")})
    return {"measured_on": machine(), "builds": rows,
            "note": "Measured on this machine only (CPU, no GPU). Peak memory is the whole process, including the model."}


def pending_experiments(built: list[str]) -> list[dict]:
    gem = "embeddinggemma-biomed" in built
    access = "Pending model access"
    return [
        {"name": "EmbeddingGemma for Biomedicine against the baselines", "status": "Completed on real data" if gem else access},
        {"name": "Matryoshka dimensions (768, 512, 256)", "status": access,
         "reason": "only EmbeddingGemma is trained for truncation; truncating the other encoders would not test anything"},
        {"name": "query prompts (SearchQuery and others) against document embeddings", "status": access},
        {"name": "image and image+text embeddings", "status": access, "reason": "needs the model and an approved image set"},
        {"name": "single-cell profile embeddings", "status": access,
         "reason": "the serialiser is written and tested against the model card's example; no model, no approved atlas subset"},
        {"name": "gene, drug, phenotype and pathway retrieval against graph edges", "status": "Pending data",
         "reason": "needs the assembled graph (data/graph)"},
        {"name": "prospective gene-disease and drug-indication tasks (dig.eval splits)", "status": "Pending data",
         "reason": "needs the graph and the 2021 release; would be labelled contaminated for any model without a cutoff"},
        {"name": "literature retrieval", "status": "Pending data", "reason": "no publication corpus is approved or indexed"},
        {"name": "paraphrase robustness and negation sensitivity", "status": "Pending data",
         "reason": "needs a written query set; none was invented"},
    ]


if __name__ == "__main__":
    r = run()
    print(json.dumps({"experiments": r["experiments"], "seconds": r.get("seconds")}, indent=1))
