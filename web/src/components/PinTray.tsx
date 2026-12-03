// Pinned entities: a small tray that follows the reader across pages. Pin something in one view, open another
// entity, and the same identifiers are ringed there. From the tray: jump back, compare pinned diseases, export.
import { Pin as PinIcon, X } from "lucide-react";
import { useState } from "react";
import { downloadCsv, downloadText } from "../lib/csv";
import { entityHref, href } from "../lib/router";
import { clearPins, MAX_PINS, pinEvents, togglePin, usePins } from "../lib/selection";

export function PinTray() {
  const pins = usePins();
  const [open, setOpen] = useState(false);
  if (!pins.length) return null;
  const diseases = pins.filter((p) => p.entityType === "disease");
  const btn = "rounded-md border border-line px-2 py-1 text-xs hover:border-accent hover:text-accent";
  return (
    <aside aria-label="Pinned entities" data-testid="pin-tray"
      className="fixed bottom-3 left-3 z-30 max-w-[min(26rem,calc(100vw-1.5rem))] rounded-xl border border-line bg-white/95 text-xs shadow-lg backdrop-blur print:hidden">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center gap-2 px-3 py-1.5 font-medium">
        <PinIcon size={13} aria-hidden /> Pinned <span className="tabular rounded-full bg-ink px-1.5 text-[11px] text-white">{pins.length}</span>
        <span aria-hidden className="ml-auto text-ink2">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <div className="space-y-2 border-t border-line p-3">
          <ul className="flex max-h-40 flex-wrap gap-1.5 overflow-y-auto">
            {pins.map((p) => (
              <li key={p.id} className="inline-flex items-center gap-1 rounded-full border border-line bg-panel py-0.5 pl-2.5 pr-1">
                <a className="link max-w-[11rem] truncate" href={entityHref(p.id)} title={`${p.entityType} · ${p.id}`}>{p.name}</a>
                <button type="button" aria-label={`Unpin ${p.name}`} onClick={() => togglePin(p.id, p.name, "tray")} className="rounded-full p-0.5 hover:bg-white"><X size={12} aria-hidden /></button>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-1.5">
            {diseases.length >= 2 && <a className={btn} href={href("compare", null, { ids: diseases.slice(0, 4).map((p) => p.id).join(",") })}>
              Compare {Math.min(diseases.length, 4)} diseases</a>}
            <button type="button" className={btn} onClick={() => downloadCsv(["id", "name", "entity_type", "pinned_in"], pins.map((p) => [p.id, p.name, p.entityType, p.sourceView]), "dig_pins")}>CSV</button>
            <button type="button" className={btn} onClick={() => downloadText(JSON.stringify({ schema_version: "1.0", selections: pinEvents(pins), entities: pins }, null, 1), "dig_pins.json", "application/json")}>JSON</button>
            <button type="button" className={btn} onClick={clearPins}>Clear</button>
          </div>
          <p className="text-[11px] text-ink2">Kept in this browser only (up to {MAX_PINS}). Pinned entities are ringed wherever they are drawn.</p>
        </div>
      )}
    </aside>
  );
}
