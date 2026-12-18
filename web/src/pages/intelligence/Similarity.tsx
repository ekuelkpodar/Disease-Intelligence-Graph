// Similarity laboratory: every layer stays visible on its own; the fused score is S = Σ w·m·s / Σ w·m with its coverage.
import { useMemo } from "react";
import { Empty, ErrorBox, Loading, Panel, useAsync } from "../../components/ui";
import { downloadCsv } from "../../lib/csv";
import { comparePair, fusedNeighbours, layerHas, rankFusion, type LayerData } from "../../lib/multiplex";
import { entityHref, href, setParams, useRoute } from "../../lib/router";
import { CAT } from "../../lib/style";
import { EVIDENCE_TEXT, isSemantic, v4Diseases, v4Layer, type V4Diseases } from "../../lib/v4";
import { DiseasePicker, LayerEvidence, num, pc, rowOfId, SaveButton, Scroll, TD, TH, type ViewProps, Examples, exampleRows } from "./common";

function parseWeights(s: string | null): Record<string, number> {
  const out: Record<string, number> = {};
  for (const part of (s ?? "").split(",")) {
    const [k, v] = part.split(":");
    const n = Number(v);
    if (k && Number.isFinite(n) && n >= 0 && n <= 3) out[k] = n;
  }
  return out;
}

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
  const dis = useAsync(v4Diseases, []);
  const lay = useAsync(() => Promise.all(keys.map(v4Layer)), [keys.join(",")]);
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
    setParams({ w: Object.entries(n).filter(([, x]) => x !== 1).map(([kk, x]) => `${kk}:${x}`).join(",") || null });
  };
  const toggle = (k: string) => { const n = new Set(off); if (n.has(k)) n.delete(k); else n.add(k); setParams({ off: [...n].join(",") || null }); };
  const label = (k: string) => layers.find((l) => l.key === k)?.label ?? k;
  const state = { a: params.get("a"), b: params.get("b"), sem: semParam, off: params.get("off"), w: params.get("w"), rrf: rrf ? "1" : null };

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
          <label className="inline-flex items-center gap-2 text-sm"><input type="checkbox" checked={rrf} onChange={(e) => setParams({ rrf: e.target.checked ? "1" : null })} />
            Rank fusion instead (reciprocal rank fusion, k = 60; uses ranks only, no weights)</label>
        </div>
      </Panel>
      {a < 0 ? <Empty>Choose disease A to begin.
          <Examples label="or try" items={exampleRows(d, (r) => enabled.length > 0 && enabled.every((la) => layerHas(la, r))).map((r) => ({ text: d.names[r], onPick: () => setParams({ a: d.ids[r] }, false) }))} /></Empty>
        : b >= 0 ? <PairView d={d} layers={enabled} all={layers} off={off} a={a} b={b} w={w} exploratory={exploratory} state={state} />
        : rrf ? <RankView d={d} layers={enabled} a={a} label={label} state={state} />
        : <NeighbourView d={d} layers={enabled} a={a} w={w} exploratory={exploratory} state={state} />}
      {reg.pendingLayers.length > 0 && <p className="text-xs text-ink2">Not in this build: {reg.pendingLayers.map((p) => `${p.key} (${p.status.toLowerCase()})`).join("; ")}.</p>}
    </div>
  );
}

type State = Record<string, string | null>;

function PairView({ d, layers, all, off, a, b, w, exploratory, state }: {
  d: V4Diseases; layers: LayerData[]; all: LayerData[]; off: Set<string>; a: number; b: number; w: Record<string, number>; exploratory: boolean; state: State;
}) {
  const { parts, fused } = comparePair(layers, a, b, w);
  const title = `${d.names[a]} and ${d.names[b]}`;
  const status = (k: string) => { const p = parts[k]; return !p.available ? "no data" : p.belowTopK ? "below top-k (approximated as 0)" : "in a top-k list"; };
  const csv = () => downloadCsv(["a", "b", "layer", "evidence", "raw", "percentile", "status", "weight", "contribution"],
    layers.map((la) => [d.ids[a], d.ids[b], la.key, EVIDENCE_TEXT[la.evidence] ?? la.evidence, parts[la.key].raw ?? "", parts[la.key].score ?? "", status(la.key), w[la.key], fused.contributions[la.key] ?? ""]),
    `similarity_${d.ids[a]}_${d.ids[b]}`.replace(/:/g, "_"));
  return (
    <Panel title={<>Layer by layer: <a className="link" href={entityHref(d.ids[a])}>{d.names[a]}</a> and <a className="link" href={entityHref(d.ids[b])}>{d.names[b]}</a></>} csv={csv}
      actions={<SaveButton item={{ id: `pair:${d.ids[a]}|${d.ids[b]}|${state.w ?? ""}|${state.off ?? ""}|${state.sem ?? ""}`, kind: "pair", title, href: href("intelligence", "similarity", state), data: { weights: w, fused: fused.score, coverage: fused.coverage } }} />}>
      <div className="grid grid-cols-2 gap-3 border-b border-line p-3 sm:grid-cols-4" data-testid="pair-summary">
        <div><div className="text-[11px] uppercase tracking-wide text-ink2">Fused score</div>
          <div className="tabular text-xl font-semibold" data-testid="fused-score">{fused.insufficient ? "insufficient evidence" : num(fused.score)}</div></div>
        <div><div className="text-[11px] uppercase tracking-wide text-ink2">Coverage</div>
          <div className="tabular text-xl font-semibold" data-testid="coverage">{pc(fused.coverage)}</div><div className="text-xs text-ink2">share of the weight that had data</div></div>
        <div><div className="text-[11px] uppercase tracking-wide text-ink2">Layers with data</div>
          <div className="tabular text-xl font-semibold" data-testid="layers-available">{fused.available} of {fused.enabled}</div></div>
        <div><div className="text-[11px] uppercase tracking-wide text-ink2">Weights</div><div className="text-sm">{exploratory ? "exploratory, not validated" : "equal"}</div></div>
      </div>
      {fused.insufficient && <p className="border-b border-line bg-amber-50 px-3 py-2 text-sm text-amber-950">No enabled layer has data for both diseases, so there is no score. This is missing evidence, not zero similarity.</p>}
      <Scroll label="Layer by layer comparison" min="min-w-[680px]">
        <table className="w-full text-xs" data-testid="pair-layers">
          <caption className="sr-only">Similarity of {title} in each layer</caption>
          <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Layer</th><th scope="col" className={TH}>What it is</th><th scope="col" className={TH}>Raw</th>
            <th scope="col" className={TH}>Percentile</th><th scope="col" className={TH}>Status</th><th scope="col" className={TH}>Weight</th><th scope="col" className={TH}>Contribution</th></tr></thead>
          <tbody>
            {all.map((la) => {
              if (off.has(la.key)) return <tr key={la.key} className="border-t border-line text-ink2" data-layer={la.key}><th scope="row" className={`${TD} text-left font-medium`}>{la.label}</th><td className={TD} colSpan={6}>switched off</td></tr>;
              const p = parts[la.key];
              return (
                <tr key={la.key} className="border-t border-line" data-layer={la.key}>
                  <th scope="row" className={`${TD} text-left font-medium`}>{la.label}</th>
                  <td className={TD}><LayerEvidence ev={la.evidence} /></td>
                  <td className={`${TD} tabular`}>{p.available && !p.belowTopK ? num(p.raw) : "–"}</td>
                  <td className={`${TD} tabular`}>{p.available ? num(p.score) : "–"}</td>
                  <td className={TD} data-status>{status(la.key)}</td>
                  <td className={`${TD} tabular`}>{w[la.key].toFixed(2)}</td>
                  <td className={`${TD} tabular`}>{fused.contributions[la.key] === null ? "–" : num(fused.contributions[la.key])}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Scroll>
      <p className="border-t border-line px-3 py-2 text-xs text-ink2">Raw values are each layer's own measure and are not comparable between layers; the percentile is the value's rank among
        that layer's stored pairs. “Below top-k” means both diseases have data and the pair is in neither one's stored neighbour list, so its small score is approximated as 0.</p>
    </Panel>
  );
}

function NeighbourView({ d, layers, a, w, exploratory, state }: { d: V4Diseases; layers: LayerData[]; a: number; w: Record<string, number>; exploratory: boolean; state: State }) {
  const rows = useMemo(() => fusedNeighbours(layers, a, w, 50), [layers, a, w]);
  const withData = layers.filter((la) => layerHas(la, a));
  const csv = () => downloadCsv(["a", "neighbour", "name", "fused", "coverage", "layers_available", "layers_enabled", ...layers.map((l) => `${l.key}_percentile`)],
    rows.map((r) => [d.ids[a], d.ids[r.row], d.names[r.row], r.score, r.coverage, r.available, r.enabled, ...layers.map((l) => (r.parts[l.key].available ? r.parts[l.key].score : "no data"))]),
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
                const none = layers.filter((l) => !r.parts[l.key].available).map((l) => l.label);
                const below = layers.filter((l) => r.parts[l.key].belowTopK).map((l) => l.label);
                return (
                  <tr key={r.row} className="border-t border-line" data-row={d.ids[r.row]}>
                    <th scope="row" className={`${TD} text-left font-medium`}><a className="link" href={entityHref(d.ids[r.row])}>{d.names[r.row]}</a>{" "}
                      <a className="tap font-normal text-ink2 underline" href={href("intelligence", "similarity", { ...state, b: d.ids[r.row] })} aria-label={`Compare with ${d.names[r.row]} layer by layer`}>layers</a></th>
                    <td className={`${TD} tabular`} data-cell="score">{num(r.score)}</td>
                    <td className={`${TD} tabular`} data-cell="coverage">{pc(r.coverage)}</td>
                    <td className={`${TD} tabular`} data-cell="layers">{r.available} of {r.enabled}</td>
                    <td className={TD}><Bar contributions={r.contributions} layers={layers} /></td>
                    <td className={`${TD} text-ink2`}>{none.length > 0 && <div>no data: {none.join(", ")}</div>}{below.length > 0 && <div>below top-k (approximated as 0): {below.join(", ")}</div>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Scroll>
      )}
      <p className="border-t border-line px-3 py-2 text-xs text-ink2">Candidates are the diseases in {d.names[a]}'s stored neighbour lists of the enabled layers. A high fused score with low coverage rests on few layers: read the two together.</p>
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
