// Similarity laboratory: every layer stays visible on its own; the fused score is S = Σ w·m·s / Σ w·m with its coverage.
import { useMemo } from "react";
import { Empty, ErrorBox, Loading, Panel, useAsync } from "../../components/ui";
import { downloadCsv } from "../../lib/csv";
import { fusedNeighboursV2, METHOD, LEGACY_METHOD, RESEARCH_ONLY, SCALE_NOTE, type LayerV2, type PairInput } from "../../lib/comparison";
import { fusedNeighbours, layerHas, rankFusion, type LayerData } from "../../lib/multiplex";
// Imported directly, not lazily: this page already needs the module for its weights, and a Suspense boundary that
// shows a fallback delays its content by about 300 ms (React throttles the swap), which made this view slower.
import WhyRelated, { parseWeights, weightParam } from "../../components/WhyRelated";
import { entityHref, href, setParams, useRoute } from "../../lib/router";
import { CAT } from "../../lib/style";
import { isSemantic, layerRef, releaseOf, v4CompareData, type V4Diseases } from "../../lib/v4";

import { DiseasePicker, LayerEvidence, num, pc, rowOfId, SaveButton, Scroll, TD, TH, type ViewProps, Examples, exampleRows } from "./common";

function Bar({ contributions, layers }: { contributions: Record<string, number | null>; layers: LayerData[] }) {
  const parts = layers.map((la, i) => ({ la, v: contributions[la.key], c: CAT[i % CAT.length] })).filter((p) => p.v !== null && p.v! > 0);
  const text = parts.map((p) => `${p.la.label} ${num(p.v, 2)}`).join(", ") || "no layer contributes";
  return (
    <span role="img" aria-label={`Contributions: ${text}`} title={text} className="flex h-3 w-32 overflow-hidden rounded bg-panel ring-1 ring-line">
      {parts.map((p) => <span key={p.la.key} style={{ width: `${100 * p.v!}%`, background: p.c }} />)}
    </span>
  );
}

export default function Similarity({ reg }: ViewProps) {
  const { params } = useRoute();
  const semantic = reg.layers.filter((l) => isSemantic(l.key));
  const network = reg.layers.filter((l) => !isSemantic(l.key));
  const semParam = params.get("sem");
  const sem = semParam === "none" ? null : semantic.find((l) => l.key === semParam)?.key ?? semantic[0]?.key ?? null;
  const off = useMemo(() => new Set((params.get("off") ?? "").split(",").filter(Boolean)), [params]);
  const weights = useMemo(() => parseWeights(params.get("w")), [params]);
  const rrf = params.get("rrf") === "1";
  const keys = [...(sem ? [sem] : []), ...network.map((l) => l.key)];
  const mode = params.get("mode") === "legacy" ? "legacy" : "v2";
  const all = useAsync(() => v4CompareData(reg, keys), [reg, keys.join(",")]);
  const dis = { data: all.data?.d ?? null, error: all.error, retry: all.retry };
  const lay = { data: all.data?.layers ?? null, error: null as unknown, retry: () => {} };
  const d = dis.data;
  const a = d ? rowOfId(d, params.get("a")) : -1, b = d ? rowOfId(d, params.get("b")) : -1;
  const enabled = useMemo(() => (lay.data ?? []).filter((la) => !off.has(la.key)), [lay.data, off]);
  const w = useMemo(() => Object.fromEntries(enabled.map((la) => [la.key, weights[la.key] ?? 1])), [enabled, weights]);
  const exploratory = enabled.some((la) => w[la.key] !== 1);

  if (!reg.layers.length) return <div data-ready="1"><Empty>No similarity layer is part of this build.</Empty></div>;
  const err = dis.error ?? lay.error;
  if (err) return <ErrorBox error={err} retry={() => { dis.retry(); lay.retry(); }} what="the similarity layers" />;
  if (!d || !lay.data) return <Loading what="similarity layers" />;
  const layers = lay.data;

  const setW = (k: string, v: number) => {
    const n = { ...weights, [k]: v };
    setParams({ w: weightParam(n) });
  };
  const toggle = (k: string) => { const n = new Set(off); if (n.has(k)) n.delete(k); else n.add(k); setParams({ off: [...n].join(",") || null }); };
  const label = (k: string) => layers.find((l) => l.key === k)?.label ?? k;
  const state = { a: params.get("a"), b: params.get("b"), sem: semParam, off: params.get("off"), w: params.get("w"), rrf: rrf ? "1" : null, mode: params.get("mode") };
  const inp: PairInput = { ids: d.ids, names: d.names, digest: all.data!.digest, pairsOf: (k) => all.data!.pairs[k] ?? null };
  const changed = ["w", "off", "sem", "mode"].some((k) => params.get(k) !== null);

  return (
    <div data-ready="1" className="space-y-4">
      <ol className="grid gap-2 text-sm sm:grid-cols-3" aria-label="How to use this page">
        {["Pick a disease to rank what is most similar to it.", "Add a second disease to compare the pair layer by layer.", "Switch layers on or off, or change their weights, to see what drives the score."].map((t, i) => (
          <li key={t} className="flex items-start gap-2 rounded-lg bg-panel px-3 py-2">
            <span aria-hidden className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-ink text-[11px] font-semibold text-white">{i + 1}</span>{t}</li>
        ))}
      </ol>
      <details className="max-w-3xl text-sm">
        <summary className="cursor-pointer text-ink2 hover:text-ink">How the combined score is computed</summary>
        <p className="mt-2">The fused score is <span className="whitespace-nowrap font-medium">S = Σ w·m·s / Σ w·m</span>: s is a layer's percentile score, m is 1 only when both
          diseases have data in that layer, w is the weight you set. A layer with no data for either disease is left out, never counted as zero,
          and the share of weight that had data (coverage) is shown beside every score.</p>
      </details>
      <div className="grid gap-3 md:grid-cols-2">
        <DiseasePicker d={d} label="Disease A" value={a} onPick={(r) => setParams({ a: r === null ? null : d.ids[r] }, false)} />
        <DiseasePicker d={d} label="Disease B (optional)" value={b} onPick={(r) => setParams({ b: r === null ? null : d.ids[r] }, false)} />
      </div>
      <Panel title="Layers" subtitle={exploratory ? <span data-testid="exploratory">Weights are exploratory, not validated: they were chosen by hand and nothing tests them.</span> : "Equal weights. Change a weight to explore; nothing validates hand-chosen weights."}>
        <div className="space-y-3 p-3">
          {semantic.length > 0 && (
            <fieldset className="text-sm">
              <legend className="text-xs font-medium text-ink2">Text-similarity layer (one at a time: embedding spaces of different models are never combined)</legend>
              <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                {semantic.map((l) => <label key={l.key} className="inline-flex items-center gap-2"><input type="radio" name="sem" checked={sem === l.key} onChange={() => setParams({ sem: l.key })} />{l.label}</label>)}
                <label className="inline-flex items-center gap-2"><input type="radio" name="sem" checked={sem === null} onChange={() => setParams({ sem: "none" })} />none</label>
              </div>
            </fieldset>
          )}
          <Scroll label="Layer weights" min="min-w-[560px]">
            <table className="w-full text-xs">
              <caption className="sr-only">Similarity layers: switch each on or off and set its weight</caption>
              <thead className="text-ink2"><tr><th scope="col" className={TH}>Use</th><th scope="col" className={TH}>Layer</th><th scope="col" className={TH}>Weight</th>
                <th scope="col" className={TH}>What a high score means</th><th scope="col" className={TH}>Diseases with data</th></tr></thead>
              <tbody>
                {layers.map((la, i) => {
                  const on = !off.has(la.key), entry = reg.layers.find((l) => l.key === la.key);
                  return (
                    <tr key={la.key} className="border-t border-line" data-layer={la.key}>
                      <td className={TD}><input type="checkbox" checked={on} onChange={() => toggle(la.key)} aria-label={`Use ${la.label}`} /></td>
                      <th scope="row" className={`${TD} text-left font-medium`}><span aria-hidden className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm" style={{ background: CAT[i % CAT.length] }} />{la.label}</th>
                      <td className={TD}>
                        <span className="flex items-center gap-2">
                          <input type="range" min={0} max={3} step={0.25} value={w[la.key] ?? 1} disabled={!on} aria-label={`Weight of ${la.label}`}
                            onChange={(e) => setW(la.key, Number(e.target.value))} className="w-28" />
                          <span className="tabular w-8">{on ? (w[la.key] ?? 1).toFixed(2) : "off"}</span>
                        </span>
                      </td>
                      <td className={TD}><LayerEvidence ev={la.evidence} /></td>
                      <td className={`${TD} tabular`}>{entry ? entry.withData.toLocaleString("en-US") : "–"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Scroll>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="inline-flex items-center gap-2 text-sm"><input type="checkbox" checked={rrf} onChange={(e) => setParams({ rrf: e.target.checked ? "1" : null })} />
              Rank fusion instead (reciprocal rank fusion, k = 60; uses ranks only, no weights)</label>
            <button type="button" data-testid="reset-weights" disabled={!changed} onClick={() => setParams({ w: null, off: null, sem: null, mode: null })}
              className="tap rounded-md border border-line px-2.5 py-1 text-xs text-ink hover:border-accent hover:text-accent disabled:opacity-50">Reset layers and weights</button>
          </div>
        </div>
      </Panel>
      {a < 0 ? <Empty>Choose disease A to begin.
          <Examples label="or try" items={exampleRows(d, (r) => enabled.length > 0 && enabled.every((la) => layerHas(la, r))).map((r) => ({ text: d.names[r], onPick: () => setParams({ a: d.ids[r] }, false) }))} /></Empty>
        : b >= 0 ? (
          <div className="space-y-2" data-testid="pair-view">
            <div className="flex justify-end"><SaveButton item={{ id: `pair:${d.ids[a]}|${d.ids[b]}|${state.w ?? ""}|${state.off ?? ""}|${state.sem ?? ""}|${state.mode ?? ""}`, kind: "pair",
              title: `${d.names[a]} and ${d.names[b]}`, href: href("intelligence", "similarity", state), entities: [d.ids[a], d.ids[b]],
              state: { method: mode === "legacy" ? LEGACY_METHOD : METHOD, weights: w, layersOff: layers.filter((la) => off.has(la.key)).map((la) => la.key), textLayer: sem, filters: { mode } },
              sources: enabled.map((la) => layerRef(la, reg)), release: releaseOf(reg, all.data!.digest),
              limitations: [RESEARCH_ONLY, SCALE_NOTE, "The score is not stored: opening the link recomputes it on the release the app then runs.",
                ...(exploratory ? ["Weights other than 1 were chosen by hand and are not validated."] : []),
                ...(mode === "legacy" ? ["Under dig-fusion/1 a pair outside both stored neighbour lists is approximated as 0."] : []),
                ...(reg.synthetic ? ["SYNTHETIC FIXTURE DATA: not a result."] : [])] }} /></div>
            <WhyRelated a={d.ids[a]} b={d.ids[b]} reg={reg} controls={false} />
          </div>)
        : rrf ? <RankView d={d} layers={enabled} a={a} label={label} state={state} />
        : <NeighbourView d={d} layers={enabled} a={a} w={w} exploratory={exploratory} state={state} inp={inp} mode={mode} />}
      {reg.pendingLayers.length > 0 && <p className="text-xs text-ink2">Not in this build: {reg.pendingLayers.map((p) => `${p.key} (${p.status.toLowerCase()})`).join("; ")}.</p>}
    </div>
  );
}

type State = Record<string, string | null>;

interface NRow { row: number; score: number | null; coverage: number; available: number; enabled: number; contributions: Record<string, number | null>;
  cell: Record<string, number | "no data">; none: string[]; below: string[] }

/** Ranked under dig-comparison/2 (pair files resolve what is outside the top-k lists) or, on request, dig-fusion/1. */
function NeighbourView({ d, layers, a, w, exploratory, state, inp, mode }: {
  d: V4Diseases; layers: LayerV2[]; a: number; w: Record<string, number>; exploratory: boolean; state: State; inp: PairInput; mode: "v2" | "legacy" }) {
  const rows = useMemo<NRow[]>(() => (mode === "legacy"
    ? fusedNeighbours(layers, a, w, 50).map((r) => ({ row: r.row, score: r.score, coverage: r.coverage, available: r.available, enabled: r.enabled, contributions: r.contributions,
      cell: Object.fromEntries(layers.map((l) => [l.key, r.parts[l.key].available ? r.parts[l.key].score ?? 0 : "no data"])),
      none: layers.filter((l) => !r.parts[l.key].available).map((l) => l.label), below: layers.filter((l) => r.parts[l.key].belowTopK).map((l) => l.label) }))
    : fusedNeighboursV2(layers, inp, a, w, 50).map((r) => ({ row: r.row, score: r.score, coverage: r.coverage ?? 0, available: r.layers_included, enabled: r.layers_requested, contributions: r.contributions,
      cell: Object.fromEntries(layers.map((l) => [l.key, r.contributions[l.key] !== null ? r.parts[l.key].score ?? 0 : "no data"])),
      none: r.exclusions.map((e) => layers.find((l) => l.key === e.layer)?.label ?? e.layer), below: [] }))), [layers, a, w, inp, mode]);
  const withData = layers.filter((la) => layerHas(la, a));
  const csv = () => downloadCsv(["a", "neighbour", "name", "fused", "coverage", "layers_available", "layers_enabled", ...layers.map((l) => `${l.key}_percentile`)],
    rows.map((r) => [d.ids[a], d.ids[r.row], d.names[r.row], r.score, r.coverage, r.available, r.enabled, ...layers.map((l) => r.cell[l.key])]),
    `fused_neighbours_${d.ids[a]}`.replace(/:/g, "_"));
  return (
    <Panel title={<>Most similar to <a className="link" href={entityHref(d.ids[a])}>{d.names[a]}</a></>} csv={csv}
      subtitle={`${d.names[a]} has data in ${withData.length} of ${layers.length} enabled layers${withData.length < layers.length ? ` (none in: ${layers.filter((l) => !layerHas(l, a)).map((l) => l.label).join(", ")})` : ""}. ${exploratory ? "Weights are exploratory." : ""}`}
      actions={<SaveButton item={{ id: `disease:${d.ids[a]}`, kind: "disease", title: d.names[a], href: href("intelligence", "similarity", state) }} />}>
      {!rows.length ? <div className="p-3"><Empty>No enabled layer holds a neighbour for this disease: there is not enough evidence to rank anything. That is missing data, not a finding of no similarity.</Empty></div> : (
        <Scroll label="Fused neighbours" min="min-w-[720px]">
          <table className="w-full text-xs" data-testid="fused-neighbours">
            <caption className="sr-only">Diseases most similar to {d.names[a]} by the fused score, with coverage</caption>
            <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Disease</th><th scope="col" className={TH}>Fused score</th><th scope="col" className={TH}>Coverage</th>
              <th scope="col" className={TH}>Layers with data</th><th scope="col" className={TH}>Contribution by layer</th><th scope="col" className={TH}>Notes</th></tr></thead>
            <tbody>
              {rows.map((r) => {
                const { none, below } = r;
                return (
                  <tr key={r.row} className="border-t border-line" data-row={d.ids[r.row]}>
                    <th scope="row" className={`${TD} text-left font-medium`}><a className="link" href={entityHref(d.ids[r.row])}>{d.names[r.row]}</a>{" "}
                      <a className="tap font-normal text-ink2 underline" href={href("intelligence", "similarity", { ...state, b: d.ids[r.row] })} aria-label={`Compare with ${d.names[r.row]} layer by layer`}>layers</a></th>
                    <td className={`${TD} tabular`} data-cell="score">{num(r.score)}</td>
                    <td className={`${TD} tabular`} data-cell="coverage">{pc(r.coverage)}</td>
                    <td className={`${TD} tabular`} data-cell="layers">{r.available} of {r.enabled}</td>
                    <td className={TD}><Bar contributions={r.contributions} layers={layers} /></td>
                    <td className={`${TD} text-ink2`}>{none.length > 0 && <div>{mode === "legacy" ? "no data" : "left out"}: {none.join(", ")}</div>}{below.length > 0 && <div>below top-k (approximated as 0): {below.join(", ")}</div>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Scroll>
      )}
      <p className="border-t border-line px-3 py-2 text-xs text-ink2">Candidates are the diseases in {d.names[a]}'s stored neighbour lists of the enabled layers. A high fused score with low coverage rests on few layers: read the two together.
        Method: <span data-testid="neighbour-method">{mode === "legacy" ? LEGACY_METHOD : METHOD}</span>{mode === "legacy" ? " (a pair outside both stored lists counts as 0)" : " (a layer that cannot be measured for a pair is left out and named)"}.{" "}
        <button type="button" className="tap link" onClick={() => setParams({ mode: mode === "legacy" ? null : "legacy" })}>{mode === "legacy" ? "Use the current method" : "Show the first published method"}</button></p>
    </Panel>
  );
}

function RankView({ d, layers, a, label, state }: { d: V4Diseases; layers: LayerData[]; a: number; label: (k: string) => string; state: State }) {
  const { rows, used } = useMemo(() => rankFusion(layers, a, 50), [layers, a]);
  const csv = () => downloadCsv(["a", "neighbour", "name", "rrf_score", "layers"], rows.map((r) => [d.ids[a], d.ids[r.row], d.names[r.row], r.score, r.layers]), `rank_fusion_${d.ids[a]}`.replace(/:/g, "_"));
  return (
    <Panel title={<>Rank fusion for <a className="link" href={entityHref(d.ids[a])}>{d.names[a]}</a></>} csv={csv}
      subtitle={used.length ? `Layers used: ${used.map(label).join(", ")}. A layer without data for this disease contributes nothing.` : "No enabled layer has data for this disease."}>
      {!rows.length ? <div className="p-3"><Empty>Nothing to rank: no enabled layer has data for this disease.</Empty></div> : (
        <Scroll label="Rank fusion" min="min-w-[520px]">
          <table className="w-full text-xs" data-testid="rank-fusion">
            <caption className="sr-only">Reciprocal rank fusion of {d.names[a]}'s neighbour lists</caption>
            <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Disease</th><th scope="col" className={TH}>RRF score</th><th scope="col" className={TH}>Found in</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.row} className="border-t border-line" data-row={d.ids[r.row]}>
                  <th scope="row" className={`${TD} text-left font-medium`}><a className="link" href={entityHref(d.ids[r.row])}>{d.names[r.row]}</a>{" "}
                    <a className="tap font-normal text-ink2 underline" href={href("intelligence", "similarity", { ...state, rrf: null, b: d.ids[r.row] })} aria-label={`Compare with ${d.names[r.row]} layer by layer`}>layers</a></th>
                  <td className={`${TD} tabular`}>{r.score.toFixed(4)}</td>
                  <td className={TD}>{r.layers.map(label).join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      )}
    </Panel>
  );
}
