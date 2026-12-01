import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { diseaseIndex, type DiseaseIndex } from "../lib/data";
import { exportNode } from "../lib/exportPng";
import { pretty } from "../lib/style";

export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; error: string | null } {
  const [state, setState] = useState<{ data: T | null; error: string | null }>({ data: null, error: null });
  useEffect(() => {
    let live = true;
    setState((s) => ({ data: s.data, error: null }));
    fn().then((data) => live && setState({ data, error: null }))
      .catch((e: unknown) => live && setState({ data: null, error: String(e) }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

export function Loading({ what = "data" }: { what?: string }) {
  return <div className="p-6 text-sm text-ink2">Loading {what}…</div>;
}
export function ErrorBox({ error }: { error: string }) {
  return <div className="m-4 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">Could not load: {error}</div>;
}

/** A chart panel with a title and an Export PNG button (custom exporter for WebGL views). */
export function Panel({ title, subtitle, name, children, onExport, className = "" }: {
  title: string; subtitle?: ReactNode; name: string; children: ReactNode; onExport?: () => void; className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <section ref={ref} className={`rounded-lg border border-line bg-white ${className}`}>
      <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-2.5">
        <div>
          <h2 className="text-[15px] font-semibold">{title}</h2>
          {subtitle && <div className="mt-0.5 text-xs text-ink2">{subtitle}</div>}
        </div>
        <button data-noexport="1" type="button"
          className="shrink-0 rounded border border-line px-2.5 py-1 text-xs text-ink2 hover:border-accent hover:text-accent"
          onClick={() => (onExport ? onExport() : ref.current && exportNode(ref.current, name))}>
          Export PNG
        </button>
      </header>
      <div className="relative">{children}</div>
      <footer className="border-t border-line px-4 py-1.5 text-[11px] text-ink2">
        Disease Intelligence Graph · research tool, not for clinical decision-making
      </footer>
    </section>
  );
}

export function Legend({ items }: { items: { color: string; label: string; dash?: string; shape?: "dot" | "line" }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink">
      {items.map((it) => (
        <span key={it.label} className="inline-flex items-center gap-1.5">
          {it.shape === "line" ? (
            <svg width="28" height="8" aria-hidden><line x1="1" x2="27" y1="4" y2="4" stroke={it.color}
              strokeWidth="2" strokeDasharray={it.dash || undefined} /></svg>
          ) : (
            <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: it.color }} />
          )}
          {it.label}
        </span>
      ))}
    </div>
  );
}

interface Hit { i: number; name: string; id: string; cat: string; via?: string }

function rank(ix: DiseaseIndex, q: string, limit = 12): Hit[] {
  const s = q.trim().toLowerCase();
  if (s.length < 2) return [];
  if (/^mondo:\d+$/i.test(s)) {
    const i = ix.ids.indexOf(s.toUpperCase());
    return i >= 0 ? [{ i, name: ix.names[i], id: ix.ids[i], cat: ix.categories[ix.cat[i]] }] : [];
  }
  const out: { h: Hit; score: number }[] = [];
  for (let i = 0; i < ix.names.length; i++) {
    const n = ix.names[i].toLowerCase();
    let score = -1;
    let via: string | undefined;
    if (n === s) score = 100;
    else if (n.startsWith(s)) score = 80 - n.length / 100;
    else if (n.includes(s)) score = 50 - n.length / 100;
    else {
      for (const syn of ix.syn[i]) {
        const t = syn.toLowerCase();
        if (t === s || t.startsWith(s)) { score = 60 - t.length / 100; via = syn; break; }
        if (t.includes(s)) { score = 30 - t.length / 100; via = syn; }
      }
    }
    if (score >= 0) {
      score += ix.core[i] ? 5 : 0;
      out.push({ h: { i, name: ix.names[i], id: ix.ids[i], cat: ix.categories[ix.cat[i]], via }, score });
    }
  }
  return out.sort((a, b) => b.score - a.score).slice(0, limit).map((o) => o.h);
}

export function DiseaseSearch({ onPick, placeholder = "Search 22,890 diseases (name, synonym or MONDO id)" }: {
  onPick: (id: string) => void; placeholder?: string;
}) {
  const [ix, setIx] = useState<DiseaseIndex | null>(null);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  useEffect(() => { diseaseIndex().then(setIx); }, []);
  const hits = useMemo(() => (ix ? rank(ix, q) : []), [ix, q]);
  const pick = (h: Hit) => { onPick(h.id); setQ(""); setOpen(false); };
  return (
    <div className="relative w-full max-w-xl">
      <input value={q} placeholder={ix ? placeholder : "Loading disease index…"} disabled={!ix}
        aria-label="Search diseases"
        onChange={(e) => { setQ(e.target.value); setOpen(true); setActive(0); }}
        onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setActive((a) => Math.min(a + 1, hits.length - 1));
          else if (e.key === "ArrowUp") setActive((a) => Math.max(a - 1, 0));
          else if (e.key === "Enter" && hits[active]) pick(hits[active]);
        }}
        className="w-full rounded-md border border-line px-3 py-2 text-sm outline-none focus:border-accent" />
      {open && hits.length > 0 && (
        <ul className="absolute z-30 mt-1 max-h-96 w-full overflow-auto rounded-md border border-line bg-white shadow-lg">
          {hits.map((h, k) => (
            <li key={h.id}>
              <button type="button" onMouseDown={() => pick(h)}
                className={`block w-full px-3 py-1.5 text-left text-sm ${k === active ? "bg-panel" : ""}`}>
                <span>{h.name}</span>
                <span className="ml-2 text-xs text-ink2">{h.id} · {pretty(h.cat)}{h.via ? ` · “${h.via}”` : ""}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-md border border-line px-3 py-2">
      <div className="text-[11px] uppercase tracking-wide text-ink2">{label}</div>
      <div className="tabular text-lg font-semibold">{value}</div>
    </div>
  );
}
