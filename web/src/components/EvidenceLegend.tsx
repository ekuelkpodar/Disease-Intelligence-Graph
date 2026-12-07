// Collapsible evidence key: floating from 640 px up; on a phone it sits in the page above the footer, so it never
// covers what is being read. Each type has a shape, a line style and a label, so it reads
// without colour.
import { useState } from "react";
import { EVIDENCE_NOTE as NOTE, EVIDENCE_STYLE } from "../lib/style";
import { ShapeIcon } from "./ui";

export function EvidenceLegend() {
  // collapsed by default; the choice is remembered
  const [open, setOpen] = useState(() => localStorage.getItem("dig-legend") === "1");
  const toggle = () => { localStorage.setItem("dig-legend", open ? "0" : "1"); setOpen(!open); };
  return (
    <aside aria-label="Evidence key"
      className="z-30 mx-3 mb-3 w-fit max-w-[calc(100vw-1.5rem)] rounded-lg sm:fixed sm:bottom-3 sm:right-3 sm:m-0 border border-line bg-white/95 text-xs shadow-lg backdrop-blur print:hidden">
      <button type="button" onClick={toggle} aria-expanded={open}
        className="flex w-full items-center justify-between gap-3 px-3 py-1.5 font-medium">
        Evidence key <span aria-hidden className="text-ink2">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <ul className="space-y-1 border-t border-line px-3 py-2">
          {Object.entries(EVIDENCE_STYLE).map(([k, s]) => (
            <li key={k} className="flex items-center gap-2">
              <ShapeIcon shape={s.shape} size={10} />
              <svg width="26" height="6" aria-hidden><line x1="1" x2="25" y1="3" y2="3" stroke="#1f1f1f" strokeWidth="2"
                strokeDasharray={s.dash || undefined} /></svg>
              <span><b className="font-medium">{s.label}</b> <span className="hidden text-ink2 sm:inline">· {NOTE[k]}</span></span>
            </li>
          ))}
        </ul>
      )}
    </aside>
  );
}
