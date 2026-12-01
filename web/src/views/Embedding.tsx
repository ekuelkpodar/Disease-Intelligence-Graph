// UMAP of disease embeddings on a canvas with lasso selection. One category is highlighted at a
// time (scatter forms cap categorical colour at 3 series; one highlight + grey stays legible).
import { useEffect, useMemo, useRef, useState } from "react";
import { ErrorBox, Legend, Loading, Panel, useAsync } from "../components/ui";
import { diseaseIndex, umap } from "../lib/data";
import { href, setParams, useRoute } from "../lib/router";
import { CAT, OTHER, fmt, pretty } from "../lib/style";

type Pt = [number, number];

function inside(p: Pt, poly: Pt[]): boolean {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}

export default function Embedding() {
  const { params } = useRoute();
  const { data, error } = useAsync(() => Promise.all([umap(), diseaseIndex()]), []);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [lasso, setLasso] = useState<Pt[]>([]);
  const [drawing, setDrawing] = useState(false);
  const W = 900, H = 640, PAD = 20;

  const view = useMemo(() => {
    if (!data) return null;
    const [U, ix] = data;
    const xs = [...U.x].sort((a, b) => a - b), ys = [...U.y].sort((a, b) => a - b);
    const q = (a: number[], f: number) => a[Math.floor(f * (a.length - 1))];
    const [x0, x1, y0, y1] = [q(xs, 0.01), q(xs, 0.99), q(ys, 0.01), q(ys, 0.99)];
    const sx = (v: number) => PAD + ((v - x0) / (x1 - x0)) * (W - 2 * PAD);
    const sy = (v: number) => H - PAD - ((v - y0) / (y1 - y0)) * (H - 2 * PAD);
    const pts: Pt[] = U.x.map((x, k) => [sx(x), sy(U.y[k])]);
    const counts = new Map<number, number>();
    U.nodes.forEach((di) => counts.set(ix.cat[di], (counts.get(ix.cat[di]) ?? 0) + 1));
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
      const on = view.ix.cat[view.U.nodes[k]] === catIdx;
      if (on !== hi) return;
      ctx.fillStyle = on ? CAT[0] : OTHER;
      ctx.globalAlpha = on ? 0.9 : 0.35;
      ctx.fillRect(x - (on ? 1.6 : 1.1), y - (on ? 1.6 : 1.1), on ? 3.2 : 2.2, on ? 3.2 : 2.2);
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

  const selected = useMemo(() => {
    if (!view || drawing || lasso.length < 3) return [];
    return view.pts.map((p, k) => (inside(p, lasso) ? k : -1)).filter((k) => k >= 0);
  }, [view, lasso, drawing]);

  const at = (e: React.PointerEvent): Pt => {
    const r = canvas.current!.getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * W, ((e.clientY - r.top) / r.height) * H];
  };

  const byCat = useMemo(() => {
    if (!view) return [];
    const m = new Map<string, number>();
    selected.forEach((k) => { const c = view.ix.categories[view.ix.cat[view.U.nodes[k]]]; m.set(c, (m.get(c) ?? 0) + 1); });
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [selected, view]);

  return (
    <div className="space-y-4 p-5" data-ready={view ? "1" : undefined}>
      {error && <ErrorBox error={error} />}
      {!view && !error && <Loading what="embedding" />}
      {view && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
          <Panel title="Embedding space of diseases" name={`umap_${catName}`}
            subtitle={<>UMAP of {fmt(view.U.nodes.length)} disease embeddings (node2vec p=q=1 on the core graph, no MONDO
              hierarchy edges) · drag to lasso a region · view clipped to the 1st–99th percentile</>}>
            <div className="flex flex-wrap items-center gap-3 px-4 pt-3 text-sm">
              <label className="text-ink2">Highlight{" "}
                <select value={catName} onChange={(e) => setParams({ cat: e.target.value })}
                  className="rounded border border-line px-2 py-1 text-ink">
                  {view.cats.map((c) => <option key={c.name} value={c.name}>{pretty(c.name)} ({fmt(c.n)})</option>)}
                </select>
              </label>
              <Legend items={[{ color: CAT[0], label: pretty(catName) }, { color: OTHER, label: "all other diseases" }]} />
            </div>
            <canvas ref={canvas} style={{ width: "100%", aspectRatio: `${W}/${H}`, touchAction: "none" }}
              className="block cursor-crosshair" aria-label="UMAP scatter; drag to select a region"
              onPointerDown={(e) => { setDrawing(true); setLasso([at(e)]); (e.target as Element).setPointerCapture(e.pointerId); }}
              onPointerMove={(e) => drawing && setLasso((l) => [...l, at(e)])}
              onPointerUp={() => setDrawing(false)} />
          </Panel>
          <aside className="rounded-lg border border-line p-4 text-sm">
            {selected.length ? (
              <>
                <div className="font-semibold">{fmt(selected.length)} diseases in lasso</div>
                <ul className="mt-2 space-y-0.5 text-xs">
                  {byCat.slice(0, 6).map(([c, n]) => <li key={c} className="flex justify-between"><span>{pretty(c)}</span>
                    <span className="tabular">{fmt(n)}</span></li>)}
                </ul>
                <div className="mt-3 text-xs text-ink2">Diseases</div>
                <ul className="mt-1 max-h-96 space-y-0.5 overflow-y-auto text-xs">
                  {selected.slice(0, 200).map((k) => {
                    const di = view.U.nodes[k];
                    return <li key={k}><a className="hover:text-accent" href={href("explorer", { d: view.ix.ids[di] })}>
                      {view.ix.names[di]}</a></li>;
                  })}
                </ul>
                <button type="button" className="mt-2 text-xs text-accent" onClick={() => setLasso([])}>clear lasso</button>
              </>
            ) : <span className="text-xs text-ink2">Drag on the map to draw a lasso around a region.</span>}
          </aside>
        </div>
      )}
    </div>
  );
}
