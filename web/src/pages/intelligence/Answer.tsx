// Answer view: one question, read by fixed rules, answered from the v4 files this section already loads (lib/answer.ts,
// the browser side of dig/assist/answer.py, schema dig-answer/1). No model is called and nothing is sent anywhere: the
// question lives in the URL (?q=) and nowhere else. Every string of the record is rendered as text. A question about a
// patient, a dose, a treatment or a diagnosis is declined before any data is read.
import { MessageCircleQuestion } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { ErrorBox, Loading, Panel, Pill, useAsync } from "../../components/ui";
import { answerFrom, browserDeps, checkCitations, interpret, NeedsLayers, reask, type Answer as AnswerRecord, type BrowserData, type EvidenceRecord } from "../../lib/answer";
import { downloadText } from "../../lib/csv";
import { entityHref, href, setParams, useRoute } from "../../lib/router";
import { isSemantic, v4CompareData, v4Diseases } from "../../lib/v4";
import { Examples, exampleRows, LayerEvidence, Scroll, TD, TH, type ViewProps } from "./common";

export const ANSWER_VIEW = {
  icon: MessageCircleQuestion, id: "answer" as string | null, label: "Answer view",
  what: "Ask how two diseases compare, what is similar to a disease, or what this build holds about one. Fixed rules read the question and list the evidence for and against, with its limits. No model writes the answer.",
};

const KIND_TEXT: Record<string, string> = {
  compare: "A comparison of two diseases, layer by layer.", similar: "A request for the diseases nearest to one disease in the similarity layers.",
  about: "A request for what this build holds about one disease.", unsupported: "Not a question this view answers.",
};
const REASON_TEXT: Record<string, string> = {
  patient: "It is about a particular person.", dosing: "It asks about a dose or a schedule.", treatment_advice: "It asks for treatment advice.",
  diagnosis: "It asks for a diagnosis.", unrecognised: "It matches none of the question forms below.",
};
const STATUS_TEXT: Record<string, string> = {
  answered: "Answered from the data of this build", needs_clarification: "Stopped: a name in the question fits more than one disease",
  abstained: "No answer given",
};
const CONTRARY_TEXT: Record<string, string> = { found: "Found", none_found: "None found among the layers measured", unassessed: "Not assessed" };
const MATCH_TEXT: Record<string, string> = {
  identifier: "identifier", name: "exact name", symbol: "symbol", synonym: "synonym", normalised: "same words", keyword: "words within the name", partial: "some words only",
};
const FIELD = "block w-full rounded-lg border border-ink2/40 bg-white px-3 py-2 text-sm text-ink outline-none focus:border-accent focus:ring-4 focus:ring-accent/15";
const BTN = "tap rounded-md border border-line px-2.5 py-1 text-xs text-ink hover:border-accent hover:text-accent";
const NO_DATA: BrowserData = { ids: [], names: [], cats: [], cat: [], source: null, layers: null, digest: null, pairsOf: () => null };

function Record({ r }: { r: EvidenceRecord }) {
  return (
    <li className="px-4 py-3" data-ref={r.ref} data-evidence={r.evidence_type}>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink2">
        <span className="tabular font-medium text-ink">{r.rank}.</span>
        <LayerEvidence ev={r.evidence_type} />
        <span>{r.source}{r.source_version ? `, version ${r.source_version}` : ", version not stated"}</span>
        {r.label === "hypothesis" && <Pill tone="warn">hypothesis, not a finding</Pill>}
        <code className="break-all text-[11px]">{r.ref}</code>
      </p>
      <p className="mt-1 break-words text-sm" data-testid="says">{r.says}</p>
      {r.flags.includes("instruction_like_text") && (
        <p role="note" data-testid="instruction-note" className="mt-1 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-950">
          This text looks like an instruction. It is shown as data and was not followed.</p>
      )}
    </li>
  );
}

export default function Answer({ reg }: ViewProps) {
  const { params } = useRoute();
  const q = params.get("q") ?? "";
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]);
  const [copied, setCopied] = useState(false);
  const moveFocus = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);

  const semantic = reg.layers.filter((l) => isSemantic(l.key));
  const keys = useMemo(() => [...(semantic[0] ? [semantic[0].key] : []), ...reg.layers.filter((l) => !isSemantic(l.key)).map((l) => l.key)], [reg]); // eslint-disable-line react-hooks/exhaustive-deps
  // the disease list is what the examples and name matching read; layer files are fetched only when a question needs them
  const dis = useAsync(v4Diseases, []);
  const load = useAsync(async (): Promise<AnswerRecord | null> => {
    if (!q.trim()) return null;
    if (interpret(q).kind === "unsupported") return answerFrom(q, browserDeps(NO_DATA));           // declined before any data is read
    const d = await v4Diseases();
    const base: BrowserData = { ...NO_DATA, ids: d.ids, names: d.names, cats: d.cats, cat: d.cat, source: reg.source ?? null };
    try { return answerFrom(q, browserDeps(base)); } catch (e) { if (!(e instanceof NeedsLayers)) throw e; }
    const all = await v4CompareData(reg, keys);
    if (all.stale) throw new Error(all.stale);
    return answerFrom(q, browserDeps({ ...base, layers: all.layers, digest: all.digest, pairsOf: (k) => all.pairs[k] ?? null,
      pairCounts: Object.fromEntries(reg.layers.map((l) => [l.key, l.pairs])) }));
  }, [q, reg]);

  // a statement is shown only when every reference it gives is a record of this answer
  const view = useMemo(() => {
    const rec = load.data;
    if (!rec) return null;
    const check = checkCitations(rec.statements, [...rec.evidence, ...rec.contrary.records]);
    const statements = rec.statements.filter((_, i) => check.statements[i].keep);
    const withheld = rec.statements.length - statements.length;
    const limitations = [...rec.limitations,
      ...(withheld ? [`${withheld} statement${withheld === 1 ? "" : "s"} withheld: ${withheld === 1 ? "its reference" : "their references"} could not be verified.`] : []),
      ...(reg.synthetic ? ["SYNTHETIC FIXTURE DATA: not a result."] : [])];
    return { rec: { ...rec, statements, limitations }, withheld };
  }, [load.data, reg]);
  useEffect(() => { if (view && moveFocus.current) { moveFocus.current = false; heading.current?.focus(); } }, [view]);

  const ask = (question: string) => { moveFocus.current = true; setText(question); setParams({ q: question.trim() || null }, false); };
  const submit = (e: FormEvent) => { e.preventDefault(); ask(text); };
  const examples = useMemo(() => {
    const d = dis.data;
    if (!d) return [];
    const [a, b] = exampleRows(d, () => true);
    if (a === undefined) return [];
    const out = [`What is known about ${d.names[a]}?`, `What is similar to ${d.names[a]}?`, ...(b !== undefined ? [`Compare ${d.names[a]} and ${d.names[b]}`] : [])];
    return out.filter((x) => interpret(x).kind !== "unsupported");
  }, [dis.data]);

  const rec = view?.rec ?? null;
  const json = () => JSON.stringify(rec, null, 1);
  const copy = () => { void navigator.clipboard?.writeText(json()).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }); };

  return (
    <div data-ready="1" className="space-y-4">
      <form onSubmit={submit} className="max-w-3xl" data-testid="answer-form">
        <label className="block text-xs font-medium text-ink2" htmlFor="answer-q">Question</label>
        <div className="mt-1 flex flex-wrap gap-2">
          <input id="answer-q" data-testid="answer-input" type="text" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false}
            placeholder="For example: compare two diseases by name" aria-describedby="answer-help" className={`${FIELD} min-w-0 flex-1`} />
          <button type="submit" data-testid="answer-submit" className="rounded-lg bg-ink px-4 py-2 text-sm font-medium text-white hover:bg-ink/85">Ask</button>
        </div>
        <p id="answer-help" className="mt-1 text-xs text-ink2">Fixed rules read the first 500 characters. The question is kept in this page's address and nowhere else; nothing is sent to a model or a third party.
          Research use only: questions about a patient, a dose, a treatment or a diagnosis are declined.</p>
        <Examples items={examples.map((x) => ({ text: x, onPick: () => ask(x) }))} />
      </form>

      {load.error ? <ErrorBox error={load.error} retry={load.retry} what="the data this answer needs" />
        : q.trim() && !rec ? <Loading what="the answer" />
        : !rec ? null : (
          <div className="space-y-4" data-testid="answer-record" data-status={rec.status} data-kind={rec.interpreted.kind}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <h2 ref={heading} tabIndex={-1} data-testid="answer-status" className="text-lg font-semibold outline-none focus-visible:underline">{STATUS_TEXT[rec.status]}</h2>
              <p className="flex flex-wrap gap-1.5" data-noexport="1">
                <button type="button" className={BTN} data-testid="copy-json" onClick={copy}>{copied ? "JSON copied" : "Copy JSON"}</button>
                <button type="button" className={BTN} data-testid="download-json" onClick={() => downloadText(json(), "answer.json", "application/json")}>Download JSON</button>
              </p>
            </div>

            {rec.abstention && (
              <section data-testid="answer-abstention" data-reason={rec.abstention.reason} aria-label="Why there is no answer" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
                <p className="font-medium" data-testid="abstention-message">{rec.abstention.message}</p>
                <div className="mt-3 grid gap-4 md:grid-cols-2">
                  <div><h3 className="text-xs font-semibold uppercase tracking-wide">This view can answer</h3>
                    <ul className="mt-1 list-disc space-y-1 pl-5" data-testid="can-answer">{rec.abstention.can_answer.map((x) => <li key={x}>{x}</li>)}</ul></div>
                  <div><h3 className="text-xs font-semibold uppercase tracking-wide">It cannot answer</h3>
                    <ul className="mt-1 list-disc space-y-1 pl-5" data-testid="cannot-answer">{rec.abstention.cannot_answer.map((x) => <li key={x}>{x}</li>)}</ul></div>
                </div>
                <h3 className="mt-3 text-xs font-semibold uppercase tracking-wide">Try instead</h3>
                <ul className="mt-1 list-disc space-y-1 pl-5" data-testid="try-instead">
                  {rec.abstention.try_instead.map((x) => <li key={x}>{x}</li>)}
                  {examples.map((x) => <li key={x}><a className="link" href={href("intelligence", "answer", { q: x })} onClick={() => { moveFocus.current = true; }}>{x}</a></li>)}
                  <li><a className="link" href={href("intelligence", "search")}>Find a disease by name</a> or <a className="link" href={href("intelligence", "similarity")}>compare diseases in the Similarity laboratory</a>.</li>
                </ul>
                <p className="mt-3 text-xs">{rec.abstention.research_only}</p>
              </section>
            )}

            <Panel title="How the question was read">
              <dl className="grid gap-x-6 gap-y-2 p-4 text-sm sm:grid-cols-[10rem_1fr]" data-testid="answer-read">
                <dt className="text-ink2">Question read</dt><dd className="break-words" data-testid="question-read">{rec.question || "(empty)"}</dd>
                <dt className="text-ink2">Kind</dt><dd data-testid="kind-text">{KIND_TEXT[rec.interpreted.kind]}{rec.interpreted.reason ? ` ${REASON_TEXT[rec.interpreted.reason] ?? rec.interpreted.reason}` : ""}</dd>
                <dt className="text-ink2">Rule</dt><dd><code data-testid="rule-id">{rec.interpreted.rule}</code></dd>
                <dt className="text-ink2">Names found in it</dt>
                <dd data-testid="mentions">{rec.interpreted.mentions.length ? rec.interpreted.mentions.map((m, i) => <span key={i} className="mr-2 inline-block break-all rounded bg-panel px-1.5 py-0.5">{m}</span>) : "none"}</dd>
              </dl>
            </Panel>

            <Panel title="Entities">
              <div className="space-y-3 p-4 text-sm" data-testid="answer-entities">
                {!rec.entities.length && <p className="text-ink2">No name was looked up.</p>}
                {rec.ambiguity && <p role="status" data-testid="answer-ambiguity" className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-amber-950">
                  This view stopped rather than guess. {rec.ambiguity.ask} {rec.ambiguity.note}</p>}
                {rec.entities.map((e, i) => (
                  <div key={i} data-entity={e.status}>
                    <p><span className="break-all rounded bg-panel px-1.5 py-0.5">{e.mention}</span>{" "}
                      {e.status === "resolved" && e.resolved ? <>is <a className="link font-medium" href={entityHref(e.resolved.id)}>{e.resolved.name ?? e.resolved.id}</a>{" "}
                        <span className="text-xs text-ink2">{e.resolved.id}, matched by {MATCH_TEXT[e.candidates.find((c) => c.close)?.match ?? ""] ?? "name"}</span></>
                        : e.status === "ambiguous" ? "fits more than one disease. Choose the one you mean:" : "was not matched to anything in this build."}</p>
                    {e.status === "ambiguous" && (
                      <ul className="mt-2 flex flex-wrap gap-2" aria-label={`Candidates for ${e.mention}`}>
                        {e.candidates.filter((c) => c.close).map((c) => (
                          <li key={c.id}><button type="button" data-candidate={c.id} onClick={() => ask(reask(rec, e.mention, c.id))}
                            className="rounded-lg border border-line bg-white px-3 py-1.5 text-left text-sm hover:border-accent hover:text-accent">
                            <span className="font-medium">{c.name ?? c.id}</span> <span className="text-xs text-ink2">{c.id} · {MATCH_TEXT[c.match] ?? c.match}</span></button></li>
                        ))}
                      </ul>
                    )}
                    {e.status === "unresolved" && e.candidates.length > 0 && (
                      <p className="mt-1 text-xs text-ink2">Nearest names, none of them chosen: {e.candidates.slice(0, 3).map((c, k) => <span key={c.id}>{k > 0 && "; "}<a className="link" href={entityHref(c.id)}>{c.name ?? c.id}</a> ({c.id})</span>)}.</p>
                    )}
                  </div>
                ))}
              </div>
            </Panel>

            <Panel title="What the data shows">
              <div data-testid="answer-shows">
                <div className="space-y-2 px-4 py-3 text-sm">
                  {rec.status !== "answered" && <p className="text-ink2" data-testid="nothing-shown">Nothing is shown: {rec.status === "abstained" ? "no answer was given" : "the question has to be settled first"}, so no evidence was read and no conclusion is drawn.</p>}
                  {rec.statements.map((s, i) => (
                    <p key={i} data-testid="answer-statement">{s.text} <span className="text-xs text-ink2">Observation; rests on {s.refs.map((x, k) => <span key={x}>{k > 0 && ", "}<code className="text-[11px]">{x}</code></span>)}.</span></p>
                  ))}
                  {view!.withheld > 0 && <p role="status" data-testid="answer-withheld" className="rounded border border-amber-200 bg-amber-50 px-2 py-1 text-amber-950">
                    {view!.withheld} statement{view!.withheld === 1 ? "" : "s"} withheld: {view!.withheld === 1 ? "its reference" : "their references"} could not be verified.</p>}
                </div>
                {rec.evidence.length > 0 && <ol className="divide-y divide-line border-t border-line" data-testid="answer-evidence" aria-label="Evidence records, in rank order">{rec.evidence.map((r) => <Record key={r.ref} r={r} />)}</ol>}
                {rec.status === "answered" && !rec.evidence.length && <p className="border-t border-line px-4 py-3 text-sm text-ink2" data-testid="no-evidence">No record is at or above the line that counts as evidence here. See the next section.</p>}
              </div>
            </Panel>

            <Panel title="Evidence against or weak">
              <div data-testid="answer-contrary" data-status={rec.contrary.status}>
                <p className="px-4 py-3 text-sm"><span className="font-medium" data-testid="contrary-state">{CONTRARY_TEXT[rec.contrary.status]}.</span> {rec.contrary.note}
                  {rec.contrary.status !== "found" && " An empty list here is never a finding of safety or of no relationship."}</p>
                {rec.contrary.records.length > 0 && <ol className="divide-y divide-line border-t border-line" aria-label="Records that are weak or point the other way">{rec.contrary.records.map((r) => <Record key={r.ref} r={r} />)}</ol>}
              </div>
            </Panel>

            <Panel title="Limitations">
              <ul className="list-disc space-y-1 py-3 pl-9 pr-4 text-sm" data-testid="answer-limitations">
                {rec.limitations.map((x, i) => <li key={i} className="break-words">{x}</li>)}
                {!rec.limitations.length && <li className="list-none text-ink2">None recorded for this record, because nothing was read. The notice below still applies.</li>}
              </ul>
            </Panel>

            <Panel title="Citations">
              {!rec.citations.length ? <p className="px-4 py-3 text-sm text-ink2" data-testid="no-citations">No record is cited, because no evidence is shown.</p> : (
                <Scroll label="Citations" min="min-w-[520px]">
                  <table className="w-full text-xs" data-testid="answer-citations">
                    <caption className="sr-only">Every record this answer shows: reference, source, version and evidence type</caption>
                    <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Reference</th><th scope="col" className={TH}>Source</th><th scope="col" className={TH}>Version</th><th scope="col" className={TH}>Evidence type</th></tr></thead>
                    <tbody>
                      {rec.citations.map((c) => (
                        <tr key={c.ref} className="border-t border-line"><th scope="row" className={`${TD} text-left font-normal`}><code>{c.ref}</code></th>
                          <td className={TD}>{c.source}</td><td className={TD}>{c.version ?? "not stated"}</td><td className={TD}><LayerEvidence ev={c.evidence_type} /></td></tr>
                      ))}
                    </tbody>
                  </table>
                </Scroll>
              )}
              <p className="border-t border-line px-4 py-2 text-xs text-ink2">A reference is a fingerprint of the record's content in this build. It shows that the record exists here, not that it proves anything.{" "}
                <a className="link" href={href("intelligence", "registry")}>Sources, versions and licences</a></p>
            </Panel>

            <p role="note" data-testid="answer-notice" className="rounded-lg border border-line bg-panel px-3 py-2 text-sm">{rec.notice}</p>
            <p className="text-xs text-ink2" data-testid="answer-method">No model was used to write this. Method: deterministic rules, {rec.method.model_calls} model calls. {rec.method.text_handling} Schema {rec.schema}.</p>
          </div>
        )}
    </div>
  );
}
