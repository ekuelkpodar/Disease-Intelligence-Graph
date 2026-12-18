import { useEffect, useRef, useState, type ReactNode } from "react";
import { NotFound } from "../lib/data";
import { ArrowRight, type LucideIcon } from "lucide-react";
import { exportNode, exportSvg } from "../lib/exportPng";
import { EVIDENCE_STYLE, type Shape } from "../lib/style";

export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; error: unknown; retry: () => void } {
  const [state, setState] = useState<{ data: T | null; error: unknown }>({ data: null, error: null });
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    setState({ data: null, error: null });
    fn().then((data) => live && setState({ data, error: null }))
      .catch((error: unknown) => live && setState({ data: null, error }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n]);
  return { ...state, retry: () => setN((x) => x + 1) };
}

export function Loading({ what = "data", hint }: { what?: string; hint?: string }) {
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-3 p-6 text-sm text-ink2">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden />
      <span>Loading {what}…{hint && <span className="block text-xs">{hint}</span>}</span>
    </div>
  );
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-line p-5 text-sm text-ink2">
      {children}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorBox({ error, retry, what = "this page" }: { error: unknown; retry?: () => void; what?: string }) {
  if (error instanceof NotFound) {
    // An entity id (MONDO:..., ENSG..., CHEMBL...) can be obsolete; a tool page ("the map") can only lack its data file.
    const isId = /^[A-Za-z][\w.]*:\S+$|^ENSG\d+$|^CHEMBL\d+$/.test(what);
    return <div role="status" data-testid="not-found"><Empty action={<a href="#/" className="link">Go to search →</a>}>
      {isId ? <>Nothing is stored for {what}. The identifier may be obsolete or not part of this graph.</>
        : <>The data for {what} is not part of this build of the site, so it cannot be shown.</>}</Empty></div>;
  }
  return (
    <div role="alert" className="m-4 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-900">
      Could not load {what}. {navigator.onLine ? "The data file may be missing or the server busy." : "You appear to be offline."}
      {retry && <button type="button" onClick={retry} className="ml-2 underline">Try again</button>}
      <div className="mt-1 text-xs opacity-70">{String(error)}</div>
    </div>
  );
}

/** A chart/table panel with title, optional exports, and the research-tool footer (kept in PNG exports). */
export function Panel({ title, subtitle, name, children, onExport, svg = false, csv, className = "", actions }: {
  title: ReactNode; subtitle?: ReactNode; name?: string; children: ReactNode; onExport?: () => void; svg?: boolean;
  csv?: () => void; className?: string; actions?: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const btn = "shrink-0 rounded-md border border-line px-2 py-1 text-xs text-ink2 transition-colors hover:border-accent hover:text-accent";
  return (
    <section ref={ref} className={`card min-w-0 overflow-hidden ${className}`}>
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-2.5">
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold">{title}</h2>
          {subtitle && <div className="mt-0.5 text-xs text-ink2">{subtitle}</div>}
        </div>
        <div className="flex flex-wrap gap-1.5" data-noexport="1">
          {actions}
          {csv && <button type="button" className={btn} onClick={csv}>CSV</button>}
          {svg && name && <button type="button" className={btn} onClick={() => ref.current && exportSvg(ref.current, name)}>SVG</button>}
          {name && <button type="button" className={btn}
            onClick={() => (onExport ? onExport() : ref.current && exportNode(ref.current, name))}>PNG</button>}
        </div>
      </header>
      <div className="relative">{children}</div>
      {name && <footer className="border-t border-line px-4 py-1.5 text-[11px] text-ink2">
        Disease Intelligence Graph · research tool, not for clinical decision-making
      </footer>}
    </section>
  );
}

export function Stat({ label, value, sub }: { label: ReactNode; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="card bg-gradient-to-b from-white to-panel/70 px-3.5 py-2.5">
      <div className="text-[11px] uppercase tracking-wide text-ink2">{label}</div>
      <div className="tabular text-xl font-semibold tracking-tight">{value}</div>
      {sub && <div className="text-xs text-ink2">{sub}</div>}
    </div>
  );
}

export function ShapeIcon({ shape, size = 10, title }: { shape: Shape; size?: number; title?: string }) {
  const s = size, h = s / 2;
  return (
    <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden={!title} role={title ? "img" : undefined}
      className="inline-block shrink-0">
      {title && <title>{title}</title>}
      {shape === "circle" && <circle cx={h} cy={h} r={h - 0.5} fill="currentColor" />}
      {shape === "diamond" && <path d={`M${h} 0.5 L${s - 0.5} ${h} L${h} ${s - 0.5} L0.5 ${h}Z`} fill="currentColor" />}
      {shape === "triangle" && <path d={`M${h} 0.5 L${s - 0.5} ${s - 0.5} L0.5 ${s - 0.5}Z`} fill="currentColor" />}
      {shape === "ring" && <circle cx={h} cy={h} r={h - 1.2} fill="none" stroke="currentColor" strokeWidth={1.6} />}
    </svg>
  );
}

/** Evidence type as shape + text (never colour alone). */
export function EvidenceBadge({ ev }: { ev: string }) {
  const st = EVIDENCE_STYLE[ev] ?? EVIDENCE_STYLE.predicted;
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-xs text-ink">
      <ShapeIcon shape={st.shape} size={9} />{st.short}
    </span>
  );
}

export function Chip({ children, on, onClick, label }: { children: ReactNode; on: boolean; onClick: () => void; label?: string }) {
  return (
    <button type="button" aria-pressed={on} aria-label={label} onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors ${on ? "border-accent bg-accent/10 text-ink" : "border-line text-ink2 line-through decoration-ink2/40"}`}>
      {children}
    </button>
  );
}

export const Pill = ({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "warn" | "good" }) => (
  <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] ${tone === "warn" ? "bg-amber-50 text-amber-900 ring-1 ring-amber-200"
    : tone === "good" ? "bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200" : "bg-panel text-ink"}`}>{children}</span>
);

/** Soft icon tints for ActionCard: background and icon colour pairs that keep 4.5:1 on the tint. */
export const TINTS = ["bg-[#e8f1fd] text-[#0f4a96]", "bg-[#fdeee6] text-[#8a3a10]", "bg-[#e2f6f1] text-[#00604d]", "bg-[#eeeafc] text-[#4330a8]",
  "bg-[#fdf3d7] text-[#6b4a00]", "bg-[#fde8ef] text-[#8a1740]", "bg-[#e6f4f8] text-[#0b5566]", "bg-[#eef0f3] text-[#343a46]"];

/** A whole-card link to a tool or view: icon, title, one sentence, optional small print and an arrow. */
export function ActionCard({ to, icon: Icon, tint = TINTS[0], title, text, foot, level = 2 }: {
  to: string; icon: LucideIcon; tint?: string; title: string; text: string; foot?: string; level?: 2 | 3;
}) {
  const H = level === 2 ? "h2" : "h3";
  return (
    <a href={to} className="card card-hover group flex h-full gap-3.5 p-4">
      <span aria-hidden className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tint}`}><Icon size={20} /></span>
      <span className="flex min-w-0 flex-1 flex-col">
        <H className="flex items-center gap-1.5 text-[15px] font-semibold">{title}
          <ArrowRight size={14} aria-hidden className="text-ink2 transition-transform group-hover:translate-x-1 group-hover:text-accent" /></H>
        <span className="mt-1 text-sm leading-relaxed text-ink2">{text}</span>
        {foot && <span className="mt-2 text-xs text-ink2">{foot}</span>}
      </span>
    </a>
  );
}
