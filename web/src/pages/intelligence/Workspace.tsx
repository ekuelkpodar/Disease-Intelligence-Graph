// Research workspace: named projects of saved items with private notes, a versioned JSON export and import, and a readable
// summary. Everything stays in this browser (lib/workspace.ts); an export is a file the reader downloads, nothing is sent.
// Imported text is untrusted and is only ever rendered as React text.
import { useId, useRef, useState, type FormEvent } from "react";
import { Empty, Panel } from "../../components/ui";
import { downloadText } from "../../lib/csv";
import { useWorkspaceStore } from "../../lib/v4";
import { clearWork, createProject, deleteProject, describeProject, DRIFT_TEXT, importWorkspace, isDrift, KINDS, LIMITS, removeWork, renameProject,
  setNote, summaryMarkdown, switchProject, workspaceJson, type ImportReport, type Kind, type WorkItem } from "../../lib/workspace";
import { Note, type ViewProps } from "./common";

const KIND: Record<Kind, string> = { disease: "Disease", pair: "Comparison", search: "Search", view: "View" };
const GROUP: Record<Kind, string> = { pair: "Comparisons", disease: "Diseases", search: "Searches", view: "Views" };
const BTN = "tap rounded-md border border-line px-2.5 py-1 text-xs text-ink hover:border-accent hover:text-accent disabled:opacity-50";
const FIELD = "block w-full min-w-0 rounded-lg border border-ink2/40 bg-white px-3 py-2 text-sm text-ink outline-none focus:border-accent focus:ring-4 focus:ring-accent/15";
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40) || "project";

function Item({ x, digest, readOnly }: { x: WorkItem; digest: string | null; readOnly: boolean }) {
  const s = x.state;
  const weights = Object.entries(s?.weights ?? {});
  const facts = [
    x.entities.length ? x.entities.join(", ") : null,
    s?.method ? `method ${s.method}` : null,
    weights.length ? (weights.some(([, v]) => v !== 1) ? `weights ${weights.map(([k, v]) => `${k} ${v}`).join(", ")} (exploratory, not validated)` : "equal weights") : null,
    s?.layersOff.length ? `layers off: ${s.layersOff.join(", ")}` : null,
    x.release ? `release ${x.release.generated?.slice(0, 10) ?? "undated"}${x.release.synthetic ? " (synthetic fixture)" : ""}` : null,
  ].filter(Boolean);
  return (
    <li className="space-y-1.5 px-3 py-2.5" data-item={x.id} data-kind={x.kind}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="min-w-0 break-words"><span className="mr-2 text-[11px] uppercase tracking-wide text-ink2">{KIND[x.kind] ?? x.kind}</span>
          <a className="link font-medium" href={x.href}>{x.title}</a>
          <span className="ml-2 text-xs text-ink2">saved {x.saved.slice(0, 10)}</span>
          {isDrift(x, digest) && <span data-testid="version-drift" className="ml-2 rounded bg-amber-50 px-1.5 py-0.5 text-xs text-amber-950 ring-1 ring-amber-200">{DRIFT_TEXT}</span>}</span>
        <button type="button" className="tap link text-xs" disabled={readOnly} onClick={() => removeWork(x.id, x.projectId)} aria-label={`Remove ${x.title}`}>remove</button>
      </div>
      {facts.length > 0 && <p className="break-words text-xs text-ink2" data-testid="item-facts">{facts.join(" · ")}</p>}
      <label className="block text-xs text-ink2">Note <span className="sr-only">on {x.title} </span>(private: stays in this browser unless you choose to export it)
        <textarea key={x.note} defaultValue={x.note} rows={2} maxLength={LIMITS.note} disabled={readOnly}
          onBlur={(e) => { if (e.target.value !== x.note) setNote(x.id, e.target.value, x.projectId); }} className={`${FIELD} mt-1`} />
      </label>
    </li>
  );
}

function Report({ r }: { r: ImportReport }) {
  if (!r.ok) return (
    <div data-testid="import-rejected" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900">
      <p><span className="font-medium">Nothing was imported and nothing was changed.</span> {r.reason}</p>
      {r.skipped.length > 0 && <SkipList r={r} />}
    </div>
  );
  return (
    <div data-testid="import-done" className="rounded-lg border border-line bg-panel px-3 py-2 text-sm">
      <p>Imported {r.imported.items} item{r.imported.items === 1 ? "" : "s"} into {r.imported.projects === 1 ? "a new project" : `${r.imported.projects} new projects`}:{" "}
        <span className="font-medium">{r.imported.names.join(", ")}</span>. Nothing that was already here was changed.
        {r.drift > 0 && <> {r.drift} {r.drift === 1 ? "item was" : "items were"} {DRIFT_TEXT}.</>}
        {r.notes_included && " The file carried private notes; they were imported with the items."}</p>
      {r.skipped.length > 0 && <SkipList r={r} />}
    </div>
  );
}
const SkipList = ({ r }: { r: ImportReport }) => (
  <>
    <p className="mt-1">Skipped {r.skipped_total}:</p>
    <ul className="ml-5 list-disc" data-testid="import-skipped">
      {r.skipped.map((s, i) => <li key={i}>{s.what}: {s.reason}</li>)}
      {r.skipped_total > r.skipped.length && <li>and {r.skipped_total - r.skipped.length} more</li>}
    </ul>
  </>
);

export default function Workspace({ reg }: ViewProps) {
  const store = useWorkspaceStore();
  const { data, readOnly } = store;
  const project = data.projects.find((p) => p.id === data.current) ?? data.projects[0];
  const items = data.items.filter((x) => x.projectId === project.id);
  const digest = reg.ids_digest ?? null;
  const [form, setForm] = useState<null | "new" | "rename">(null);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [notes, setNotes] = useState(false);
  const [report, setReport] = useState<ImportReport | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const selectId = useId(), nameId = useId(), fileId = useId();

  const open = (f: "new" | "rename") => { setForm(f); setName(f === "rename" ? project.name : ""); setProblem(null); };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const r = form === "new" ? createProject(name) : renameProject(project.id, name);
    if (r.ok) setForm(null); else setProblem(r.reason);
  };
  const remove = () => {
    if (window.confirm(`Delete the project “${project.name}” and its ${items.length} saved item${items.length === 1 ? "" : "s"} from this browser? This cannot be undone.`)) deleteProject(project.id);
  };
  const onFile = async (f: File | undefined) => {
    if (!f) return;
    const refused = (reason: string): ImportReport => ({ ok: false, reason, imported: { projects: 0, items: 0, names: [] }, skipped: [], skipped_total: 0, drift: 0, notes_included: false });
    if (f.size > LIMITS.importBytes) setReport(refused(`The file is larger than ${(LIMITS.importBytes / 1024 / 1024).toFixed(0)} MB, which is more than a workspace export can be.`));
    else {
      let text: string | null = null;
      try { text = await f.text(); } catch { /* reported below */ }
      setReport(text === null ? refused("The file could not be read.") : importWorkspace(text, { mode: "merge", currentDigest: digest }));
    }
    if (file.current) file.current.value = "";
  };
  const stem = `dig_workspace_${slug(project.name)}`;

  return (
    <div data-ready="1" className="space-y-4">
      <Note>Saved items stay in this browser (local storage). Nothing is uploaded, there is no account, and clearing your browser data removes them.
        Export a project to keep a copy or to open it in another browser.</Note>
      {store.problem === "newer" && <div data-testid="workspace-newer"><Note tone="warn">The workspace stored in this browser was written by a newer version of the app
        {store.newerVersion !== null && <> (format {store.newerVersion})</>}. It is not shown and cannot be changed here, so that nothing in it is overwritten: the stored data is untouched.
        Reload the page to get the current version of the app.</Note></div>}
      {store.problem === "storage" && <div data-testid="workspace-memory"><Note tone="warn">This browser's storage is blocked or full, so nothing will persist: what you save works until this tab
        is closed and is then gone. Export the project to keep a copy.</Note></div>}
      {store.backupKey && <div data-testid="workspace-backup"><Note tone="warn">The workspace stored in this browser could not be read in full. Nothing was thrown away: a copy of what was stored is kept in this
        browser's local storage under <code className="break-all">{store.backupKey}</code>.</Note></div>}
      {store.migratedFrom !== null && <div data-testid="workspace-migrated"><Note>Your saved items were moved to the new workspace format. Nothing was lost: they are in the project “My workspace”.</Note></div>}

      <Panel title="Project">
        <div className="space-y-3 p-3 text-sm">
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-0 flex-1 basis-56">
              <label htmlFor={selectId} className="block text-xs font-medium text-ink2">Current project (new saves go here)</label>
              <select id={selectId} data-testid="project-select" value={project.id} onChange={(e) => { switchProject(e.target.value); setForm(null); }} className={`${FIELD} mt-1`}>
                {data.projects.map((p) => <option key={p.id} value={p.id}>{p.name} ({data.items.filter((x) => x.projectId === p.id).length})</option>)}
              </select>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={BTN} disabled={readOnly} onClick={() => open("new")}>New project</button>
              <button type="button" className={BTN} disabled={readOnly} onClick={() => open("rename")}>Rename</button>
              <button type="button" className={BTN} disabled={readOnly} onClick={remove}>Delete project</button>
            </div>
          </div>
          {form && (
            <form onSubmit={submit} className="flex flex-wrap items-end gap-2" data-testid="project-form">
              <div className="min-w-0 flex-1 basis-56">
                <label htmlFor={nameId} className="block text-xs font-medium text-ink2">{form === "new" ? "Name of the new project" : `New name for “${project.name}”`}</label>
                <input id={nameId} autoFocus value={name} maxLength={LIMITS.projectName} onChange={(e) => setName(e.target.value)} className={`${FIELD} mt-1`}
                  aria-invalid={problem ? true : undefined} aria-describedby={problem ? `${nameId}-problem` : undefined} />
              </div>
              <div className="flex gap-2">
                <button type="submit" className={BTN}>{form === "new" ? "Create" : "Save name"}</button>
                <button type="button" className={BTN} onClick={() => setForm(null)}>Cancel</button>
              </div>
              {problem && <p id={`${nameId}-problem`} role="alert" className="w-full text-xs text-red-900">{problem}</p>}
            </form>
          )}
          <label className="block text-xs font-medium text-ink2">Description (optional; included in exports)
            <input key={`${project.id}:${project.description}`} defaultValue={project.description} maxLength={LIMITS.description} disabled={readOnly} data-testid="project-description"
              onBlur={(e) => describeProject(project.id, e.target.value)} className={`${FIELD} mt-1 font-normal`} />
          </label>
        </div>
      </Panel>

      <Panel title="Export and import">
        <div className="space-y-3 p-3 text-sm">
          <p className="text-ink2">An export holds what you saved: links, entity identifiers, comparison settings, and references to the layers and the release used. It holds no scores
            and no rows of the site's data. Your private notes are left out unless you tick the box.</p>
          <label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" checked={notes} onChange={(e) => setNotes(e.target.checked)} data-testid="include-notes" />
            <span>Include my private notes</span></label>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={BTN} data-testid="export-project"
              onClick={() => downloadText(workspaceJson({ projectId: project.id, includeNotes: notes }), `${stem}.json`, "application/json")}>Export project (JSON)</button>
            <button type="button" className={BTN} data-testid="export-summary"
              onClick={() => downloadText(summaryMarkdown(project.id, { includeNotes: notes, base: location.origin + location.pathname }), `${stem}_summary.md`, "text/markdown")}>Research summary (Markdown)</button>
          </div>
          <div>
            <label htmlFor={fileId} className="block text-xs font-medium text-ink2">Import a workspace export (JSON, at most {(LIMITS.importBytes / 1024 / 1024).toFixed(0)} MB). It is added as a new project;
              nothing here is replaced.</label>
            <input id={fileId} ref={file} type="file" accept=".json,application/json" disabled={readOnly} data-testid="import-file"
              onChange={(e) => { void onFile(e.target.files?.[0]); }} className="mt-1 block w-full min-w-0 max-w-full text-sm" />
          </div>
          <div aria-live="polite" data-testid="import-report">{report && <Report r={report} />}</div>
        </div>
      </Panel>

      <Panel title={`Saved items in “${project.name}” (${items.length})`}
        actions={<button type="button" disabled={!items.length || readOnly} className={BTN}
          onClick={() => { if (window.confirm(`Remove every saved item of “${project.name}” from this browser?`)) clearWork(); }}>Remove all items</button>}>
        {!items.length ? <div className="p-3"><Empty>Nothing saved yet. Use “Save to workspace” on the search, atlas, similarity and semantic-vs-network views.</Empty></div> : (
          <div data-testid="workspace-items" className="text-sm">
            {KINDS.map((k) => {
              const group = items.filter((x) => x.kind === k).reverse();
              return group.length > 0 && (
                <section key={k} aria-label={GROUP[k]} data-group={k}>
                  <h3 className="border-b border-line bg-panel px-3 py-1.5 text-xs font-medium text-ink2">{GROUP[k]} ({group.length})</h3>
                  <ul className="divide-y divide-line border-b border-line">{group.map((x) => <Item key={x.id} x={x} digest={digest} readOnly={readOnly} />)}</ul>
                </section>
              );
            })}
          </div>
        )}
      </Panel>
    </div>
  );
}
