// Known-answer tests of the pure parts of src/lib/workspace.ts (no browser, no bundle, no storage): the migration table,
// the sanitisers, the export record, the import of an untrusted file and the readable summary.
import { expect, test } from "@playwright/test";
import { RESEARCH_ONLY } from "../src/lib/comparison";
import { buildExport, buildSummary, cleanItem, cleanText, DEFAULT_PROJECT, DRIFT_TEXT, emptyWorkspace, EXPORT_SCHEMA, isCurie, LIMITS, loadFrom, mdText, migrate,
  MIGRATIONS, planImport, safeHref, scan, SCHEMA, type Release, type WorkItem, type WorkspaceV2 } from "../src/lib/workspace";

const NOW = "2026-12-23T10:00:00.000Z";
const REL: Release = { generated: "2026-01-01T00:00:00+00:00", source: "synthetic fixture", ids_digest: "aaaa1111", synthetic: true };
const V1 = { v: 1, items: [
  { id: "pair:MONDO:1|MONDO:2|genes:2|ontology|none|legacy", kind: "pair", title: "A and B", saved: "2026-12-01T09:00:00.000Z",
    href: "#/intelligence/similarity?a=MONDO:1&b=MONDO:2&sem=none&off=ontology&w=genes:2&mode=legacy", data: { weights: { genes: 2, phenotypes: 1 }, method: "dig-fusion/1" } },
  { id: "search:alpha", kind: "search", title: "Search: alpha", href: "#/intelligence/search?q=alpha", saved: "2026-12-02T09:00:00.000Z" },
] };
const item = (over: Partial<WorkItem> = {}): WorkItem => ({ id: "pair:x", kind: "pair", title: "A and B", href: "#/intelligence/similarity?a=MONDO:1&b=MONDO:2", saved: NOW,
  projectId: "default", note: "my private thought", entities: ["MONDO:1", "MONDO:2"],
  state: { method: "dig-comparison/2", weights: { genes: 2, phenotypes: 1 }, layersOff: ["ontology"], textLayer: null, filters: { mode: "v2" } },
  sources: [{ key: "genes", label: "Shared causal genes", evidence: "curated", schema: "dig-layer/2", ids_digest: "aaaa1111" }], release: REL, limitations: [RESEARCH_ONLY], ...over });
const ws = (items: WorkItem[] = [item()]): WorkspaceV2 => ({ ...emptyWorkspace(NOW), items });
const file = (over: Record<string, unknown> = {}, w = ws()) => JSON.stringify({ ...buildExport(w, { now: NOW, release: REL, includeNotes: true }), ...over });
let n = 0;
const opts = { now: NOW, currentDigest: "aaaa1111", newId: () => `p-new${++n}` };

test("migration: a version 1 blob becomes version 2 without loss, in the default project", () => {
  const m = migrate(V1);
  expect(m.ok && m.from).toBe(1);
  const l = loadFrom(JSON.stringify(V1), NOW);
  expect(l).toMatchObject({ problem: null, rewrite: true, from: 1, dropped: 0, backup: null });
  expect(l.data.schema).toBe(SCHEMA);
  expect(l.data.projects).toEqual([{ id: "default", name: DEFAULT_PROJECT, created: "2026-12-01T09:00:00.000Z", updated: "2026-12-01T09:00:00.000Z", description: "" }]);
  expect(l.data.items).toHaveLength(2);
  const [pair, search] = l.data.items;
  expect(pair).toMatchObject({ id: V1.items[0].id, kind: "pair", title: "A and B", href: V1.items[0].href, saved: V1.items[0].saved, projectId: "default", note: "",
    entities: ["MONDO:1", "MONDO:2"], release: null, sources: [], limitations: [],
    state: { method: "dig-fusion/1", weights: { genes: 2, phenotypes: 1 }, layersOff: ["ontology"], textLayer: null, filters: { sem: "none", off: "ontology", w: "genes:2", mode: "legacy" } } });
  expect(search).toMatchObject({ kind: "search", entities: [], state: { method: null, weights: {}, filters: { q: "alpha" } } });
  // a migration is a pure function: the input is not changed and the same input gives the same output
  expect(MIGRATIONS[1](V1)).toEqual(MIGRATIONS[1](JSON.parse(JSON.stringify(V1))));
  expect(V1.items[0]).not.toHaveProperty("projectId");
});

test("load: a newer version is left alone, corrupt text is handed back for a backup, nothing stored gives an empty default", () => {
  const newer = loadFrom(JSON.stringify({ v: 99, schema: "dig-workspace/99", things: [1] }), NOW);
  expect(newer).toMatchObject({ problem: "newer", rewrite: false, backup: null, from: 99 });
  expect(newer.data.items).toEqual([]);
  for (const text of ["{not json", "[1,2]", "{\"v\":\"2\"}", "{\"v\":1,\"items\":5}", "null"]) {
    const l = loadFrom(text, NOW);
    expect(l, text).toMatchObject({ problem: "corrupt", backup: text, rewrite: false });
  }
  expect(loadFrom(null, NOW)).toMatchObject({ problem: null, backup: null, rewrite: false, data: emptyWorkspace(NOW) });
  // a current blob with one unusable record: the rest is kept, the original text is handed back for a backup
  const text = JSON.stringify({ ...ws(), items: [item(), { ...item({ id: "bad" }), href: "https://example.org/" }] });
  const l = loadFrom(text, NOW);
  expect(l).toMatchObject({ problem: null, dropped: 1, rewrite: true, backup: text });
  expect(l.data.items.map((x) => x.id)).toEqual(["pair:x"]);
  // an item whose project is gone is kept, in the first project
  expect(loadFrom(JSON.stringify({ ...ws([item({ projectId: "gone" })]) }), NOW).data.items[0].projectId).toBe("default");
});

test("sanitise: text loses control characters and is capped; links, CURIEs and prototype keys are checked", () => {
  expect(cleanText("a\u0000b\u0007c\u202Ed\uFEFF", 50)).toBe("abcd");
  expect(cleanText("line one\nline\ttwo", 50)).toBe("line one line two");
  expect(cleanText("line one\r\nline two", 50, true)).toBe("line one\nline two");
  expect(cleanText("x".repeat(500), 200)).toHaveLength(200);
  expect(cleanText("ab\ud83d\ude00", 3)).toBe("ab");                          // never half a character
  expect(cleanText(42, 10)).toBe("");
  expect(cleanText("<img src=x onerror=alert(1)>", 100)).toBe("<img src=x onerror=alert(1)>");     // kept as text; the app never renders HTML

  for (const ok of ["#/intelligence/similarity?a=MONDO:0004979&b=MONDO:0005148&w=genes:2,phenotypes:0.5", "#/disease/MONDO:0004979", "#/intelligence/search?q=crohn%27s+disease"])
    expect(safeHref(ok), ok).toBe(ok);
  for (const no of ["javascript:alert(1)", "#/x?u=javascript:alert(1)", "#/x?u=JaVaScRiPt%3Aalert(1)", "https://example.org/#/disease/MONDO:1", "//example.org", "#disease", "/disease",
    "#/x?u=https://example.org", "#/x?u=data:text/html,x", "#/a b", "#/a\"b", "#/a<b", "#/a\\b", "#/a\nb", "#/" + "x".repeat(LIMITS.href), 5, null])
    expect(safeHref(no), String(no).slice(0, 40)).toBeNull();

  for (const ok of ["MONDO:0004979", "HP:0000118", "CHEBI:15377", "ENSG00000141510", "CHEMBL25", "REACT:R-HSA-1234"]) expect(isCurie(ok), ok).toBe(true);
  for (const no of ["MONDO", "MONDO:", ":123", "MONDO:12 3", "<b>:1", "MONDO:1;drop", "a".repeat(40) + ":1", 7]) expect(isCurie(no), String(no)).toBe(false);

  expect(scan(JSON.parse('{"a":{"__proto__":{"polluted":true}}}'))).toContain("__proto__");
  expect(scan(JSON.parse('{"a":[{"constructor":1}]}'))).toContain("constructor");
  expect(scan(JSON.parse('{"prototype":1}'))).toContain("prototype");
  expect(scan(JSON.parse("[".repeat(20) + "]".repeat(20)))).toContain("nested");
  expect(scan({ a: [1, "x", null, { b: 2 }] })).toBeNull();
});

test("sanitise: an item keeps only known fields; a bad link, entity, kind or setting refuses it", () => {
  const c = cleanItem({ ...item(), title: "  A\u0000 and B  ", extra: "dropped", state: { ...item().state, surprise: 1, filters: { mode: "v2", "bad key": "x", n: 5 } },
    sources: [{ key: "genes", label: "L", html: "<b>" }, { key: "no spaces allowed" }, "x"], release: { ...REL, extra: 1 } }, NOW);
  expect(c.ok).toBe(true);
  if (!c.ok) return;
  expect(c.value.title).toBe("A and B");
  expect(Object.keys(c.value).sort()).toEqual(["entities", "href", "id", "kind", "limitations", "note", "projectId", "release", "saved", "sources", "state", "title"]);
  expect(c.value.state).toEqual({ method: "dig-comparison/2", weights: { genes: 2, phenotypes: 1 }, layersOff: ["ontology"], textLayer: null, filters: { mode: "v2" } });
  expect(c.value.sources).toEqual([{ key: "genes", label: "L" }]);
  expect(c.value.release).toEqual(REL);
  const refused = (over: Record<string, unknown>) => { const r = cleanItem({ ...item(), ...over }, NOW); return r.ok ? null : r.reason; };
  expect(refused({ href: "javascript:alert(1)" })).toContain("in-app link");
  expect(refused({ entities: ["MONDO:1", "not a curie"] })).toContain("CURIE");
  expect(refused({ kind: "exploit" })).toContain("kind");
  expect(refused({ title: "\u0000" })).toContain("title");
  expect(refused({ state: { ...item().state, weights: { genes: 99 } } })).toContain("weights");
  expect(refused({ state: { ...item().state, weights: { genes: "2" } } })).toContain("weights");
  expect(refused({ state: { ...item().state, method: "<script>" } })).toContain("method");
  expect(refused({ state: { ...item().state, layersOff: ["a b"] } })).toContain("switched-off");
  expect(cleanItem({ ...item(), saved: "yesterday", note: "x".repeat(9000) }, NOW)).toMatchObject({ ok: true, value: { saved: NOW, note: "x".repeat(LIMITS.note) } });
});

test("export: notes are left out by default and present on request; only saved references are written", () => {
  const w = ws([item(), item({ id: "other", projectId: "p2" })]);
  w.projects.push({ id: "p2", name: "Second", created: NOW, updated: NOW, description: "" });
  const e = buildExport(w, { now: NOW, release: REL });
  expect(e).toMatchObject({ schema: EXPORT_SCHEMA, version: 1, workspace_schema: SCHEMA, exported: NOW, notes_redacted: true, app: { release: REL } });
  expect(e.items).toHaveLength(2);
  for (const x of e.items) { expect(x).not.toHaveProperty("note"); expect(x).not.toHaveProperty("version_drift"); }
  expect(JSON.stringify(e)).not.toContain("my private thought");
  expect(e.items[0]).toMatchObject({ entities: ["MONDO:1", "MONDO:2"], state: { method: "dig-comparison/2", weights: { genes: 2, phenotypes: 1 }, layersOff: ["ontology"] },
    release: { ids_digest: "aaaa1111" }, sources: [{ key: "genes", schema: "dig-layer/2" }], limitations: [RESEARCH_ONLY] });
  expect(e.notes.join(" ")).toContain("redistribution restrictions");
  expect(e.notes.join(" ")).toContain("no rows of the site's data bundle");
  expect(e.notes).toContain(RESEARCH_ONLY);
  expect(e.notes.join(" ")).toContain("SYNTHETIC FIXTURE DATA");
  const withNotes = buildExport(w, { now: NOW, release: REL, includeNotes: true, projectId: "p2" });
  expect(withNotes.notes_redacted).toBe(false);
  expect(withNotes.projects.map((p) => p.id)).toEqual(["p2"]);
  expect(withNotes.items).toEqual([expect.objectContaining({ id: "other", note: "my private thought" })]);
});

test("import: a valid file is added as a new project and never replaces anything", () => {
  const mine = ws([item({ id: "mine", note: "keep me" })]);
  const { report, next } = planImport(file(), mine, opts);
  expect(report).toMatchObject({ ok: true, reason: null, imported: { projects: 1, items: 1, names: [`${DEFAULT_PROJECT} (imported)`] }, skipped: [], drift: 0, notes_included: true });
  expect(next!.projects).toHaveLength(2);
  expect(next!.projects[0]).toEqual(mine.projects[0]);
  expect(next!.items[0]).toEqual(mine.items[0]);
  expect(next!.projects[1].id).not.toBe("default");
  expect(next!.items[1]).toMatchObject({ id: "pair:x", projectId: next!.projects[1].id, note: "my private thought" });
  expect(next!.current).toBe(next!.projects[1].id);
  expect(mine.projects).toHaveLength(1);                                          // the input is not changed
  // importing the same file again gives another project with another name
  const again = planImport(file(), next!, opts);
  expect(again.report.imported.names).toEqual([`${DEFAULT_PROJECT} (imported 2)`]);
  // the first export format ({ v: 1, exported, items }, no schema) is an older version and is converted
  const old = planImport(JSON.stringify({ ...V1, exported: NOW }), mine, opts);
  expect(old.report).toMatchObject({ ok: true, imported: { projects: 1, items: 2 } });
  expect(old.next!.items[1].state).toMatchObject({ method: "dig-fusion/1", layersOff: ["ontology"] });
});

test("import: version drift is marked when the file's release digest is not this build's, and only then", () => {
  const drifted = planImport(file(), ws([]), { ...opts, currentDigest: "bbbb2222" });
  expect(drifted.report.drift).toBe(1);
  expect(drifted.next!.items[0].version_drift).toBe(true);
  expect(planImport(file(), ws([]), opts).next!.items[0]).not.toHaveProperty("version_drift");
  // a digest that is not known on either side is not called drift, and a flag carried by the file is not trusted
  expect(planImport(file(), ws([]), { ...opts, currentDigest: null }).report.drift).toBe(0);
  const flagged = JSON.parse(file());
  flagged.items[0].version_drift = true;
  expect(planImport(JSON.stringify(flagged), ws([]), opts).next!.items[0]).not.toHaveProperty("version_drift");
});

test("import: a refused file changes nothing and says why", () => {
  const mine = ws([item({ id: "mine" })]);
  const refused = (text: unknown) => { const r = planImport(text, mine, opts); expect(r.next).toBeNull(); expect(r.report.ok).toBe(false); return r.report.reason!; };
  expect(refused("x".repeat(LIMITS.importBytes + 1))).toContain("larger than 2 MB");
  expect(refused("{oops")).toContain("not valid JSON");
  expect(refused(42)).toContain("could not be read");
  expect(refused("[]")).toContain("not a workspace export");
  expect(refused(JSON.stringify({ schema: "dig-comparison-export/1", items: [] }))).toContain("not a workspace export");
  expect(refused(JSON.stringify(ws()))).toContain("not a workspace export");                       // the stored blob is not an export
  expect(refused(file({ schema: "dig-workspace-export/2", version: 2 }))).toContain("newer version");
  expect(refused(file({ version: 7 }))).toContain("disagree");
  expect(refused(file().replace('"schema"', '"__proto__":{"polluted":1},"schema"'))).toContain("__proto__");
  expect(({} as Record<string, unknown>).polluted).toBeUndefined();
  expect(refused(file({ items: [{ ...item(), href: "javascript:alert(1)" }] }))).toContain("No item in the file passed");
  expect(refused(file({ items: Array.from({ length: LIMITS.fileItems + 1 }, (_, i) => item({ id: `i${i}` })) }))).toContain("more than 2,000 items");
  expect(refused(file({ projects: Array.from({ length: LIMITS.fileProjects + 1 }, (_, i) => ({ id: `p${i}`, name: `P${i}` })) }))).toContain("more than 100 projects");
  expect(refused(file({ projects: [], items: [] }))).toContain("no project and no item");
  expect(refused(file({ projects: "x" }))).toContain("must be lists");
  const full = ws(Array.from({ length: LIMITS.items }, (_, i) => item({ id: `i${i}` })));
  expect(planImport(file(), full, opts)).toMatchObject({ next: null, report: { ok: false } });
  expect(mine).toEqual(ws([item({ id: "mine" })]));
});

test("import: bad items are skipped with a reason, the rest is imported, and text stays text", () => {
  const items = [item({ id: "good", title: "<img src=x onerror=alert(1)>" }), { ...item({ id: "js" }), href: "javascript:alert(1)" }, { ...item({ id: "ent" }), entities: ["x y"] },
    item({ id: "good" }), item({ id: "orphan", projectId: "nowhere" }), "not an object"];
  const { report, next } = planImport(file({ items }), ws([]), opts);
  expect(report.ok).toBe(true);
  expect(report.imported).toMatchObject({ projects: 2, items: 2 });
  expect(report.skipped_total).toBe(4);
  expect(report.skipped.map((s) => s.reason).join(" | ")).toMatch(/in-app link.*CURIE.*twice.*not an object/);
  const added = next!.items;
  expect(added[0].title).toBe("<img src=x onerror=alert(1)>");
  expect(next!.projects.find((p) => p.id === added[1].projectId)!.name).toBe("Imported items");
  // unknown fields of the file do not survive
  expect(Object.keys(planImport(file({ evil: { nested: true } }), ws([]), opts).next!)).toEqual(["schema", "v", "current", "projects", "items"]);
});

test("summary: plain markdown with the settings, the release, the limitations and the research-only sentence", () => {
  const w = ws([item({ title: "A <script> and *B*", version_drift: true }), item({ id: "search:alpha", kind: "search", title: "Search: alpha", href: "#/intelligence/search?q=alpha", state: null, entities: [], sources: [] })]);
  const md = buildSummary(w, "default", { now: NOW, release: REL, base: "https://example.org/app/" });
  expect(md).toContain(`# Research summary: ${DEFAULT_PROJECT}`);
  expect(md).toContain(RESEARCH_ONLY);
  expect(md).toContain("## Comparisons (1)");
  expect(md).toContain("A &lt;script&gt; and \\*B\\*");
  expect(md).not.toContain("<script>");
  expect(md).toContain("- Entities: `MONDO:1`, `MONDO:2`");
  expect(md).toContain("- Scoring method: `dig-comparison/2`");
  expect(md).toContain("- Weights: genes 2, phenotypes 1 (chosen by hand: exploratory, not validated)");
  expect(md).toContain("- Layers switched off: ontology");
  expect(md).toContain("disease-list digest `aaaa1111`");
  expect(md).toContain(DRIFT_TEXT);
  expect(md).toContain("- Link in the app: `#/intelligence/similarity?a=MONDO:1&b=MONDO:2` (https://example.org/app/#/intelligence/similarity?a=MONDO:1&b=MONDO:2)");
  expect(md).toContain("## Searches (1)");
  expect(md).toContain("Private notes are not included.");
  expect(md).not.toContain("my private thought");
  expect(buildSummary(w, "default", { now: NOW, release: REL, includeNotes: true })).toContain("- Private note: my private thought");
  expect(mdText("a|b [c](d) `e`")).toBe("a\\|b \\[c\\](d) \\`e\\`");
  expect(buildSummary(w, "missing", { now: NOW, release: REL })).toBe("");
});
