"""Leakage audit of the benchmark: which scorer may be used in a prospective claim on which split, and why not.

The audit is built from what the code declares and from a static reading of the scorers' source. It never looks at
a benchmark result, so it cannot be bent by one, and it runs without any data:

    python -m dig.eval.leakage            # the audit of every registered scorer, as JSON on stdout

What it checks, and how far each check goes:

  declared leak        the scorer's `leaky` attribute, and the deviations written in module docstrings that are
                       repeated in DECLARED below with the file they come from.
  current data         a static search of the scorer's class, and of the functions of dig it reaches by name, for a
                       short list of known readers of current data (READERS). A match is reported as
                       "possible, needs review", never as a fact: the search cannot tell a gene index from a feature,
                       and it cannot see a read it does not know. A scorer may instead declare `data_reads` (a tuple
                       of words from DATA_READS), which replaces the search.
  ontology relatives   whether the split hides the labels of the disease's MONDO ancestors and descendants (only the
                       zero-shot split does), and which scorers read the ontology.
  duplicate studies    NOT checked. The harness has no study-level identifiers for its labels, so one finding counted
                       under two sources, or a held-out label that restates a training label, cannot be detected.
  literature counts    current PubTator paper counts include papers written after the cutoff; scorers that use them.
  embedding models     the training cutoff of each text model in dig/embeddings/registry.py SPECS. A model whose
                       cutoff is not published is treated as contaminated on a prospective split.
  tuning on test labels   hyper-parameters are module constants (listed), and the documented deviations: the
                       stacker is cross-fitted on held-out labels of other diseases; the strongest simple baseline
                       is chosen with held-out labels (which can only make the comparison harder).

Verdict per scorer and split (`prospective_claim_allowed`):
  - false on a split that is not prospective (random, zero-shot), whatever the scorer;
  - false, status "contaminated", when a leak is declared or a model's cutoff is unknown;
  - false, status "not cleared", when the static search finds a possible reader of current data and nothing
    declared covers it (this includes features newer than the cutoff, such as the current interactome);
  - true, with the wording "none declared or detected by these checks", otherwise. The audit never says that a
    scorer has no leakage: it can only say what these checks did not find.
An ensemble inherits the worst verdict of its components.

A verdict of false withholds a POSITIVE claim only ("beats popularity prospectively"). A leak can only help a
scorer, so "does not beat popularity" stands for a contaminated scorer as well.
"""
from __future__ import annotations

import copy
import importlib
import inspect
import json
import re
import sys

CLEAN = "none declared or detected by these checks"
CONTAMINATED, NOT_CLEARED, NOT_PROSPECTIVE = "contaminated", "not cleared (possible, needs review)", "not a prospective evaluation"
POSSIBLE = "possible, needs review"
KINDS = ("random", "disease_family", "temporal", "independent_source", "forward", "zero_shot")

# ---------------------------------------------------------------- splits (from the definitions in splits.py)
SPLIT_INFO = {
    "time_split_genes": {
        "evaluation_kind": "temporal", "task": "gene", "prospective": True, "hides_ontology_relatives": False,
        "cutoff": "Open Targets 21.09",
        "definition": "training labels from Open Targets 21.09; positives are genetic associations new in 26.09"},
    "time_split_indications": {
        "evaluation_kind": "temporal", "task": "drug", "prospective": True, "hides_ontology_relatives": False,
        "cutoff": "Open Targets 21.09",
        "definition": ("training labels from Open Targets 21.09; positives reached phase 3 or approval by 26.09. Pairs "
                       "whose drug was already late-phase for a related disease in 21.09 are dropped from the positives; "
                       "the relatives' training labels stay visible")},
    "zero_shot_disease": {
        "evaluation_kind": "zero_shot", "task": "drug", "prospective": False, "hides_ontology_relatives": True,
        "cutoff": None,
        "definition": ("every indication of the disease and of its MONDO ancestors and descendants is hidden; folds are "
                       "MONDO top-level categories; labels and disease genes are current, so nothing here is prospective")},
    "random_edge": {
        "evaluation_kind": "random", "task": "gene", "prospective": False, "hides_ontology_relatives": False,
        "cutoff": None, "definition": "a random 20% of each disease's current genetic associations is held out; leaks time by design"},
    "time_split_finngen": {
        "evaluation_kind": "independent_source", "also": ["temporal"], "task": "gene", "prospective": True,
        "hides_ontology_relatives": False, "cutoff": "Open Targets 21.09 (labels: FinnGen R6 to R13)",
        "definition": ("training labels from Open Targets 21.09; positives are genes new to FinnGen fine-mapping between "
                       "R6 and R13, a source independent of Open Targets curation. It is also a time split, but its "
                       "label window opens a few months after the training date")},
}
KINDS_ABSENT_REASON = {
    "disease_family": ("no split holds out a disease family while leaving the labels of related diseases visible; "
                       "zero_shot_disease uses MONDO top-level categories as folds and is reported as zero_shot"),
    "forward": ("the harness scores no prediction that was frozen before its outcome was known; "
                "dig/prediction_registry.py can freeze predictions, and nothing has been evaluated against it here"),
}


def describe_split(split) -> dict:
    """Kind and leakage-relevant facts of a split, from SPLIT_INFO for the repository's splits. `split` is a name or
    a Split. An unknown Split may declare `meta["evaluation_kind"]`; it is prospective when it carries
    `meta["train_release"]` (the convention the path model already uses). Anything else is "undeclared"."""
    name = split if isinstance(split, str) else split.name
    if name in SPLIT_INFO:
        return {"name": name, **SPLIT_INFO[name]}
    meta = {} if isinstance(split, str) else (split.meta or {})
    kind = meta.get("evaluation_kind", "undeclared")
    if kind != "undeclared" and kind not in KINDS:
        raise ValueError(f"unknown evaluation kind {kind!r}; known: {', '.join(KINDS)}")
    return {"name": name, "evaluation_kind": kind, "task": None if isinstance(split, str) else split.task,
            "prospective": bool(meta.get("train_release")), "cutoff": meta.get("train_release"),
            "hides_ontology_relatives": bool(meta.get("hides_ontology_relatives", False)),
            "definition": "not one of the repository's splits: taken from the split's own meta"}


def evaluation_kind(split) -> str:
    return describe_split(split)["evaluation_kind"]


def kinds_absent(splits) -> dict[str, str]:
    """Evaluation kinds none of `splits` (names, Split objects or descriptions from describe_split) provides, with
    the reason. Kinds are never created empty."""
    have = set()
    for n in splits:
        d = n if isinstance(n, dict) else describe_split(n)
        have |= {d["evaluation_kind"], *d.get("also", [])}
    return {k: KINDS_ABSENT_REASON.get(k, "no split of this kind is among the splits run") for k in KINDS if k not in have}


# ---------------------------------------------------------------- static search
DATA_READS = ("split", "current_graph", "current_features", "current_literature", "ontology", "frozen_release")
# (check, pattern, what a match means). Matches are "possible, needs review".
READERS = [
    ("current_graph", r"\bnc\.edges\(", "the current graph's edge table (data/graph/edges.parquet)"),
    ("current_graph", r"\bnc\.disease_genes\(", "current disease genes from the graph"),
    ("current_graph", r"\bnc\.nodes\(|\bnc\.disease_meta\(", "current node tables"),
    ("current_graph", r"data/graph|\bGRAPH\b", "a path under data/graph"),
    ("current_graph", r"(nodes|edges)_\w+\.parquet", "a current node or edge table under data/processed"),
    ("current_graph", r"\b(read|scan)_parquet\(", "a table read from disk (which release it holds is not visible here)"),
    ("current_features", r"\bnc\.(interactome|bfs_to_sets|random_sets)\(|\buse_network\(|\bstacked_layers\(|\bdiamond\(",
     "the current interactome (STRING 12.5, HuRI, BioPlex: newer than a 2021 cutoff)"),
    ("current_features", r"\bgene_embeddings\(|gtex", "current expression or pathway features (GTEx v10, Reactome 98)"),
    ("current_literature", r"\bgene_papers\(|gene_attention|pubtator|[\"']literature[\"']|degree\+literature",
     "current PubTator paper counts"),
    ("ontology", r"\bnc\.ancestors\(|\bnc\.related\(|\bpropagate_up\(|\blineage", "the current MONDO hierarchy"),
]
# Deviations and statements written in the modules themselves, repeated here so the audit can cite them.
# contaminates: None (a note), "prospective" (any prospective split) or "prospective_gene" (gene tasks only).
# clears: static checks this statement answers (the match is then listed as covered, not as open).
DECLARED = {
    "ensemble_stacker": [
        {"check": "tuning_on_test_labels", "contaminates": "prospective", "source": "dig/v3/ensemble.py module docstring",
         "detail": ("cross-fitted over disease groups: the weights that score a disease are learned from the held-out "
                    "labels of other diseases of the same period, so it is not strictly prospective")},
        {"check": "literature_counts", "contaminates": "prospective_gene", "source": "dig/v3/ensemble.py module docstring",
         "detail": "on gene tasks the literature covariate is the 2026 PubTator paper count"}],
    "ensemble_borda": [
        {"check": "current_literature", "contaminates": None, "source": "dig/v3/ensemble.py module docstring",
         "clears": ["current_literature"],
         "detail": ("the Borda ensemble uses no covariates; the literature covariate in the shared Ensemble class belongs "
                    "to the stacker")}],
    "text_gene_centroid": [
        {"check": "current_features", "contaminates": "prospective", "source": "dig/v3/text.py module docstring",
         "detail": "gene text is a 2026 snapshot (NCBI summaries, UniProt function) and may describe associations found after the cutoff"}],
    "text_disease_gene": [
        {"check": "current_features", "contaminates": "prospective", "source": "dig/v3/text.py module docstring",
         "detail": "gene text is a 2026 snapshot (NCBI summaries, UniProt function) and may describe associations found after the cutoff"}],
    "pathnet": [
        {"check": "current_graph", "contaminates": None, "source": "dig/v3/pathnet.py module docstring and build_graph",
         "detail": ("on a time split the drug-task graph takes disease genes from split.genes_all (the training release); "
                    "cached models are keyed on a fingerprint of graph, labels, hyper-parameters and training mode. "
                    "Reactome pathways, MONDO IS_A and the interactome are still current")}],
    **{n: [{"check": "frozen_release", "contaminates": None, "source": "dig/eval/r2.py module docstring and Evidence2021.score",
            "clears": ["current_graph", "current_features", "ontology"],
            "detail": ("reads only the Open Targets 21.09 association file; the interactome is used for the gene index, "
                       "not as a feature. The MONDO hierarchy used for relatives and identifier mapping is current")}]
       for n in ("ot2021_animal_models", "ot2021_literature", "ot2021_other_evidence", "ot2021_relatives_genetics")},
}
BLOCKING_POSSIBLE = ("current_graph", "current_features", "current_literature")     # an open match withholds a claim
PHASE5_MODULES = {"dig.v3.ensemble": ["signed_consistency", "signature_reversal", "re2g_support", "ensemble_borda", "ensemble_stacker"],
                  "dig.v3.text": ["text_gene_centroid", "text_disease_gene", "text_similar_diseases"],
                  "dig.v3.pathnet": ["pathnet"]}
_IMPORT_ERRORS = (ImportError, OSError, RuntimeError, AttributeError)      # what a missing optional extra raises
_IDENT = re.compile(r"\b[A-Za-z_]\w*\b")


def reachable_source(obj, depth: int = 3) -> dict[str, str]:
    """Source of a scorer's class and of the functions and classes of dig, or of the scorer's own module, that it
    reaches by name (through module globals, up to `depth` hops). Returns qualified name -> source. Anything that cannot be read is left out: the caller
    reports an empty result as "source not readable", not as clean."""
    cls = obj if inspect.isclass(obj) else type(obj)
    out: dict[str, str] = {}
    todo = [(cls, 0)]
    while todo:
        o, d = todo.pop()
        key = f"{getattr(o, '__module__', '?')}.{getattr(o, '__qualname__', '?')}"
        if key in out:
            continue
        try:
            src = inspect.getsource(o)
        except (OSError, TypeError):
            continue
        out[key] = src
        if d >= depth:
            continue
        glob = vars(sys.modules[o.__module__]) if o.__module__ in sys.modules else {}
        for name in set(_IDENT.findall(src)):
            x = glob.get(name)
            mod = str(getattr(x, "__module__", ""))
            if (inspect.isfunction(x) or inspect.isclass(x)) and (mod.startswith("dig.") or mod == cls.__module__):
                todo.append((x, d + 1))
    return out


def static_flags(scorer) -> tuple[list[dict], bool]:
    """Possible readers of current data found in the scorer's reachable source and in its own string attributes
    (a scorer configured with null="degree+literature" says so there). Returns (flags, source_was_readable)."""
    src = reachable_source(scorer)
    own = " ".join(str(v) for k, v in vars(scorer).items() if isinstance(v, str) and k != "description") if hasattr(scorer, "__dict__") else ""
    flags = []
    for check, pattern, what in READERS:
        rx = re.compile(pattern, re.IGNORECASE)
        where = sorted(k for k, s in src.items() if rx.search(s)) + (["the scorer's own settings"] if rx.search(own) else [])
        if where:
            flags.append({"check": check, "level": POSSIBLE, "detail": what, "matched_in": where})
    return flags, bool(src)


def embedding_models(scorer) -> list[dict]:
    """Text models a scorer depends on, with their published training cutoff. From a declared `embedding_model`
    attribute (a key of SPECS, or several), else from reaching dig.v3.text, whose primary encoder is looked up in
    SPECS by its model id."""
    try:
        from ..embeddings.registry import SPECS
    except _IMPORT_ERRORS as e:                                                # the registry itself is needed for a cutoff
        SPECS, err = {}, f"{type(e).__name__}: {e}"
    else:
        err = None
    keys = getattr(scorer, "embedding_model", None)
    keys = [keys] if isinstance(keys, str) else list(keys or [])
    if not keys and any(k.startswith("dig.v3.text.") for k in reachable_source(scorer)):
        T = sys.modules["dig.v3.text"]
        mid = T.MODELS[T.PRIMARY][0]
        keys = [next((k for k, s in SPECS.items() if s.model_id == mid), mid)]
    out = []
    for k in keys:
        spec = SPECS.get(k)
        cutoff = spec.knowledge_cutoff if spec is not None else None
        out.append({"key": k, "model_id": spec.model_id if spec is not None else None,
                    "in_registry": spec is not None, "knowledge_cutoff": cutoff,
                    "treated_as": ("cutoff stated: compare it with the split's cutoff by hand" if cutoff else
                                   "contaminated on a prospective split (training cutoff not published"
                                   + ("" if spec is not None else "; model not in dig/embeddings/registry.py SPECS") + ")"),
                    **({"registry_error": err} if err else {})})
    return out


def components_of(scorer, task: str | None) -> list[str]:
    """Names of the scorers an ensemble combines: a declared `components` attribute, else the COMPONENTS table of
    the module of a scorer of kind "ensemble"."""
    c = getattr(scorer, "components", None)
    if c is None and getattr(scorer, "kind", "") == "ensemble":
        c = getattr(sys.modules.get(type(scorer).__module__), "COMPONENTS", None)
    if c is None:
        return []
    if isinstance(c, dict):
        return sorted({x for t, v in c.items() if task is None or t == task for x in v})
    return list(c)


# ---------------------------------------------------------------- the audit
def _own(scorer) -> dict:
    """One scorer on its own (components are resolved by audit())."""
    name = scorer.name
    declared = [dict(d, level="declared") for d in DECLARED.get(name, [])]
    reads = getattr(scorer, "data_reads", None)
    if reads is not None:
        bad = [r for r in reads if r not in DATA_READS]
        if bad:
            raise ValueError(f"{name}: unknown data_reads {bad}; known: {', '.join(DATA_READS)}")
        flags, readable = [{"check": r, "level": "declared", "detail": "declared by the scorer's data_reads"}
                           for r in reads if r not in ("split", "frozen_release")], True
        how = "declared by the scorer (data_reads)"
    else:
        flags, readable = static_flags(scorer)
        how = "static search of the source" if readable else "source not readable: nothing could be searched"
    cleared = {c for d in declared for c in d.get("clears", [])}
    for f in flags:
        f["covered_by_declaration"] = f["check"] in cleared
    models = embedding_models(scorer)
    return {"class": f"{type(scorer).__module__}.{type(scorer).__qualname__}", "kind": getattr(scorer, "kind", None),
            "tasks": list(getattr(scorer, "tasks", ())), "declared_leaky": bool(getattr(scorer, "leaky", False)),
            "description": getattr(scorer, "description", ""), "reads_determined_by": how, "source_readable": readable,
            "declared": declared, "flags": flags, "embedding_models": models}


def _verdict(name: str, own: dict, info: dict) -> dict:
    """Status of one scorer on one split, before components."""
    if not info["prospective"]:
        return {"prospective_claim_allowed": False, "status": NOT_PROSPECTIVE,
                "reasons": [f"the split is of kind {info['evaluation_kind']}, not a prospective one"]}
    hard, soft = [], []
    if own["declared_leaky"]:
        hard.append("declared leaky by the scorer" + (f": {own['description']}" if own["description"] else ""))
    for d in own["declared"]:
        c = d.get("contaminates")
        if c == "prospective" or (c == "prospective_gene" and info.get("task") == "gene"):
            hard.append(f"{d['detail']} ({d['source']})")
    for m in own["embedding_models"]:
        if not m["knowledge_cutoff"]:
            hard.append(f"text model {m['key']}: training cutoff not published, treated as contaminated")
        else:
            soft.append(f"text model {m['key']}: cutoff \"{m['knowledge_cutoff']}\" has to be compared with the split's cutoff by hand")
    for f in own["flags"]:
        if f["check"] not in BLOCKING_POSSIBLE or f.get("covered_by_declaration"):
            continue
        if f["level"] == "declared":
            hard.append(f"{f['check']}: {f['detail']}")
        else:
            soft.append(f"{f['check']} ({POSSIBLE}): {f['detail']}")
    if not own["source_readable"]:
        soft.append("the scorer's source could not be read, so nothing was searched")
    if hard:
        return {"prospective_claim_allowed": False, "status": CONTAMINATED, "reasons": hard + soft}
    if soft:
        return {"prospective_claim_allowed": False, "status": NOT_CLEARED, "reasons": soft}
    return {"prospective_claim_allowed": True, "status": CLEAN, "reasons": []}


def _constants(module_name: str) -> dict:
    m = sys.modules.get(module_name)
    out = {}
    for k, v in sorted(vars(m).items()) if m else []:
        if k.isupper() and not k.startswith("_") and isinstance(v, (int, float, str, tuple)) and not isinstance(v, bool):
            if isinstance(v, str) and len(v) > 40:
                continue
            out[k] = v if not isinstance(v, tuple) else list(v)
    return out


def audit(scorers, splits, not_importable: dict[str, str] | None = None) -> dict:
    """The leakage audit for `scorers` (Scorer objects) on `splits` (Split objects or split names). Reads code and
    declared metadata only. `not_importable` maps scorer names that could not be loaded to the reason."""
    infos = {d["name"]: d for d in (describe_split(s) for s in splits)}
    by = {s.name: s for s in scorers}
    owns = {n: _own(s) for n, s in by.items()}
    out_sc = {}
    for n, s in by.items():
        o = owns[n]
        per = {}
        for k, info in infos.items():
            if info.get("task") is not None and info["task"] not in o["tasks"]:
                continue
            v = _verdict(n, o, info)
            comps = components_of(s, info.get("task"))
            if comps and info["prospective"]:
                worst = []
                for c in comps:
                    if c == n:
                        continue
                    if c not in owns:
                        if c in (not_importable or {}):
                            worst.append((NOT_CLEARED, f"component {c} could not be audited ({not_importable[c]})"))
                        continue                                          # not registered: the ensemble does not use it
                    if info.get("task") is not None and info["task"] not in owns[c]["tasks"]:
                        continue
                    cv = _verdict(c, owns[c], info)
                    if not cv["prospective_claim_allowed"]:
                        worst.append((cv["status"], f"component {c}: {cv['status']} ({cv['reasons'][0]})"))
                if worst:
                    status = CONTAMINATED if CONTAMINATED in (v["status"], *[w[0] for w in worst]) else NOT_CLEARED
                    v = {"prospective_claim_allowed": False, "status": status, "reasons": v["reasons"] + [w[1] for w in worst]}
            per[k] = v
        out_sc[n] = {**o, "components": {k: components_of(s, infos[k].get("task")) for k in per} if components_of(s, None) else {},
                     "splits": per}
    lit_static = {n for n, o in owns.items()
                  if any(f["check"] == "current_literature" and not f.get("covered_by_declaration") for f in o["flags"])}
    lit_declared = sorted({n for n, o in owns.items() if any(d["check"] == "literature_counts" for d in o["declared"])}
                          | {n for n in lit_static if owns[n]["declared_leaky"]})
    lit_possible = sorted(lit_static - set(lit_declared))
    onto = sorted(n for n, o in owns.items() if any(f["check"] == "ontology" for f in o["flags"]))
    models: dict[str, dict] = {}
    for n, o in owns.items():
        for m in o["embedding_models"]:
            models.setdefault(m["key"], {**m, "used_by": []})["used_by"].append(n)
    try:
        from ..embeddings.registry import SPECS
        registry = {k: {"model_id": s.model_id, "knowledge_cutoff": s.knowledge_cutoff, "synthetic": s.synthetic,
                        "cutoff_known": bool(s.knowledge_cutoff)} for k, s in SPECS.items()}
    except _IMPORT_ERRORS as e:
        registry = {"status": f"not importable: {type(e).__name__}: {e}"}
    mods = sorted({type(s).__module__ for s in by.values()})
    return {
        "method": ("declared metadata and static inspection of the scorers' source; no benchmark result is read. "
                   f"A scorer with nothing found is reported as \"{CLEAN}\", which does not mean the scorer is free of leakage."),
        "splits": infos, "evaluation_kinds_absent": kinds_absent(list(infos.values())),
        "scorers": out_sc, "not_importable": dict(not_importable or {}),
        "checks": {
            "current_graph": {"how": "static search for known readers of current data; a match is " + POSSIBLE,
                              "readers_searched": [{"check": c, "pattern": p, "means": w} for c, p, w in READERS]},
            "ontology_relatives": {
                "splits_hiding_relatives": sorted(k for k, i in infos.items() if i["hides_ontology_relatives"]),
                "splits_not_hiding_relatives": sorted(k for k, i in infos.items() if not i["hides_ontology_relatives"]),
                "scorers_reading_the_hierarchy": onto,
                "note": ("on a split that does not hide relatives, a label of a parent or child disease in training can "
                         "restate a held-out label; the related-disease sensitivity analysis of the benchmark addresses "
                         "the dependence between diseases, not this")},
            "duplicate_studies": {"status": "not checked",
                                  "reason": ("labels carry no study identifier in the harness, so one finding reported by "
                                             "two sources or in two releases cannot be recognised")},
            "literature_counts": {"declared": lit_declared, "possible_static_match": lit_possible,
                                  "note": "PubTator counts are current (2026); on a prospective split they include papers written after the cutoff"},
            "embedding_models": {"used": models, "registry": registry,
                                 "rule": "a model with no published training cutoff is treated as contaminated on a prospective split"},
            "tuning_on_test_labels": {
                "status": "hyper-parameters are module constants; whether a constant was chosen after looking at a split cannot be seen from the code",
                "modules": {m: _constants(m) for m in mods},
                "deviations": [d | {"scorer": n} for n, o in owns.items() for d in o["declared"] if d["check"] == "tuning_on_test_labels"]
                + [{"scorer": "(benchmark)", "check": "tuning_on_test_labels", "source": "dig/eval/bench.py BASELINE_RULE",
                    "detail": ("the strongest simple baseline is chosen by its precision@10 on the held-out labels of the "
                               "same diseases; this can only make the comparison harder for the scorer")}]},
        },
        "limits": ["the static search knows only the readers listed under checks.current_graph.readers_searched",
                   "a match cannot tell a harmless use (a gene index) from a feature: every match needs a person to read the code",
                   "candidate lists and drug targets come from the Split; whether the split's own inputs are newer than its cutoff is stated in the split's notes, not audited here",
                   "duplicate studies are not checked",
                   "nothing here is measured: an audited scorer is not shown to be leak-free"],
    }


def exclude_from_prospective(result: dict, audit_: dict | None = None) -> dict:
    """A copy of a benchmark result in which every leaderboard row carries `prospective_claim` (allowed, status,
    reasons) and every split carries `prospective_summary`. The audit is `audit_`, else the result's own
    `leakage_audit`; with neither, the copy is returned unlabelled and the report says the audit was not run.
    A scorer the audit does not know is not allowed a claim."""
    out = copy.deepcopy(result)
    a = audit_ if audit_ is not None else out.get("leakage_audit")
    if not a:
        return out
    for k, s in out.get("splits", {}).items():
        info = a.get("splits", {}).get(k)
        allowed, excluded, claims, withheld = [], {}, [], []
        for r in s.get("leaderboard", []):
            v = a.get("scorers", {}).get(r["scorer"], {}).get("splits", {}).get(k)
            if v is None:
                v = {"prospective_claim_allowed": False, "status": "not audited",
                     "reasons": ["the audit has no entry for this scorer on this split"]}
            r["prospective_claim"] = {"allowed": v["prospective_claim_allowed"], "status": v["status"], "reasons": v["reasons"]}
            ci = r.get("delta_vs_popularity_ci")
            better = bool(ci and ci[0] > 0)                               # the report's own rule for "beats popularity"
            if v["prospective_claim_allowed"]:
                allowed.append(r["scorer"])
                if better:
                    claims.append(r["scorer"])
            else:
                excluded[r["scorer"]] = v["status"]
                if better:
                    withheld.append(r["scorer"])
        s["prospective_summary"] = {"prospective_split": bool(info and info["prospective"]), "allowed": allowed,
                                    "excluded": excluded, "beats_popularity_and_allowed": claims,
                                    "beats_popularity_but_excluded": withheld}
    return out


def registered() -> tuple[list, dict[str, str]]:
    """Every registered scorer, and the Phase 5 scorers that could not be loaded with the reason (the registry
    skips all of them when one of their modules fails to import, e.g. without the `learn` extra)."""
    from .registry import REGISTRY
    missing: dict[str, str] = {}
    errors = {}
    for mod in PHASE5_MODULES:
        try:
            importlib.import_module(mod)
        except _IMPORT_ERRORS as e:
            errors[mod] = f"{type(e).__name__}: {e}"
    for mod, names in PHASE5_MODULES.items():
        for n in names:
            if n not in REGISTRY:
                why = errors.get(mod) or "; ".join(f"{m} failed ({e})" for m, e in errors.items()) or "not registered"
                missing[n] = f"not importable: {why}"
    return list(REGISTRY.values()), missing


def run_audit(split_names: list[str] | None = None) -> dict:
    from .splits import OPTIONAL_SPLITS, SPLITS
    scorers, missing = registered()
    return audit(scorers, split_names or [*SPLITS, *OPTIONAL_SPLITS], missing)


if __name__ == "__main__":
    text = json.dumps(run_audit([a for a in sys.argv[1:] if not a.startswith("-")] or None), indent=1, default=str)
    try:
        print(text)
        sys.stdout.flush()
    except BrokenPipeError:                     # `| head`: the reader closed the pipe; not an error
        sys.stderr.close()
