import { Empty, Panel } from "../../components/ui";
import { downloadText } from "../../lib/csv";
import { clearWork, removeWork, useWorkspace, workspaceJson } from "../../lib/v4";
import { Note } from "./common";

const KIND: Record<string, string> = { disease: "Disease", pair: "Comparison", search: "Search", view: "View" };

export default function Workspace() {
  const items = useWorkspace();
  return (
    <div data-ready="1" className="space-y-4">
      <Note>Saved items stay in this browser (local storage). Nothing is uploaded, there is no account, and clearing your browser data removes them.
        Export the list to keep a copy.</Note>
      <Panel title={`Saved items (${items.length})`}
        actions={<>
          <button type="button" disabled={!items.length} onClick={() => downloadText(workspaceJson(), "dig_workspace.json", "application/json")}
            className="rounded-md border border-line px-2 py-1 text-xs hover:border-accent disabled:opacity-50">Export JSON</button>
          <button type="button" disabled={!items.length} onClick={() => { if (window.confirm("Remove every saved item from this browser?")) clearWork(); }}
            className="rounded-md border border-line px-2 py-1 text-xs hover:border-accent disabled:opacity-50">Clear all</button>
        </>}>
        {!items.length ? <div className="p-3"><Empty>Nothing saved yet. Use “Save to workspace” on the search, atlas, similarity and semantic-vs-network views.</Empty></div> : (
          <ul className="divide-y divide-line text-sm" data-testid="workspace-items">
            {[...items].reverse().map((x) => (
              <li key={x.id} className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2">
                <span className="min-w-0"><span className="mr-2 text-[11px] uppercase tracking-wide text-ink2">{KIND[x.kind] ?? x.kind}</span>
                  <a className="link font-medium" href={x.href}>{x.title}</a>
                  <span className="ml-2 text-xs text-ink2">saved {x.saved.slice(0, 10)}</span></span>
                <button type="button" className="tap link text-xs" onClick={() => removeWork(x.id)} aria-label={`Remove ${x.title}`}>remove</button>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
