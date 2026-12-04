"""v3 Phase 7c: read-only MCP server for AI agents (Python MCP SDK).

Tools: search_entity, get_disease_profile, get_module, get_hypotheses, explain_path, compare_diseases, cite_sources,
and from roadmap R8.2: query_path (follow a chain of up to three predicates from one entity and rank where it ends)
and explain_hypothesis (everything the graph holds for and against one drug-disease hypothesis, in one response).

Rules the server enforces:
  * Read-only. The DuckDB store is opened read-only and no tool accepts SQL.
  * Shippable data only. Every edge comes from the `edges_shippable` view (dig/store.py), so local-only sources
    (CTD, FooDB, HMDB, the Deng atlas, ClinicalTrials.gov, unconfirmed-licence interactomes) are never returned.
    Hypothesis tables are read through an allow-list of columns, so trial-derived columns cannot leak either.
  * Evidence stays typed. Every edge row carries evidence_type, source and source_version; predictions are returned
    only by get_hypotheses, with evidence_type "predicted".
  * Every response carries the label "hypothesis, not medical advice" (LABEL) and the graph's intended use.

Run:  dig mcp          (stdio transport; needs data/store, built with `dig store`)
Claude Code / Claude Desktop config:  {"mcpServers": {"dig": {"command": "dig", "args": ["mcp"]}}}

The logic lives in Backend (plain methods returning dicts) so it is tested without an MCP client; main() only
registers those methods as tools.
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb

from . import store
from .config import REPORTS, sources
from .schema import PREDICATES

LABEL = "hypothesis, not medical advice"
USE = "Research tool. Not for clinical decisions. Predictions are computational hypotheses, never curated facts."
MAX_LIMIT = 200
EDGE_COLS = "subject, predicate, object, evidence_type, source, source_version, score"
EVIDENCE_ORDER = "CASE evidence_type WHEN 'curated' THEN 0 WHEN 'statistical' THEN 1 WHEN 'text_mined' THEN 2 ELSE 3 END"
# hypothesis columns an agent may see (anything else in the parquet, e.g. a trial-derived column, is dropped)
HYP_COLS = ["disease", "disease_name", "drug", "drug_name", "z", "d_c", "n_targets", "in_trials", "approved_in_lineage",
            "n_networks_supporting", "n_networks_tested", "direction_label", "signed_consistency",
            "ensemble_probability", "ensemble_rank", "in_conformal_80", "in_conformal_90", "n_components_top10",
            "contraindicated_in_lineage", "target_safety_events"]
# columns of reports/v3/hypothesis_novelty.parquet an agent may see (dig/v3/novelty.py; a description, not a score)
NOVELTY_COLS = ["n_targets", "n_targets_with_papers", "target_papers_median", "target_pct_median", "least_studied_target",
                "least_studied_papers", "least_studied_pct", "n_targets_understudied", "disease_papers", "disease_pct", "tdl_counts"]
MAX_STEPS = 3
HIERARCHIES = ("IS_A", "PHENOTYPE_IS_A", "SUBPATHWAY_OF")      # a plain step follows these child -> parent only
KNOWN_PAIR = {"TREATED_BY": "disease", "INVESTIGATED_FOR": "drug", "OFF_LABEL": "drug", "CONTRAINDICATED_FOR": "drug"}   # predicate -> subject end
HYP_TABLES = ["pred_drug_repurposing_hypotheses_v3_ensemble", "pred_drug_repurposing_hypotheses_v3_signed",
              "pred_drug_repurposing_hypotheses"]


def _clamp(limit: int) -> int:
    return max(1, min(int(limit), MAX_LIMIT))


class Backend:
    def __init__(self, db: Path | None = None, modules: Path | None = None, novelty: Path | None = None, benchmark: Path | None = None):
        self.con = store.connect(db)
        self.modules = modules if modules is not None else REPORTS / "v3" / "modules_by_network.parquet"
        self.novelty = novelty if novelty is not None else REPORTS / "v3" / "hypothesis_novelty.parquet"
        self.benchmark = benchmark if benchmark is not None else REPORTS / "v3" / "benchmark.json"
        tables = {r[0] for r in self.con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        self.hyp = next((t for t in HYP_TABLES if t in tables), None)
        self.hyp_tables = {t: [c for c in HYP_COLS if c in {r[0] for r in self.con.execute(f"DESCRIBE {t}").fetchall()}]
                           for t in HYP_TABLES if t in tables}
        self.hyp_cols = self.hyp_tables[self.hyp] if self.hyp else []

    # ------------------------------------------------------------ helpers
    def _rows(self, sql: str, params: list | None = None) -> list[dict]:
        cur = self.con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]

    def _wrap(self, **payload) -> dict:
        return {"label": LABEL, "intended_use": USE, **payload}

    def _node(self, node_id: str) -> dict | None:
        r = self._rows("SELECT id, name, node_type, category, source, source_version FROM nodes WHERE id = ?", [node_id])
        return r[0] if r else None

    def _missing(self, node_id: str) -> dict:
        return self._wrap(error=f"unknown id {node_id!r}; use search_entity to find the id")

    def _neighbours(self, node_id: str, predicates: list[str], limit: int, as_object: bool = False) -> list[dict]:
        """Edges from (or to) a node for the given predicates, best evidence tier first, with the other end's name."""
        me, other = ("object", "subject") if as_object else ("subject", "object")
        marks = ", ".join("?" for _ in predicates)
        return self._rows(
            f"SELECT e.{other} AS id, n.name, e.predicate, e.evidence_type, e.source, e.source_version, e.score "
            f"FROM edges_shippable e LEFT JOIN nodes n ON n.id = e.{other} "
            f"WHERE e.{me} = ? AND e.predicate IN ({marks}) ORDER BY {EVIDENCE_ORDER}, e.score DESC NULLS LAST, id LIMIT ?",
            [node_id, *predicates, limit])

    # ------------------------------------------------------------ tools
    def search_entity(self, query: str, node_type: str | None = None, limit: int = 10) -> dict:
        """Find diseases, genes, drugs, phenotypes or pathways by name or id."""
        q = query.strip()
        where, params = "(id = ? OR name ILIKE ?)", [q, f"%{q}%"]
        if node_type:
            where += " AND node_type = ?"
            params.append(node_type)
        rows = self._rows(
            f"SELECT id, name, node_type, source, source_version FROM nodes WHERE {where} "
            "ORDER BY (id = ?) DESC, (lower(name) = lower(?)) DESC, length(name), id LIMIT ?", [*params, q, q, _clamp(limit)])
        return self._wrap(query=q, results=rows)

    def get_disease_profile(self, disease_id: str, limit: int = 15) -> dict:
        """What the graph says about one disease: edge counts by evidence type, genes, phenotypes, drugs."""
        node = self._node(disease_id)
        if not node or node["node_type"] != "disease":
            return self._missing(disease_id)
        n = _clamp(limit)
        counts = self._rows("SELECT predicate, evidence_type, count(*) AS edges FROM edges_shippable "
                            "WHERE subject = ? OR object = ? GROUP BY ALL ORDER BY ALL", [disease_id, disease_id])
        return self._wrap(
            disease=node, edge_counts=counts,
            parents=self._neighbours(disease_id, ["IS_A"], n),
            genes=self._neighbours(disease_id, ["CAUSED_BY_GENE", "GWAS_LOCUS"], n),
            phenotypes=self._neighbours(disease_id, ["HAS_PHENOTYPE"], n),
            treatments=self._neighbours(disease_id, ["TREATED_BY"], n),
            investigated=self._neighbours(disease_id, ["INVESTIGATED_FOR"], n, as_object=True),
            contraindicated=self._neighbours(disease_id, ["CONTRAINDICATED_FOR"], n, as_object=True),
            note="Lists are truncated to `limit` rows, best evidence tier first. ASSOCIATED_WITH_GENE (mostly predicted "
                 "or text-mined) is counted in edge_counts but not listed under genes.")

    def get_module(self, disease_id: str, limit: int = 50) -> dict:
        """The disease's gene set and whether it forms a connected module on each interactome (Phase 1)."""
        node = self._node(disease_id)
        if not node:
            return self._missing(disease_id)
        genes = self._neighbours(disease_id, ["CAUSED_BY_GENE", "GWAS_LOCUS"], _clamp(limit))
        mod = []
        if self.modules.exists():
            cur = duckdb.execute("SELECT network, \"null\" AS null_model, n_genes, lcc, z, p, fdr FROM read_parquet(?) "
                                 "WHERE disease = ? ORDER BY network, null_model", [str(self.modules), disease_id])
            cols = [d[0] for d in cur.description]
            mod = [dict(zip(cols, r, strict=True)) | {"evidence_type": "statistical", "source": "DIG v3 Phase 1 (dig/v3/interactomes.py)"}
                   for r in cur.fetchall()]
        return self._wrap(disease=node, genes=genes, module_significance=mod,
                          note="z = size of the largest connected component of the disease genes against degree-matched "
                               "(or degree+literature-matched) random gene sets. Conclusions depend on the interactome: "
                               "compare the rows. Genes listed are direct annotations; the module test also uses genes "
                               "inherited from descendant diseases.")

    def get_hypotheses(self, disease_id: str | None = None, drug_id: str | None = None, direction: str | None = None,
                       min_networks: int = 0, limit: int = 20) -> dict:
        """Drug-repurposing hypotheses (predicted, never curated) with direction, robustness and calibrated score."""
        if not self.hyp:
            return self._wrap(error="no hypothesis table in the store")
        where, params = ["1 = 1"], []
        for col, val in (("disease", disease_id), ("drug", drug_id), ("direction_label", direction)):
            if val and col in self.hyp_cols:
                where.append(f"{col} = ?")
                params.append(val)
        if min_networks and "n_networks_supporting" in self.hyp_cols:
            where.append("n_networks_supporting >= ?")
            params.append(int(min_networks))
        order = "ensemble_probability DESC NULLS LAST, z" if "ensemble_probability" in self.hyp_cols else "z"
        rows = self._rows(f"SELECT {', '.join(self.hyp_cols)} FROM {self.hyp} WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?",
                          [*params, _clamp(limit)])
        for r in rows:
            r |= {"evidence_type": "predicted", "source": f"DIG {self.hyp.removeprefix('pred_')}", "label": LABEL}
        return self._wrap(
            hypotheses=rows, table=self.hyp,
            note="z = network proximity of the drug's targets to the disease genes (more negative = closer); it does not "
                 "measure efficacy or safety. direction_label is exploratory (it did not predict held-out outcomes). On "
                 "prospective benchmarks no DIG scorer beats ranking by popularity; see reports/v3/benchmark.md. Failed "
                 "clinical trials are not included in this output (licence), so their absence means nothing.")

    def explain_path(self, from_id: str, to_id: str, limit: int = 10, include_text_mined: bool = False) -> dict:
        """Evidence paths of length 1 to 3 between two entities over curated and statistical edges (never predicted)."""
        a, b = self._node(from_id), self._node(to_id)
        if not a or not b:
            return self._missing(from_id if not a else to_id)
        n = _clamp(limit)
        tiers = self._tiers(include_text_mined)
        self.con.execute(f"CREATE OR REPLACE TEMP VIEW e_ AS SELECT {EDGE_COLS} FROM edges_shippable WHERE evidence_type IN {tiers}")
        und = "(SELECT subject AS u, object AS v, * FROM e_ UNION ALL SELECT object AS u, subject AS v, * FROM e_)"

        def edge(prefix: str) -> str:
            return (f"{{'subject': {prefix}.subject, 'predicate': {prefix}.predicate, 'object': {prefix}.object, "
                    f"'evidence_type': {prefix}.evidence_type, 'source': {prefix}.source, 'source_version': {prefix}.source_version}}")
        paths = []
        for r in self._rows(f"SELECT {edge('x')} AS e1 FROM {und} x WHERE x.u = ? AND x.v = ? LIMIT ?", [from_id, to_id, n]):
            paths.append({"length": 1, "nodes": [from_id, to_id], "edges": [r["e1"]]})
        for r in self._rows(f"SELECT x.v AS mid, {edge('x')} AS e1, {edge('y')} AS e2 FROM {und} x JOIN {und} y ON x.v = y.u "
                            f"WHERE x.u = ? AND y.v = ? AND x.v NOT IN (?, ?) ORDER BY mid LIMIT ?", [from_id, to_id, from_id, to_id, n]):
            paths.append({"length": 2, "nodes": [from_id, r["mid"], to_id], "edges": [r["e1"], r["e2"]]})
        if len(paths) < n:
            for r in self._rows(
                    f"SELECT x.v AS m1, z.u AS m2, {edge('x')} AS e1, {edge('y')} AS e2, {edge('z')} AS e3 "
                    f"FROM {und} x JOIN {und} y ON x.v = y.u JOIN {und} z ON y.v = z.u "
                    f"WHERE x.u = ? AND z.v = ? AND x.v NOT IN (?, ?) AND z.u NOT IN (?, ?) AND x.v <> z.u ORDER BY m1, m2 LIMIT ?",
                    [from_id, to_id, from_id, to_id, from_id, to_id, n - len(paths)]):
                paths.append({"length": 3, "nodes": [from_id, r["m1"], r["m2"], to_id], "edges": [r["e1"], r["e2"], r["e3"]]})
        ids = sorted({x for p in paths for x in p["nodes"]})
        names = dict(self.con.execute(f"SELECT id, name FROM nodes WHERE id IN ({', '.join('?' for _ in ids)})", ids).fetchall()) if ids else {}
        for p in paths:
            p["names"] = [names.get(x, x) for x in p["nodes"]]
        return self._wrap(**{"from": a, "to": b}, paths=paths[:n],
                          note="Paths are existing graph edges, shortest first; they show how the two entities are connected, "
                               "not that one affects the other. Predicted edges are never used.")

    def compare_diseases(self, disease_a: str, disease_b: str, limit: int = 20) -> dict:
        """Shared genes, phenotypes and drugs of two diseases, with the Jaccard index of each layer."""
        a, b = self._node(disease_a), self._node(disease_b)
        if not a or not b:
            return self._missing(disease_a if not a else disease_b)
        out = {}
        layers = {"genes": (["CAUSED_BY_GENE", "GWAS_LOCUS"], False), "phenotypes": (["HAS_PHENOTYPE"], False),
                  "drugs": (["TREATED_BY"], False)}
        for layer, (preds, _) in layers.items():
            marks = ", ".join("?" for _ in preds)
            rows = self._rows(
                f"WITH x AS (SELECT object AS id, min({EVIDENCE_ORDER}) AS tier, string_agg(DISTINCT source, '; ') AS sources "
                f"           FROM edges_shippable WHERE subject = ? AND predicate IN ({marks}) GROUP BY object), "
                f"     y AS (SELECT object AS id, min({EVIDENCE_ORDER}) AS tier, string_agg(DISTINCT source, '; ') AS sources "
                f"           FROM edges_shippable WHERE subject = ? AND predicate IN ({marks}) GROUP BY object) "
                "SELECT (SELECT count(*) FROM x) AS n_a, (SELECT count(*) FROM y) AS n_b, x.id, n.name, "
                "       ['curated', 'statistical', 'text_mined', 'predicted'][greatest(x.tier, y.tier) + 1] AS evidence_type, "
                "       x.sources AS source_a, y.sources AS source_b "
                "FROM x JOIN y USING (id) LEFT JOIN nodes n ON n.id = x.id ORDER BY greatest(x.tier, y.tier), x.id",
                [disease_a, *preds, disease_b, *preds])
            sizes = self._rows(f"SELECT (SELECT count(DISTINCT object) FROM edges_shippable WHERE subject = ? AND predicate IN ({marks})) AS n_a, "
                               f"(SELECT count(DISTINCT object) FROM edges_shippable WHERE subject = ? AND predicate IN ({marks})) AS n_b",
                               [disease_a, *preds, disease_b, *preds])[0]
            union = sizes["n_a"] + sizes["n_b"] - len(rows)
            out[layer] = {"n_a": sizes["n_a"], "n_b": sizes["n_b"], "shared": len(rows),
                          "jaccard": round(len(rows) / union, 4) if union else None,
                          "shared_items": [{k: r[k] for k in ("id", "name", "evidence_type", "source_a", "source_b")} for r in rows[:_clamp(limit)]]}
        lineage = self._rows("SELECT count(*) AS n FROM edges_shippable WHERE predicate = 'IS_A' AND "
                             "((subject = ? AND object = ?) OR (subject = ? AND object = ?))", [disease_a, disease_b, disease_b, disease_a])[0]["n"]
        return self._wrap(a=a, b=b, parent_child=bool(lineage), layers=out,
                          note="Direct annotations only (no inheritance from descendant diseases). evidence_type of a shared "
                               "item is the weaker of its two tiers. Sharing depends on how well studied both diseases are.")

    def _tiers(self, include_text_mined: bool) -> str:
        return "('curated', 'statistical', 'text_mined')" if include_text_mined else "('curated', 'statistical')"

    def _best_edge(self, u: str, v: str, predicate: str, tiers: str) -> dict | None:
        r = self._rows(f"SELECT subject, predicate, object, evidence_type, source, source_version FROM edges_shippable "
                       f"WHERE predicate = ? AND evidence_type IN {tiers} AND ((subject = ? AND object = ?) OR (subject = ? AND object = ?)) "
                       f"ORDER BY {EVIDENCE_ORDER}, (subject = ?) DESC LIMIT 1", [predicate, u, v, v, u, u])
        return r[0] if r else None

    def query_path(self, start_id: str, predicates: list[str], end_type: str | None = None, limit: int = 20,
                   include_text_mined: bool = False, examples: int = 2) -> dict:
        """Follow a chain of 1 to 3 predicates from one entity and rank the entities it ends at by number of routes.
        Example: start = a disease, predicates = ["CAUSED_BY_GENE", "PARTICIPATES_IN"] gives the pathways of its causal
        genes. A step is followed in whichever direction the edge is stored; add "^-1" to follow it backwards only
        (e.g. "IS_A^-1" for child diseases; plain "IS_A" goes to parents). Curated and statistical edges only."""
        start = self._node(start_id)
        if not start:
            return self._missing(start_id)
        steps = [(p.removesuffix("^-1"), p.endswith("^-1")) for p in (predicates or [])]
        unknown = sorted({name for name, _ in steps if name not in PREDICATES})
        if not 1 <= len(steps) <= MAX_STEPS or unknown:
            return self._wrap(error=(f"unknown predicate(s) {unknown}" if unknown else f"give 1 to {MAX_STEPS} predicates"),
                              predicates={k: {"from": sorted(v[0]), "to": sorted(v[1])} for k, v in PREDICATES.items()})
        tiers, n, k = self._tiers(include_text_mined), _clamp(limit), len(steps)
        # one temporary table per step (distinct (u, v), whatever the evidence tiers) and per frontier, so each step
        # scans the edge view once however many example routes are read afterwards
        for i, (name, reverse) in enumerate(steps, 1):
            fwd = f"SELECT subject AS u, object AS v FROM edges_shippable WHERE predicate = ? AND evidence_type IN {tiers}"
            back = f"SELECT object AS u, subject AS v FROM edges_shippable WHERE predicate = ? AND evidence_type IN {tiers}"
            parts = [back] if reverse else [fwd] if name in HIERARCHIES else [fwd, back]
            self.con.execute(f"CREATE OR REPLACE TEMP TABLE qp_s{i} AS {' UNION '.join(parts)}", [name] * len(parts))
            prev, first = ("(SELECT ? AS node, 1::BIGINT AS n)", [start_id]) if i == 1 else (f"qp_f{i - 1}", [])
            self.con.execute(f"CREATE OR REPLACE TEMP TABLE qp_f{i} AS SELECT s.v AS node, sum(f.n)::BIGINT AS n "
                             f"FROM {prev} f JOIN qp_s{i} s ON s.u = f.node WHERE s.v <> ? GROUP BY s.v", [*first, start_id])
        where, wp = ("WHERE n.node_type = ?", [end_type]) if end_type else ("", [])
        rows = self._rows(
            f"SELECT f.node AS id, n.name, n.node_type, f.n AS routes, (SELECT count(*) FROM qp_s{k} s WHERE s.v = f.node) AS end_degree "
            f"FROM qp_f{k} f LEFT JOIN nodes n ON n.id = f.node {where} ORDER BY f.n DESC, f.node LIMIT ?", [*wp, n])
        total = self._rows(f"SELECT count(*) AS ends, coalesce(sum(f.n), 0) AS routes FROM qp_f{k} f LEFT JOIN nodes n ON n.id = f.node {where}", wp)[0]
        # example routes for the first ends: one join over the step tables with both ends fixed
        mids = [f"qp_s{i}.v" for i in range(1, k)]
        joins = " ".join(f"JOIN qp_s{i} ON qp_s{i}.u = qp_s{i - 1}.v" for i in range(2, k + 1))
        sel = ", ".join(f"{m} AS m{j}" for j, m in enumerate(mids, 1)) or "1 AS one"
        shown = rows[:10] if examples > 0 else []
        for r in rows:
            r["examples"] = []
        for r in shown:
            found = self._rows(f"SELECT DISTINCT {sel} FROM qp_s1 {joins} WHERE qp_s1.u = ? AND qp_s{k}.v = ?"
                               + "".join(f" AND {m} <> ?" for m in mids) + " ORDER BY ALL LIMIT ?",
                               [start_id, r["id"], *([start_id] * len(mids)), min(int(examples), 5)])
            r["examples"] = [{"nodes": [start_id, *(f[f"m{j}"] for j in range(1, k)), r["id"]]} for f in found]
        ids = sorted({x for r in shown for e in r["examples"] for x in e["nodes"]})
        names = dict(self.con.execute(f"SELECT id, name FROM nodes WHERE id IN ({', '.join('?' for _ in ids)})", ids).fetchall()) if ids else {}
        for r in shown:
            for e in r["examples"]:
                e["names"] = [names.get(x, x) for x in e["nodes"]]
                e["edges"] = [self._best_edge(u, v, steps[j][0], tiers) for j, (u, v) in enumerate(zip(e["nodes"], e["nodes"][1:], strict=False))]
        return self._wrap(start=start, predicates=[p + ("^-1" if rev else "") for p, rev in steps], ends=rows,
                          total_ends=total["ends"], total_routes=int(total["routes"]),
                          note="routes = number of walks from the start to that entity along the chain (a walk may pass "
                               "through the same middle entity twice; it never returns to the start). More routes mostly "
                               "means a better-connected entity, not a stronger link: end_degree is how many last-step "
                               "edges the entity has in the whole graph, so compare routes with it before reading anything "
                               "into a rank. Predicted edges are never followed. Examples are given for the first 10 ends.")

    def _ancestors(self, disease_id: str) -> list[str]:
        return [r["id"] for r in self._rows(
            "WITH RECURSIVE up(id, depth) AS (SELECT object, 1 FROM edges_shippable WHERE predicate = 'IS_A' AND subject = ? "
            "UNION SELECT e.object, up.depth + 1 FROM up JOIN edges_shippable e ON e.predicate = 'IS_A' AND e.subject = up.id WHERE up.depth < 20) "
            "SELECT id, min(depth) AS d FROM up GROUP BY id ORDER BY d, id", [disease_id])]

    def explain_hypothesis(self, drug_id: str, disease_id: str, limit: int = 10) -> dict:
        """Everything the graph holds for and against one drug-disease hypothesis: the prediction rows, what is already
        known about the pair (approved, in trials, contraindicated, also for parent diseases), the drug's targets and
        the disease's genes, connecting paths, and how well studied the targets and the disease already are."""
        drug, disease = self._node(drug_id), self._node(disease_id)
        if not drug or drug["node_type"] != "drug":
            return self._missing(drug_id)
        if not disease or disease["node_type"] != "disease":
            return self._missing(disease_id)
        n = _clamp(limit)
        hyps = []
        for t, cols in self.hyp_tables.items():
            if "drug" in cols and "disease" in cols:
                for r in self._rows(f"SELECT {', '.join(cols)} FROM {t} WHERE drug = ? AND disease = ?", [drug_id, disease_id]):
                    hyps.append(r | {"table": t, "evidence_type": "predicted", "source": f"DIG {t.removeprefix('pred_')}", "label": LABEL})
        lineage = [disease_id, *self._ancestors(disease_id)]
        marks = ", ".join("?" for _ in lineage)
        known = self._rows(
            f"SELECT e.predicate, CASE WHEN e.subject = ? THEN e.object ELSE e.subject END AS disease, n.name AS disease_name, "
            f"e.evidence_type, e.source, e.source_version FROM edges_shippable e "
            f"LEFT JOIN nodes n ON n.id = CASE WHEN e.subject = ? THEN e.object ELSE e.subject END "
            f"WHERE e.predicate IN ({', '.join('?' for _ in KNOWN_PAIR)}) AND ((e.subject = ? AND e.object IN ({marks})) OR (e.object = ? AND e.subject IN ({marks}))) "
            f"ORDER BY e.predicate, {EVIDENCE_ORDER}, disease", [drug_id, drug_id, *KNOWN_PAIR, drug_id, *lineage, drug_id, *lineage])
        for r in known:
            r["on"] = "this disease" if r["disease"] == disease_id else "a parent disease"
        targets = self._neighbours(drug_id, ["DRUG_TARGETS"], MAX_LIMIT)
        genes = {g["id"]: g for g in self._neighbours(disease_id, ["CAUSED_BY_GENE", "GWAS_LOCUS"], MAX_LIMIT)}
        shared = [{"id": t["id"], "name": t["name"], "target_edge": {k: t[k] for k in ("predicate", "evidence_type", "source", "source_version")},
                   "disease_edge": {k: genes[t["id"]][k] for k in ("predicate", "evidence_type", "source", "source_version")}}
                  for t in targets if t["id"] in genes]
        novelty = None
        if self.novelty.exists():
            cur = duckdb.execute("SELECT * FROM read_parquet(?) WHERE drug = ? AND disease = ?", [str(self.novelty), drug_id, disease_id])
            cols = [d[0] for d in cur.description]
            row = cur.fetchone()
            if row:
                novelty = {c: v for c, v in zip(cols, row, strict=True) if c in NOVELTY_COLS}
        ensemble = None
        if self.benchmark.exists():
            from .web_v3 import ensemble_meta
            m = ensemble_meta(json.loads(self.benchmark.read_text()), None)
            ensemble = {"beat_popularity_on_zero_shot_split": m["validated"], "delta_vs_popularity": m.get("deltaVsPopularity")}
        against = [r for r in known if r["predicate"] == "CONTRAINDICATED_FOR"]
        return self._wrap(
            drug=drug, disease=disease, is_a_dig_hypothesis=bool(hyps), hypothesis_rows=hyps,
            already_known=[r for r in known if r["predicate"] != "CONTRAINDICATED_FOR"], counter_evidence=against,
            targets=targets[:n], n_targets=len(targets), disease_genes=list(genes.values())[:n], n_disease_genes=len(genes),
            targets_that_are_disease_genes=shared, paths=self.explain_path(drug_id, disease_id, limit=n)["paths"],
            novelty=novelty, ensemble_benchmark=ensemble,
            not_checked=["failed or stopped clinical trials (ClinicalTrials.gov is local-only, so no trial outcome is in this output)",
                         "whether the drug-disease pair itself has been studied in the literature (no open pair-level table)",
                         "dose, exposure and tissue: a network path says nothing about them"],
            note="This collects what the graph holds; it does not weigh it. already_known lists approvals, off-label use and "
                 "trials for the disease or a parent disease: a hypothesis that is already approved for a parent is not new. "
                 "counter_evidence lists contraindications only. An empty list means nothing of that kind is recorded, not "
                 "that the drug is safe or untested. hypothesis_rows are predictions: z is network proximity, not efficacy, "
                 "and on prospective benchmarks no DIG scorer beats ranking by popularity (reports/v3/benchmark.md). novelty "
                 "describes paper counts of the targets and the disease (percentile near 1 = very well studied); it is not a "
                 "score. Paths show that the entities are connected, not that the drug acts through them.")

    def cite_sources(self, only_used: bool = True) -> dict:
        """Every data source with version, licence and whether it may be redistributed."""
        rows = []
        for k, v in sources().items():
            if not isinstance(v, dict) or (only_used and v.get("status") not in ("ok", "manual")):
                continue
            rows.append({"key": k, "name": v.get("name"), "version": v.get("version"), "license": v.get("license"),
                         "redistribute": v.get("redistribute"), "status": v.get("status"),
                         "local_only": k in store.RESTRICTED})
        return self._wrap(sources=rows, note="local_only sources are used for local validation and report statistics only; "
                                             "no tool of this server returns their rows.")


TOOLS = ["search_entity", "get_disease_profile", "get_module", "get_hypotheses", "explain_path", "compare_diseases", "cite_sources",
         "query_path", "explain_hypothesis"]


def build_server(backend: Backend | None = None):
    """Register the Backend methods as MCP tools. Works with MCP SDK 2.x (MCPServer) and 1.x (FastMCP)."""
    try:
        from mcp.server.mcpserver import MCPServer as Server
    except ImportError:
        from mcp.server.fastmcp import FastMCP as Server
    be = backend or Backend()
    srv = Server("disease-intelligence-graph", instructions=(
        "Read-only access to the Disease Intelligence Graph (MONDO diseases linked to genes, phenotypes, drugs and omics "
        f"layers). {USE} Every row carries evidence_type (curated | statistical | text_mined | predicted), source and "
        "source_version: keep them when you report a fact. Start with search_entity to get ids."))

    def text(fn):
        def run(**kw) -> str:
            return json.dumps(fn(**kw), default=str)
        return run
    # explicit signatures keep the tool schemas typed
    @srv.tool(description=Backend.search_entity.__doc__)
    def search_entity(query: str, node_type: str | None = None, limit: int = 10) -> str:
        return text(be.search_entity)(query=query, node_type=node_type, limit=limit)

    @srv.tool(description=Backend.get_disease_profile.__doc__)
    def get_disease_profile(disease_id: str, limit: int = 15) -> str:
        return text(be.get_disease_profile)(disease_id=disease_id, limit=limit)

    @srv.tool(description=Backend.get_module.__doc__)
    def get_module(disease_id: str, limit: int = 50) -> str:
        return text(be.get_module)(disease_id=disease_id, limit=limit)

    @srv.tool(description=Backend.get_hypotheses.__doc__)
    def get_hypotheses(disease_id: str | None = None, drug_id: str | None = None, direction: str | None = None,
                       min_networks: int = 0, limit: int = 20) -> str:
        return text(be.get_hypotheses)(disease_id=disease_id, drug_id=drug_id, direction=direction,
                                       min_networks=min_networks, limit=limit)

    @srv.tool(description=Backend.explain_path.__doc__)
    def explain_path(from_id: str, to_id: str, limit: int = 10, include_text_mined: bool = False) -> str:
        return text(be.explain_path)(from_id=from_id, to_id=to_id, limit=limit, include_text_mined=include_text_mined)

    @srv.tool(description=Backend.compare_diseases.__doc__)
    def compare_diseases(disease_a: str, disease_b: str, limit: int = 20) -> str:
        return text(be.compare_diseases)(disease_a=disease_a, disease_b=disease_b, limit=limit)

    @srv.tool(description=Backend.query_path.__doc__)
    def query_path(start_id: str, predicates: list[str], end_type: str | None = None, limit: int = 20,
                   include_text_mined: bool = False, examples: int = 2) -> str:
        return text(be.query_path)(start_id=start_id, predicates=predicates, end_type=end_type, limit=limit,
                                   include_text_mined=include_text_mined, examples=examples)

    @srv.tool(description=Backend.explain_hypothesis.__doc__)
    def explain_hypothesis(drug_id: str, disease_id: str, limit: int = 10) -> str:
        return text(be.explain_hypothesis)(drug_id=drug_id, disease_id=disease_id, limit=limit)

    @srv.tool(description=Backend.cite_sources.__doc__)
    def cite_sources(only_used: bool = True) -> str:
        return text(be.cite_sources)(only_used=only_used)
    return srv


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
