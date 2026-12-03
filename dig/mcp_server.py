"""v3 Phase 7c: read-only MCP server for AI agents (Python MCP SDK).

Tools: search_entity, get_disease_profile, get_module, get_hypotheses, explain_path, compare_diseases, cite_sources.

Rules the server enforces:
  * Read-only. The DuckDB store is opened read-only and no tool accepts SQL.
  * Shippable data only. Every edge comes from the `edges_shippable` table (dig/store.py), so local-only sources
    (CTD, FooDB, HMDB, the Deng atlas, ClinicalTrials.gov, unconfirmed-licence interactomes) are never returned:
    an edge known only from them is absent, and an edge that also has a shippable source lists that source only.
    Hypothesis tables are read through an allow-list of columns, so trial-derived columns cannot leak either.
  * Evidence stays typed. Every edge row carries evidence_type and the parallel lists sources and source_versions
    (a graph edge is one row per subject, predicate, object and evidence type, and may have several sources);
    predictions are returned only by get_hypotheses, with evidence_type "predicted" and a single source.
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

LABEL = "hypothesis, not medical advice"
USE = "Research tool. Not for clinical decisions. Predictions are computational hypotheses, never curated facts."
MAX_LIMIT = 200
EDGE_COLS = "subject, predicate, object, evidence_type, sources, source_versions, score"
# every source of a group of edges, as one sorted "a; b" string
SRC_AGG = "array_to_string(list_sort(list_distinct(flatten(list(sources)))), '; ')"
EVIDENCE_ORDER = "CASE evidence_type WHEN 'curated' THEN 0 WHEN 'statistical' THEN 1 WHEN 'text_mined' THEN 2 ELSE 3 END"
# hypothesis columns an agent may see (anything else in the parquet, e.g. a trial-derived column, is dropped)
HYP_COLS = ["disease", "disease_name", "drug", "drug_name", "z", "d_c", "n_targets", "in_trials", "approved_in_lineage",
            "n_networks_supporting", "n_networks_tested", "direction_label", "signed_consistency",
            "ensemble_probability", "ensemble_rank", "in_conformal_80", "in_conformal_90", "n_components_top10",
            "contraindicated_in_lineage", "target_safety_events"]
HYP_TABLES = ["pred_drug_repurposing_hypotheses_v3_ensemble", "pred_drug_repurposing_hypotheses_v3_signed",
              "pred_drug_repurposing_hypotheses"]


def _clamp(limit: int) -> int:
    return max(1, min(int(limit), MAX_LIMIT))


class Backend:
    def __init__(self, db: Path | None = None, modules: Path | None = None):
        self.con = store.connect(db)
        self.modules = modules if modules is not None else REPORTS / "v3" / "modules_by_network.parquet"
        tables = {r[0] for r in self.con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        self.hyp = next((t for t in HYP_TABLES if t in tables), None)
        self.hyp_cols = ([c for c in HYP_COLS if c in {r[0] for r in self.con.execute(f"DESCRIBE {self.hyp}").fetchall()}]
                         if self.hyp else [])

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
            f"SELECT e.{other} AS id, n.name, e.predicate, e.evidence_type, e.sources, e.source_versions, e.score "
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
        tiers = "('curated', 'statistical', 'text_mined')" if include_text_mined else "('curated', 'statistical')"
        self.con.execute(f"CREATE OR REPLACE TEMP VIEW e_ AS SELECT {EDGE_COLS} FROM edges_shippable WHERE evidence_type IN {tiers}")
        und = "(SELECT subject AS u, object AS v, * FROM e_ UNION ALL SELECT object AS u, subject AS v, * FROM e_)"

        def edge(prefix: str) -> str:
            return (f"{{'subject': {prefix}.subject, 'predicate': {prefix}.predicate, 'object': {prefix}.object, "
                    f"'evidence_type': {prefix}.evidence_type, 'sources': {prefix}.sources, "
                    f"'source_versions': {prefix}.source_versions}}")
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
                f"WITH x AS (SELECT object AS id, min({EVIDENCE_ORDER}) AS tier, {SRC_AGG} AS sources "
                f"           FROM edges_shippable WHERE subject = ? AND predicate IN ({marks}) GROUP BY object), "
                f"     y AS (SELECT object AS id, min({EVIDENCE_ORDER}) AS tier, {SRC_AGG} AS sources "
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


TOOLS = ["search_entity", "get_disease_profile", "get_module", "get_hypotheses", "explain_path", "compare_diseases", "cite_sources"]


def build_server(backend: Backend | None = None):
    """Register the Backend methods as MCP tools. Works with MCP SDK 2.x (MCPServer) and 1.x (FastMCP)."""
    try:
        from mcp.server.mcpserver import MCPServer as Server
    except ImportError:
        from mcp.server.fastmcp import FastMCP as Server
    be = backend or Backend()
    srv = Server("disease-intelligence-graph", instructions=(
        "Read-only access to the Disease Intelligence Graph (MONDO diseases linked to genes, phenotypes, drugs and omics "
        f"layers). {USE} Every edge row carries evidence_type (curated | statistical | text_mined | predicted) and the "
        "parallel lists sources and source_versions: keep them when you report a fact. Start with search_entity to get ids."))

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

    @srv.tool(description=Backend.cite_sources.__doc__)
    def cite_sources(only_used: bool = True) -> str:
        return text(be.cite_sources)(only_used=only_used)
    return srv


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
