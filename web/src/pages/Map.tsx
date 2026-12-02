// The Map (Phase 3): one navigable map of diseases. Base layer: the fused embedding (graph + text + phenotype, UMAP)
// with labelled Leiden regions, or a network layer (shared genes, drugs, symptoms, clinical comorbidity) with a
// disparity-filter backbone slider. Semantic zoom, lasso -> summary, overlays, search-to-fly. Every state is in the URL.
import Graph from "graphology";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import MapCanvas, { type MapCanvasHandle, type MapLabel, type Satellite } from "../components/MapCanvas";
import { Metric } from "../components/Metric";
import { SearchBox } from "../components/Search";
import { ErrorBox, Loading, Panel, useAsync } from "../components/ui";
import { mapEmbedding, mapNet, mapOverlays, mapSummary, type MapRegion, type MapSummary } from "../lib/data";
import { getSandboxOverlay, onSandboxOverlay } from "../lib/sandboxStore";
import { entityHref, go, href, setParams, useRoute } from "../lib/router";
import { CAT, fmt, OTHER, pct, pretty, seqColor } from "../lib/style";

const LAYERS = [
  { key: "embedding", label: "Similarity map" }, { key: "genes", label: "Shared genes" }, { key: "drugs", label: "Shared drugs" },
  { key: "symptoms", label: "Shared symptoms" }, { key: "comorbidity", label: "Clinical comorbidity" },
  { key: "multiplex", label: "Linked in ≥ 2 layers" },
];
const LAYER_NAME: Record<string, string> = { genes: "genes", drugs: "drugs", symptoms: "symptoms", comorbidity: "comorbidity" };
// default slider position: symptoms has no links at α ≤ 0.05; multiplex α is the 2nd-best per-layer α (6 links ≤ 0.05)
const DEFAULT_ALPHA: Record<string, number> = { symptoms: 0.2, multiplex: 0.5 };
interface Overlay { key: string; label: string; col?: string; value: (v: number) => number; legend: [string, string]; note: string }
const OVERLAYS: Overlay[] = [
  { key: "category", label: "MONDO category", value: (v) => v, legend: ["", ""], note: "" },
  { key: "evidence", label: "Evidence density", col: "evidence", value: (v) => Math.log10(1 + v) / 4.5, legend: ["few edges", "10⁴+ edges"], note: "All edges touching the disease, log scale." },
  { key: "nonGenetic", label: "Non-genetic share", col: "nonGenetic", value: (v) => v, legend: ["0%", "100%"], note: "Share of clinical comorbidities with no shared gene or module overlap (Austrian data; ≥ 3 partners with genes)." },
  { key: "inflammation", label: "Near inflammation", col: "inflammation", value: (z) => Math.min(1, Math.max(0, -z / 6)), legend: ["z ≥ 0", "z ≤ −6"], note: "Endophenotype proximity z; ≤ −2 is close." },
  { key: "thrombosis", label: "Near thrombosis", col: "thrombosis", value: (z) => Math.min(1, Math.max(0, -z / 6)), legend: ["z ≥ 0", "z ≤ −6"], note: "Endophenotype proximity z; ≤ −2 is close." },
  { key: "fibrosis", label: "Near fibrosis", col: "fibrosis", value: (z) => Math.min(1, Math.max(0, -z / 6)), legend: ["z ≥ 0", "z ≤ −6"], note: "Endophenotype proximity z; ≤ −2 is close." },
  { key: "oxidative", label: "Near oxidative stress", col: "oxidative", value: (z) => Math.min(1, Math.max(0, -z / 6)), legend: ["z ≥ 0", "z ≤ −6"], note: "Endophenotype proximity z; ≤ −2 is close." },
  { key: "understudied", label: "Understudied module genes", col: "understudied", value: (v) => Math.min(1, Math.sqrt(v) / 5), legend: ["0", "25+"], note: "Genes in a significant module with few papers (bottom quartile, PubTator3)." },
  { key: "foods", label: "Food-compound proximity", col: "foods", value: (v) => Math.min(1, v / 8), legend: ["0", "8 compounds"], note: "Polyphenols whose targets sit close to the module (z ≤ −2). Hypotheses." },
  { key: "sandbox", label: "Your sandbox result", value: (z) => Math.min(1, Math.max(0, -z / 6)), legend: ["z ≥ 0", "z ≤ −6"], note: "Proximity of the genes you pasted in the sandbox. Held in this tab's memory only." },
];
const ENDO_KEYS = ["inflammation", "thrombosis", "fibrosis", "oxidative"];

export default function MapPage() {
  const { params } = useRoute();
  const layer = LAYERS.some((l) => l.key === params.get("layer")) ? params.get("layer")! : "embedding";
  const overlayKey = params.get("overlay") ?? "category";
  const overlay = OVERLAYS.find((o) => o.key === overlayKey) ?? OVERLAYS[0];
  const only = params.get("only") === "1";
  const focus = params.get("focus");
  const sandboxRes = useSyncExternalStore(onSandboxOverlay, getSandboxOverlay);
  const [sel, setSel] = useState<string[] | null>(null);
  const [lasso, setLasso] = useState(false);
  const [needSum, setNeedSum] = useState(false);
  const canvas = useRef<MapCanvasHandle>(null);
  useEffect(() => { document.title = "Map · Disease Intelligence Graph"; }, []);
  useEffect(() => { setSel(null); }, [layer]);

  const base = useAsync(() => Promise.all([layer === "embedding" ? mapEmbedding() : mapNet(layer), mapOverlays()]), [layer]);
  const sum = useAsync(() => (needSum || sel ? mapSummary() : Promise.resolve(null)), [needSum, !!sel]);
  // type the payload by its shape, not by the URL: while a new layer loads, the previous layer's data is still here
  const net = base.data && "nodes" in base.data[0] ? base.data[0] : null;
  const alphaMax = net?.alphaMax ?? 1;
  const alpha = Math.min(Number(params.get("alpha") ?? DEFAULT_ALPHA[layer] ?? 0.05), alphaMax);
  const labelMin = net?.labelMin ?? 20;

  const built = useMemo(() => {
    if (!base.data) return null;
    const [B, ov] = base.data;
    // names and categories come with the overlays (same ids), not from the 1.5 MB search index
    const ix = { d: { ids: ov.ids, names: ov.names, cat: ov.cat }, categories: ov.categories };
    const nameOf = new Map(ix.d.ids.map((id, i) => [id, i]));
    const ovIx = new Map(ov.ids.map((id, i) => [id, i]));
    const nodes = "ids" in B ? B.ids : B.nodes;
    const groups: number[] = "ids" in B ? B.region : B.community;
    const regions: MapRegion[] = "ids" in B ? B.regions : B.groups;
    // MONDO category colours: 7 largest + other
    const catCount = new Map<number, number>();
    nodes.forEach((id) => { const c = ix.d.cat[nameOf.get(id) ?? -1]; catCount.set(c, (catCount.get(c) ?? 0) + 1); });
    const topCats = [...catCount.entries()].filter(([c]) => c !== undefined).sort((a, b) => b[1] - a[1]).slice(0, 7).map(([c]) => c);
    const col = overlay.col ? ov.cols.indexOf(overlay.col) : -1;
    const g = new Graph({ type: "undirected", multi: false });
    let withVal = 0, close = 0;
    nodes.forEach((id, k) => {
      const di = nameOf.get(id);
      const cat = di !== undefined ? ix.d.cat[di] : -1;
      let color = CAT[topCats.indexOf(cat)] ?? OTHER;
      let v: number | null = null;
      if (overlay.key === "sandbox") v = sandboxRes?.z.get(id) ?? null;
      else if (col >= 0) v = ov.rows[ovIx.get(id) ?? -1]?.[col] ?? null;
      if (overlay.key !== "category") {
        color = v === null ? "#e4e4e4" : seqColor(overlay.value(v));
        if (v !== null) withVal++;
        if (v !== null && (ENDO_KEYS.includes(overlay.key) || overlay.key === "sandbox") && v <= -2) close++;
      }
      const evn = ov.rows[ovIx.get(id) ?? -1]?.[0] ?? 0;
      g.addNode(id, { x: B.x[k], y: B.y[k], size: 1.3 + 0.45 * Math.log10(1 + evn) + (overlay.key !== "category" && v !== null ? 0.8 : 0), color,
        label: di !== undefined ? ix.d.names[di] : id, group: groups[k], value: v, zIndex: v !== null ? 1 : 0 });
    });
    if (net) for (const [a, b, w, al, , mask] of net.edges) {
      const x = nodes[a], y = nodes[b];
      const via = mask !== undefined && net.layers ? net.layers.filter((_, i) => mask & (1 << i)).map((l) => LAYER_NAME[l] ?? l) : undefined;
      if (!g.hasEdge(x, y)) g.addEdge(x, y, { size: 0.4 + Math.min(1.5, Math.log10(1 + w)), alpha: al, via });
    }
    const labels: MapLabel[] = regions.filter((r) => r.size >= labelMin).map((r) => ({ key: String(r.id), x: r.x, y: r.y, size: r.size,
      text: r.label.length > 38 ? r.label.slice(0, 37) + "…" : r.label }));
    const legend = overlay.key === "category" ? [...topCats.map((c, i) => ({ color: CAT[i], label: pretty(ix.categories[c] ?? "other") })), { color: OTHER, label: "other" }] : null;
    return { g, labels, legend, regions, groups, nodes, nameOf, ix, withVal, close };
  }, [base.data, overlay, sandboxRes, net, labelMin]);

  const highlight = useMemo(() => {
    if (!built) return null;
    if (sel) return new Set(sel);
    if (only && (ENDO_KEYS.includes(overlay.key) || overlay.key === "sandbox")) {
      const s = new Set<string>();
      built.g.forEachNode((n, a) => { if (a.value !== null && a.value <= -2) s.add(n); });
      return s;
    }
    return null;
  }, [built, sel, only, overlay]);

  const edgeStats = useMemo(() => {
    if (!net) return null;
    const kept = net.edges.filter((e) => e[3] <= alpha);
    return { kept: kept.length, sig: kept.filter((e) => e[4] !== null && e[4] < 0.05).length, hasQ: net.edges.some((e) => e[4] !== null),
      nodes: new Set(kept.flatMap((e) => [e[0], e[1]])).size };
  }, [net, alpha]);

  const satellites = useMemo(() => {
    const S = sum.data;
    if (!S) return undefined;
    const ix = new Map(S.ids.map((id, i) => [id, i]));
    return (d: string): Satellite[] | null => {
      const r = S.rows[ix.get(d) ?? -1];
      if (!r) return null;
      return [...r[0].slice(0, 5).map((k) => ({ id: S.genes[k][0], label: S.genes[k][1], kind: "gene" as const })),
        ...r[2].slice(0, 3).map((k) => ({ id: S.drugs[k][0], label: S.drugs[k][1].toLowerCase(), kind: "drug" as const }))];
    };
  }, [sum.data]);

  useEffect(() => { if (built && focus) setTimeout(() => canvas.current?.flyTo(focus), 250); }, [built, focus]);

  if (base.error) return <div className="p-5"><ErrorBox error={base.error} retry={base.retry} what="the map" /></div>;
  const regionSel = (r: MapRegion) => built && setSel(built.nodes.filter((_, k) => built.groups[k] === r.id));
  return (
    <div className="mx-auto max-w-[1500px] space-y-3 px-4 pb-24 pt-4 sm:px-5" data-ready={built ? "1" : undefined}>
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Map of diseases</h1>
          <p className="max-w-3xl text-sm text-ink2">{layer === "embedding"
            ? "Each dot is a disease, placed by a fused embedding of its graph neighbourhood, its MONDO text and its symptom profile. Labelled regions are automatic clusters. Zoom in for diseases, then genes and drugs."
            : layer === "multiplex"
              ? "Diseases linked in at least two layers (shared genes, drugs, symptoms, clinical comorbidity). The slider keeps links that are backbone links in at least two layers."
              : "Diseases linked by what they share. Use the slider to keep only the statistically strongest links (disparity-filter backbone)."}</p>
        </div>
        <div className="w-full max-w-xs"><SearchBox kinds={["disease"]} onPick={(h) => setParams({ focus: h.id })} placeholder="Fly to a disease" label="Fly to a disease" /></div>
      </header>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <div className="flex flex-wrap rounded-md border border-line p-0.5" role="group" aria-label="Base layer">
          {LAYERS.map((l) => (
            <button key={l.key} type="button" aria-pressed={layer === l.key} onClick={() => setParams({ layer: l.key === "embedding" ? null : l.key, alpha: null, focus: null })}
              className={`rounded px-3 py-1 ${layer === l.key ? "bg-accent text-white" : "text-ink2 hover:text-ink"}`}>{l.label}</button>))}
        </div>
        <label className="text-ink2">Colour / overlay{" "}
          <select value={overlay.key} onChange={(e) => setParams({ overlay: e.target.value === "category" ? null : e.target.value, only: null })} className="rounded border border-line px-2 py-1 text-ink">
            {OVERLAYS.map((o) => <option key={o.key} value={o.key} disabled={o.key === "sandbox" && !sandboxRes}>{o.label}{o.key === "sandbox" && !sandboxRes ? " (run the sandbox first)" : ""}</option>)}
          </select></label>
        {(ENDO_KEYS.includes(overlay.key) || overlay.key === "sandbox") && (
          <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={only} onChange={(e) => setParams({ only: e.target.checked ? "1" : null })} />
            only diseases close to it (z ≤ −2)</label>)}
        <button type="button" aria-pressed={lasso} onClick={() => setLasso(!lasso)}
          className={`rounded-md border px-3 py-1 ${lasso ? "border-accent bg-accent/10 text-accent" : "border-line text-ink2 hover:text-ink"}`}>
          {lasso ? "Lasso on: draw around a region" : "Lasso select"}</button>
      </div>
      {net && edgeStats && (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-line px-3 py-2 text-sm">
          <label htmlFor="alpha" className="font-medium">Backbone <Metric k="disparity" value={alpha} /></label>
          <input id="alpha" type="range" min={-3} max={Math.log10(alphaMax)} step={0.05} value={Math.log10(alpha)} className="w-64"
            onChange={(e) => setParams({ alpha: (10 ** Number(e.target.value)).toPrecision(2) })} aria-valuetext={`alpha ${alpha}`} />
          <span className="tabular">α ≤ {alpha < 0.01 ? alpha.toExponential(1) : alpha.toPrecision(2)}: <b>{fmt(edgeStats.kept)}</b> of {fmt(net.edgesTotal)} links kept, {fmt(edgeStats.nodes)} diseases
            {edgeStats.hasQ && <> · {fmt(edgeStats.sig)} also FDR &lt; 0.05</>}</span>
          {net.alphaMax < 1 && <span className="text-xs text-ink2">(only links with α ≤ {net.alphaMax} are loaded)</span>}
          <a className="link text-xs" href={href("methods") + "#v2-map"}>how the threshold changes usefulness →</a>
        </div>
      )}
      {!built ? <Loading what="map" /> : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
          <Panel title={LAYERS.find((l) => l.key === layer)!.label} name={`map_${layer}_${overlay.key}`} onExport={() => canvas.current?.exportPng(`map_${layer}_${overlay.key}`)}
            subtitle={<>{fmt(built.nodes.length)} diseases · {built.regions.filter((r) => r.size >= labelMin).length} labelled regions · scroll to zoom · drag to pan · double-click to open
              {overlay.key !== "category" && <> · {fmt(built.withVal)} with a value{built.close ? `, ${fmt(built.close)} close (z ≤ −2)` : ""}</>}</>}>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 pt-2 text-xs">
              {built.legend ? built.legend.map((l) => <span key={l.label}><span className="mr-1 inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: l.color }} />{l.label}</span>)
                : <><span>{overlay.legend[0]}</span><span className="inline-block h-2.5 w-32 rounded-sm" style={{ background: `linear-gradient(90deg, ${seqColor(0)}, ${seqColor(0.5)}, ${seqColor(1)})` }} />
                  <span>{overlay.legend[1]}</span><span className="text-ink2">· grey: no data · {overlay.note}</span></>}
            </div>
            <MapCanvas ref={canvas} graph={built.g} height={640} labels={built.labels} alpha={net ? alpha : 1} selected={focus} highlight={highlight}
              lasso={lasso} onLasso={(s) => { setSel(s); setLasso(false); }} onSelect={(n) => setParams({ focus: n })} onOpen={(id) => go(entityHref(id))}
              satellites={satellites} onNeedSatellites={() => !needSum && setNeedSum(true)} dimOnFocus={!!net} />
          </Panel>
          <aside className="space-y-3">
            {sel ? <Selection ids={sel} S={sum.data} names={built} onClear={() => setSel(null)} />
              : focus && built.g.hasNode(focus) ? <Focus id={focus} g={built.g} />
                : <Regions regions={built.regions} min={labelMin} onPick={(r) => { canvas.current?.flyToPoint(r.x, r.y); regionSel(r); }} />}
          </aside>
        </div>
      )}
    </div>
  );
}

function Regions({ regions, min, onPick }: { regions: MapRegion[]; min: number; onPick: (r: MapRegion) => void }) {
  const rs = [...regions].filter((r) => r.size >= min).sort((a, b) => b.size - a.size);
  return (
    <Panel title="Regions" subtitle="Automatic clusters, labelled by their main MONDO category and most enriched Reactome pathway. Select one to summarise it.">
      <ul className="max-h-[560px] divide-y divide-line overflow-y-auto text-sm">
        {rs.map((r) => (
          <li key={r.id}><button type="button" onClick={() => onPick(r)} className="w-full px-4 py-1.5 text-left hover:bg-panel">
            <span className="font-medium">{pretty(r.category ?? "other")}</span>{r.pathway && <span className="text-ink2"> · {r.pathway}</span>}
            <span className="block text-xs text-ink2">{fmt(r.size)} diseases · {pct(r.category_share)} {pretty(r.category ?? "")}</span></button></li>))}
      </ul>
    </Panel>
  );
}

function Focus({ id, g }: { id: string; g: Graph }) {
  const nb = g.neighbors(id).filter((n) => !n.startsWith("sat:"));
  return (
    <Panel title={g.getNodeAttribute(id, "label")} subtitle={`${nb.length} links in this view`}>
      <div className="space-y-2 p-4 text-sm">
        <a className="link" href={entityHref(id)}>Open the disease page →</a>
        {nb.length > 0 && <ul className="max-h-72 space-y-0.5 overflow-y-auto text-xs">{nb.slice(0, 40).map((n) => (
          <li key={n}><button type="button" className="link text-left" onClick={() => setParams({ focus: n })}>{g.getNodeAttribute(n, "label")}</button>
            {g.getEdgeAttribute(id, n, "via") && <span className="text-ink2"> · {(g.getEdgeAttribute(id, n, "via") as string[]).join(" + ")}</span>}</li>))}</ul>}
        {nb.length > 0 && <a className="link text-xs" href={href("compare", null, { ids: [id, ...nb.slice(0, 2)].join(",") })}>Compare with its two closest →</a>}
      </div>
    </Panel>
  );
}

function Selection({ ids, S, names, onClear }: { ids: string[]; S: MapSummary | null; names: { g: Graph; ix: { d: { cat: number[] }; categories: string[] }; nameOf: Map<string, number> }; onClear: () => void }) {
  const r = useMemo(() => {
    if (!S) return null;
    const pos = new Map(S.ids.map((id, i) => [id, i]));
    const tally = (k: 0 | 1 | 2) => {
      const all = new Map<number, number>(), sel = new Map<number, number>();
      S.rows.forEach((row) => row[k].forEach((x) => all.set(x, (all.get(x) ?? 0) + 1)));
      ids.forEach((id) => S.rows[pos.get(id) ?? -1]?.[k].forEach((x) => sel.set(x, (sel.get(x) ?? 0) + 1)));
      return [...sel.entries()].filter(([, n]) => n >= 2).map(([x, n]) => ({ x, n, fold: (n / ids.length) / ((all.get(x) ?? 1) / S.rows.length) }))
        .sort((a, b) => b.n * Math.log2(1 + b.fold) - a.n * Math.log2(1 + a.fold)).slice(0, 10);
    };
    const ev = ids.map((id) => [id, S.rows[pos.get(id) ?? -1]?.[3] ?? 0] as const).sort((a, b) => b[1] - a[1]);
    return { genes: tally(0), pathways: tally(1), drugs: tally(2), ev };
  }, [S, ids]);
  const cats = new Map<string, number>();
  ids.forEach((id) => { const c = names.ix.categories[names.ix.d.cat[names.nameOf.get(id) ?? -1]] ?? "other"; cats.set(c, (cats.get(c) ?? 0) + 1); });
  return (
    <Panel title={`${fmt(ids.length)} diseases selected`} actions={<button type="button" className="rounded border border-line px-2 py-1 text-xs" onClick={onClear}>Clear</button>}>
      <div className="space-y-3 p-4 text-sm">
        <ul className="space-y-0.5 text-xs">{[...cats.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([c, n]) => (
          <li key={c} className="flex justify-between"><span>{pretty(c)}</span><span className="tabular">{fmt(n)}</span></li>))}</ul>
        {!r ? <Loading what="region summary" /> : (
          <>
            <Block title="Top shared genes" items={r.genes.map((g) => [S!.genes[g.x][1], g.n, g.fold, entityHref(S!.genes[g.x][0])])} n={ids.length} />
            <Block title="Enriched pathways" items={r.pathways.map((p) => [S!.pathways[p.x], p.n, p.fold, null])} n={ids.length} />
            <Block title="Approved drugs" items={r.drugs.map((d) => [S!.drugs[d.x][1].toLowerCase(), d.n, d.fold, entityHref(S!.drugs[d.x][0])])} n={ids.length} />
            <EndoBlock ids={ids} />
            <a className="link block text-sm font-medium" href={href("compare", null, { ids: r.ev.slice(0, 4).map((x) => x[0]).join(",") })}>Compare these (the 4 best-documented) →</a>
            <details className="text-xs"><summary className="cursor-pointer">All selected diseases</summary>
              <ul className="mt-1 max-h-60 space-y-0.5 overflow-y-auto">{ids.slice(0, 300).map((id) => <li key={id}><a className="link" href={entityHref(id)}>{names.g.getNodeAttribute(id, "label")}</a></li>)}</ul></details>
          </>
        )}
      </div>
    </Panel>
  );
}

function Block({ title, items, n }: { title: string; items: [string, number, number, string | null][]; n: number }) {
  return (
    <div>
      <div className="text-xs font-semibold uppercase tracking-wide text-ink2">{title}</div>
      {items.length ? <ul className="mt-1 space-y-0.5 text-xs">{items.map(([lab, k, fold, to]) => (
        <li key={lab} className="flex justify-between gap-2"><span className="min-w-0 truncate">{to ? <a className="link" href={to}>{lab}</a> : lab}</span>
          <span className="tabular shrink-0 text-ink2">{k}/{n} · {fold.toFixed(1)}×</span></li>))}</ul>
        : <p className="text-xs text-ink2">None shared by two or more selected diseases.</p>}
    </div>
  );
}

function EndoBlock({ ids }: { ids: string[] }) {
  const { data } = useAsync(mapOverlays, []);
  if (!data) return null;
  const pos = new Map(data.ids.map((id, i) => [id, i]));
  const rows = ENDO_KEYS.map((k) => {
    const c = data.cols.indexOf(k);
    let have = 0, close = 0;
    ids.forEach((id) => { const v = data.rows[pos.get(id) ?? -1]?.[c]; if (v !== null && v !== undefined) { have++; if (v <= -2) close++; } });
    return { k, have, close };
  });
  return (
    <div>
      <div className="text-xs font-semibold uppercase tracking-wide text-ink2">Endophenotype overlap <Metric k="endoZ" /></div>
      <ul className="mt-1 space-y-0.5 text-xs">{rows.map((r) => (
        <li key={r.k} className="flex justify-between"><span className="capitalize">{r.k === "oxidative" ? "oxidative stress" : r.k}</span>
          <span className="tabular text-ink2">{r.have ? `${r.close} of ${r.have} close` : "no tested diseases"}</span></li>))}</ul>
    </div>
  );
}
