// Evidence ladder: counts by evidence type as one compact stacked bar plus a text key, with a "Why believe this?"
// popover that says what each type means and lists sources with version and licence (read from meta.json when the
// popover opens, so pages that show a ladder do not pay for it up front). Segments differ by fill pattern and the
// key repeats every count as text, so nothing depends on colour.
import * as Popover from "@radix-ui/react-popover";
import type { CSSProperties, ReactNode } from "react";
import { EVIDENCE, meta, type Evidence, type Meta } from "../lib/data";
import { href } from "../lib/router";
import { EVIDENCE_NOTE, EVIDENCE_STYLE, fmt, pct } from "../lib/style";
import { ErrorBox, Loading, ShapeIcon, useAsync } from "./ui";

const INK = EVIDENCE_STYLE.curated.color;
// solid -> dense hatch -> sparse hatch -> hollow: the same "less certain = lighter" order as the marker shapes
const FILL: Record<Evidence, CSSProperties> = {
  curated: { background: INK },
  statistical: { background: `repeating-linear-gradient(45deg, ${INK} 0 2px, #fff 2px 4px)` },
  text_mined: { background: `repeating-linear-gradient(90deg, ${INK} 0 1px, #fff 1px 5px)` },
  predicted: { background: "#fff" },
};

type Counts = Partial<Record<Evidence, number>>;
const share = (n: number, total: number) => (n / total < 0.001 ? "<0.1%" : pct(n / total, n / total < 0.1 ? 1 : 0));

function Sources({ names }: { names?: string[] }) {
  const { data: m, error, retry } = useAsync(meta, []);
  if (error) return <ErrorBox error={error} retry={retry} what="the source list" />;
  if (!m) return <Loading what="sources" />;
  const all = Object.entries(m.sources);
  const find = (s: string): Meta["sources"][string] | undefined =>
    m.sources[s] ?? all.find(([k, v]) => k.toLowerCase() === s.toLowerCase() || v.name?.toLowerCase() === s.toLowerCase())?.[1];
  const rows: [string, Meta["sources"][string] | undefined][] = names
    ? names.map((s) => [find(s)?.name ?? s, find(s)])
    : all.filter(([, v]) => v.status === "ok" || v.status === "optional").map(([, v]) => [v.name, v]);
  return (
    <table className="w-full text-left text-[11px]">
      <caption className="sr-only">Sources with version and licence</caption>
      <thead className="text-ink2"><tr>{["Source", "Version", "Licence"].map((h) => <th key={h} scope="col" className="py-0.5 pr-2 font-normal">{h}</th>)}</tr></thead>
      <tbody>{rows.map(([n, s]) => (
        <tr key={n} className="border-t border-line align-top"><td className="py-0.5 pr-2 font-medium">{n}</td>
          <td className="py-0.5 pr-2">{s?.version ?? "not recorded"}</td><td className="py-0.5">{s?.license ?? "not recorded"}</td></tr>))}</tbody>
    </table>
  );
}

/** <EvidenceLadder counts={h.edgesByEvidence} unit="edges" label="All edges in the graph" />
 *  `sources`: source names behind these counts (matched against meta.json); omitted = every source in the build. */
export function EvidenceLadder({ counts, unit, label, sources, sourcesNote, linkKey = false, className = "" }: {
  counts: Counts; unit: string; label: string; sources?: string[]; sourcesNote?: ReactNode; linkKey?: boolean; className?: string;
}) {
  const total = EVIDENCE.reduce((a, e) => a + (counts[e] ?? 0), 0);
  const summary = total ? `${label}: ${EVIDENCE.map((e) => `${fmt(counts[e] ?? 0)} ${EVIDENCE_STYLE[e].label}`).join(", ")} ${unit}.` : `${label}: no ${unit}.`;
  return (
    <div className={`min-w-0 text-sm ${className}`} data-testid="evidence-ladder">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="text-xs text-ink2">{label}</span>
        <Popover.Root>
          <Popover.Trigger className="link text-xs">Why believe this?</Popover.Trigger>
          <Popover.Portal>
            <Popover.Content sideOffset={6} collisionPadding={12} aria-label="Why believe this?"
              className="z-50 max-h-[70vh] w-[340px] max-w-[calc(100vw-1.5rem)] space-y-2 overflow-y-auto rounded-lg border border-line bg-white p-3 text-xs leading-relaxed shadow-xl">
              <div className="text-sm font-semibold">Why believe this?</div>
              <p>Every link keeps its evidence type, and the four types are never merged. Read them as a ladder: the higher the rung, the more a link has been checked.</p>
              <ol className="space-y-1">{EVIDENCE.map((e) => (
                <li key={e} className="flex gap-2"><span className="mt-0.5"><ShapeIcon shape={EVIDENCE_STYLE[e].shape} size={10} /></span>
                  <span><b className="font-medium">{EVIDENCE_STYLE[e].label}</b> · {EVIDENCE_NOTE[e]} · <span className="tabular">{fmt(counts[e] ?? 0)}</span> {unit}</span></li>))}</ol>
              <div className="font-medium">{sources ? "Sources behind these links" : "Sources in this build"}</div>
              {sourcesNote && <p className="text-ink2">{sourcesNote}</p>}
              <Sources names={sources} />
              <a className="link" href={href("methods") + "#evidence"}>Evidence types, sources and licences →</a>
              <Popover.Arrow className="fill-white" />
            </Popover.Content>
          </Popover.Portal>
        </Popover.Root>
      </div>
      <div role="img" aria-label={summary} className="mt-1 flex h-3 w-full gap-px overflow-hidden rounded-sm">
        {total > 0 ? EVIDENCE.filter((e) => (counts[e] ?? 0) > 0).map((e) => (
          <span key={e} title={`${EVIDENCE_STYLE[e].label}: ${fmt(counts[e] ?? 0)} ${unit}`} className="h-full min-w-[3px] border border-[#1f1f1f]"
            style={{ ...FILL[e], flexGrow: counts[e], flexBasis: 0 }} />
        )) : <span className="h-full w-full border border-dashed border-line" />}
      </div>
      <ul className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {EVIDENCE.map((e) => {
          const n = counts[e] ?? 0;
          const body = <><span aria-hidden className="inline-block h-2.5 w-4 shrink-0 border border-[#1f1f1f]" style={FILL[e]} />
            <ShapeIcon shape={EVIDENCE_STYLE[e].shape} size={9} />{EVIDENCE_STYLE[e].label}
            <span className="tabular text-ink2">{fmt(n)}{total > 0 && n > 0 && ` (${share(n, total)})`}</span></>;
          return <li key={e}>{linkKey ? <a href={href("methods") + "#evidence"} className="inline-flex items-center gap-1.5 hover:underline">{body}</a>
            : <span className="inline-flex items-center gap-1.5">{body}</span>}</li>;
        })}
      </ul>
    </div>
  );
}
