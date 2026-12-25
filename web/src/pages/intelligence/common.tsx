// Shared pieces of the v4 Biomedical Intelligence views.
import { Bookmark, ChartNoAxesCombined, Database, GitCompareArrows, Home, Layers, ScatterChart, Search, type LucideIcon } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { EvidenceBadge, Pill } from "../../components/ui";
import { EVIDENCE_STYLE } from "../../lib/style";
import { EVIDENCE_TEXT, inWorkspace, matchDiseases, removeWork, saveWork, useWorkspaceStore, type V4Diseases, type V4Registry } from "../../lib/v4";
import type { NewItem } from "../../lib/workspace";

export interface ViewProps { reg: V4Registry }
export const VIEWS: { id: string | null; label: string; what: string; icon: LucideIcon }[] = [
  { icon: Home, id: null, label: "Overview", what: "" },
  { icon: Search, id: "search", label: "Semantic search", what: "Find a disease by name, then see what is similar to it in each layer, with the basis of every result." },
  { icon: ScatterChart, id: "atlas", label: "Disease atlas", what: "A 2-D picture of one embedding space, coloured by disease category. Select a disease to see its nearest neighbours." },
  { icon: Layers, id: "similarity", label: "Similarity laboratory", what: "Compare diseases layer by layer, choose which layers count and how much, and see the coverage behind every fused score." },
  { icon: GitCompareArrows, id: "concordance", label: "Semantic vs network", what: "Where text similarity and a network layer agree, and where they do not: four quadrants of disease pairs." },
  { icon: ChartNoAxesCombined, id: "evaluation", label: "Model evaluation", what: "The benchmark: every experiment with its status, baselines, confidence intervals and leakage notes." },
  { icon: Database, id: "registry", label: "Data & model registry", what: "Models, embedding collections and similarity layers in this build, with licences, sources and what is pending." },
  { icon: Bookmark, id: "workspace", label: "Research workspace", what: "Diseases, comparisons and searches you saved. Kept in this browser only." },
];

export const num = (v: number | null | undefined, d = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "–" : v.toFixed(d));
export const pc = (v: number | null | undefined, d = 0) => (v === null || v === undefined ? "–" : `${(100 * v).toFixed(d)}%`);
export const rareOf = (d: V4Diseases, i: number) => d.rare.charCodeAt(i) === 49;
export const catOf = (d: V4Diseases, i: number) => (d.cat[i] >= 0 ? d.cats[d.cat[i]] : "uncategorised");
export const rowOfId = (d: V4Diseases, id: string | null) => (id ? d.ids.indexOf(id) : -1);

/** Evidence of a layer: the app's evidence mark where the type is one of the four, plain words otherwise. */
export function LayerEvidence({ ev }: { ev: string }) {
  if (EVIDENCE_STYLE[ev]) return <EvidenceBadge ev={ev} />;
  return <span className="whitespace-nowrap text-xs text-ink2">{EVIDENCE_TEXT[ev] ?? ev}</span>;
}

const STATUS_TONE: Record<string, "good" | "warn" | "neutral"> = {
  "Completed on real data": "good", built: "good", "Completed on synthetic fixtures": "warn", "Partially completed": "neutral",
};
export function StatusBadge({ status }: { status: string }) {
  return <span data-status={status}><Pill tone={STATUS_TONE[status] ?? (/pending|failed|inconclusive|not /i.test(status) ? "warn" : "neutral")}>{status}</Pill></span>;
}

/** Combobox over the v4 disease list (names and MONDO ids). */
export function DiseasePicker({ d, label, value, onPick, placeholder }: {
  d: V4Diseases; label: string; value: number; onPick: (row: number | null) => void; placeholder?: string;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listId = useId();
  const hits = q.trim().length >= 2 ? matchDiseases(d, q, 12) : [];
  const pick = (r: number) => { onPick(r); setQ(""); setOpen(false); };
  return (
    <div className="relative min-w-0">
      <label className="block text-xs font-medium text-ink2">{label}
        <input role="combobox" aria-expanded={open && hits.length > 0} aria-controls={listId} aria-autocomplete="list"
          aria-activedescendant={hits[active] !== undefined ? `${listId}-${active}` : undefined}
          value={q} placeholder={placeholder ?? "Type a disease name or MONDO id"}
          onChange={(e) => { setQ(e.target.value); setOpen(true); setActive(0); }} onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, hits.length - 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
            else if (e.key === "Enter" && hits[active] !== undefined) { e.preventDefault(); pick(hits[active]); }
            else if (e.key === "Escape") setOpen(false);
          }}
          className="mt-1 block w-full rounded-lg border border-ink2/40 bg-white px-3 py-2 text-sm font-normal text-ink outline-none focus:border-accent focus:ring-4 focus:ring-accent/15" />
      </label>
      {open && q.trim().length >= 2 && (
        <ul id={listId} role="listbox" aria-label={`${label}: matches`}
          className="absolute z-30 mt-1 max-h-72 w-full overflow-auto rounded-lg border border-line bg-white py-1 text-left shadow-xl">
          {!hits.length && <li className="px-3 py-2 text-sm text-ink2">No disease name contains “{q}”.</li>}
          {hits.map((r, k) => (
            <li key={r} id={`${listId}-${k}`} role="option" aria-selected={k === active}
              onMouseDown={(e) => { e.preventDefault(); pick(r); }} onMouseEnter={() => setActive(k)}
              className={`cursor-pointer px-3 py-1.5 text-sm ${k === active ? "bg-accent/10" : ""}`}>
              <span className="font-medium">{d.names[r]}</span> <span className="text-xs text-ink2">{d.ids[r]} · {catOf(d, r).replace(/_/g, " ")}</span>
            </li>
          ))}
        </ul>
      )}
      {value >= 0 && (
        <p className="mt-1 flex flex-wrap items-center gap-2 text-sm" data-picked={d.ids[value]}>
          <span className="font-medium">{d.names[value]}</span><span className="text-xs text-ink2">{d.ids[value]}</span>
          <button type="button" className="tap link text-xs" onClick={() => onPick(null)} aria-label={`Clear ${label}`}>clear</button>
        </p>
      )}
    </div>
  );
}

/** Saves into the current workspace project. `item` may carry the entities, settings, layer references, release and
 *  limitations of the view; what is not given is read from the link and the loaded registry. */
export function SaveButton({ item, children }: { item: NewItem; children?: ReactNode }) {
  const store = useWorkspaceStore();
  const [failed, setFailed] = useState<string | null>(null);
  const on = inWorkspace(item.id);
  const click = () => { const r = on ? removeWork(item.id) : saveWork(item); setFailed(r.ok ? null : r.reason); };
  return (
    <span className="inline-flex shrink-0 flex-wrap items-center justify-end gap-2">
      {failed && <span role="status" className="text-xs text-red-900">{failed}</span>}
      <button type="button" aria-pressed={on} onClick={click} disabled={store.readOnly}
        title={store.readOnly ? "The workspace in this browser was written by a newer version of the app and is read-only here." : undefined}
        className={`shrink-0 rounded-md border px-2 py-1 text-xs transition-colors disabled:opacity-50 ${on ? "border-accent bg-accent/10 text-ink" : "border-line text-ink2 hover:border-accent hover:text-accent"}`}>
        {on ? "Saved to workspace ✓" : children ?? "Save to workspace"}
      </button>
    </span>
  );
}

export const Note = ({ children, tone = "plain" }: { children: ReactNode; tone?: "plain" | "warn" }) => (
  <div role="note" className={`rounded-lg border px-3 py-2 text-sm ${tone === "warn" ? "border-amber-200 bg-amber-50 text-amber-950" : "border-line bg-panel text-ink"}`}>{children}</div>
);

/** A wide chart or table that scrolls sideways inside its card and can be reached by keyboard. */
export const Scroll = ({ label, children, min }: { label: string; children: ReactNode; min?: string }) => (
  <div className="overflow-x-auto" tabIndex={0} role="group" aria-label={`${label}; scrolls sideways on a narrow screen`}>
    <div className={min ?? ""}>{children}</div>
  </div>
);
export const TH = "px-3 py-1.5 text-left font-medium";
export const TD = "px-3 py-1.5 align-top";

/** One-click examples under an empty form, so a first-time reader never has to guess what to type. */
export function Examples({ label = "Try", items }: { label?: string; items: { text: string; onPick: () => void }[] }) {
  if (!items.length) return null;
  return (
    <p className="mt-3 flex flex-wrap items-center gap-2 text-sm" data-testid="examples">
      <span className="text-ink2">{label}</span>
      {items.map((x) => (
        <button key={x.text} type="button" onClick={x.onPick}
          className="rounded-full border border-line bg-white px-3 py-1 text-sm text-ink transition-colors hover:border-accent hover:text-accent">{x.text}</button>
      ))}
    </p>
  );
}
/** The first few diseases that have data in every given layer (so an example always shows something). */
export function exampleRows(d: V4Diseases, has: (row: number) => boolean, n = 3): number[] {
  // candidates with short names, then n of them spread evenly, so the examples are not three neighbours in the list
  const ok: number[] = [];
  for (let r = 0; r < d.ids.length && ok.length < 600; r++) if (has(r) && d.names[r].length <= 40) ok.push(r);
  if (ok.length <= n) return ok;
  return Array.from({ length: n }, (_, k) => ok[Math.floor((k * ok.length) / n)]);
}
