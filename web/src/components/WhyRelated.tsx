// "Why are these diseases related?": one disease pair, layer by layer, under dig-comparison/2 (lib/comparison.ts), with
// the first published rule (dig-fusion/1) beside it. Everything the view shows is in the URL (weights, layers switched
// off, text layer, method, open or closed), so a link or a reload restores it, and the JSON export carries the same
// record the Python side writes. Research use only: nothing here is a statement about treatment.
import { useMemo, useState } from "react";
import { ErrorBox, Empty, Loading, useAsync } from "./ui";
import { downloadCsv, downloadText } from "../lib/csv";
import { comparePairV2, headline, LEGACY_METHOD, METHOD, statusText, type Comparison, type LayerRow } from "../lib/comparison";
import { comparePair } from "../lib/multiplex";
import { entityHref, href, setParams, useRoute } from "../lib/router";
import { EVIDENCE_TEXT, isSemantic, v4CompareData, v4Registry, type V4Registry } from "../lib/v4";

export function parseWeights(s: string | null): Record<string, number> {
  const out: Record<string, number> = {};
  for (const part of (s ?? "").split(",")) {
    const [k, v] = part.split(":");
    const n = Number(v);
    if (k && v !== undefined && v !== "" && Number.isFinite(n) && n >= 0 && n <= 3) out[k] = n;
  }
  return out;
}
export const weightParam = (w: Record<string, number>) => Object.entries(w).filter(([, x]) => x !== 1).map(([k, x]) => `${k}:${x}`).join(",") || null;

const num = (v: number | null | undefined, d = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "–" : v.toFixed(d));
const pc = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${(100 * v).toFixed(0)}%`);
const CLASS_TEXT: Record<string, string> = { text: "text", ontology: "ontology", biological: "biological" };
const COVER_TEXT: Record<string, string> = { present: "has data", absent: "no input", unknown: "not known" };
const TH = "px-3 py-1.5 text-left font-medium", TD = "px-3 py-1.5 align-top";

export interface WhyProps {
  a: string; b: string;
  /** show the weight and layer controls here (the Similarity laboratory has its own above the view) */
  controls?: boolean;
  defaultOpen?: boolean;
  reg?: V4Registry;
}

export default function WhyRelated({ a, b, controls = true, defaultOpen = true, reg: given }: WhyProps) {
  const regs = useAsync(() => (given ? Promise.resolve(given) : v4Registry()), [given]);
  if (regs.error) return <div data-testid="why-related" data-state="unavailable"><ErrorBox error={regs.error} retry={regs.retry} what="the layer-by-layer comparison" /></div>;
  if (!regs.data) return <div data-testid="why-related" data-state="loading"><Loading what="the comparison layers" /></div>;
  return <Inner a={a} b={b} controls={controls} defaultOpen={defaultOpen} reg={regs.data} />;
}

function Inner({ a, b, controls, defaultOpen, reg }: Required<Omit<WhyProps, "reg">> & { reg: V4Registry }) {
  const { params } = useRoute();
  const semantic = reg.layers.filter((l) => isSemantic(l.key)), network = reg.layers.filter((l) => !isSemantic(l.key));
  const semParam = params.get("sem");
  const sem = semParam === "none" ? null : semantic.find((l) => l.key === semParam)?.key ?? semantic[0]?.key ?? null;
  const keys = [...(sem ? [sem] : []), ...network.map((l) => l.key)];
  const open = (params.get("why") ?? (defaultOpen ? "1" : "0")) === "1";
  const mode = params.get("mode") === "legacy" ? "legacy" : "v2";
  const off = useMemo(() => new Set((params.get("off") ?? "").split(",").filter(Boolean)), [params]);
  const weights = useMemo(() => parseWeights(params.get("w")), [params]);
  const load = useAsync(() => v4CompareData(reg, keys), [reg, keys.join(",")]);
  const [copied, setCopied] = useState(false);

  const view = useMemo(() => {
    if (!load.data) return null;
    const { d, digest, layers, pairs } = load.data;
    const i = d.ids.indexOf(a), j = d.ids.indexOf(b);
    if (i < 0 || j < 0 || i === j) return { i, j, d, cmp: null as Comparison | null, legacy: null };
    const on = layers.filter((la) => !off.has(la.key));
    const w = Object.fromEntries(on.map((la) => [la.key, weights[la.key] ?? 1]));
    const counts = Object.fromEntries(reg.layers.map((l) => [l.key, l.pairs]));
    const cmp = comparePairV2(on, { ids: d.ids, names: d.names, digest, pairsOf: (k) => pairs[k] ?? null, pairCounts: counts }, i, j, w);
    return { i, j, d, cmp, legacy: comparePair(on, i, j, w) };
  }, [load.data, a, b, off, weights, reg]);

  const toggleOpen = () => setParams({ why: open ? "0" : "1" });
  const head = (
    <h2 className="text-base font-semibold">
      <button type="button" data-testid="why-toggle" aria-expanded={open} aria-controls="why-body" onClick={toggleOpen}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-panel focus-visible:outline-2 focus-visible:outline-accent">
        <span>Why are these diseases related?</span><span aria-hidden className="text-ink2">{open ? "−" : "+"}</span>
      </button>
    </h2>
  );
  const shell = (state: string, body: React.ReactNode) => (
    <section className="card overflow-hidden" data-testid="why-related" data-state={state} aria-label="Why are these diseases related?">
      {head}{open && <div id="why-body" className="border-t border-line">{body}</div>}
    </section>
  );
  if (!reg.layers.length) return shell("empty", <div className="p-4"><Empty>No similarity layer is part of this build, so the two diseases cannot be compared layer by layer.</Empty></div>);
  if (load.error) return shell("failed", <ErrorBox error={load.error} retry={load.retry} what="the comparison layers" />);
  if (!load.data || !view) return shell("loading", <Loading what="the comparison layers" />);
  const { d, cmp, legacy } = view;
  if (!cmp || !legacy) {
    const missing = [a, b].filter((x) => !d.ids.includes(x));
    return shell("empty", <div className="p-4" data-testid="why-unmapped"><Empty>{a === b ? "Choose two different diseases." : <>{missing.join(" and ")} {missing.length > 1 ? "are" : "is"} not in this build's
      disease list, so no layer can be read for the pair. This is a mapping gap, not a finding that the diseases are unrelated.</>}</Empty></div>);
  }

  const { layers, stale, digest } = load.data;
  const r = cmp.result, st = cmp.statements, hl = headline(cmp);
  const isLegacy = mode === "legacy";
  const score = isLegacy ? legacy.fused.score : r.score;
  const cov = isLegacy ? legacy.fused.coverage : r.coverage;
  const row = (k: string) => cmp.layers.find((x) => x.key === k);
  const legacyStatus = (k: string) => { const p = legacy.parts[k]; return !p.available ? "no data" : p.belowTopK ? "below top-k (approximated as 0)" : "in a top-k list"; };
  const unverified = cmp.layers.some((x) => !x.ordering_verified);
  const incompatible = cmp.layers.filter((x) => x.measurement === "incompatible_version");
  const exploratory = cmp.weights_are !== "equal";
  const setW = (k: string, v: number) => setParams({ w: weightParam({ ...weights, [k]: v }) });
  const toggle = (k: string) => { const n = new Set(off); if (n.has(k)) n.delete(k); else n.add(k); setParams({ off: [...n].join(",") || null }); };
  const reset = () => setParams({ w: null, off: null, sem: null, mode: null });
  const changed = params.get("w") !== null || params.get("off") !== null || params.get("sem") !== null || params.get("mode") !== null;
  const stem = `comparison_${a}_${b}`.replace(/:/g, "_");

  const record = () => ({
    ...cmp, exported: new Date().toISOString(), shown_method: isLegacy ? LEGACY_METHOD : METHOD, url: location.href,
    settings: { weights: Object.fromEntries(cmp.layers.map((x) => [x.key, x.weight])), switched_off: [...off], text_layer: sem, mode },
    bundle: { generated: reg.generated, source: reg.source, synthetic: reg.synthetic, ids_digest: digest, registry_schema: reg.schema ?? null },
    legacy: { method: LEGACY_METHOD, score: legacy.fused.score, coverage: legacy.fused.coverage, contributions: legacy.fused.contributions },
    notes: [st.research_only, cmp.scale_note, "Weights other than 1 were chosen by hand and are not validated.",
      ...(reg.synthetic ? ["SYNTHETIC FIXTURE DATA: not a result."] : [])],
  });
  const exportJson = () => downloadText(JSON.stringify(record(), null, 1), `${stem}.json`, "application/json");
  const exportCsv = () => downloadCsv(
    ["a", "b", "method", "layer", "class", "evidence", "coverage_a", "coverage_b", "measurement", "raw", "units", "percentile", "weight", "included", "contribution", "reason"],
    cmp.layers.map((x) => [a, b, METHOD, x.key, x.class, EVIDENCE_TEXT[x.evidence] ?? x.evidence, x.coverage_a, x.coverage_b, x.measurement, x.raw ?? "", x.units ?? "",
      x.score ?? "", x.weight, x.included ? "yes" : "no", x.contribution ?? "", x.reason ?? ""]), stem);
  const copy = () => { void navigator.clipboard?.writeText(location.href).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }); };
  const btn = "tap rounded-md border border-line px-2.5 py-1 text-xs text-ink hover:border-accent hover:text-accent";

  return shell("ready", (
    <div data-ready="1">
      {stale && <p role="alert" data-testid="why-stale" className="border-b border-line bg-red-50 px-4 py-2 text-sm text-red-900">{stale}</p>}
      {incompatible.length > 0 && <p role="alert" data-testid="why-incompatible" className="border-b border-line bg-red-50 px-4 py-2 text-sm text-red-900">
        {incompatible.map((x) => x.label).join(", ")}: built on a different disease list than the one loaded, so {incompatible.length > 1 ? "they are" : "it is"} left out. Reload to fetch matching files.</p>}
      {unverified && !incompatible.length && <p data-testid="why-unverified" className="border-b border-line bg-amber-50 px-4 py-2 text-sm text-amber-950">
        This build's files were written before ordering digests existed: rows are matched by position and that match was not verified. Pairs outside the stored neighbour lists are reported as not computed.</p>}

      <dl className="grid grid-cols-2 gap-x-4 gap-y-3 px-4 py-3 lg:grid-cols-4" data-testid="why-summary">
        <div><dt className="text-[11px] uppercase tracking-wide text-ink2">Combined score</dt>
          <dd className="tabular text-xl font-semibold" data-testid="fused-score">{score === null ? "insufficient evidence" : num(score)}</dd>
          <dd className="text-xs text-ink2" data-testid="shown-method">{isLegacy ? LEGACY_METHOD : METHOD}; a weighted mean of percentiles, not a probability</dd></div>
        <div><dt className="text-[11px] uppercase tracking-wide text-ink2">Coverage</dt>
          <dd className="tabular text-xl font-semibold" data-testid="coverage">{pc(cov ?? 0)}</dd>
          <dd className="text-xs text-ink2">{isLegacy ? "share of the weight that had data" : <>weight included {num(r.included_weight, 2)} of {num(r.requested_weight, 2)} requested</>}</dd></div>
        <div><dt className="text-[11px] uppercase tracking-wide text-ink2">Contributing layers</dt>
          <dd className="tabular text-xl font-semibold" data-testid="layers-available">{isLegacy ? `${legacy.fused.available} of ${legacy.fused.enabled}` : `${r.layers_included} of ${r.layers_requested}`}</dd>
          <dd className="text-xs text-ink2">{cmp.layers.filter((x) => x.included).map((x) => x.label).join(", ") || "none"}</dd></div>
        <div><dt className="text-[11px] uppercase tracking-wide text-ink2">Weights</dt><dd className="text-sm" data-testid="weights-are">{exploratory ? "exploratory, not validated" : "equal"}</dd></div>
        <div className="col-span-2"><dt className="text-[11px] uppercase tracking-wide text-ink2">Strongest evidence</dt>
          <dd className="text-sm" data-testid="why-strongest">{hl.strongest
            ? <><span className="font-medium">{hl.strongest.label}</span> ({CLASS_TEXT[hl.strongest.class]}): percentile {num(hl.strongest.score, 2)}
              {hl.strongest.raw !== null && <>, raw {num(hl.strongest.raw)}{hl.strongest.units ? ` ${hl.strongest.units}` : ""}</>}.
              {hl.strongest.class === "text" && " Text similarity is not evidence of a biological relationship."}</>
            : "No included layer shows similarity for this pair."}</dd></div>
        <div className="col-span-2"><dt className="text-[11px] uppercase tracking-wide text-ink2">Biggest limitation</dt>
          <dd className="text-sm" data-testid="why-limitation">{hl.limitation}</dd></div>
      </dl>
      <div className="space-y-1 border-t border-line px-4 py-3 text-sm">
        <p data-testid="why-biology">{st.biological}</p>
        {st.disagreement && <p data-testid="why-disagreement">{st.disagreement} This is an outlier of two measures to look at, not a finding.</p>}
        {score === null && <p className="rounded bg-amber-50 px-2 py-1 text-amber-950" data-testid="why-insufficient">No requested layer could be measured for both diseases, so there is no score. This is missing evidence, not zero similarity.</p>}
        <p className="text-xs text-ink2" data-testid="why-research">{st.research_only}</p>
        <p className="flex flex-wrap items-center gap-2 pt-1" data-noexport="1">
          <a className="link text-sm" data-testid="why-sources" href={href("intelligence", "registry")}>Sources, versions and licences of these layers →</a>
          <button type="button" className={btn} data-testid="export-json" onClick={exportJson}>Export JSON</button>
          <button type="button" className={btn} data-testid="export-csv" onClick={exportCsv}>CSV</button>
          <button type="button" className={btn} data-testid="copy-link" onClick={copy}>{copied ? "Link copied" : "Copy link"}</button>
        </p>
      </div>

      {controls && (
        <fieldset className="border-t border-line px-4 py-3" data-testid="why-controls">
          <legend className="sr-only">Layers and weights</legend>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-ink2">Switch a layer off or change its weight to see what the score rests on. Hand-chosen weights are exploratory: nothing validates them.</p>
            <button type="button" className={btn} data-testid="reset-weights" onClick={reset} disabled={!changed}>Reset</button>
          </div>
          {semantic.length > 1 && (
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm" role="radiogroup" aria-label="Text-similarity layer (one at a time)">
              {semantic.map((l) => <label key={l.key} className="inline-flex items-center gap-2"><input type="radio" name="why-sem" checked={sem === l.key} onChange={() => setParams({ sem: l.key })} />{l.label}</label>)}
              <label className="inline-flex items-center gap-2"><input type="radio" name="why-sem" checked={sem === null} onChange={() => setParams({ sem: "none" })} />no text layer</label>
            </div>
          )}
          <ul className="mt-2 grid gap-x-6 gap-y-2 sm:grid-cols-2">
            {layers.map((la) => {
              const on = !off.has(la.key), v = weights[la.key] ?? 1;
              return (
                <li key={la.key} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm" data-control={la.key}>
                  <label className="inline-flex min-w-0 flex-1 items-center gap-2"><input type="checkbox" checked={on} onChange={() => toggle(la.key)} /><span className="truncate">{la.label}</span></label>
                  <label className="inline-flex items-center gap-2 text-xs text-ink2">weight
                    <input type="number" min={0} max={3} step={0.25} value={v} disabled={!on} aria-label={`Weight of ${la.label}`}
                      onChange={(e) => { const n = Number(e.target.value); if (e.target.value !== "" && Number.isFinite(n) && n >= 0 && n <= 3) setW(la.key, n); }}
                      className="w-20 rounded border border-ink2/40 bg-white px-2 py-1 text-sm text-ink" /></label>
                </li>
              );
            })}
          </ul>
        </fieldset>
      )}

      <div className="overflow-x-auto border-t border-line" tabIndex={0} role="group" aria-label="Layer by layer comparison; scrolls sideways on a narrow screen">
        <table className="w-full min-w-[760px] text-xs" data-testid="pair-layers">
          <caption className="px-4 py-2 text-left text-xs text-ink2">Each layer for <a className="link" href={entityHref(a)}>{cmp.a.name ?? a}</a> (A) and{" "}
            <a className="link" href={entityHref(b)}>{cmp.b.name ?? b}</a> (B). Raw values are each layer's own measure and are not comparable between layers.</caption>
          <thead className="bg-panel text-ink2"><tr>
            <th scope="col" className={TH}>Layer</th><th scope="col" className={TH}>Kind</th><th scope="col" className={TH}>A</th><th scope="col" className={TH}>B</th>
            <th scope="col" className={TH}>Pair</th><th scope="col" className={TH}>Raw</th><th scope="col" className={TH}>Percentile</th>
            <th scope="col" className={TH}>Weight</th><th scope="col" className={TH}>Contribution</th></tr></thead>
          <tbody>
            {layers.map((la) => {
              const x: LayerRow | undefined = row(la.key);
              if (!x) return <tr key={la.key} className="border-t border-line text-ink2" data-layer={la.key}><th scope="row" className={`${TD} text-left font-medium`}>{la.label}</th><td className={TD} colSpan={8}>switched off</td></tr>;
              const lp = legacy.parts[la.key], lc = legacy.fused.contributions[la.key];
              return (
                <tr key={la.key} className={`border-t border-line ${x.included || isLegacy ? "" : "text-ink2"}`} data-layer={la.key} data-measurement={x.measurement} data-included={x.included ? "1" : "0"}>
                  <th scope="row" className={`${TD} text-left font-medium`}>{la.label}</th>
                  <td className={TD}>{CLASS_TEXT[x.class]}<span className="block text-ink2">{EVIDENCE_TEXT[x.evidence] ?? x.evidence}</span></td>
                  <td className={TD} data-cov="a">{COVER_TEXT[x.coverage_a]}</td><td className={TD} data-cov="b">{COVER_TEXT[x.coverage_b]}</td>
                  <td className={TD}><span data-status>{isLegacy ? legacyStatus(la.key) : statusText(x)}</span>
                    {!isLegacy && x.bound !== null && x.measurement !== "exact" && <span className="block text-ink2">raw value at most {num(x.bound)}</span>}</td>
                  <td className={`${TD} tabular`} title={x.units ?? undefined}>{isLegacy ? (lp.available && !lp.belowTopK ? num(lp.raw) : "–") : num(x.raw)}</td>
                  <td className={`${TD} tabular`}>{isLegacy ? (lp.available ? num(lp.score) : "–") : num(x.score)}</td>
                  <td className={`${TD} tabular`}>{x.weight.toFixed(2)}</td>
                  <td className={`${TD} tabular`} data-cell="contribution">{isLegacy ? (lc === null ? "–" : num(lc)) : x.contribution === null ? "–" : num(x.contribution)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="grid gap-4 border-t border-line px-4 py-3 text-sm md:grid-cols-2">
        <div data-testid="exclusions">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink2">Left out of the score ({r.exclusions.length})</h3>
          {r.exclusions.length === 0 ? <p className="mt-1 text-ink2">Nothing: every requested layer was measured for this pair.</p> : (
            <ul className="mt-1 space-y-1">
              {r.exclusions.map((e) => <li key={e.layer} data-excluded={e.layer}><span className="font-medium">{row(e.layer)?.label ?? e.layer}</span>: {e.reason ?? e.measurement}.</li>)}
            </ul>
          )}
          {off.size > 0 && <p className="mt-1 text-xs text-ink2">Switched off by you: {[...off].map((k) => layers.find((l) => l.key === k)?.label ?? k).join(", ")}.</p>}
        </div>
        <div data-testid="sensitivity">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink2">How much the method matters</h3>
          <fieldset className="mt-1">
            <legend className="sr-only">Method shown</legend>
            <label className="flex items-start gap-2"><input type="radio" name="why-mode" className="mt-1" checked={!isLegacy} onChange={() => setParams({ mode: null })} />
              <span><span className="font-medium">{METHOD}</span>: <span className="tabular" data-testid="score-v2">{r.score === null ? "no score" : num(r.score)}</span>, coverage {pc(r.coverage ?? 0)}.
                A pair whose value was never retained is left out.</span></label>
            <label className="mt-1 flex items-start gap-2"><input type="radio" name="why-mode" className="mt-1" checked={isLegacy} onChange={() => setParams({ mode: "legacy" })} />
              <span><span className="font-medium">{LEGACY_METHOD}</span> (first published rule): <span className="tabular" data-testid="score-legacy">{legacy.fused.score === null ? "no score" : num(legacy.fused.score)}</span>,
                coverage {pc(legacy.fused.coverage)}. Such a pair counts as 0.</span></label>
          </fieldset>
          <p className="mt-1 text-xs text-ink2" data-testid="sensitivity-diff">{cmp.sensitivity.difference === null ? "The two methods cannot be compared for this pair: at least one gives no score."
            : Math.abs(cmp.sensitivity.difference) < 5e-4 ? "Both methods give the same score for this pair."
            : `Difference: ${cmp.sensitivity.difference > 0 ? "+" : ""}${num(cmp.sensitivity.difference)} (new minus first).`}</p>
          <p className="mt-1 text-xs text-ink2">{cmp.scale_note}</p>
        </div>
      </div>
    </div>
  ));
}
