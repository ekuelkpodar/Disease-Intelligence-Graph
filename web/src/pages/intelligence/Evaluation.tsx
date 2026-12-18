// Model evaluation: reports/v4/benchmark.json as written by dig/v4/bench.py. Nothing is recomputed here, and a result
// is marked as better only when the paired bootstrap interval of the difference excludes zero.
import type { ReactNode } from "react";
import { Empty, ErrorBox, Loading, Pill, useAsync } from "../../components/ui";
import { fmt, pretty } from "../../lib/style";
import { v4Benchmark, type CI, type V4Benchmark } from "../../lib/v4";
import { Note, num, Scroll, StatusBadge, TD, TH, type ViewProps } from "./common";

const ci = (c: CI | undefined) => (!c || c.mean === null ? "–" : <>{num(c.mean)} <span className="text-ink2">[{num(c.lo)}, {num(c.hi)}]</span></>);
const show = (v: unknown): string => (v === null || v === undefined ? "–" : typeof v === "number" ? (Number.isInteger(v) ? fmt(v) : v.toFixed(Math.abs(v) < 10 ? 3 : 1))
  : typeof v === "object" ? Object.entries(v as Record<string, unknown>).map(([k, x]) => `${pretty(k)}: ${show(x)}`).join("; ") : String(v));

function Section({ title, status, note, children, id }: { title: string; status?: string; note?: ReactNode; children: ReactNode; id?: string }) {
  return (
    <section className="card overflow-hidden" data-section={id}>
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-2.5">
        <div className="min-w-0"><h2 className="text-[15px] font-semibold">{title}</h2>{note && <div className="mt-0.5 max-w-3xl text-xs text-ink2">{note}</div>}</div>
        {status && <StatusBadge status={status} />}
      </header>
      {children}
    </section>
  );
}

/** rows × columns of objects: `data[row][col]`. */
function Matrix({ data, caption, cell, rowHead = "Model" }: { data: Record<string, Record<string, unknown>>; caption: string; cell?: (v: unknown) => ReactNode; rowHead?: string }) {
  const rows = Object.keys(data);
  const cols = [...new Set(rows.flatMap((r) => Object.keys(data[r] ?? {})))];
  if (!rows.length) return <p className="p-3 text-sm text-ink2">No rows.</p>;
  return (
    <Scroll label={caption} min="min-w-[560px]">
      <table className="w-full text-xs">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>{rowHead}</th>{cols.map((c) => <th key={c} scope="col" className={TH}>{pretty(c)}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r} className="border-t border-line"><th scope="row" className={`${TD} text-left font-medium`}>{r}</th>
          {cols.map((c) => <td key={c} className={`${TD} tabular`}>{cell ? cell(data[r][c]) : show(data[r][c])}</td>)}</tr>)}</tbody>
      </table>
    </Scroll>
  );
}
const KV = ({ obj }: { obj: Record<string, unknown> }) => (
  <dl className="grid gap-x-6 gap-y-1 p-3 text-xs sm:grid-cols-2">
    {Object.entries(obj).map(([k, v]) => <div key={k} className="flex justify-between gap-3 border-b border-line/60 py-0.5"><dt className="text-ink2">{pretty(k)}</dt><dd className="tabular text-right">{show(v)}</dd></div>)}
  </dl>
);

function order(models: string[], baseline: string): string[] {
  const first = ["random", baseline].filter((m) => models.includes(m));
  return [...first, ...models.filter((m) => !first.includes(m))];
}

function Verdict({ v }: { v: string }) {
  return v === "better" ? <Pill tone="good">better</Pill> : <span className="text-xs">{v}</span>;
}

function Body({ b }: { b: V4Benchmark }) {
  const baseline = String(b.parameters?.baseline ?? "tfidf");
  const synthetic = b.synthetic || Object.values(b.tasks).some((t) => t.status === "Completed on synthetic fixtures");
  return (
    <div data-ready="1" className="space-y-5">
      {synthetic && <Note tone="warn"><strong data-testid="synthetic-eval">Synthetic demonstration, not scientific evidence.</strong> These numbers come from test fixtures and say nothing about any model or disease.</Note>}
      <p className="max-w-3xl text-sm">What the embedding spaces recover about diseases, beside two baselines: neighbours drawn at random and a word-overlap model ({baseline}).
        Every number has a 95% bootstrap interval. A model is called better only when the interval of the paired difference excludes zero.</p>
      <Section title="Experiments" note="Every experiment that was planned, with what happened to it." id="experiments">
        <ul className="divide-y divide-line text-sm" data-testid="experiments">
          {b.experiments.map((e) => (
            <li key={e.name} className="flex flex-wrap items-baseline gap-2 px-3 py-2">
              <span className="font-medium">{e.name}</span><StatusBadge status={e.status} />
              {e.reason && <span className="text-xs text-ink2">{e.reason}</span>}
              {e.diseases !== undefined && <span className="text-xs text-ink2">{fmt(e.diseases)} diseases{e.models ? `; models: ${e.models.join(", ")}` : ""}</span>}
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Models" id="models">
        <Scroll label="Models in the benchmark" min="min-w-[640px]">
          <table className="w-full text-xs" data-testid="eval-models">
            <caption className="sr-only">Models in the benchmark and their status</caption>
            <thead className="bg-panel text-ink2"><tr>{["Model", "Status", "Licence", "Training cutoff", "Why"].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}</tr></thead>
            <tbody>{Object.entries(b.models).map(([k, m]) => (
              <tr key={k} className="border-t border-line" data-model={k}>
                <th scope="row" className={`${TD} text-left font-medium`}>{m.model_id}<div className="font-normal text-ink2">{k}</div></th>
                <td className={TD}><StatusBadge status={m.status} /></td><td className={TD}>{m.license ?? "–"}</td>
                <td className={TD}>{m.knowledge_cutoff ?? "not published"}</td><td className={`${TD} max-w-80 text-ink2`}>{m.reason ?? (m.rows ? `${fmt(m.rows)} vectors, ${m.dim} dimensions` : "")}</td>
              </tr>
            ))}</tbody>
          </table>
        </Scroll>
      </Section>
      {b.dataset && <Section title="Data" id="dataset"><KV obj={b.dataset} /></Section>}
      {Object.entries(b.tasks).map(([name, t]) => {
        const models = order([...new Set(Object.values(t.metrics).flatMap((m) => Object.keys(m)))], baseline);
        const paired = b.paired.filter((p) => p.metric.startsWith(name + "/"));
        return (
          <Section key={name} title={`Task: ${pretty(name)}`} status={t.status} id={`task-${name}`}
            note={<>{t.description}{t.queries !== undefined && <> {fmt(t.queries)} query diseases.</>} <strong>Caveat:</strong> {t.caveat}</>}>
            <Scroll label={`Results for ${pretty(name)}`} min="min-w-[600px]">
              <table className="w-full text-xs" data-testid={`task-${name}`}>
                <caption className="sr-only">Mean and 95% interval per metric and model for {pretty(name)}</caption>
                <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Metric</th>
                  {models.map((m) => <th key={m} scope="col" className={TH}>{m}{m === "random" ? " (baseline)" : m === baseline ? " (word-overlap baseline)" : ""}</th>)}</tr></thead>
                <tbody>{Object.entries(t.metrics).map(([metric, by]) => (
                  <tr key={metric} className="border-t border-line"><th scope="row" className={`${TD} text-left font-medium`}>{metric}</th>
                    {models.map((m) => <td key={m} className={`${TD} tabular`}>{ci(by[m])}</td>)}</tr>
                ))}</tbody>
              </table>
            </Scroll>
            {paired.length > 0 && (
              <Scroll label={`Paired differences for ${pretty(name)}`} min="min-w-[560px]">
                <table className="w-full border-t border-line text-xs" data-testid={`paired-${name}`}>
                  <caption className="px-3 py-1.5 text-left text-xs text-ink2">Paired differences over the same diseases (first model minus second)</caption>
                  <thead className="bg-panel text-ink2"><tr>{["Metric", "Comparison", "Difference [95% interval]", "Diseases", "Verdict for the first model"].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}</tr></thead>
                  <tbody>{paired.map((p) => (
                    <tr key={`${p.metric}|${p.a}|${p.b}`} className="border-t border-line">
                      <th scope="row" className={`${TD} text-left font-medium`}>{p.metric.split("/")[1]}</th><td className={TD}>{p.a} − {p.b}</td>
                      <td className={`${TD} tabular`}>{ci(p)}</td><td className={`${TD} tabular`}>{fmt(p.n)}</td><td className={TD}><Verdict v={p.verdict} /></td>
                    </tr>
                  ))}</tbody>
                </table>
              </Scroll>
            )}
          </Section>
        );
      })}
      {b.rare && <Section title="Rare diseases only" id="rare" note="The same per-disease values, restricted to rare diseases."><Matrix data={transpose(b.rare)} caption="Rare-disease results" cell={(v) => ci(v as CI)} /></Section>}
      {b.ablation && (
        <Section title="Which text is embedded (template ablation)" status={b.ablation.status} id="ablation"
          note={<>{b.ablation.note}{b.ablation.diseases !== undefined && <> {fmt(b.ablation.diseases)} diseases.</>}{b.ablation.missing?.length ? <> Not built: {b.ablation.missing.join(", ")}.</> : null}</>}>
          {b.ablation.rows ? <Matrix data={b.ablation.rows} caption="Template ablation" rowHead="Model / template" cell={(v) => ci(v as CI)} /> : <p className="p-3 text-sm text-ink2">No result.</p>}
        </Section>
      )}
      {b.reproduction && (
        <Section title="Check against the earlier Map result" status={b.reproduction.status} id="reproduction" note={<>{b.reproduction.metric ?? b.reproduction.reason}. {b.reproduction.differences}</>}>
          {b.reproduction.rows ? <Matrix data={Object.fromEntries(Object.entries(b.reproduction.rows).map(([m, r]) => [m, { "reported earlier": r.reported, now: r.now, diseases: r.diseases }]))}
            caption="Reproduction of the earlier neighbour check" cell={(v) => (v && typeof v === "object" ? ci(v as CI) : show(v))} /> : null}
        </Section>
      )}
      {b.pair_auroc && <Section title="Disease pairs sharing a causal gene against random pairs" id="auroc" note="AUROC of the cosine similarity. “Hard” keeps only positive pairs that are not ontology relatives and whose texts do not mention the gene symbol."><Matrix data={b.pair_auroc} caption="Pair AUROC" /></Section>}
      {b.cluster && <Section title="Agreement of clusters with disease categories" id="cluster" note="k-means on a sample, one cluster per category."><Matrix data={b.cluster} caption="Cluster agreement" /></Section>}
      {b.hubness && <Section title="Hubness" id="hubness" note="How unevenly diseases appear in other diseases' neighbour lists. A space with strong hubs returns the same few diseases for many queries."><Matrix data={b.hubness} caption="Hubness" /></Section>}
      {b.index && (
        <Section title="Vector index" status={b.index.status} id="index" note={b.index.collection ? `${b.index.collection}: ${fmt(b.index.rows ?? 0)} vectors of ${b.index.dim} dimensions.` : undefined}>
          <Matrix rowHead="Index" caption="Index speed and recall" data={Object.fromEntries(([["exact", b.index.exact], ["faiss_hnsw", b.index.faiss_hnsw]] as [string, Record<string, unknown> | undefined][])
            .filter(([, v]) => v).map(([k, v]) => [k, Object.fromEntries(Object.entries(v!).filter(([kk]) => kk !== "kind"))]))} />
          {b.index.machine && <p className="border-t border-line px-3 py-1.5 text-xs text-ink2">Measured on: {show(b.index.machine)}</p>}
        </Section>
      )}
      {b.resources && (
        <Section title="Cost of building the embeddings" id="resources" note={b.resources.note}>
          {b.resources.builds.length ? <Matrix rowHead="Collection" caption="Build cost" data={Object.fromEntries(b.resources.builds.map((r) => [String(r.collection), Object.fromEntries(Object.entries(r).filter(([k]) => k !== "collection"))]))} />
            : <p className="p-3 text-sm text-ink2">No build was measured.</p>}
        </Section>
      )}
      {b.leakage && (
        <Section title="Leakage and contamination" id="leakage" note="What each result can and cannot be taken to show.">
          <div className="space-y-2 p-3 text-sm" data-testid="leakage">
            {b.leakage.time_split && <p>{b.leakage.time_split}</p>}
            {b.leakage.models && <ul className="list-disc pl-5 text-xs">{Object.entries(b.leakage.models).map(([m, v]) => <li key={m}><strong>{m}</strong>: training cutoff {v.knowledge_cutoff}; treated as: {v.treated_as}.</li>)}</ul>}
            {b.leakage.tasks && <ul className="list-disc pl-5 text-xs">{Object.entries(b.leakage.tasks).map(([t, v]) => <li key={t}><strong>{pretty(t)}</strong>: {v}</li>)}</ul>}
            <KV obj={Object.fromEntries(Object.entries(b.leakage).filter(([k, v]) => typeof v === "number" && k !== "seed"))} />
            {b.leakage.templates && Object.keys(b.leakage.templates).length > 0 && <p className="text-xs text-ink2">Templates whose text states the answer and must not be used for: {Object.entries(b.leakage.templates).map(([t, v]) => `${t} (${v.join(", ")})`).join("; ")}.</p>}
          </div>
        </Section>
      )}
      {b.parameters && <Section title="Fixed parameters" id="parameters" note="Set before any result was computed."><KV obj={b.parameters} /></Section>}
    </div>
  );
}

function transpose(x: Record<string, Record<string, CI>>): Record<string, Record<string, unknown>> {
  const out: Record<string, Record<string, unknown>> = {};
  for (const [metric, by] of Object.entries(x)) for (const [m, v] of Object.entries(by)) (out[m] ??= {})[metric] = v;
  return out;
}

export default function Evaluation({ reg }: ViewProps) {
  const { data, error, retry } = useAsync(v4Benchmark, []);
  if (!reg.benchmark) return <div data-ready="1"><Empty>No benchmark is part of this build.</Empty></div>;
  if (error) return <ErrorBox error={error} retry={retry} what="the model evaluation" />;
  if (!data) return <Loading what="the benchmark" />;
  return <Body b={data} />;
}
