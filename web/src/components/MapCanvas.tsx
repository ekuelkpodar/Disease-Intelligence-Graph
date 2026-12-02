// WebGL map canvas for the Map page (Sigma v3). Semantic zoom: region labels when zoomed out, disease labels in the
// middle, gene and drug "satellites" around visible diseases when zoomed in close. Lasso selection on a canvas
// overlay. Edges carry a disparity-filter alpha and are hidden above the current threshold.
import Graph from "graphology";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import Sigma from "sigma";
import { exportSigma } from "../lib/exportSigma";
// satellites use colours outside the categorical palette so they never read as a disease category
const SAT_GENE = "#191919", SAT_DRUG = "#a0522d";

export interface MapLabel { key: string; x: number; y: number; text: string; size: number }
export interface Satellite { id: string; label: string; kind: "gene" | "drug" }
export interface MapCanvasHandle { flyTo: (node: string) => void; flyToPoint: (x: number, y: number) => void; exportPng: (name: string) => Promise<void> }

interface Props {
  graph: Graph; height: number; labels: MapLabel[]; alpha: number; selected: string | null;
  highlight: Set<string> | null; lasso: boolean; onLasso: (nodes: string[]) => void;
  onSelect: (node: string | null) => void; onOpen: (id: string) => void;
  satellites?: (disease: string) => Satellite[] | null; onNeedSatellites?: () => void; dimOnFocus?: boolean;
}

const FAR = 0.45, CLOSE = 0.09, MAX_SAT_DISEASES = 12;

const MapCanvas = forwardRef<MapCanvasHandle, Props>(function MapCanvas(p, ref) {
  const box = useRef<HTMLDivElement>(null);
  const lassoCv = useRef<HTMLCanvasElement>(null);
  const sigma = useRef<Sigma | null>(null);
  const hover = useRef<string | null>(null);
  const props = useRef(p);
  props.current = p;
  const [labelPos, setLabelPos] = useState<{ key: string; left: number; top: number; text: string; size: number }[]>([]);
  const [zoom, setZoom] = useState<"far" | "mid" | "close">("far");

  useEffect(() => {
    if (!box.current) return;
    const g = p.graph;
    const s = new Sigma(g, box.current, {
      labelRenderedSizeThreshold: 5, labelDensity: 0.45, labelSize: 11, labelColor: { color: "#191919" }, defaultEdgeColor: "#cfcfcf",
      zIndex: true, minCameraRatio: 0.01, maxCameraRatio: 3, renderEdgeLabels: false,
      nodeReducer: (n, a) => {
        const P = props.current;
        const focus = hover.current ?? P.selected;
        let out = a;
        if (P.highlight && !a.satellite && !P.highlight.has(n)) out = { ...out, color: "#ececec", label: "", zIndex: 0 };
        if (focus && g.hasNode(focus)) {
          if (n === focus || g.areNeighbors(n, focus)) return { ...out, zIndex: 2, highlighted: n === focus };
          // dim the rest only in network layers, where the focus has real links to show
          if (P.dimOnFocus) return { ...out, color: "#ececec", label: "", zIndex: 0 };
        }
        if ((sigma.current?.getCamera().ratio ?? 1) > FAR && !a.satellite) return { ...out, label: "" };
        return out;
      },
      edgeReducer: (e, a) => {
        const P = props.current;
        if (a.alpha !== undefined && a.alpha > P.alpha) return { ...a, hidden: true };
        const focus = hover.current ?? P.selected;
        if (!focus) return a;
        const [x, y] = g.extremities(e);
        return x === focus || y === focus ? { ...a, color: "#7a7a7a", size: 1.2 } : { ...a, hidden: true };
      },
    });
    const cameraRatio = () => s.getCamera().ratio;
    let bucket = "";
    const place = () => {
      const r = cameraRatio();
      const z = r > FAR ? "far" : r > CLOSE ? "mid" : "close";
      setZoom(z);
      if (z !== bucket) { bucket = z; requestAnimationFrame(() => s.refresh({ skipIndexation: true })); } // reducers depend on zoom
      if (r <= FAR * 0.8) { setLabelPos([]); return; }
      const P = props.current;
      // greedy collision avoidance: biggest regions first, skip a label whose box overlaps one already placed
      const { width, height } = s.getDimensions();
      const placed: [number, number, number, number][] = [];
      const out: { key: string; left: number; top: number; text: string; size: number }[] = [];
      for (const l of [...P.labels].sort((a, b) => b.size - a.size)) {
        const v = s.graphToViewport({ x: l.x, y: l.y });
        const fs = Math.min(15, 9 + Math.sqrt(l.size) / 4), w = l.text.length * fs * 0.56 + 8, h = fs + 6;
        const bx: [number, number, number, number] = [v.x - w / 2, v.y - h / 2, v.x + w / 2, v.y + h / 2];
        if (bx[2] < 0 || bx[3] < 0 || bx[0] > width || bx[1] > height) continue;
        if (placed.some((q) => !(bx[2] < q[0] || bx[0] > q[2] || bx[3] < q[1] || bx[1] > q[3]))) continue;
        placed.push(bx);
        out.push({ key: l.key, left: v.x, top: v.y, text: l.text, size: l.size });
      }
      setLabelPos(out);
    };
    let satKey = "";
    const satellites = () => {
      const P = props.current;
      const r = cameraRatio();
      const old = g.filterNodes((_, a) => a.satellite);
      if (r <= CLOSE) P.onNeedSatellites?.();
      if (r > CLOSE || !P.satellites) {
        if (old.length) { old.forEach((n) => g.dropNode(n)); satKey = ""; }
        return;
      }
      const { width, height } = s.getDimensions();
      const vis: [string, number][] = [];
      g.forEachNode((n, a) => {
        if (a.satellite) return;
        const v = s.graphToViewport({ x: a.x, y: a.y });
        if (v.x > 0 && v.y > 0 && v.x < width && v.y < height) vis.push([n, (v.x - width / 2) ** 2 + (v.y - height / 2) ** 2]);
      });
      // a focused, visible disease gets its own wider ring; otherwise the best-documented visible diseases get small ones
      const focus = P.selected && g.hasNode(P.selected) && vis.some((v) => v[0] === P.selected) ? P.selected : null;
      vis.sort((a, b) => g.getNodeAttribute(b[0], "size") - g.getNodeAttribute(a[0], "size"));
      const pick = focus ? [focus] : vis.slice(0, MAX_SAT_DISEASES).map((v) => v[0]);
      const key = pick.join("|") + r.toFixed(3);
      if (key === satKey) return;
      satKey = key;
      old.forEach((n) => g.dropNode(n));
      const o = s.viewportToGraph({ x: 0, y: 0 }), o2 = s.viewportToGraph({ x: focus ? 55 : 24, y: 0 });
      const rad = Math.hypot(o2.x - o.x, o2.y - o.y);
      for (const d of pick) {
        const sats = (P.satellites(d) ?? []).slice(0, focus ? 8 : 3);
        if (!sats.length) continue;
        const a = g.getNodeAttributes(d);
        sats.forEach((t, i) => {
          const id = `sat:${d}:${t.id}`;
          if (g.hasNode(id)) return;
          const ang = (2 * Math.PI * i) / sats.length - Math.PI / 2;
          g.addNode(id, { x: a.x + rad * Math.cos(ang), y: a.y + rad * Math.sin(ang), size: focus ? 2.4 : 1.6,
            label: t.kind === "gene" ? t.label : `Rx ${t.label}`, color: t.kind === "gene" ? SAT_GENE : SAT_DRUG,
            satellite: true, target: t.id, zIndex: 3, forceLabel: !!focus });
          g.addEdge(d, id, { size: 0.8, color: "#9a9a9a", satellite: true });
        });
      }
    };
    let pending = 0;
    s.getCamera().on("updated", () => {
      place();
      cancelAnimationFrame(pending);
      pending = requestAnimationFrame(() => setTimeout(satellites, 120));
    });
    s.on("enterNode", ({ node }) => { hover.current = node; s.refresh({ skipIndexation: true }); });
    s.on("leaveNode", () => { hover.current = null; s.refresh({ skipIndexation: true }); });
    s.on("clickNode", ({ node }) => {
      const a = g.getNodeAttributes(node);
      if (a.satellite) props.current.onOpen(a.target); else props.current.onSelect(node);
    });
    s.on("doubleClickNode", ({ node, preventSigmaDefault }) => { preventSigmaDefault(); const a = g.getNodeAttributes(node); props.current.onOpen(a.satellite ? a.target : node); });
    s.on("clickStage", () => props.current.onSelect(null));
    sigma.current = s;
    (window as unknown as { __digMap?: Sigma }).__digMap = s; // test hook (read-only use in e2e)
    place();
    return () => { s.kill(); sigma.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.graph]);

  useEffect(() => { sigma.current?.refresh({ skipIndexation: true }); }, [p.alpha, p.selected, p.highlight]);
  useEffect(() => { sigma.current?.getCamera().emit("updated", sigma.current.getCamera().getState()); }, [p.labels, p.satellites]);

  // lasso
  useEffect(() => {
    const cv = lassoCv.current;
    if (!cv || !p.lasso) return;
    const ctx = cv.getContext("2d")!;
    let pts: [number, number][] = [];
    let down = false;
    const fit = () => { cv.width = cv.clientWidth; cv.height = cv.clientHeight; };
    fit();
    const at = (e: PointerEvent): [number, number] => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    const draw = () => {
      ctx.clearRect(0, 0, cv.width, cv.height);
      if (pts.length < 2) return;
      ctx.strokeStyle = "#191919"; ctx.setLineDash([5, 4]); ctx.lineWidth = 1.5; ctx.fillStyle = "rgba(37,125,224,0.08)";
      ctx.beginPath(); ctx.moveTo(...pts[0]); pts.forEach((q) => ctx.lineTo(...q)); ctx.closePath(); ctx.fill(); ctx.stroke();
    };
    const dn = (e: PointerEvent) => { down = true; pts = [at(e)]; cv.setPointerCapture(e.pointerId); };
    const mv = (e: PointerEvent) => { if (down) { pts.push(at(e)); draw(); } };
    const up = () => {
      down = false;
      const s = sigma.current;
      if (!s || pts.length < 3) { ctx.clearRect(0, 0, cv.width, cv.height); return; }
      const sel: string[] = [];
      s.getGraph().forEachNode((n, a) => {
        if (a.satellite) return;
        const v = s.graphToViewport({ x: a.x, y: a.y });
        let c = false;
        for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
          const [xi, yi] = pts[i], [xj, yj] = pts[j];
          if ((yi > v.y) !== (yj > v.y) && v.x < ((xj - xi) * (v.y - yi)) / (yj - yi) + xi) c = !c;
        }
        if (c) sel.push(n);
      });
      props.current.onLasso(sel);
    };
    cv.addEventListener("pointerdown", dn); cv.addEventListener("pointermove", mv); cv.addEventListener("pointerup", up);
    return () => { cv.removeEventListener("pointerdown", dn); cv.removeEventListener("pointermove", mv); cv.removeEventListener("pointerup", up); ctx.clearRect(0, 0, cv.width, cv.height); };
  }, [p.lasso]);

  useImperativeHandle(ref, () => ({
    flyTo: (node) => {
      const s = sigma.current;
      if (!s || !p.graph.hasNode(node)) return;
      const d = s.getNodeDisplayData(node);
      if (d) s.getCamera().animate({ x: d.x, y: d.y, ratio: 0.08 }, { duration: 700 });
    },
    flyToPoint: (x, y) => {
      const s = sigma.current;
      if (!s) return;
      const v = s.graphToViewport({ x, y });
      const fp = s.viewportToFramedGraph(v);
      s.getCamera().animate({ x: fp.x, y: fp.y, ratio: 0.3 }, { duration: 700 });
    },
    exportPng: async (name) => { if (sigma.current) await exportSigma(sigma.current, name); },
  }), [p.graph]);

  return (
    <div className="relative" style={{ height: p.height }}>
      <div ref={box} className="absolute inset-0" role="img" aria-label="Disease map. Use the region list and search for keyboard access." />
      <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
        {labelPos.map((l) => (
          <span key={l.key} className="absolute -translate-x-1/2 -translate-y-1/2 whitespace-nowrap rounded bg-white/75 px-1 font-semibold text-ink"
            style={{ left: l.left, top: l.top, fontSize: Math.min(15, 9 + Math.sqrt(l.size) / 4) }}>{l.text}</span>
        ))}
      </div>
      <canvas ref={lassoCv} className={`absolute inset-0 h-full w-full ${p.lasso ? "cursor-crosshair" : "pointer-events-none"}`} style={{ touchAction: "none" }} aria-hidden />
      <div className="pointer-events-none absolute bottom-2 left-2 rounded bg-white/85 px-2 py-0.5 text-[11px] text-ink2">
        {zoom === "far" ? "Zoomed out: regions" : zoom === "mid" ? "Diseases (labels appear as you zoom)" : <>Close: <span style={{ color: SAT_GENE }}>●</span> genes and <span style={{ color: SAT_DRUG }}>●</span> approved drugs (Rx) around the focused or best-documented diseases; click one to open it</>}</div>
    </div>
  );
});

export default MapCanvas;
