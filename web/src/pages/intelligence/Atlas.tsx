// Disease atlas: a 2-D UMAP of one embedding space drawn on a canvas (tens of thousands of points), with a
// searchable picker and a neighbour list as the path that needs no pointer.
import { useEffect, useMemo, useRef, useState } from "react";
import { Empty, ErrorBox, Loading, Panel, useAsync } from "../../components/ui";
import { downloadCsv } from "../../lib/csv";
import { neighboursOf } from "../../lib/multiplex";
import { entityHref, href, setParams, useRoute } from "../../lib/router";
import { togglePin, usePins } from "../../lib/selection";
import { CAT, fmt, OTHER, pretty } from "../../lib/style";
import { v4Atlas, v4Diseases, v4Layer } from "../../lib/v4";
import { catOf, DiseasePicker, Note, num, rareOf, rowOfId, SaveButton, type ViewProps } from "./common";

const H = 560, PAD = 16;

export default function Atlas({ reg }: ViewProps) {
  const { params } = useRoute();
  const model = reg.atlases.find((a) => a.model === params.get("model"))?.model ?? reg.atlases[0]?.model ?? null;
  const dis = useAsync(v4Diseases, []);
  const atlas = useAsync(() => (model ? v4Atlas(model) : Promise.resolve(null)), [model]);
  const layerKey = model && reg.layers.some((l) => l.key === `semantic_${model}`) ? `semantic_${model}` : null;
  const layer = useAsync(() => (layerKey ? v4Layer(layerKey) : Promise.resolve(null)), [layerKey]);
  const pins = usePins();
  const rareOnly = params.get("rare") === "1";
  const off = useMemo(() => new Set((params.get("off") ?? "").split(",").filter(Boolean).map(Number)), [params]);
  const d = dis.data, a = atlas.data;
  const sel = d ? rowOfId(d, params.get("sel")) : -1;

  const wrap = useRef<HTMLDivElement>(null), canvas = useRef<HTMLCanvasElement>(null);
  const [w, setW] = useState(800);
  const [view, setView] = useState({ k: 1, x: 0, y: 0 });
  const [hover, setHover] = useState<{ p: number; px: number; py: number } | null>(null);
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(Math.max(280, el.clientWidth)));
    ro.observe(el);
    setW(Math.max(280, el.clientWidth));
    return () => ro.disconnect();
  }, [d, a]);

  // colours: the eight largest categories get a colour, the rest are grey (and say so in the legend)
  const colour = useMemo(() => {
    if (!d) return [] as string[];
    const n = new Array(d.cats.length).fill(0);
    d.cat.forEach((c) => { if (c >= 0) n[c]++; });
    const order = n.map((v, i) => [v, i]).sort((x, y) => y[0] - x[0]).map((x) => x[1]);
    const col = new Array(d.cats.length).fill(OTHER);
    order.slice(0, CAT.length).forEach((c, i) => { col[c] = CAT[i]; });
    return col as string[];
  }, [d]);
  const visible = useMemo(() => {
    if (!d || !a) return [] as number[];
    const out: number[] = [];
    a.rows.forEach((r, p) => { if (!(rareOnly && !rareOf(d, r)) && !off.has(d.cat[r])) out.push(p); });
    return out;
  }, [d, a, rareOnly, off]);
  const scale = useMemo(() => {
    if (!a || !a.x.length) return null;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (let i = 0; i < a.x.length; i++) { x0 = Math.min(x0, a.x[i]); x1 = Math.max(x1, a.x[i]); y0 = Math.min(y0, a.y[i]); y1 = Math.max(y1, a.y[i]); }
    const sx = (w - 2 * PAD) / Math.max(x1 - x0, 1e-9), sy = (H - 2 * PAD) / Math.max(y1 - y0, 1e-9);
    return { px: (p: number) => (PAD + (a.x[p] - x0) * sx) * view.k + view.x, py: (p: number) => (H - PAD - (a.y[p] - y0) * sy) * view.k + view.y };
  }, [a, w, view]);
  const pointOfRow = useMemo(() => { const m = new Map<number, number>(); a?.rows.forEach((r, p) => m.set(r, p)); return m; }, [a]);
  const pinned = useMemo(() => new Set(pins.map((p) => p.id)), [pins]);

  useEffect(() => {
    const cv = canvas.current;
    if (!cv || !d || !a || !scale) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = w * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d")!;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, H);
    const r = visible.length > 5000 ? 1.6 : visible.length > 500 ? 2.4 : 4.5;
    g.globalAlpha = visible.length > 5000 ? 0.6 : 0.85;
    for (const p of visible) {
      const c = d.cat[a.rows[p]];
      g.fillStyle = c >= 0 ? colour[c] : OTHER;
      g.beginPath(); g.arc(scale.px(p), scale.py(p), r, 0, 6.2832); g.fill();
    }
    g.globalAlpha = 1;
    for (const p of visible) if (pinned.has(d.ids[a.rows[p]])) {       // pinned diseases: amber ring, as in the other views
      g.strokeStyle = "#f59e0b"; g.lineWidth = 2.5; g.beginPath(); g.arc(scale.px(p), scale.py(p), r + 4, 0, 6.2832); g.stroke();
    }
    const sp = sel >= 0 ? pointOfRow.get(sel) : undefined;
    if (sp !== undefined) {
      g.strokeStyle = "#191919"; g.lineWidth = 2; g.beginPath(); g.arc(scale.px(sp), scale.py(sp), r + 6, 0, 6.2832); g.stroke();
      g.fillStyle = "#191919"; g.beginPath(); g.arc(scale.px(sp), scale.py(sp), r + 1, 0, 6.2832); g.fill();
    }
  }, [d, a, scale, visible, colour, w, sel, pinned, pointOfRow]);

  if (!reg.atlases.length) return <div data-ready="1"><Empty>No atlas is part of this build: a 2-D map is written only for embedding spaces whose outputs may be published.</Empty></div>;
  const err = dis.error ?? atlas.error;
  if (err) return <ErrorBox error={err} retry={() => { dis.retry(); atlas.retry(); }} what="the disease atlas" />;
  if (!d || !a) return <Loading what="the disease atlas" />;

  const nearest = (mx: number, my: number): number | null => {
    if (!scale) return null;
    let best = -1, bd = 14 * 14;
    for (const p of visible) { const dx = scale.px(p) - mx, dy = scale.py(p) - my, q = dx * dx + dy * dy; if (q < bd) { bd = q; best = p; } }
    return best >= 0 ? best : null;
  };
  const at = (e: React.PointerEvent) => { const b = canvas.current!.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top] as const; };
  const zoom = (f: number) => setView((v) => { const k = Math.min(40, Math.max(1, v.k * f)); const r = k / v.k; return k === 1 ? { k: 1, x: 0, y: 0 } : { k, x: w / 2 - (w / 2 - v.x) * r, y: H / 2 - (H / 2 - v.y) * r }; });
  const toggleCat = (c: number) => { const n = new Set(off); if (n.has(c)) n.delete(c); else n.add(c); setParams({ off: [...n].sort((x, y) => x - y).join(",") || null }); };
  const nb = sel >= 0 && layer.data ? neighboursOf(layer.data, sel) : [];
  const selId = sel >= 0 ? d.ids[sel] : null;
  const csv = () => downloadCsv(["id", "name", "category", "rare", "x", "y"],
    visible.map((p) => { const r = a.rows[p]; return [d.ids[r], d.names[r], catOf(d, r), rareOf(d, r) ? "yes" : "no", a.x[p], a.y[p]]; }), `disease_atlas_${a.model}`);
  const hr = hover ? a.rows[hover.p] : -1;

  return (
    <div data-ready="1" className="space-y-4">
      <Note>A 2-D map <strong>distorts distances</strong>: it keeps close neighbours roughly together and says little about how far apart two
        groups really are. Read it as a picture of neighbourhoods in one embedding space, and use the neighbour list for actual similarities.</Note>
      <div className="grid gap-3 md:grid-cols-[1fr_auto] md:items-end">
        <DiseasePicker d={d} label="Find and select a disease" value={sel} onPick={(r) => setParams({ sel: r === null ? null : d.ids[r] })} />
        <div className="flex flex-wrap items-center gap-3 text-sm">
          {reg.atlases.length > 1 && (
            <label className="text-xs font-medium text-ink2">Embedding space
              <select value={a.model} onChange={(e) => setParams({ model: e.target.value })} className="mt-1 block rounded-lg border border-ink2/40 bg-white px-2 py-2 text-sm font-normal text-ink">
                {reg.atlases.map((x) => <option key={x.model} value={x.model}>{x.model}</option>)}
              </select>
            </label>
          )}
          <label className="inline-flex items-center gap-2"><input type="checkbox" checked={rareOnly} onChange={(e) => setParams({ rare: e.target.checked ? "1" : null })} />Rare diseases only</label>
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Panel title={`Disease atlas · ${a.model}`} subtitle={<span data-testid="atlas-count">{fmt(visible.length)} of {fmt(a.rows.length)} diseases shown</span>} csv={csv}
          actions={<>
            <button type="button" className="tap rounded-md border border-line px-2 py-1 text-xs" onClick={() => zoom(1.6)} aria-label="Zoom in">+</button>
            <button type="button" className="tap rounded-md border border-line px-2 py-1 text-xs" onClick={() => zoom(1 / 1.6)} aria-label="Zoom out">−</button>
            <button type="button" className="rounded-md border border-line px-2 py-1 text-xs" onClick={() => setView({ k: 1, x: 0, y: 0 })}>Reset view</button>
          </>}>
          <div ref={wrap} className="relative touch-none select-none">
            <canvas ref={canvas} style={{ width: w, height: H, cursor: hover ? "pointer" : "grab" }} role="img"
              aria-label={`Scatter plot of ${fmt(visible.length)} diseases in the ${a.model} embedding space, coloured by category. Use the disease picker above and the neighbour list to explore without a pointer.`}
              onPointerDown={(e) => { const [x, y] = at(e); drag.current = { x, y, moved: false }; (e.target as Element).setPointerCapture(e.pointerId); }}
              onPointerMove={(e) => {
                const [x, y] = at(e);
                const g = drag.current;
                if (g) {
                  if (Math.abs(x - g.x) + Math.abs(y - g.y) > 4) g.moved = true;
                  if (g.moved && view.k > 1) { setView((v) => ({ ...v, x: v.x + x - g.x, y: v.y + y - g.y })); g.x = x; g.y = y; }
                  return;
                }
                const p = nearest(x, y);
                setHover(p === null ? null : { p, px: x, py: y });
              }}
              onPointerUp={(e) => {
                const g = drag.current; drag.current = null;
                if (g && !g.moved) { const [x, y] = at(e); const p = nearest(x, y); if (p !== null) setParams({ sel: d.ids[a.rows[p]] }); }
              }}
              onPointerLeave={() => setHover(null)} />
            {hover && hr >= 0 && (
              <div className="pointer-events-none absolute z-10 max-w-64 rounded-md border border-line bg-white px-2 py-1 text-xs shadow-lg"
                style={{ left: Math.min(hover.px + 10, w - 200), top: Math.max(hover.py - 34, 0) }}>
                <div className="font-medium">{d.names[hr]}</div><div className="text-ink2">{pretty(catOf(d, hr))}{rareOf(d, hr) ? " · rare" : ""}</div>
              </div>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5 border-t border-line px-3 py-2" role="group" aria-label="Categories shown">
            {d.cats.map((c, i) => (
              <button key={c} type="button" aria-pressed={!off.has(i)} onClick={() => toggleCat(i)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs ${off.has(i) ? "border-line text-ink2 line-through" : "border-ink2/40"}`}>
                <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: colour[i] }} />{pretty(c)}{colour[i] === OTHER ? " (grey)" : ""}
              </button>
            ))}
          </div>
        </Panel>
        <section className="card min-w-0 p-4" aria-label="Selected disease" data-testid="atlas-selected">
          {sel < 0 ? <p className="text-sm text-ink2">Select a disease with the picker or by clicking a point to list its nearest neighbours in this embedding space.</p> : (
            <>
              <h2 className="text-base font-semibold">{d.names[sel]}</h2>
              <p className="text-xs text-ink2">{selId} · {pretty(catOf(d, sel))}{rareOf(d, sel) ? " · rare" : ""}{pointOfRow.has(sel) ? "" : " · not on this map"}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <a className="rounded-md border border-line px-2 py-1 text-xs hover:border-accent" href={entityHref(selId!)}>Disease page</a>
                <a className="rounded-md border border-line px-2 py-1 text-xs hover:border-accent" href={href("intelligence", "similarity", { a: selId })}>Similarity laboratory</a>
                <button type="button" className="rounded-md border border-line px-2 py-1 text-xs hover:border-accent" aria-pressed={pinned.has(selId!)}
                  onClick={() => togglePin(selId!, d.names[sel], "atlas")}>{pinned.has(selId!) ? "Unpin" : "Pin"}</button>
                <SaveButton item={{ id: `disease:${selId}`, kind: "disease", title: d.names[sel], href: href("intelligence", "atlas", { sel: selId, model: a.model }) }} />
              </div>
              <h3 className="mt-4 text-sm font-semibold">Nearest neighbours by text similarity</h3>
              <p className="text-xs text-ink2">Cosine between description embeddings ({a.model}). Text similarity, not evidence of a shared mechanism.</p>
              {layer.error ? <p className="mt-2 text-sm text-ink2">The neighbour list of this space is not part of this build.</p>
                : !layerKey ? <p className="mt-2 text-sm text-ink2">No neighbour layer was exported for this space.</p>
                : !layer.data ? <Loading what="neighbours" />
                : !nb.length ? <p className="mt-2 text-sm text-ink2">No neighbours are stored for this disease.</p>
                : (
                  <ol className="mt-2 space-y-1.5 text-sm" data-testid="atlas-neighbours">
                    {nb.map((n) => (
                      <li key={n.row} className="flex items-baseline justify-between gap-2">
                        <span className="min-w-0"><button type="button" className="link text-left" onClick={() => setParams({ sel: d.ids[n.row] })}>{d.names[n.row]}</button>
                          {" "}<a className="tap text-xs text-ink2 underline" href={href("intelligence", "similarity", { a: selId, b: d.ids[n.row] })} aria-label={`Compare ${d.names[sel]} with ${d.names[n.row]}`}>compare</a></span>
                        <span className="tabular shrink-0 text-xs text-ink2">{num(n.raw, 2)}</span>
                      </li>
                    ))}
                  </ol>
                )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
