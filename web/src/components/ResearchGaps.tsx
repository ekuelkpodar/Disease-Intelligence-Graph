// Research gaps on the Attention page: where the similarity layers hold data and how much has been published, by
// disease family. It counts and lists; it computes no "gap score" and ranks nothing. Publication attention (papers) and
// evidence coverage (layers) stay in separate, labelled groups of columns. Every count opens the diseases behind it.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ErrorBox, Loading, Panel, useAsync } from "./ui";
import { NotFound } from "../lib/data";
import {
  ALL, binText, coverageRule, describeSel, gapModel, loadGaps, medianPapers, parseSel, rowsFor, selKey, withoutText,
  type GapModel, type GapsFile, type Selection,
} from "../lib/gaps";
import { entityHref, setParams, useRoute } from "../lib/router";
import { fmt, pct, SEQ } from "../lib/style";
import type { V4Diseases } from "../lib/v4";

const STEP = 50;
const TH = "px-3 py-1.5 text-left font-medium";
const TD = "px-3 py-1.5 align-top";
const famText = (f: string) => (f === ALL ? "All diseases" : f.replace(/_/g, " "));
/** Light steps of the sequential ramp only, so the dark text in a cell keeps its contrast; the share is also written. */
const shade = (share: number) => SEQ[Math.max(0, Math.min(6, Math.round(share * 6)))];
const ABSENT: Record<string, string> = { absent: "no input", unknown: "not known: no input, or nothing above the table threshold" };

const Scroll = ({ label, children, min }: { label: string; children: ReactNode; min: string }) => (
  <div className="overflow-x-auto" tabIndex={0} role="group" aria-label={`${label}; scrolls sideways on a narrow screen`}>
    <div className={min}>{children}</div>
  </div>
);

export default function ResearchGaps() {
  const { data, error, retry } = useAsync(loadGaps, []);
  return (
    <section aria-labelledby="gaps-h" data-testid="research-gaps" className="space-y-4">
      <h2 id="gaps-h" className="text-xl font-semibold tracking-tight">Research gaps: coverage and attention</h2>
      {error instanceof NotFound ? (
        <p role="status" data-testid="gaps-status" className="rounded-lg border border-dashed border-line p-5 text-sm text-ink2">
          The research-gaps file is not part of this build of the site, so this section cannot be shown.</p>)
        : error ? <ErrorBox error={error} retry={retry} what="the research-gaps file" />
        : !data ? <Loading what="research gaps" />
        : data.mismatch ? (
          <p role="status" data-testid="gaps-refused" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
            {data.mismatch} Its rows cannot be matched to the diseases of this build, so no number is given.</p>)
        : <Gaps g={data.g} d={data.d} />}
    </section>
  );
}

function Gaps({ g, d }: { g: GapsFile; d: V4Diseases }) {
  const { params } = useRoute();
  const m = useMemo(() => gapModel(g, d), [g, d]);
  const grouped = params.get("gfam") !== "0";
  const rule = coverageRule(m, params.get("gcov"));
  const binRaw = params.get("gbin");
  const binFilter = m.bin && binRaw !== null && /^\d+$/.test(binRaw) && Number(binRaw) < m.bins.length ? Number(binRaw) : null;
  const sel = parseSel(params.get("gsel"));
  const families = grouped ? m.families : [ALL];
  const att = g.attention.status === "available" ? g.attention : null;
  const without = withoutText(m, rule);
  const recordsRef = useRef<HTMLDivElement>(null);
  const [jump, setJump] = useState(0);
  useEffect(() => { if (jump) { recordsRef.current?.scrollIntoView({ block: "nearest" }); recordsRef.current?.focus({ preventScroll: true }); } }, [jump]);
  const open = (s: Selection) => { setParams({ gsel: selKey(s) }); setJump((x) => x + 1); };

  /** A count that opens its records. Zero opens nothing, so it is plain text. */
  const count = (s: Selection, dark = false) => {
    const rows = rowsFor(m, s, rule, binFilter);
    if (rows === null) return <span className="text-ink2">not available</span>;
    if (!rows.length) return <span className="tabular" data-sel={selKey(s)}>0</span>;
    const on = sel !== null && selKey(sel) === selKey(s);
    return (
      <button type="button" data-sel={selKey(s)} aria-pressed={on} onClick={() => open(s)}
        aria-label={`${fmt(rows.length)} diseases (${describeSel(m, s, rule, binFilter)}): list them`}
        className={`tap tabular cursor-pointer underline underline-offset-2 ${dark ? "text-ink" : "text-accent"} ${on ? "font-semibold decoration-2" : ""}`}>{fmt(rows.length)}</button>
    );
  };

  return (
    <div className="space-y-4" data-gaps-ready="1">
      {g.synthetic && (
        <div role="note" data-testid="gaps-synthetic-banner" className="rounded-lg border-2 border-amber-400 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-950">
          Synthetic demonstration data, not real biomedical results. The diseases and counts in this section are invented test fixtures.
        </div>
      )}
      <p className="max-w-3xl text-sm text-ink2" data-testid="gaps-reading">{g.reading}</p>
      <div role="note" className="max-w-3xl rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">
        <p><strong>Few papers is not proof of novelty.</strong></p>
        <p><strong>A layer with data is not evidence strength.</strong></p>
        <p className="mt-1">This section counts diseases. It gives no gap score and ranks nothing, and it is not for clinical decisions.</p>
      </div>

      <form className="flex flex-wrap items-end gap-x-5 gap-y-3 text-sm" onSubmit={(e) => e.preventDefault()} aria-label="Research gaps: what to show">
        <label className="inline-flex items-center gap-2"><input type="checkbox" checked={grouped} data-testid="gaps-group"
          onChange={(e) => setParams({ gfam: e.target.checked ? null : "0", gsel: null })} />Group rows by disease family</label>
        <label className="block w-full min-w-0 text-xs font-medium text-ink2 sm:w-auto">Coverage means
          <select data-testid="gaps-coverage" value={rule} onChange={(e) => setParams({ gcov: e.target.value === "any" ? null : e.target.value })}
            className="mt-1 block w-full max-w-full rounded-lg border border-ink2/40 bg-white px-2 py-1.5 text-sm font-normal text-ink sm:w-auto">
            <optgroup label="Biological layers">
              <option value="any">at least one biological layer has data</option>
              <option value="all">every biological layer has data</option>
            </optgroup>
            <optgroup label="A single layer">
              {m.layers.map((la) => <option key={la.key} value={la.key}>{la.label} ({la.class})</option>)}
            </optgroup>
          </select>
        </label>
        {att && (
          <label className="block w-full min-w-0 text-xs font-medium text-ink2 sm:w-auto">Papers (filters the family table)
            <select data-testid="gaps-bin" value={binFilter ?? ""} onChange={(e) => setParams({ gbin: e.target.value === "" ? null : e.target.value })}
              className="mt-1 block w-full max-w-full rounded-lg border border-ink2/40 bg-white px-2 py-1.5 text-sm font-normal text-ink sm:w-auto">
              <option value="">any number of papers</option>
              {m.bins.map((b, k) => <option key={b} value={k}>{k === 0 ? b : `${b} papers`}</option>)}
            </select>
          </label>
        )}
      </form>
      {m.bio.length === 0 && <p role="status" className="text-sm text-ink2">This build has no biological layer, so no disease can have biological coverage.</p>}
      {!att && g.attention.status === "not available" && (
        <p role="status" data-testid="gaps-no-attention" className="rounded-lg border border-line bg-panel px-3 py-2 text-sm">
          Publication attention is not available in this build: {g.attention.reason}. No paper count is shown or assumed.</p>
      )}

      <Panel title={att ? "Diseases by family and number of papers" : "Diseases by family"}
        subtitle={<>Each cell: the number of diseases, then how many of them are {without}. Shading shows that share (darker = larger); the same share is written in the cell.
          {att && " “No mapped count” is its own column: it is a mapping gap, not zero papers."}</>}>
        <Scroll label="Diseases by family and number of papers" min={att ? "min-w-[860px]" : "min-w-[360px]"}>
          <table className="w-full text-xs" data-testid="gaps-matrix">
            <caption className="sr-only">Number of diseases by {grouped ? "disease family" : "all diseases"} and paper-count group, with the share {without}</caption>
            <thead className="bg-panel text-ink2">
              {att && <tr><td className={TH} /><th scope="colgroup" colSpan={m.bins.length} className={TH}>Publication attention: papers mentioning the disease</th><td className={TH} /></tr>}
              <tr>
                <th scope="col" className={TH}>{grouped ? "Family" : "Group"}</th>
                {m.bins.map((b, k) => <th key={b} scope="col" data-bin={k} className={`${TH} ${binFilter === k ? "text-ink underline" : ""}`}>{b}{binFilter === k && <span className="sr-only"> (the selected filter)</span>}</th>)}
                <th scope="col" className={TH}>All diseases</th>
              </tr>
            </thead>
            <tbody>
              {families.map((f) => (
                <tr key={f} className="border-t border-line" data-family={f}>
                  <th scope="row" className={`${TD} text-left font-medium`}>{famText(f)}</th>
                  {[...m.bins.map((_, k) => [`bin:${k}`, `binx:${k}`]), ["tot", "totx"]].map(([all, x]) => {
                    const n = rowsFor(m, { kind: all, family: f }, rule, null)?.length ?? 0;
                    const nx = rowsFor(m, { kind: x, family: f }, rule, null)?.length ?? 0;
                    return (
                      <td key={all} className={`${TD} text-ink`} data-cell={all} style={n ? { background: shade(nx / n) } : undefined}>
                        <div className="text-sm font-medium">{count({ kind: all, family: f }, true)}</div>
                        {n > 0 && <div className="whitespace-nowrap">{count({ kind: x, family: f }, true)} without ({pct(nx / n)})</div>}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
        <p className="border-t border-line px-3 py-2 text-xs text-ink2">“Without” here means {without}. The denominator of every share is the number of diseases in the same cell. Paper groups are fixed powers of ten.</p>
      </Panel>

      <Panel title={grouped ? "By disease family" : "All diseases"}
        subtitle={<span data-testid="gaps-table-scope">{binFilter === null ? "Every count is out of the row's “Diseases”, the denominator." : `Only diseases with ${binText(m, binFilter)}: every count, and the denominator “Diseases”, is within that group.`} Select a count to list the diseases behind it.</span>}>
        <Scroll label="Coverage and attention by family" min="min-w-[760px]">
          <table className="w-full text-xs" data-testid="gaps-families">
            <caption className="sr-only">Per family: diseases, evidence coverage by layer, and publication attention, in separate column groups</caption>
            <thead className="bg-panel text-ink2">
              <tr>
                <td className={TH} colSpan={2} />
                <th scope="colgroup" colSpan={2 + m.layers.length} className={`${TH} border-l border-line`}>Evidence coverage: diseases with data in a layer (not evidence strength)</th>
                {att && <th scope="colgroup" colSpan={2} className={`${TH} border-l border-line`}>Publication attention (not novelty)</th>}
              </tr>
              <tr>
                <th scope="col" className={TH}>{grouped ? "Family" : "Group"}</th>
                <th scope="col" className={TH}>Diseases (denominator)</th>
                <th scope="col" className={`${TH} border-l border-line`}>No biological layer</th>
                <th scope="col" className={TH}>All biological layers</th>
                {m.layers.map((la) => <th key={la.key} scope="col" className={TH}>{la.label}<div className="font-normal">{la.class}</div></th>)}
                {att && <th scope="col" className={`${TH} border-l border-line`}>No mapped paper count</th>}
                {att && <th scope="col" className={TH}>Median papers (counted only)</th>}
              </tr>
            </thead>
            <tbody>
              {families.map((f) => {
                const counted = rowsFor(m, { kind: "counted", family: f }, rule, binFilter) ?? [];
                const med = medianPapers(m, counted);
                return (
                  <tr key={f} className="border-t border-line" data-family={f}>
                    <th scope="row" className={`${TD} text-left font-medium`}>{famText(f)}</th>
                    <td className={TD}>{count({ kind: "n", family: f })}</td>
                    <td className={`${TD} border-l border-line`}>{count({ kind: "nobio", family: f })}</td>
                    <td className={TD}>{count({ kind: "allbio", family: f })}</td>
                    {m.layers.map((la) => <td key={la.key} className={TD}>{count({ kind: `L:${la.key}`, family: f })}</td>)}
                    {att && <td className={`${TD} border-l border-line`}>{count({ kind: "nopap", family: f })}</td>}
                    {att && <td className={`${TD} tabular`} data-cell="median">{med === null ? "none counted" : <>{fmt(med, Number.isInteger(med) ? 0 : 1)} <span className="text-ink2">(median of the</span> {count({ kind: "counted", family: f })} <span className="text-ink2">counted)</span></>}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Scroll>
      </Panel>

      <div ref={recordsRef} tabIndex={-1} className="outline-none">
        {sel ? <Records m={m} d={d} sel={sel} title={describeSel(m, sel, rule, binFilter)} rows={rowsFor(m, sel, rule, binFilter)} />
          : <p className="text-sm text-ink2" data-testid="gap-records-empty">Select any count above to list the diseases behind it.</p>}
      </div>

      <section aria-labelledby="gaps-na" data-testid="gaps-not-available" className="rounded-lg border border-line bg-panel px-4 py-3 text-sm">
        <h3 id="gaps-na" className="font-semibold">Not available in this build</h3>
        <ul className="mt-1 list-disc space-y-1 pl-5">
          {g.not_available.map((x) => <li key={x.what}><strong>{x.what.charAt(0).toUpperCase() + x.what.slice(1)}</strong>: {x.reason}.</li>)}
          {!att && g.attention.status === "not available" && <li><strong>Publication attention</strong>: {g.attention.reason}.</li>}
        </ul>
        <p className="mt-1 text-xs text-ink2">Nothing is shown in their place.</p>
      </section>

      <details className="max-w-3xl text-sm" data-testid="gaps-meaning">
        <summary className="tap cursor-pointer font-medium text-ink hover:text-accent">What these numbers mean</summary>
        <div className="mt-2 space-y-3">
          <div>
            <h3 className="font-semibold">Denominators</h3>
            <p>The file holds {fmt(m.n)} diseases. A family's denominator is the number of its diseases, shown in every row
              (families come from the {m.familySource}; a disease without one is “uncategorised”).
              {att && <> Of {fmt(att.denominators.diseases)} diseases, {fmt(att.denominators.with_a_mapped_count)} have a mapped paper count and{" "}
                {fmt(att.denominators.no_mapped_count)} have none ({fmt(att.denominators.not_in_attention_table)} of those are not in the attention table at all);{" "}
                {fmt(att.denominators.count_shared_with_another_disease)} share their count with another disease class.</>}</p>
          </div>
          {att && (
            <div>
              <h3 className="font-semibold">“No mapped count” and mapping losses</h3>
              <ul className="list-disc space-y-1 pl-5">{att.notes.map((t) => <li key={t}>{t}</li>)}</ul>
              <p className="mt-1 text-xs text-ink2">Source of the counts: {att.source}. The median is taken over diseases with a mapped count only.</p>
            </div>
          )}
          <div>
            <h3 className="font-semibold">What a layer without data means</h3>
            <ul className="list-disc space-y-1 pl-5">
              {m.layers.map((la) => <li key={la.key}><strong>{la.label}</strong> ({la.class}; {fmt(la.with_data)} of {fmt(m.n)} diseases have data): a disease without data means {ABSENT[la.absent_means] ?? la.absent_means}.</li>)}
            </ul>
          </div>
          <div>
            <h3 className="font-semibold">Thresholds</h3>
            <p>Paper groups are powers of ten and fixed: {m.bins.length ? m.bins.join("; ") : "none in this build"}. They were not chosen after looking at the counts.
              “Data in a layer” means the layer holds any input for the disease, whatever its amount or quality.</p>
          </div>
        </div>
      </details>
    </div>
  );
}

function Records({ m, d, sel, title, rows }: { m: GapModel; d: V4Diseases; sel: Selection; title: string; rows: number[] | null }) {
  const [shown, setShown] = useState(STEP);
  useEffect(() => { setShown(STEP); }, [sel.kind, sel.family]);
  const close = <button type="button" className="shrink-0 rounded-md border border-line px-2 py-1 text-xs text-ink2 hover:border-accent hover:text-accent" onClick={() => setParams({ gsel: null })}>Close list</button>;
  if (rows === null) return <Panel title="Diseases behind this number" actions={close}><p role="status" className="p-3 text-sm text-ink2" data-testid="gap-records-none">This build has no such count, so there is nothing to list.</p></Panel>;
  const page = rows.slice(0, shown);
  return (
    <Panel title="Diseases behind this number" actions={close}
      subtitle={<span data-testid="gap-records-title"><span data-testid="gap-records-total">{fmt(rows.length)}</span> {rows.length === 1 ? "disease" : "diseases"} ({title}). Showing {fmt(page.length)}.</span>}>
      <Scroll label="Diseases behind this number" min="min-w-[640px]">
        <table className="w-full text-xs" data-testid="gap-records" data-total={rows.length}>
          <caption className="sr-only">The diseases counted: {title}</caption>
          <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Disease</th><th scope="col" className={TH}>Family</th>
            {m.papers && <th scope="col" className={TH}>Papers (attention)</th>}<th scope="col" className={TH}>Layers with data (coverage)</th></tr></thead>
          <tbody>
            {page.map((i) => {
              const with_ = m.layers.filter((la) => la.has.charCodeAt(i) === 49);
              return (
                <tr key={i} className="border-t border-line" data-row={d.ids[i]}>
                  <th scope="row" className={`${TD} text-left font-medium`}><a className="link" href={entityHref(d.ids[i])}>{d.names[i]}</a> <span className="font-normal text-ink2">{d.ids[i]}</span></th>
                  <td className={TD}>{famText(m.fam[i])}</td>
                  {m.papers && <td className={`${TD} tabular`} data-cell="papers">{m.papers[i] > 0 ? fmt(m.papers[i]) : "no mapped count"}</td>}
                  <td className={TD} data-cell="layers">{with_.length ? with_.map((la) => la.label).join(", ") : "none"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Scroll>
      {rows.length > shown && (
        <p className="border-t border-line px-3 py-2 text-xs">
          <button type="button" className="tap link" data-testid="gap-records-more" onClick={() => setShown((x) => x + STEP)}>Show {fmt(Math.min(STEP, rows.length - shown))} more</button>
          <span className="ml-2 text-ink2">{fmt(rows.length - shown)} not shown yet</span>
        </p>
      )}
    </Panel>
  );
}
