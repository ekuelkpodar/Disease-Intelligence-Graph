// Guided entry points (M8): four reasons a researcher opens this section, each leading to views that already exist.
// It adds no menu and no page: the chosen reason is kept in the URL (?for=) so a link or Back restores it, and the
// guided comparison only builds the link to the comparison view. Definitions are in plain language first, with the
// technical statement behind a disclosure.
import { useState } from "react";
import { href, setParams, useRoute } from "../../lib/router";
import type { V4Diseases } from "../../lib/v4";
import { DiseasePicker, Examples, exampleRows } from "./common";

type Intent = "learn" | "explore" | "investigate" | "monitor";
const INTENTS: { id: Intent; label: string; what: string; links: { text: string; to: string; note: string }[]; caveat?: string }[] = [
  { id: "learn", label: "Learn", what: "Understand what the scores mean before reading any of them.",
    links: [
      { text: "Method notes", to: href("methods"), note: "how each analysis works and what it cannot show" },
      { text: "Model evaluation", to: href("intelligence", "evaluation"), note: "what was tested, against which baseline, and what failed" },
      { text: "Data and model registry", to: href("intelligence", "registry"), note: "every source, version and licence in this build" },
    ] },
  { id: "explore", label: "Explore", what: "Look around without a question yet.",
    links: [
      { text: "Disease atlas", to: href("intelligence", "atlas"), note: "one picture of one text model's view of the diseases" },
      { text: "Semantic search", to: href("intelligence", "search"), note: "find a disease by name, then its neighbours" },
      { text: "Research attention and gaps", to: href("attention"), note: "where data and papers are thin" },
    ] },
  { id: "investigate", label: "Investigate", what: "Compare two diseases and check what the comparison rests on.",
    links: [
      { text: "Layer overlap and sensitivity", to: href("intelligence", "sensitivity"), note: "which layers repeat each other, and what moves when one is removed" },
      { text: "Ask a question", to: href("intelligence", "answer"), note: "a rule-based answer with its evidence, or a refusal that says why" },
      { text: "Drug hypotheses", to: href("hypotheses"), note: "each with a dossier: method, evidence for and against, limits" },
      { text: "Evidence records", to: href("evidence"), note: "studies behind a claim, repeated citations and conflicts" },
    ] },
  { id: "monitor", label: "Monitor", what: "Come back to saved work and see whether the data under it has changed.",
    links: [
      { text: "Research workspace", to: href("intelligence", "workspace"), note: "saved comparisons, marked when they were saved on another data release" },
      { text: "Data and model registry", to: href("intelligence", "registry"), note: "the date and contents of this build" },
    ],
    caveat: "There are no alerts. Nothing is sent anywhere: saved work stays in this browser, and a change shows only when you open it." },
];

const TERMS: { term: string; plain: string; technical: string }[] = [
  { term: "Layer", plain: "One way of comparing two diseases: by shared genes, shared symptoms, shared drugs, shared pathways, position in the disease classification, or how their descriptions read.",
    technical: "Each layer stores, for every disease, its nearest neighbours and a raw value (a count, an IDF-weighted cosine, a Jaccard index or a text-embedding cosine)." },
  { term: "Percentile", plain: "How a pair ranks within one layer, from 0 to 1. It is a rank, not a probability.",
    technical: "The share of the layer's stored neighbour entries with a raw value at or below this pair's. It is not a percentile among all possible pairs." },
  { term: "Combined score", plain: "The weighted average of the percentiles of the layers that could be measured for this pair. A layer that could not be measured is left out, not counted as zero.",
    technical: "S = sum(w * s) / sum(w) over layers measured exactly or known to be below the source threshold (method dig-comparison/2). No score is given when no layer is eligible." },
  { term: "Coverage", plain: "How much of what you asked for went into the score. Low coverage means the score rests on few layers.",
    technical: "Included weight divided by requested positive weight." },
  { term: "Left out", plain: "A layer with no data for one of the diseases, or whose value for this pair was never kept. The comparison lists each one with the reason.",
    technical: "Measurements absent_input, unknown, not_computed, unmapped and incompatible_version are excluded; below_cutoff is included as 0 with the cut-off shown." },
];

export function GuidedStart({ d }: { d: V4Diseases | null | undefined }) {
  const { params } = useRoute();
  const raw = params.get("for");
  const intent = INTENTS.find((x) => x.id === raw) ?? null;
  const [a, setA] = useState(-1);
  const [b, setB] = useState(-1);
  const ready = d && a >= 0 && b >= 0 && a !== b;
  const ex = d ? exampleRows(d, () => true, 4) : [];
  return (
    <section aria-labelledby="guide-h" className="card p-5" data-testid="guide">
      <h2 id="guide-h" className="text-base font-semibold">What are you here to do?</h2>
      <div role="group" aria-label="Reason for visiting" className="mt-3 flex flex-wrap gap-2">
        {INTENTS.map((x) => (
          <button key={x.id} type="button" aria-pressed={intent?.id === x.id} data-intent={x.id}
            onClick={() => setParams({ for: intent?.id === x.id ? null : x.id })}
            className={`min-h-11 rounded-full border px-4 py-1.5 text-sm font-medium transition-colors ${intent?.id === x.id ? "border-accent bg-accent text-white" : "border-line bg-white text-ink hover:border-accent hover:text-accent"}`}>
            {x.label}
          </button>
        ))}
      </div>
      {!intent && <p className="mt-3 text-sm text-ink2">Choose one to see where to start. Every view is also listed below.</p>}
      {intent && (
        <div className="mt-4" data-testid="guide-panel" data-for={intent.id}>
          <p className="text-sm">{intent.what}</p>
          {intent.id === "investigate" && (
            <div className="mt-4 rounded-xl border border-line bg-panel p-4" data-testid="guided-comparison">
              <h3 className="text-sm font-semibold">Guided comparison</h3>
              <ol className="mt-2 list-decimal space-y-3 pl-5 text-sm">
                <li>Choose the first disease.
                  {d ? <div className="mt-1.5 max-w-xl"><DiseasePicker d={d} label="First disease" value={a} onPick={(r) => setA(r ?? -1)} />
                    {a >= 0 && <p className="mt-1 text-sm" data-testid="guide-a">Chosen: <strong>{d.names[a]}</strong></p>}</div>
                    : <p className="mt-1 text-ink2">The disease list is not part of this build.</p>}
                </li>
                <li>Choose the second disease.
                  {d && <div className="mt-1.5 max-w-xl"><DiseasePicker d={d} label="Second disease" value={b} onPick={(r) => setB(r ?? -1)} />
                    {b >= 0 && <p className="mt-1 text-sm" data-testid="guide-b">Chosen: <strong>{d.names[b]}</strong></p>}</div>}
                  {d && ex.length >= 2 && <Examples label="Or try a pair" items={[{ text: `${d.names[ex[0]]} and ${d.names[ex[1]]}`, onPick: () => { setA(ex[0]); setB(ex[1]); } }]} />}
                  {d && a >= 0 && a === b && <p className="mt-1 text-sm text-ink2" role="status">Choose two different diseases.</p>}
                </li>
                <li>Read the result in this order: which layers were measured, which were left out and why, then the score. Then switch a layer off and see whether the picture changes.
                  <div className="mt-2">
                    {ready ? <a className="inline-flex min-h-11 items-center rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white" data-testid="guide-open"
                      href={href("intelligence", "similarity", { a: d.ids[a], b: d.ids[b], why: "1" })}>Open the comparison</a>
                      : <span className="text-ink2">The link appears when two diseases are chosen.</span>}
                  </div>
                </li>
              </ol>
            </div>
          )}
          <ul className="mt-4 space-y-2 text-sm" data-testid="guide-links">
            {intent.links.map((l) => <li key={l.to + l.text}><a className="link font-medium" href={l.to}>{l.text}</a><span className="text-ink2">: {l.note}</span></li>)}
          </ul>
          {intent.caveat && <p className="mt-3 text-sm text-ink2" data-testid="guide-caveat">{intent.caveat}</p>}
        </div>
      )}
      <details className="mt-4 text-sm" data-testid="guide-terms">
        <summary className="cursor-pointer font-medium">What the words mean</summary>
        <dl className="mt-2 space-y-3">
          {TERMS.map((t) => (
            <div key={t.term}>
              <dt className="font-medium">{t.term}</dt>
              <dd className="text-ink2">{t.plain}
                <details className="mt-1"><summary className="cursor-pointer text-xs">Technical definition</summary><p className="mt-1 text-xs">{t.technical}</p></details>
              </dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-ink2">None of these is evidence that a treatment works, and none is for clinical decisions.</p>
      </details>
    </section>
  );
}
