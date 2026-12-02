// The Map: the diseasome networks and the disease embedding in one view (mode toggle). Phase 3 turns this
// into a semantic-zoom map with overlays; this version keeps both layouts, search-to-fly, and the lasso.
import Graph from "graphology";
import { useEffect, useMemo, useRef, useState } from "react";
import SigmaView, { type SigmaHandle } from "../components/SigmaView";
import { SearchBox } from "../components/Search";
import { Empty, ErrorBox, Loading, Panel, Stat, useAsync } from "../components/ui";
import { diseasome, meta, searchIndex, umap } from "../lib/data";
import { entityHref, href, setParams, useRoute } from "../lib/router";
import { CAT, OTHER, fmt, pretty } from "../lib/style";

const LAYERS = [
  { key: "genes", label: "Shared genes" }, { key: "symptoms", label: "Shared symptoms" },
  { key: "drugs", label: "Shared drugs" }, { key: "multiplex", label: "Linked in ≥ 2 layers" },
];

export default function MapPage() {
  const { params } = useRoute();
  const mode = params.get("mode") === "embedding" ? "embedding" : "network";
  useEffect(() => { document.title = "Map · Disease Intelligence Graph"; }, []);
  return (
    <div className="mx-auto max-w-7xl space-y-3 px-4 pb-24 pt-4 sm:px-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Map of diseases</h1>
          <p className="text-sm text-ink2">{mode === "network" ? "Diseases linked by what they share. Close = similar; colours = communities or MONDO categories."
            : "Each dot is a disease, placed by a graph embedding: neighbours share genes, drugs and symptoms."}</p>
        </div>
        <div className="flex rounded-md border border-line p-0.5" role="group" aria-label="Map type">
          {(["network", "embedding"] as const).map((m) => (
            <button key={m} type="button" aria-pressed={mode === m} onClick={() => setParams({ mode: m === "network" ? null : m, focus: null })}
              className={`rounded px-3 py-1.5 text-sm ${mode === m ? "bg-accent text-white" : "text-ink2 hover:text-ink"}`}>
              {m === "network" ? "Disease network" : "Embedding"}</button>
          ))}
        </div>
      </header>
      {mode === "network" ? <Network params={params} /> : <Embedding params={params} />}
    </div>
  );
}

function Network({ params }: { params: URLSearchParams }) {
  const layer = params.get("layer") || "genes";
  const colorBy = params.get("color") === "category" ? "category" : "community";
  const focus = params.get("focus");
  const sig = useRef<SigmaHandle>(null);
  const { data, error, retry } = useAsync(() => Promise.all([diseasome(layer), searchIndex(), meta()]), [layer]);
  const built = useMemo(() => {
    if (!data) return null;
    const [L, ix] = data;
    const key = (k: number) => (colorBy === "community" ? L.community[k] : ix.d.cat[L.nodes[k]]);
    const counts = new Map<number, number>();
    L.nodes.forEach((_, k) => counts.set(key(k), (counts.get(key(k)) ?? 0) + 1));
    const top = [...counts.entries()].filter(([g]) => g >= 0).sort((a, b) => b[1] - a[1]).slice(0, 7);
    const color = new Map(top.map(([g], i) => [g, CAT[i]]));
    const g = new Graph({ type: "undirected" });
    const deg = new Array(L.nodes.length).fill(0);
    for (let e = 0; e < L.edges.length; e += 2) { deg[L.edges[e]]++; deg[L.edges[e + 1]]++; }
    L.nodes.forEach((di, k) => g.addNode(ix.d.ids[di], { x: L.x[k], y: L.y[k], size: 1.5 + Math.sqrt(deg[k]) * 0.9,
      label: ix.d.names[di], color: color.get(key(k)) ?? OTHER }));
    for (let e = 0; e < L.edges.length; e += 2) {
      const a = ix.d.ids[L.nodes[L.edges[e]]], b = ix.d.ids[L.nodes[L.edges[e + 1]]];
      if (!g.hasEdge(a, b)) g.addEdge(a, b, { size: 0.4 });
    }
    const legend = top.map(([grp, n], i) => ({ color: CAT[i], label: colorBy === "community" ? `community ${i + 1} (${fmt(n)})` : `${pretty(ix.categories[grp])} (${fmt(n)})` }));
    const rest = L.nodes.length - top.reduce((a, [, n]) => a + n, 0);
    if (rest > 0) legend.push({ color: OTHER, label: `other (${fmt(rest)})` });
    return { g, legend, L };
  }, [data, colorBy]);
  useEffect(() => { if (built && focus) setTimeout(() => sig.current?.focus(focus), 300); }, [built, focus]);
  const ls = data && layer !== "multiplex" ? (data[2].netsci.diseasome as { layers?: Record<string, Record<string, number>> }).layers?.[layer] : undefined;
  return (
    <div className="space-y-3" data-ready={built ? "1" : undefined}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap rounded-md border border-line p-0.5" role="group" aria-label="Link type">
          {LAYERS.map((l) => (
            <button key={l.key} type="button" aria-pressed={layer === l.key} onClick={() => setParams({ layer: l.key === "genes" ? null : l.key, focus: null })}
              className={`rounded px-3 py-1 text-sm ${layer === l.key ? "bg-panel font-medium text-ink ring-1 ring-line" : "text-ink2 hover:text-ink"}`}>{l.label}</button>
          ))}
        </div>
        <label className="text-sm text-ink2">Colour by{" "}
          <select value={colorBy} onChange={(e) => setParams({ color: e.target.value === "community" ? null : e.target.value })}
            className="rounded border border-line px-2 py-1 text-sm text-ink">
            <option value="community">Leiden community</option><option value="category">MONDO category</option></select></label>
        <div className="w-full max-w-xs"><SearchBox kinds={["disease"]} onPick={(h) => setParams({ focus: h.id })} placeholder="Fly to a disease" label="Fly to a disease" /></div>
      </div>
      {error ? <ErrorBox error={error} retry={retry} what="the map" /> : null}
      {!built && !error && <Loading what="network" />}
      {built && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
          <Panel title={`Diseases linked by ${LAYERS.find((l) => l.key === layer)?.label.toLowerCase()}`} name={`map_${layer}_${colorBy}`}
            onExport={() => sig.current?.exportPng(`map_${layer}_${colorBy}`)}
            subtitle={<>{fmt(built.L.nodes.length)} diseases · strongest {built.L.edgeCap} links per disease shown (of {fmt(built.L.edgesBeforeCap)}) · DrL layout · labels appear as you zoom</>}>
            <ul className="flex flex-wrap gap-x-3 gap-y-1 px-4 pt-3 text-xs">{built.legend.map((l) => <li key={l.label}><span className="mr-1 inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: l.color }} />{l.label}</li>)}</ul>
            <SigmaView ref={sig} graph={built.g} selected={focus} labelThreshold={14} onSelect={(n) => setParams({ focus: n })} height={600} />
          </Panel>
          <aside className="space-y-3">
            {focus && built.g.hasNode(focus) ? (
              <div className="rounded-lg border border-line p-4 text-sm">
                <a className="link font-semibold" href={entityHref(focus)}>{built.g.getNodeAttribute(focus, "label")}</a>
                <div className="text-xs text-ink2">{built.g.degree(focus)} links in this view</div>
                <ul className="mt-2 max-h-72 space-y-0.5 overflow-y-auto text-xs">
                  {built.g.neighbors(focus).slice(0, 40).map((n) => <li key={n}><button type="button" className="link text-left" onClick={() => setParams({ focus: n })}>{built.g.getNodeAttribute(n, "label")}</button></li>)}
                </ul>
                <a className="link mt-2 inline-block text-xs" href={href("compare", null, { ids: [focus, ...built.g.neighbors(focus).slice(0, 2)].join(",") })}>Compare with its two closest →</a>
              </div>
            ) : focus ? <Empty>This disease has no links in this view. Try another link type.</Empty>
              : <Empty>Click a disease, or search to fly to one. Scroll to zoom, drag to pan.</Empty>}
            {ls && <div className="grid grid-cols-2 gap-2">
              <Stat label="Modularity" value={(ls.modularity as number).toFixed(2)} />
              <Stat label="Communities ≥ 10" value={ls.communities_ge_10} />
              <Stat label="ARI vs MONDO" value={(ls.ari_vs_mondo_category as number).toFixed(2)} />
              <Stat label="NMI vs MONDO" value={(ls.nmi_vs_mondo_category as number).toFixed(2)} />
            </div>}
            <p className="text-xs text-ink2">Links are shared genes, symptoms or drugs: associations, not shared mechanisms. ARI/NMI measure how
              closely the communities follow MONDO's own categories (0 = not at all, 1 = exactly).</p>
          </aside>
        </div>
      )}
    </div>
  );
}

type Pt = [number, number];
function inside(p: Pt, poly: Pt[]): boolean {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}

function Embedding({ params }: { params: URLSearchParams }) {
  const { data, error, retry } = useAsync(() => Promise.all([umap(), searchIndex()]), []);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [lasso, setLasso] = useState<Pt[]>([]);
  const [drawing, setDrawing] = useState(false);
  const W = 900, H = 640, PAD = 20;
  const view = useMemo(() => {
    if (!data) return null;
    const [U, ix] = data;
    const q = (a: number[], f: number) => a[Math.floor(f * (a.length - 1))];
    const xs = [...U.x].sort((a, b) => a - b), ys = [...U.y].sort((a, b) => a - b);
    const [x0, x1, y0, y1] = [q(xs, 0.01), q(xs, 0.99), q(ys, 0.01), q(ys, 0.99)];
    const pts: Pt[] = U.x.map((x, k) => [PAD + ((x - x0) / (x1 - x0)) * (W - 2 * PAD), H - PAD - ((U.y[k] - y0) / (y1 - y0)) * (H - 2 * PAD)]);
    const counts = new Map<number, number>();
    U.nodes.forEach((di) => counts.set(ix.d.cat[di], (counts.get(ix.d.cat[di]) ?? 0) + 1));
    const cats = [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([c, n]) => ({ c, name: ix.categories[c], n }));
    return { U, ix, pts, cats };
  }, [data]);
  const catName = params.get("cat") ?? view?.cats[0]?.name ?? "";
  const catIdx = view ? view.ix.categories.indexOf(catName) : -1;
  useEffect(() => {
    const cv = canvas.current;
    if (!cv || !view) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = W * dpr; cv.height = H * dpr;
    const ctx = cv.getContext("2d")!;
    ctx.scale(dpr, dpr);
    ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, W, H);
    const draw = (hi: boolean) => view.pts.forEach(([x, y], k) => {
      const on = view.ix.d.cat[view.U.nodes[k]] === catIdx;
      if (on !== hi) return;
      ctx.fillStyle = on ? CAT[0] : OTHER; ctx.globalAlpha = on ? 0.9 : 0.35;
      const s = on ? 3.2 : 2.2; ctx.fillRect(x - s / 2, y - s / 2, s, s);
    });
    draw(false); draw(true);
    ctx.globalAlpha = 1;
    if (lasso.length > 1) {
      ctx.strokeStyle = "#191919"; ctx.lineWidth = 1.5; ctx.setLineDash([5, 4]);
      ctx.beginPath(); ctx.moveTo(...lasso[0]); lasso.forEach((p) => ctx.lineTo(...p));
      if (!drawing) ctx.closePath();
      ctx.stroke(); ctx.setLineDash([]);
    }
  }, [view, catIdx, lasso, drawing]);
  const selected = useMemo(() => (!view || drawing || lasso.length < 3 ? [] : view.pts.map((p, k) => (inside(p, lasso) ? k : -1)).filter((k) => k >= 0)), [view, lasso, drawing]);
  const at = (e: React.PointerEvent): Pt => { const r = canvas.current!.getBoundingClientRect(); return [((e.clientX - r.left) / r.width) * W, ((e.clientY - r.top) / r.height) * H]; };
  if (error) return <ErrorBox error={error} retry={retry} what="the embedding" />;
  if (!view) return <Loading what="embedding" />;
  const byCat = new Map<string, number>();
  selected.forEach((k) => { const c = view.ix.categories[view.ix.d.cat[view.U.nodes[k]]]; byCat.set(c, (byCat.get(c) ?? 0) + 1); });
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]" data-ready="1">
      <Panel title="Embedding space" name={`umap_${catName}`}
        subtitle={<>UMAP of {fmt(view.U.nodes.length)} disease embeddings (node2vec on the core graph, MONDO hierarchy excluded) · drag to lasso · view clipped to the 1st–99th percentile</>}>
        <div className="flex flex-wrap items-center gap-3 px-4 pt-3 text-sm">
          <label className="text-ink2">Highlight{" "}
            <select value={catName} onChange={(e) => setParams({ cat: e.target.value })} className="rounded border border-line px-2 py-1 text-ink">
              {view.cats.map((c) => <option key={c.name} value={c.name}>{pretty(c.name)} ({fmt(c.n)})</option>)}</select></label>
          <span className="text-xs"><span className="mr-1 inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: CAT[0] }} />{pretty(catName)}
            <span className="ml-3 mr-1 inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: OTHER }} />all other diseases</span>
        </div>
        <canvas ref={canvas} style={{ width: "100%", aspectRatio: `${W}/${H}`, touchAction: "none" }} className="block cursor-crosshair"
          aria-label="Disease embedding scatter; drag to select a region. The category table on the right lists the selection."
          onPointerDown={(e) => { setDrawing(true); setLasso([at(e)]); (e.target as Element).setPointerCapture(e.pointerId); }}
          onPointerMove={(e) => drawing && setLasso((l) => [...l, at(e)])} onPointerUp={() => setDrawing(false)} />
      </Panel>
      <aside className="rounded-lg border border-line p-4 text-sm">
        {selected.length ? (
          <>
            <div className="font-semibold">{fmt(selected.length)} diseases selected</div>
            <ul className="mt-2 space-y-0.5 text-xs">{[...byCat.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6).map(([c, n]) => <li key={c} className="flex justify-between"><span>{pretty(c)}</span><span className="tabular">{fmt(n)}</span></li>)}</ul>
            <a className="link mt-2 inline-block text-xs" href={href("compare", null, { ids: selected.slice(0, 4).map((k) => view.ix.d.ids[view.U.nodes[k]]).join(",") })}>Compare the first four →</a>
            <ul className="mt-2 max-h-96 space-y-0.5 overflow-y-auto text-xs">{selected.slice(0, 200).map((k) => { const di = view.U.nodes[k];
              return <li key={k}><a className="link" href={entityHref(view.ix.d.ids[di])}>{view.ix.d.names[di]}</a></li>; })}</ul>
            <button type="button" className="link mt-2 text-xs" onClick={() => setLasso([])}>Clear selection</button>
          </>
        ) : <span className="text-xs text-ink2">Drag on the map to draw a lasso around a region and list its diseases.</span>}
      </aside>
    </div>
  );
}
