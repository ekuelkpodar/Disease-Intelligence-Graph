// The research workspace: named projects of saved diseases, comparisons, searches and views, kept in this browser only
// (local storage), with schema migrations and a versioned JSON import/export. Nothing here is sent anywhere.
//
//   stored blob     dig-workspace/2        { schema, v: 2, current, projects, items }      key "dig-workspace"
//   export file     dig-workspace-export/1 { schema, version: 1, ..., projects, items }    private notes left out by default
//
// What is saved is a reference, never a result: entity identifiers, the in-app link, the comparison settings, the layer
// and release references and the limitations. No score and no row of the data bundle is stored or exported, which is how
// redistribution restrictions on the underlying sources are respected. An imported file is untrusted: see planImport.
//
// This module has no React and touches no browser object when it is imported (the unit tests import it in Node); the
// hooks are in lib/v4.ts. `localStorage` is only reached inside functions.
import { LEGACY_METHOD, METHOD, RESEARCH_ONLY } from "./comparison";

export const SCHEMA = "dig-workspace/2";
export const VERSION = 2;
export const EXPORT_SCHEMA = "dig-workspace-export/1";
export const EXPORT_VERSION = 1;
export const KEY = "dig-workspace";
export const CORRUPT_PREFIX = "dig-workspace-corrupt-";
export const DEFAULT_PROJECT = "My workspace";
export const DRIFT_TEXT = "saved on another release: results may differ";

/** Bounds on what is stored and on what an import may hold. Lengths are in UTF-16 code units. */
export const LIMITS = {
  importBytes: 2 * 1024 * 1024,      // an import file larger than this is refused before it is parsed
  depth: 12, nodes: 200_000,          // nesting and number of values in an import file
  fileProjects: 100, fileItems: 2000, // per import file
  projects: 200, items: 5000,         // in the workspace after a merge
  title: 200, note: 5000, projectName: 80, description: 500, id: 400, href: 2000,
  entities: 50, layers: 64, filters: 20, filterValue: 300, sourceField: 200, limitations: 20, limitation: 1000,
  maxWeight: 3, skippedListed: 50,
} as const;

export type Kind = "disease" | "pair" | "search" | "view";
export const KINDS: Kind[] = ["pair", "disease", "search", "view"];
export interface Project { id: string; name: string; created: string; updated: string; description: string }
/** How a saved view was configured. For a comparison every field is filled; for other kinds `method` is null. */
export interface ItemState {
  method: string | null; weights: Record<string, number>; layersOff: string[]; textLayer: string | null; filters: Record<string, string>;
}
/** A machine-readable evidence reference: one similarity layer and the version fields of the file it was read from. */
export interface SourceRef {
  key: string; label?: string; evidence?: string; class?: string; source?: string; model?: string; revision?: string;
  template?: string; measure?: string; schema?: string; ids_digest?: string;
}
export interface Release { generated: string | null; source: string | null; ids_digest: string | null; synthetic: boolean }
export interface WorkItem {
  id: string; kind: Kind; title: string; href: string; saved: string; projectId: string;
  /** private free text typed by the user; left out of an export unless they ask for it */
  note: string;
  entities: string[]; state: ItemState | null; sources: SourceRef[]; release: Release | null; limitations: string[];
  /** set on import when the file's release digest is not this build's */
  version_drift?: boolean;
}
export interface WorkspaceV2 { schema: typeof SCHEMA; v: 2; current: string; projects: Project[]; items: WorkItem[] }
export type NewItem = Pick<WorkItem, "id" | "kind" | "title" | "href"> & Partial<Pick<WorkItem, "entities" | "state" | "sources" | "release" | "limitations">>;
export type Result = { ok: true } | { ok: false; reason: string };

// ------------------------------------------------------------------ sanitising (pure)
const FORBIDDEN = new Set(["__proto__", "constructor", "prototype"]);
// C0 and C1 controls except tab and newline, the bidirectional overrides and isolates, and the byte-order mark
const CONTROL = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u202A-\u202E\u2066-\u2069\uFEFF]/g;
const LAYER_KEY = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
const METHOD_ID = /^[A-Za-z0-9][A-Za-z0-9_.\/-]{0,63}$/;
const FILTER_KEY = /^[A-Za-z][A-Za-z0-9_]{0,31}$/;
const CURIE = /^(?:[A-Za-z][A-Za-z0-9_.]{0,30}:[A-Za-z0-9_.-]{1,60}|ENSG\d{6,15}|CHEMBL\d{1,10})$/;
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$/;
const ENTITY_PARAMS = ["a", "b", "sel"];

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => v !== null && typeof v === "object" && !Array.isArray(v);

/** Plain text from an untrusted value: control characters removed, length capped. Never HTML: the app renders it as text. */
export function cleanText(v: unknown, max: number, multiline = false): string {
  if (typeof v !== "string") return "";
  let s = (v.length > max * 4 + 64 ? v.slice(0, max * 4 + 64) : v).replace(CONTROL, "");
  s = (multiline ? s.replace(/\r\n?/g, "\n").replace(/[\u2028\u2029]/g, "\n") : s.replace(/[\t\n\r\u2028\u2029]+/g, " ")).trim();
  if (s.length > max) {
    s = s.slice(0, max);
    const last = s.charCodeAt(s.length - 1);
    if (last >= 0xd800 && last <= 0xdbff) s = s.slice(0, -1);      // do not leave half a character
  }
  return s;
}
export const isCurie = (v: unknown): v is string => typeof v === "string" && CURIE.test(v);
/** An in-app hash link, or null. Anything that is not `#/...`, or that carries a scheme, a script, markup or white space, is refused. */
export function safeHref(v: unknown): string | null {
  if (typeof v !== "string" || v.length > LIMITS.href || !v.startsWith("#/")) return null;
  if (/[\u0000-\u0020\u007F-\u009F\\<>"'`]/.test(v)) return null;
  let decoded = v;
  try { decoded = decodeURIComponent(v); } catch { return null; }
  for (const s of [v, decoded]) if (/(?:^|[^a-z])(?:javascript|vbscript|data)\s*:/i.test(s) || s.includes("://")) return null;
  return v;
}
const isoDate = (v: unknown, fallback: string) => (typeof v === "string" && ISO.test(v) && !Number.isNaN(Date.parse(v)) ? v : fallback);

/** The settings a link carries (every query parameter that is not an entity) and the entities it names. */
export function fromHref(href: string): { entities: string[]; filters: Record<string, string>; layersOff: string[]; textLayer: string | null } {
  const q = href.includes("?") ? href.slice(href.indexOf("?") + 1).split("#")[0] : "";
  const p = new URLSearchParams(q);
  const entities = ENTITY_PARAMS.map((k) => p.get(k)).filter(isCurie);
  const filters: [string, string][] = [];
  for (const [k, v] of p) if (!ENTITY_PARAMS.includes(k) && FILTER_KEY.test(k) && !FORBIDDEN.has(k) && filters.length < LIMITS.filters) filters.push([k, cleanText(v, LIMITS.filterValue)]);
  const sem = p.get("sem");
  return { entities: [...new Set(entities)], filters: Object.fromEntries(filters),
    layersOff: (p.get("off") ?? "").split(",").filter((k) => LAYER_KEY.test(k)).slice(0, LIMITS.layers),
    textLayer: sem && sem !== "none" && LAYER_KEY.test(sem) ? sem : null };
}

type Cleaned<T> = { ok: true; value: T } | { ok: false; reason: string };
const bad = (reason: string): { ok: false; reason: string } => ({ ok: false, reason });

function cleanState(v: unknown): Cleaned<ItemState | null> {
  if (v === null || v === undefined) return { ok: true, value: null };
  if (!isObj(v)) return bad("its settings are not an object");
  const method = v.method === null || v.method === undefined ? null : v.method;
  if (method !== null && !(typeof method === "string" && METHOD_ID.test(method))) return bad("its scoring method is not a valid identifier");
  const weights: [string, number][] = [];
  if (v.weights !== undefined && v.weights !== null) {
    if (!isObj(v.weights) || Object.keys(v.weights).length > LIMITS.layers) return bad("its weights are not valid");
    for (const [k, x] of Object.entries(v.weights)) {
      if (FORBIDDEN.has(k) || !LAYER_KEY.test(k) || typeof x !== "number" || !Number.isFinite(x) || x < 0 || x > LIMITS.maxWeight) return bad(`its weights are not valid (each must be a number from 0 to ${LIMITS.maxWeight})`);
      weights.push([k, x]);
    }
  }
  const off = v.layersOff ?? [];
  if (!Array.isArray(off) || off.length > LIMITS.layers || !off.every((k) => typeof k === "string" && LAYER_KEY.test(k))) return bad("its list of switched-off layers is not valid");
  const text = v.textLayer ?? null;
  if (text !== null && !(typeof text === "string" && LAYER_KEY.test(text))) return bad("its text layer is not a valid layer key");
  const filters: [string, string][] = [];
  if (isObj(v.filters)) for (const [k, x] of Object.entries(v.filters)) {
    if (filters.length >= LIMITS.filters) break;
    if (!FORBIDDEN.has(k) && FILTER_KEY.test(k) && typeof x === "string") filters.push([k, cleanText(x, LIMITS.filterValue)]);
  }
  return { ok: true, value: { method: method as string | null, weights: Object.fromEntries(weights), layersOff: [...new Set(off as string[])], textLayer: text as string | null, filters: Object.fromEntries(filters) } };
}
const SOURCE_FIELDS = ["label", "evidence", "class", "source", "model", "revision", "template", "measure", "schema", "ids_digest"] as const;
function cleanSources(v: unknown): SourceRef[] {
  if (!Array.isArray(v)) return [];
  const out: SourceRef[] = [];
  for (const s of v.slice(0, LIMITS.layers)) {
    if (!isObj(s) || typeof s.key !== "string" || !LAYER_KEY.test(s.key)) continue;
    const ref: SourceRef = { key: s.key };
    for (const f of SOURCE_FIELDS) { const t = cleanText(s[f], LIMITS.sourceField); if (t) ref[f] = t; }
    out.push(ref);
  }
  return out;
}
function cleanRelease(v: unknown): Release | null {
  if (!isObj(v)) return null;
  const s = (x: unknown) => cleanText(x, LIMITS.sourceField) || null;
  return { generated: s(v.generated), source: s(v.source), ids_digest: s(v.ids_digest), synthetic: v.synthetic === true };
}
/** One item from an untrusted record. Text is cleaned and capped; a link, an entity or a setting that is not valid refuses the item. */
export function cleanItem(v: unknown, now: string): Cleaned<WorkItem> {
  if (!isObj(v)) return bad("it is not an object");
  const id = cleanText(v.id, LIMITS.id), title = cleanText(v.title, LIMITS.title);
  if (!id) return bad("it has no identifier");
  if (!title) return bad("it has no title");
  if (!(KINDS as unknown[]).includes(v.kind)) return bad("its kind is not one of disease, pair, search, view");
  const href = safeHref(v.href);
  if (href === null) return bad("its link is not an in-app link (it must start with #/ and carry no scheme or script)");
  const ents = v.entities ?? [];
  if (!Array.isArray(ents) || ents.length > LIMITS.entities || !ents.every(isCurie)) return bad("an entity identifier is not a valid CURIE");
  const state = cleanState(v.state);
  if (!state.ok) return state;
  const lim = Array.isArray(v.limitations) ? v.limitations.slice(0, LIMITS.limitations).map((x) => cleanText(x, LIMITS.limitation)).filter(Boolean) : [];
  const item: WorkItem = { id, kind: v.kind as Kind, title, href, saved: isoDate(v.saved, now), projectId: cleanText(v.projectId, LIMITS.projectName),
    note: cleanText(v.note, LIMITS.note, true), entities: [...new Set(ents as string[])], state: state.value, sources: cleanSources(v.sources),
    release: cleanRelease(v.release), limitations: lim };
  if (v.version_drift === true) item.version_drift = true;
  return { ok: true, value: item };
}
export function cleanProject(v: unknown, now: string): Cleaned<Project> {
  if (!isObj(v)) return bad("it is not an object");
  const id = cleanText(v.id, LIMITS.projectName), name = cleanText(v.name, LIMITS.projectName);
  if (!id) return bad("it has no identifier");
  if (!name) return bad("it has no name");
  const created = isoDate(v.created, now);
  return { ok: true, value: { id, name, created, updated: isoDate(v.updated, created), description: cleanText(v.description, LIMITS.description) } };
}
/** Null, or why an untrusted parsed value is refused whole: a prototype-pollution key, too deep, or too many values. */
export function scan(root: unknown): string | null {
  let nodes = 0;
  const walk = (v: unknown, depth: number): string | null => {
    if (++nodes > LIMITS.nodes) return `it holds more than ${LIMITS.nodes.toLocaleString("en-US")} values`;
    if (v === null || typeof v !== "object") return null;
    if (depth > LIMITS.depth) return `it is nested more than ${LIMITS.depth} levels deep`;
    if (Array.isArray(v)) { for (const x of v) { const r = walk(x, depth + 1); if (r) return r; } return null; }
    for (const k of Object.keys(v)) {
      if (FORBIDDEN.has(k)) return `it contains the reserved key “${k}”`;
      const r = walk((v as Obj)[k], depth + 1);
      if (r) return r;
    }
    return null;
  };
  return walk(root, 0);
}

// ------------------------------------------------------------------ migrations (pure)
/** MIGRATIONS[n] turns a stored blob of version n into version n + 1. Applied in order on read; each is a pure function. */
export const MIGRATIONS: Record<number, (old: unknown) => unknown> = {
  // v1 { v: 1, items: [{ id, kind, title, href, saved, data? }] }: one flat list, no projects. Every item moves to the
  // default project. Entities and settings are read back from the item's link; a pair's `data` held its weights and method.
  1: (old) => {
    if (!isObj(old) || !Array.isArray(old.items)) throw new Error("a version 1 workspace must hold a list of items");
    const items = old.items.filter(isObj).map((x) => {
      const h = fromHref(typeof x.href === "string" ? x.href : ""), data = isObj(x.data) ? x.data : {};
      const weights = isObj(data.weights) ? Object.fromEntries(Object.entries(data.weights).filter(([k, w]) => !FORBIDDEN.has(k) && typeof w === "number")) : {};
      return { id: x.id, kind: x.kind, title: x.title, href: x.href, saved: x.saved, projectId: "default", note: "", entities: h.entities,
        state: { method: typeof data.method === "string" ? data.method : null, weights, layersOff: h.layersOff, textLayer: h.textLayer, filters: h.filters },
        sources: [], release: null, limitations: [] };
    });
    const first = items.map((x) => x.saved).filter((s): s is string => typeof s === "string" && ISO.test(s)).sort()[0];
    return { schema: SCHEMA, v: 2, current: "default", projects: [{ id: "default", name: DEFAULT_PROJECT, created: first, updated: first, description: "" }], items };
  },
};
export type Migrated = { ok: true; data: unknown; from: number } | { ok: false; reason: "newer" | "invalid"; version: number | null };
export function migrate(raw: unknown): Migrated {
  if (!isObj(raw) || typeof raw.v !== "number" || !Number.isInteger(raw.v) || raw.v < 1) return { ok: false, reason: "invalid", version: null };
  const from = raw.v;
  if (from > VERSION) return { ok: false, reason: "newer", version: from };
  let data: unknown = raw;
  try { for (let v = from; v < VERSION; v++) data = MIGRATIONS[v](data); } catch { return { ok: false, reason: "invalid", version: from }; }
  return { ok: true, data, from };
}
const newProject = (id: string, name: string, now: string): Project => ({ id, name, created: now, updated: now, description: "" });
export const emptyWorkspace = (now: string): WorkspaceV2 => ({ schema: SCHEMA, v: 2, current: "default", projects: [newProject("default", DEFAULT_PROJECT, now)], items: [] });

/** A version 2 blob made well-formed: every record cleaned, every item in an existing project. `dropped` counts records that could not be kept. */
export function normalise(raw: unknown, now: string): { data: WorkspaceV2; dropped: number } {
  const o = isObj(raw) ? raw : {};
  let dropped = 0;
  const projects: Project[] = [];
  for (const p of Array.isArray(o.projects) ? o.projects : []) {
    const c = cleanProject(p, now);
    if (c.ok && !projects.some((x) => x.id === c.value.id)) projects.push(c.value); else dropped++;
  }
  if (!projects.length) projects.push(newProject("default", DEFAULT_PROJECT, now));
  const items = new Map<string, WorkItem>();
  for (const x of Array.isArray(o.items) ? o.items : []) {
    const c = cleanItem(x, now);
    if (!c.ok) { dropped++; continue; }
    if (!projects.some((p) => p.id === c.value.projectId)) c.value.projectId = projects[0].id;     // an orphan is kept, in the first project
    items.set(`${c.value.projectId}\u0000${c.value.id}`, c.value);
  }
  const current = typeof o.current === "string" && projects.some((p) => p.id === o.current) ? o.current : projects[0].id;
  return { data: { schema: SCHEMA, v: 2, current, projects, items: [...items.values()] }, dropped };
}
export interface Loaded {
  data: WorkspaceV2;
  /** "newer": written by a later version of the app, must not be overwritten. "corrupt": could not be read at all. */
  problem: null | "newer" | "corrupt";
  /** the stored text to keep under a backup key before anything is written (corrupt, or records had to be dropped) */
  backup: string | null;
  /** the stored blob should be replaced by `data` (it was migrated or repaired) */
  rewrite: boolean;
  from: number | null; dropped: number;
}
/** What a stored blob means. Pure: the caller does the writing. */
export function loadFrom(text: string | null, now: string): Loaded {
  const empty = emptyWorkspace(now);
  if (text === null) return { data: empty, problem: null, backup: null, rewrite: false, from: null, dropped: 0 };
  let raw: unknown;
  try { raw = JSON.parse(text); } catch { return { data: empty, problem: "corrupt", backup: text, rewrite: false, from: null, dropped: 0 }; }
  const m = migrate(raw);
  if (!m.ok) return m.reason === "newer" ? { data: empty, problem: "newer", backup: null, rewrite: false, from: m.version, dropped: 0 }
    : { data: empty, problem: "corrupt", backup: text, rewrite: false, from: m.version, dropped: 0 };
  const n = normalise(m.data, now);
  return { data: n.data, problem: null, backup: n.dropped > 0 ? text : null, rewrite: m.from < VERSION || n.dropped > 0, from: m.from, dropped: n.dropped };
}

// ------------------------------------------------------------------ export (pure)
export type ExportItem = Omit<WorkItem, "note" | "version_drift"> & { note?: string };
export interface WorkspaceExport {
  schema: typeof EXPORT_SCHEMA; version: 1; workspace_schema: typeof SCHEMA; exported: string;
  app: { name: string; release: Release | null; comparison_methods: string[] };
  /** true: the private notes were left out of this file */
  notes_redacted: boolean;
  projects: Project[]; items: ExportItem[];
  /** remarks about the file itself (not the user's private notes) */
  notes: string[];
}
export const EXPORT_CONTENT_NOTE = "This file holds only what its author saved in the research workspace: in-app links, entity identifiers, comparison " +
  "settings, and references to the layers and the release used. It holds no scores and no rows of the site's data bundle, which is how " +
  "redistribution restrictions on the underlying sources are respected. Open a link in the app to recompute a result.";
export interface ExportOptions { projectId?: string; includeNotes?: boolean }
export function buildExport(data: WorkspaceV2, opts: ExportOptions & { now: string; release: Release | null }): WorkspaceExport {
  const include = opts.includeNotes === true;
  const projects = data.projects.filter((p) => opts.projectId === undefined || p.id === opts.projectId);
  const ids = new Set(projects.map((p) => p.id));
  const items = data.items.filter((x) => ids.has(x.projectId)).map((x): ExportItem => {
    const { note, version_drift: _drift, ...rest } = x;
    return include ? { ...rest, note } : rest;
  });
  return { schema: EXPORT_SCHEMA, version: 1, workspace_schema: SCHEMA, exported: opts.now,
    app: { name: "Disease Intelligence Graph", release: opts.release, comparison_methods: [METHOD, LEGACY_METHOD] },
    notes_redacted: !include, projects: projects.map((p) => ({ ...p })), items,
    notes: [EXPORT_CONTENT_NOTE,
      include ? "Private notes are included because the person who exported this file chose to include them."
        : "Private notes were left out of this file (notes_redacted: true). They stay in the browser they were written in.",
      RESEARCH_ONLY,
      "An item saved on another release of the data may give different results on this one; compare release.ids_digest.",
      ...(opts.release?.synthetic || items.some((x) => x.release?.synthetic) ? ["SYNTHETIC FIXTURE DATA: at least one item was saved on synthetic demonstration data. It is not a result."] : [])] };
}

// ------------------------------------------------------------------ import (pure)
export interface ImportReport {
  ok: boolean;
  /** why the whole file was refused (nothing was changed), or null */
  reason: string | null;
  imported: { projects: number; items: number; names: string[] };
  skipped: { what: string; reason: string }[];
  skipped_total: number;
  /** items saved on another release than this build's */
  drift: number;
  notes_included: boolean;
}
/** Older export files, by version. Version 0 is the file the first workspace wrote: { v: 1, exported, items }, no schema field. */
export const EXPORT_MIGRATIONS: Record<number, (old: unknown) => unknown> = {
  0: (old) => { const m = MIGRATIONS[1](old) as Obj; return { schema: EXPORT_SCHEMA, version: 1, notes_redacted: true, projects: m.projects, items: m.items }; },
};
function uniqueName(name: string, taken: Set<string>): string {
  if (!taken.has(name)) return name;
  for (let n = 1; ; n++) {
    const suffix = n === 1 ? " (imported)" : ` (imported ${n})`;
    const next = name.slice(0, LIMITS.projectName - suffix.length) + suffix;
    if (!taken.has(next)) return next;
  }
}
export interface ImportOptions { mode?: "merge"; currentDigest?: string | null; now?: string; newId?: () => string }
/** Reads an untrusted export file against the workspace `data` and returns the report with the workspace it would give
 *  (`next`, null when the file is refused). It only ever adds: imported projects get new identifiers and, where a name
 *  is taken, a suffix; nothing that exists is changed or replaced. */
export function planImport(text: unknown, data: WorkspaceV2, opts: ImportOptions = {}): { report: ImportReport; next: WorkspaceV2 | null } {
  const now = opts.now ?? new Date().toISOString(), newId = opts.newId ?? (() => randomId("p"));
  const report: ImportReport = { ok: false, reason: null, imported: { projects: 0, items: 0, names: [] }, skipped: [], skipped_total: 0, drift: 0, notes_included: false };
  const refuse = (reason: string) => ({ report: { ...report, reason }, next: null });
  const skip = (what: string, reason: string) => { report.skipped_total++; if (report.skipped.length < LIMITS.skippedListed) report.skipped.push({ what, reason }); };
  const mb = (LIMITS.importBytes / 1024 / 1024).toFixed(0);
  if (typeof text !== "string") return refuse("The file could not be read as text.");
  if (text.length > LIMITS.importBytes) return refuse(`The file is larger than ${mb} MB, which is more than a workspace export can be.`);
  let raw: unknown;
  try { raw = JSON.parse(text); } catch { return refuse("The file is not valid JSON."); }
  const problem = scan(raw);
  if (problem) return refuse(`The file was refused because ${problem}.`);
  if (!isObj(raw)) return refuse("The file is not a workspace export.");

  let version: number;
  if (typeof raw.schema === "string") {
    const m = /^dig-workspace-export\/(\d{1,4})$/.exec(raw.schema);
    if (!m) return refuse(`The file is not a workspace export (its schema is “${cleanText(raw.schema, 60)}”, not ${EXPORT_SCHEMA}).`);
    version = Number(m[1]);
    if (raw.version !== undefined && raw.version !== version) return refuse("The file's schema and version fields disagree.");
  } else if (raw.schema === undefined && raw.v === 1 && Array.isArray(raw.items) && raw.projects === undefined) version = 0;
  else return refuse(`The file is not a workspace export (no ${EXPORT_SCHEMA} schema field).`);
  if (version > EXPORT_VERSION) return refuse(`The file was written by a newer version of the app (export version ${version}; this version reads up to ${EXPORT_VERSION}). Update the app, then import it again.`);
  try { for (let v = version; v < EXPORT_VERSION; v++) raw = EXPORT_MIGRATIONS[v](raw); } catch { return refuse("The file is an older workspace export that could not be converted."); }
  const file = raw as Obj;

  const fileProjects = file.projects ?? [], fileItems = file.items ?? [];
  if (!Array.isArray(fileProjects) || !Array.isArray(fileItems)) return refuse("The file is not a workspace export (projects and items must be lists).");
  if (fileProjects.length > LIMITS.fileProjects) return refuse(`The file holds more than ${LIMITS.fileProjects} projects.`);
  if (fileItems.length > LIMITS.fileItems) return refuse(`The file holds more than ${LIMITS.fileItems.toLocaleString("en-US")} items.`);
  if (!fileProjects.length && !fileItems.length) return refuse("The file holds no project and no item.");

  const taken = new Set(data.projects.map((p) => p.name));
  const added: Project[] = [], byOld = new Map<string, Project>();
  const add = (name: string, created: string, updated: string, description: string) => {
    const p: Project = { id: newId(), name: uniqueName(name, taken), created, updated, description };
    taken.add(p.name); added.push(p);
    return p;
  };
  fileProjects.forEach((v, i) => {
    const c = cleanProject(v, now);
    if (!c.ok) return skip(`project ${i + 1}`, c.reason);
    if (byOld.has(c.value.id)) return skip(`project “${c.value.name}”`, "another project in the file has the same identifier");
    byOld.set(c.value.id, add(c.value.name, c.value.created, c.value.updated, c.value.description));
  });
  let loose: Project | null = null;
  const items: WorkItem[] = [], seen = new Set<string>();
  fileItems.forEach((v, i) => {
    const c = cleanItem(v, now);
    if (!c.ok) return skip(isObj(v) && cleanText(v.title, 80) ? `“${cleanText(v.title, 80)}”` : `item ${i + 1}`, c.reason);
    const x = c.value;
    const project = byOld.get(x.projectId) ?? (loose ??= add("Imported items", now, now, ""));
    const k = `${project.id}\u0000${x.id}`;
    if (seen.has(k)) return skip(`“${x.title}”`, "the file holds this item twice");
    seen.add(k);
    delete x.version_drift;
    const theirs = x.release?.ids_digest ?? null, ours = opts.currentDigest ?? null;
    if (theirs !== null && ours !== null && theirs !== ours) { x.version_drift = true; report.drift++; }
    if (x.note) report.notes_included = true;
    items.push({ ...x, projectId: project.id });
  });
  if (fileItems.length && !items.length) return refuse("No item in the file passed the checks, so nothing was imported.");
  if (!added.length) return refuse("No project in the file passed the checks, so nothing was imported.");
  if (data.projects.length + added.length > LIMITS.projects) return refuse(`Importing this file would give more than ${LIMITS.projects} projects in the workspace.`);
  if (data.items.length + items.length > LIMITS.items) return refuse(`Importing this file would give more than ${LIMITS.items.toLocaleString("en-US")} items in the workspace.`);
  report.ok = true;
  report.imported = { projects: added.length, items: items.length, names: added.map((p) => p.name) };
  return { report, next: { ...data, current: added[0].id, projects: [...data.projects, ...added], items: [...data.items, ...items] } };
}

// ------------------------------------------------------------------ readable summary (pure)
const KIND_HEAD: Record<Kind, string> = { pair: "Comparisons", disease: "Diseases", search: "Searches", view: "Views" };
/** User text inside markdown: nothing in it may act as markup or HTML. */
export const mdText = (s: string) => s.replace(/[\\`*_[\]#|~]/g, "\\$&").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const code = (s: string) => "`" + s.replace(/`/g, "%60") + "`";
const releaseText = (r: Release | null) => (r === null ? "not recorded"
  : `${r.source ?? "source not recorded"}, generated ${r.generated ?? "at an unrecorded time"}, disease-list digest ${r.ids_digest ? code(r.ids_digest.slice(0, 16)) : "not recorded"}${r.synthetic ? " (SYNTHETIC FIXTURE DATA: not a result)" : ""}`);
export const isDrift = (x: WorkItem, digest: string | null | undefined) =>
  x.version_drift === true || (!!digest && !!x.release?.ids_digest && x.release.ids_digest !== digest);

export interface SummaryOptions { includeNotes?: boolean; base?: string }
export function buildSummary(data: WorkspaceV2, projectId: string, opts: SummaryOptions & { now: string; release: Release | null }): string {
  const p = data.projects.find((x) => x.id === projectId);
  if (!p) return "";
  const items = data.items.filter((x) => x.projectId === p.id);
  const out: string[] = [`# Research summary: ${mdText(p.name)}`, ""];
  if (p.description) out.push(mdText(p.description), "");
  out.push(`Written ${opts.now.slice(0, 10)} from the Disease Intelligence Graph research workspace. ${items.length} saved item${items.length === 1 ? "" : "s"}.`, "",
    `> ${RESEARCH_ONLY}`, "", `Release of the app that wrote this summary: ${releaseText(opts.release)}.`, "");
  for (const kind of KINDS) {
    const group = items.filter((x) => x.kind === kind);
    if (!group.length) continue;
    out.push(`## ${KIND_HEAD[kind]} (${group.length})`, "");
    group.forEach((x, i) => {
      out.push(`### ${i + 1}. ${mdText(x.title)}`, "");
      if (x.entities.length) out.push(`- Entities: ${x.entities.map(code).join(", ")}`);
      const s = x.state;
      if (kind === "pair") {
        const w = Object.entries(s?.weights ?? {});
        out.push(`- Scoring method: ${s?.method ? code(s.method) : "not recorded"}`,
          `- Weights: ${!w.length ? "not recorded" : w.map(([k, v]) => `${mdText(k)} ${v}`).join(", ") + (w.some(([, v]) => v !== 1) ? " (chosen by hand: exploratory, not validated)" : " (equal)")}`,
          `- Layers switched off: ${s?.layersOff.length ? s.layersOff.map(mdText).join(", ") : "none"}`,
          `- Text-similarity layer: ${s?.textLayer ? mdText(s.textLayer) : "none or not recorded"}`);
      }
      const f = Object.entries(s?.filters ?? {});
      if (f.length) out.push(`- Filters: ${f.map(([k, v]) => code(`${k}=${v}`)).join(", ")}`);
      if (x.sources.length) out.push(`- Evidence references: ${x.sources.map((r) => `${mdText(r.label ?? r.key)} (${[`layer ${r.key}`, r.evidence, r.source && `source ${r.source}`,
        r.model && `model ${r.model}${r.revision ? "@" + r.revision : ""}`, r.schema].filter(Boolean).map((t) => mdText(String(t))).join("; ")})`).join(", ")}`);
      out.push(`- Release when saved: ${releaseText(x.release)}${isDrift(x, opts.release?.ids_digest) ? `. **${DRIFT_TEXT}**` : ""}`, `- Saved: ${x.saved.slice(0, 10)}`);
      if (x.limitations.length) out.push("- Limitations:", ...x.limitations.map((l) => `  - ${mdText(l)}`));
      out.push(`- Link in the app: ${code(x.href)}${opts.base ? ` (${opts.base}${x.href})` : ""}`);
      if (opts.includeNotes && x.note) out.push(`- Private note: ${mdText(x.note).replace(/\n+/g, " / ")}`);
      out.push("");
    });
  }
  if (!items.length) out.push("Nothing is saved in this project.", "");
  out.push("## About this file", "", EXPORT_CONTENT_NOTE, "",
    opts.includeNotes ? "Private notes are included because the person who wrote this file chose to include them." : "Private notes are not included.", "", RESEARCH_ONLY, "");
  return out.join("\n");
}

// ------------------------------------------------------------------ the store (this browser only)
export interface Store {
  data: WorkspaceV2;
  /** the stored blob was written by a newer version of the app: nothing can be changed here and nothing is written */
  readOnly: boolean;
  /** false: the last write did not reach browser storage, so changes live in this tab only */
  persistent: boolean;
  problem: null | "newer" | "storage";
  /** key under which an unreadable or repaired blob was kept, if that happened in this session */
  backupKey: string | null;
  migratedFrom: number | null;
  newerVersion: number | null;
}
let store: Store | null = null;
let locked = false;          // never write: a backup could not be made, or the blob is from a newer version
let release: Release | null = null;
const subs = new Set<() => void>();

export function randomId(prefix: string): string {
  const b = new Uint8Array(8);
  if (typeof crypto !== "undefined" && crypto.getRandomValues) crypto.getRandomValues(b); else for (let i = 0; i < b.length; i++) b[i] = Math.floor(Math.random() * 256);
  return `${prefix}-${[...b].map((x) => x.toString(16).padStart(2, "0")).join("")}`;
}
function storage(): Storage | null {
  try { return typeof localStorage === "undefined" ? null : localStorage; } catch { return null; }
}
function init(): Store {
  const now = new Date().toISOString(), ls = storage();
  let text: string | null = null, reachable = ls !== null;
  if (ls) try { text = ls.getItem(KEY); } catch { reachable = false; }
  const l = loadFrom(text, now);
  const s: Store = { data: l.data, readOnly: l.problem === "newer", persistent: reachable, problem: l.problem === "newer" ? "newer" : reachable ? null : "storage",
    backupKey: null, migratedFrom: l.from !== null && l.from < VERSION ? l.from : null, newerVersion: l.problem === "newer" ? l.from : null };
  locked = s.readOnly;
  if (!ls || !reachable || s.readOnly) return s;
  if (l.backup !== null) {
    const key = `${CORRUPT_PREFIX}${Date.now()}`;
    try {
      ls.setItem(key, l.backup);
      s.backupKey = key;
      if (l.problem === "corrupt") ls.removeItem(KEY);       // the copy is safe; do not back it up again on the next visit
    } catch { locked = true; s.persistent = false; s.problem = "storage"; return s; }   // no copy could be kept: leave the blob alone
  }
  if (l.rewrite) {
    if (l.from !== null && l.from < VERSION && text !== null) try { ls.setItem(`${KEY}-before-v${VERSION}`, text); } catch { /* the migration loses nothing; the copy is a courtesy */ }
    try { ls.setItem(KEY, JSON.stringify(l.data)); } catch { s.persistent = false; s.problem = "storage"; }
  }
  return s;
}
export function getStore(): Store {
  if (store === null) {
    store = init();
    if (typeof window !== "undefined") window.addEventListener("storage", (e) => {     // another tab changed the workspace
      if (e.key !== null && e.key !== KEY) return;
      store = init();
      subs.forEach((f) => f());
    });
  }
  return store;
}
export function subscribe(f: () => void): () => void { subs.add(f); return () => { subs.delete(f); }; }
/** For tests: forget the in-memory state and read storage again. */
export function resetStore(): void { store = null; locked = false; }

const READ_ONLY = "The workspace was written by a newer version of the app and is read-only here.";
function commit(data: WorkspaceV2): Result {
  const s = getStore();
  if (s.readOnly) return { ok: false, reason: READ_ONLY };
  let persistent = false;
  const ls = locked ? null : storage();
  if (ls) try { ls.setItem(KEY, JSON.stringify(data)); persistent = true; } catch { /* full or blocked: this tab only */ }
  store = { ...s, data, persistent, problem: persistent ? null : "storage" };
  subs.forEach((f) => f());
  return { ok: true };
}
const touch = (d: WorkspaceV2, projectId: string, now: string): Project[] => d.projects.map((p) => (p.id === projectId ? { ...p, updated: now } : p));

/** The release of the data this page runs on, recorded with each save and used to mark version drift. */
export function setRelease(r: Release | null): void { release = r; }
export const currentRelease = () => release;
export const currentProject = (): Project => { const d = getStore().data; return d.projects.find((p) => p.id === d.current) ?? d.projects[0]; };
export const inWorkspace = (id: string) => { const d = getStore().data; return d.items.some((x) => x.id === id && x.projectId === d.current); };

/** Save into the current project. An item already there under the same id is replaced and keeps its private note. */
export function saveWork(item: NewItem): Result {
  const d = getStore().data, now = new Date().toISOString();
  const old = d.items.find((x) => x.id === item.id && x.projectId === d.current);
  const h = fromHref(typeof item.href === "string" ? item.href : "");
  const rel = item.release ?? release;
  const c = cleanItem({ ...item, saved: now, projectId: d.current, note: old?.note ?? "",
    entities: item.entities ?? h.entities,
    state: item.state ?? { method: null, weights: {}, layersOff: [], textLayer: null, filters: h.filters },
    release: rel, limitations: item.limitations ?? [RESEARCH_ONLY, ...(rel?.synthetic ? ["SYNTHETIC FIXTURE DATA: not a result."] : [])] }, now);
  if (!c.ok) return { ok: false, reason: `This cannot be saved: ${c.reason}.` };
  if (!old && d.items.length >= LIMITS.items) return { ok: false, reason: `The workspace is full (${LIMITS.items.toLocaleString("en-US")} items). Remove some first.` };
  return commit({ ...d, projects: touch(d, d.current, now), items: [...d.items.filter((x) => x !== old), c.value] });
}
export function removeWork(id: string, projectId?: string): Result {
  const d = getStore().data, pid = projectId ?? d.current;
  return commit({ ...d, projects: touch(d, pid, new Date().toISOString()), items: d.items.filter((x) => !(x.id === id && x.projectId === pid)) });
}
/** Remove every item of the current project (the project itself stays). */
export function clearWork(): Result {
  const d = getStore().data;
  return commit({ ...d, projects: touch(d, d.current, new Date().toISOString()), items: d.items.filter((x) => x.projectId !== d.current) });
}
export function setNote(id: string, note: string, projectId?: string): Result {
  const d = getStore().data, pid = projectId ?? d.current, text = cleanText(note, LIMITS.note, true);
  const x = d.items.find((y) => y.id === id && y.projectId === pid);
  if (!x) return { ok: false, reason: "That item is no longer in the workspace." };
  if (x.note === text) return { ok: true };
  return commit({ ...d, projects: touch(d, pid, new Date().toISOString()), items: d.items.map((y) => (y === x ? { ...y, note: text } : y)) });
}
function validName(d: WorkspaceV2, name: string, except?: string): Cleaned<string> {
  const n = cleanText(name, LIMITS.projectName);
  if (!n) return bad("Give the project a name.");
  if (d.projects.some((p) => p.name === n && p.id !== except)) return bad(`There is already a project called “${n}”.`);
  return { ok: true, value: n };
}
/** Create a project and switch to it. */
export function createProject(name: string): Result & { id?: string } {
  const d = getStore().data, n = validName(d, name);
  if (!n.ok) return n;
  if (d.projects.length >= LIMITS.projects) return { ok: false, reason: `A workspace holds at most ${LIMITS.projects} projects.` };
  const p = newProject(randomId("p"), n.value, new Date().toISOString());
  const r = commit({ ...d, current: p.id, projects: [...d.projects, p] });
  return r.ok ? { ok: true, id: p.id } : r;
}
export function renameProject(id: string, name: string): Result {
  const d = getStore().data, n = validName(d, name, id);
  if (!n.ok) return n;
  const now = new Date().toISOString();
  return commit({ ...d, projects: d.projects.map((p) => (p.id === id ? { ...p, name: n.value, updated: now } : p)) });
}
export function describeProject(id: string, description: string): Result {
  const d = getStore().data, text = cleanText(description, LIMITS.description), now = new Date().toISOString();
  if (d.projects.find((p) => p.id === id)?.description === text) return { ok: true };
  return commit({ ...d, projects: d.projects.map((p) => (p.id === id ? { ...p, description: text, updated: now } : p)) });
}
/** Delete a project and its items. The workspace always keeps one project: deleting the last one leaves an empty default. */
export function deleteProject(id: string): Result {
  const d = getStore().data;
  if (!d.projects.some((p) => p.id === id)) return { ok: false, reason: "That project no longer exists." };
  let projects = d.projects.filter((p) => p.id !== id);
  if (!projects.length) projects = [newProject(randomId("p"), DEFAULT_PROJECT, new Date().toISOString())];
  return commit({ ...d, current: d.current === id ? projects[0].id : d.current, projects, items: d.items.filter((x) => x.projectId !== id) });
}
export function switchProject(id: string): Result {
  const d = getStore().data;
  if (!d.projects.some((p) => p.id === id)) return { ok: false, reason: "That project no longer exists." };
  return d.current === id ? { ok: true } : commit({ ...d, current: id });
}

/** The export record (dig-workspace-export/1) of one project, or of every project. Private notes are left out unless asked for. */
export const exportWorkspace = (opts: ExportOptions = {}): WorkspaceExport =>
  buildExport(getStore().data, { ...opts, now: new Date().toISOString(), release });
export const workspaceJson = (opts: ExportOptions = {}) => JSON.stringify(exportWorkspace(opts), null, 1);
/** Plain-language markdown of one project (the current one when none is given). */
export function summaryMarkdown(project?: string | Project, opts: SummaryOptions = {}): string {
  const d = getStore().data;
  return buildSummary(d, typeof project === "string" ? project : project?.id ?? d.current, { ...opts, now: new Date().toISOString(), release });
}
/** Import an untrusted export file. It merges: nothing that exists is changed. A refused file changes nothing at all. */
export function importWorkspace(text: unknown, opts: ImportOptions = {}): ImportReport {
  const s = getStore();
  const { report, next } = planImport(text, s.data, { ...opts, currentDigest: opts.currentDigest !== undefined ? opts.currentDigest : release?.ids_digest ?? null });
  if (!next) return report;
  if (s.readOnly) return { ...report, ok: false, reason: READ_ONLY, imported: { projects: 0, items: 0, names: [] } };
  commit(next);
  return report;
}
