// "Why believe this claim?" as a drawer: the claim, how many records stand behind it and how many independent
// studies those really are, the studies one by one, the disagreements with both sides, and every listed record.
// It only prints what v3/evidence.json.gz holds (dig.provenance.summarise). Every string from the file is rendered
// as text; a link is rendered only for an https source URL.
import { X } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { conflictLabel, countSentence, plural, safeUrl, show, unknownSentence, type ClaimSummary, type Conflict, type ConflictSide, type StudyGroup } from "../lib/dossier";
import { EVIDENCE_NOTE, EVIDENCE_STYLE } from "../lib/style";
import { Pill, ShapeIcon } from "./ui";

const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex='-1'])";

/** A modal drawer from the right edge (full width on a phone). Focus moves in, Tab stays inside, Escape or the
 *  backdrop closes, and focus goes back to the control that opened it. */
export function Drawer({ open, onClose, title, kicker, testid, children }: {
  open: boolean; onClose: () => void; title: ReactNode; kicker?: ReactNode; testid?: string; children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const close = useRef(onClose);
  close.current = onClose;
  const titleId = useId();
  useEffect(() => {
    if (!open) return;
    const panel = ref.current;
    const at = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (!at || !panel?.contains(at)) opener.current = at; // a development double-run must not take the panel for the opener
    panel?.focus();
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close.current(); return; }
      if (e.key !== "Tab" || !panel) return;
      const f = [...panel.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.getClientRects().length > 0);
      if (!f.length) { e.preventDefault(); return; }
      const first = f[0], last = f[f.length - 1], at = document.activeElement;
      if (!panel.contains(at)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && (at === first || at === panel)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("keydown", key, true);
      document.body.style.overflow = overflow;
      const back = opener.current;
      (back && back.isConnected && back !== document.body ? back : document.getElementById("main"))?.focus();
    };
  }, [open]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40 print:static print:bg-white" data-testid={testid && `${testid}-backdrop`}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} data-testid={testid}
        className="flex h-full w-full flex-col bg-white shadow-2xl outline-none sm:max-w-2xl lg:max-w-3xl">
        <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            {kicker && <div className="text-[11px] uppercase tracking-wide text-ink2">{kicker}</div>}
            <h2 id={titleId} className="text-base font-semibold [overflow-wrap:anywhere]">{title}</h2>
          </div>
          <button type="button" onClick={onClose} aria-label="Close"
            className="tap inline-flex shrink-0 items-center gap-1 rounded-md border border-line px-2 py-1 text-xs text-ink2 hover:border-accent hover:text-accent">
            <X size={14} aria-hidden />Close</button>
        </header>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 text-sm [overflow-wrap:anywhere]">{children}</div>
      </div>
    </div>, document.body);
}

/** The same warning the Intelligence pages show for fixture data. */
export const SyntheticBanner = () => (
  <div role="note" data-testid="synthetic-banner" className="rounded-lg border-2 border-amber-400 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-950">
    Synthetic demonstration data, not real biomedical results. The entities, records and numbers shown here are invented test fixtures.
  </div>
);

export function Section({ title, children, testid }: { title: string; children: ReactNode; testid?: string }) {
  return <section data-testid={testid}><h3 className="text-sm font-semibold">{title}</h3><div className="mt-1.5 space-y-1.5">{children}</div></section>;
}

async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  const ta = Object.assign(document.createElement("textarea"), { value: text });
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  if (!ok) throw new Error("copy failed");
}
export function CopyId({ id, what = "id" }: { id: string; what?: string }) {
  const [state, setState] = useState("");
  const click = () => copyText(id).then(() => setState("Copied"), () => setState("Copy failed")).then(() => setTimeout(() => setState(""), 2500));
  return (
    <span className="inline-flex items-center gap-2">
      <button type="button" onClick={click} aria-label={`Copy ${what}`} className="tap rounded border border-line px-1.5 py-0.5 text-xs hover:border-accent hover:text-accent">Copy</button>
      <span role="status" className="text-xs text-ink2">{state}</span>
    </span>
  );
}

const TYPES = ["curated", "statistical", "text_mined", "predicted"];
const TH = "px-2 py-1.5 text-left font-medium", TD = "px-2 py-1.5 align-top";

function Group({ g, c, n }: { g: StudyGroup; c: ClaimSummary; n: number }) {
  const out = g.status !== "supporting";
  const why = c.retracted.filter((r) => (r.independence_group ? r.independence_group === g.id : g.evidence_ids.includes(r.evidence_id)));
  const reason = (r: ClaimSummary["retracted"][number]) => (r.reason === "record" ? `marked ${show(r.review_status)}`
    : r.reason === "same_study_retracted" ? `relays a study that another record marks as retracted (its own review status: ${show(r.review_status)})`
      : show(r.reason).replace(/_/g, " "));
  return (
    <li data-testid="study-group" data-status={g.status} className={`rounded-lg border px-3 py-2 ${out ? "border-amber-300 bg-amber-50" : "border-line bg-panel/60"}`}>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-medium">Study {n}</span>
        {g.repeated_citation && <Pill>repeated citation</Pill>}
        {g.basis === "unknown" && <Pill tone="warn">unknown basis</Pill>}
        {out && <Pill tone="warn">{g.status}: not counted as support</Pill>}
      </div>
      <dl className={`mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs ${out ? "line-through decoration-ink2/70" : ""}`}>
        <dt className="text-ink2">Identifiers</dt><dd>{g.basis === "unknown" ? "unknown (the record gives no publication or study identifier)" : show(g.identifiers)}</dd>
        <dt className="text-ink2">Grouped by</dt><dd>{g.basis === "identifier" ? "shared identifier" : g.basis === "declared" ? "declared by the source" : "unknown"}</dd>
        <dt className="text-ink2">Relayed by</dt><dd>{plural(g.sources.length, "database")}: {show(g.sources)}</dd>
        <dt className="text-ink2">Records</dt><dd>{g.n_records} listed, {g.n_support} counted as support</dd>
        <dt className="text-ink2">Evidence type</dt><dd>{g.evidence_types.map((t) => EVIDENCE_STYLE[t]?.label ?? t).join(", ") || "unknown"}</dd>
        <dt className="text-ink2">Direction</dt><dd>{show(g.directions)}</dd>
      </dl>
      {g.repeated_citation && <p className="mt-1 text-xs text-ink2">One study that arrives through {plural(g.sources.length, "database")}. It is counted once.</p>}
      {out && <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs" data-testid="retracted-reasons">
        {why.map((r) => <li key={r.evidence_id}>Record {show(r.record_id)} from {show(r.source)}: {reason(r)}.</li>)}
        {!why.length && <li>The reason is unknown.</li>}
      </ul>}
    </li>
  );
}

const SIDE_ROWS: [keyof ConflictSide, string][] = [["direction", "Direction"], ["population", "Population"], ["tissue", "Tissue"], ["measurement", "Measurement"], ["sources", "Relayed by"]];
function ConflictBlock({ x, groupNo }: { x: Conflict; groupNo: Map<string, number> }) {
  const side = (s: ConflictSide) => (groupNo.has(s.group) ? `Study ${groupNo.get(s.group)}` : "Study");
  const sameStudy = x.a.group === x.b.group;
  return (
    <li data-testid="conflict" data-kind={x.kind} className="rounded-lg border border-line px-3 py-2">
      <div className="font-medium" data-testid="conflict-label">{conflictLabel(x.kind)}</div>
      <table className="mt-1 w-full table-fixed border-collapse text-xs">
        <caption className="sr-only">Both sides of the disagreement, with their context</caption>
        <thead><tr className="border-b border-line text-ink2">
          <th scope="col" className="w-[26%] py-1 pr-2 text-left font-medium"><span className="sr-only">Field</span></th>
          <th scope="col" className="py-1 pr-2 text-left font-medium">{side(x.a)}{sameStudy && ", first record"}</th>
          <th scope="col" className="py-1 text-left font-medium">{side(x.b)}{sameStudy && ", other record"}</th>
        </tr></thead>
        <tbody>
          {SIDE_ROWS.map(([k, label]) => {
            const differs = x.differs_in.includes(k), unknown = x.unknown_in.includes(k);
            return (
              <tr key={k} className="border-b border-line/60 last:border-0" data-field={k}>
                <th scope="row" className="py-1 pr-2 text-left align-top font-normal text-ink2">{label}{differs && <span className="block text-ink">differs</span>}{unknown && <span className="block text-ink">unknown</span>}</th>
                <td className="py-1 pr-2 align-top" data-side="a">{show(x.a[k])}</td>
                <td className="py-1 align-top" data-side="b">{show(x.b[k])}</td>
              </tr>);
          })}
        </tbody>
      </table>
      <p className="mt-1 text-xs text-ink2">Same context: {show(x.same_context)}. Same study: {show(x.same_study)}.</p>
    </li>
  );
}

function Records({ c, groupNo }: { c: ClaimSummary; groupNo: Map<string, number> }) {
  const eff = (e: ClaimSummary["evidence"][number]["effect"]) => (e === "unknown" || !e ? "unknown"
    : [e.value, e.unit, e.direction].every((v) => show(v) === "unknown") ? "unknown" : `value ${show(e.value)}; unit ${show(e.unit)}; direction ${show(e.direction)}`);
  const unc = (u: ClaimSummary["evidence"][number]["uncertainty"]) => (u === "unknown" || !u ? "unknown"
    : [u.kind, u.lo, u.hi, u.se].every((v) => show(v) === "unknown") ? "unknown" : `${show(u.kind)}: low ${show(u.lo)}, high ${show(u.hi)}, standard error ${show(u.se)}`);
  return (
    <div className="overflow-x-auto rounded-lg border border-line" tabIndex={0} role="group" aria-label="All listed evidence records; scrolls sideways on a narrow screen">
      <table className="w-full min-w-[88rem] border-collapse text-xs" data-testid="evidence-records">
        <caption className="sr-only">All listed evidence records for this claim</caption>
        <thead className="bg-panel text-ink2"><tr>
          {["Record", "Study", "Evidence type", "Original source", "Relayed by", "Publications", "Study identifiers", "Population", "Tissue", "Measurement", "Effect",
            "Uncertainty", "Review status", "Observed", "Made public", "Ingested", "Mapping", "Licence", "Link"].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}
        </tr></thead>
        <tbody>
          {c.evidence.map((e) => {
            const url = safeUrl(e.source_url);
            const out = c.retracted.some((r) => r.evidence_id === e.id);
            return (
              <tr key={e.id} className="border-t border-line" data-record={show(e.record_id)}>
                <th scope="row" className={`${TD} text-left font-normal`}>{show(e.record_id)}{out && <span className="block text-amber-900">not counted as support</span>}</th>
                <td className={TD}>{groupNo.has(e.independence_group) ? `Study ${groupNo.get(e.independence_group)}` : "unknown"}</td>
                <td className={TD}>{EVIDENCE_STYLE[e.evidence_type]?.label ?? show(e.evidence_type)}</td>
                <td className={TD}>{show(e.original_source)}</td>
                <td className={TD}>{show(e.aggregator_chain)}</td>
                <td className={TD}>{show(e.publications)}</td>
                <td className={TD}>{show(e.study_ids)}</td>
                <td className={TD}>{show(e.population)}</td>
                <td className={TD}>{show(e.tissue)}</td>
                <td className={TD}>{show(e.measurement)}</td>
                <td className={TD}>{eff(e.effect)}</td>
                <td className={TD}>{unc(e.uncertainty)}</td>
                <td className={TD}>{show(e.review_status)}</td>
                <td className={TD}>{show(e.observation_date)}</td>
                <td className={TD}>{show(e.public_date)}</td>
                <td className={TD}>{show(e.ingestion_date)}</td>
                <td className={TD}>{show(e.mapping_justification)}{e.mapping_ambiguous === true ? " (ambiguous)" : e.mapping_ambiguous === false ? "" : " (ambiguity unknown)"}</td>
                <td className={TD}>{show(e.license)}</td>
                <td className={TD} data-testid="record-link">{url ? <a className="link" href={url} target="_blank" rel="noopener noreferrer">source record</a> : "no link available"}</td>
              </tr>);
          })}
        </tbody>
      </table>
    </div>
  );
}

export function EvidenceDrawer({ claim: c, open, onClose, synthetic = false }: { claim: ClaimSummary | null; open: boolean; onClose: () => void; synthetic?: boolean }) {
  if (!c) return null;
  const k = c.claim;
  const groupNo = new Map(c.groups.map((g, i) => [g.id, i + 1]));
  const nConflicts = c.conflicts.length;
  return (
    <Drawer open={open} onClose={onClose} title={c.title || `${k.subject} ${k.predicate} ${k.object}`} kicker="Evidence for one claim" testid="evidence-drawer">
      {synthetic && <SyntheticBanner />}
      <Section title="Claim" testid="ev-claim">
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5">
          <dt className="text-ink2">Subject</dt><dd>{show(k.subject)}</dd>
          <dt className="text-ink2">Predicate</dt><dd>{show(k.predicate)}</dd>
          <dt className="text-ink2">Object</dt><dd>{show(k.object)}</dd>
          <dt className="text-ink2">Context</dt><dd>{show(k.context)}</dd>
          <dt className="text-ink2">Version</dt><dd>{show(k.version)}</dd>
          <dt className="text-ink2">Claim id</dt><dd className="flex flex-wrap items-center gap-2"><code className="text-xs">{k.id}</code><CopyId id={k.id} what="claim id" /></dd>
        </dl>
      </Section>
      <Section title="How much stands behind it" testid="ev-counts">
        <p data-testid="count-sentence" className="font-medium">{countSentence(c)}</p>
        <p data-testid="unknown-sentence">{unknownSentence(c)}</p>
        {c.records_listed !== c.records && <p>{plural(c.records_listed, "record")} {c.records_listed === 1 ? "is" : "are"} listed below; {c.records} {c.records === 1 ? "counts" : "count"} as
          support. Retracted and withdrawn records are listed but not counted.</p>}
        <p className="text-xs text-ink2">A study relayed by several databases is one study, not several. Identifiers are matched as text, so the number of independent studies is an upper bound.</p>
      </Section>
      <Section title="By evidence type" testid="ev-types">
        <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {TYPES.map((t) => {
            const n = c.by_evidence_type?.[t], st = EVIDENCE_STYLE[t];
            return (
              <li key={t} data-type={t} className="rounded-lg border border-line px-2.5 py-2" title={EVIDENCE_NOTE[t]}>
                <div className="flex items-center gap-1.5 text-xs font-medium"><ShapeIcon shape={st.shape} size={10} />{st.label}</div>
                <div className="tabular mt-0.5 text-lg font-semibold leading-tight">{n ? n.records : "unknown"}</div>
                <div className="text-xs text-ink2">{n ? <>{n.records === 1 ? "record" : "records"}; {plural(n.independent_groups, "independent study", "independent studies")}; {n.groups_with_unknown_basis} of unknown basis</> : "unknown"}</div>
              </li>);
          })}
        </ul>
        <p className="text-xs text-ink2">The four types are kept apart and are not added up: a prediction is not a curated record. A study relayed under two types appears in both cells.</p>
      </Section>
      <Section title={`Studies (${c.groups.length})`} testid="ev-groups">
        {c.groups.length ? <ol className="space-y-2">{c.groups.map((g, i) => <Group key={g.id} g={g} c={c} n={i + 1} />)}</ol> : <p>No study is listed.</p>}
      </Section>
      <Section title={`Disagreements (${nConflicts})`} testid="ev-conflicts">
        {nConflicts ? <ul className="space-y-2">{c.conflicts.map((x, i) => <ConflictBlock key={i} x={x} groupNo={groupNo} />)}</ul>
          : <p>No two listed records point in opposite directions.</p>}
      </Section>
      <Section title="Mapping" testid="ev-mapping">
        <p>{plural(c.ambiguous_mappings, "record")} with an ambiguous mapping (the source identifier could mean more than one entity).</p>
        <p>{plural(c.mappings_unknown, "record")} whose mapping is unknown (the source does not say how the identifier was matched).</p>
      </Section>
      <Section title="Source links" testid="ev-links">
        <p>{c.missing_source_url === 0 ? "Every listed record has a source link." : `${plural(c.missing_source_url, "record")}: no link available. No link is made up for ${c.missing_source_url === 1 ? "it" : "them"}.`}</p>
      </Section>
      <Section title="Withheld records" testid="ev-withheld">
        <p>{plural(c.local_only_withheld, "record")} from local-only sources withheld.{" "}
          {c.local_only_withheld > 0 ? "They are not shown in this public view and are not in any count above, because their licences do not allow redistribution."
            : "Records from sources that may not be redistributed would be counted here and not shown in this public view."}</p>
      </Section>
      <Section title={`All listed records (${c.evidence.length})`} testid="ev-records">
        {c.evidence.length ? <Records c={c} groupNo={groupNo} /> : <p>No record is listed.</p>}
      </Section>
      {c.notes?.length > 0 && <Section title="Notes" testid="ev-notes">
        <ul className="list-disc space-y-0.5 pl-4 text-xs text-ink2">{c.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
      </Section>}
      <p className="text-xs text-ink2">Research tool, not for clinical decision-making.</p>
    </Drawer>
  );
}
