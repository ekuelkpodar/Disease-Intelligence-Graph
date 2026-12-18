// Layer stack: every kind of link an entity has, drawn as a stack of discs (one per layer) around a shared spine.
// Selecting a layer opens its disc into a top-down view with one wedge per evidence type; the other layers fold
// into thin slabs that stay clickable. D3 owns the SVG (data joins and transitions); React owns the controls, the
// tooltip and the list of links, which is the keyboard and screen-reader route to everything the drawing shows.
// Evidence type is always a marker shape and a line style, never colour alone; colour only tells layers apart.
import { easeCubicInOut } from "d3-ease";
import { select } from "d3-selection";
import { symbol, symbolCircle, symbolDiamond, symbolTimes, symbolTriangle } from "d3-shape";
import "d3-transition";
import { ArrowLeft, ArrowRight, Layers, Pin as PinIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { EVIDENCE, type Evidence } from "../lib/data";
import { discs, place, rowHeights, wedges, CAP, type Disc, type Pt, type StackLayer } from "../lib/layers";
import { downloadCsv } from "../lib/csv";
import { entityHref, go } from "../lib/router";
import { linkLayer, togglePin, useLinkedLayer, usePins } from "../lib/selection";
import { CAT, EVIDENCE_NOTE, EVIDENCE_STYLE, fmt, INK, predLabel } from "../lib/style";
import { EvidenceLadder } from "./EvidenceLadder";
import { Chip, EvidenceBadge, ShapeIcon } from "./ui";

const SHAPES = { circle: symbolCircle, diamond: symbolDiamond, triangle: symbolTriangle, ring: symbolCircle } as const;
const glyph = (p: Pt) => symbol(p.node.flag ? symbolTimes : SHAPES[EVIDENCE_STYLE[p.node.ev].shape], p.size)() ?? "";
const color = (i: number) => CAT[i % CAT.length];
const clip = (s: string, n = 22) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

/* eslint-disable @typescript-eslint/no-explicit-any -- one helper is shared by selections and transitions */
type Target = any;

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

export function LayerStack({ name, layers, sel, onSel, note }: {
  name: string; layers: StackLayer[]; sel: string | null; onSel: (key: string | null) => void; note?: string;
}) {
  const [on, setOn] = useState<Set<Evidence>>(() => new Set(EVIDENCE));
  const [hover, setHover] = useState<Pt | null>(null);
  const pins = usePins();
  const linked = useLinkedLayer();
  const [wrap, W] = useWidth();
  const svg = useRef<SVGSVGElement>(null);
  const first = useRef(true);
  const pick = useRef(onSel);
  pick.current = onSel;
  const cur = layers.find((l) => l.key === sel && l.total > 0) ?? null;
  const selKey = cur?.key ?? null;
  const rows = useMemo(() => rowHeights(layers), [layers]);
  // an open layer needs room for its round disc, whatever the closed stack's height was
  const H = Math.max(rows.reduce((a, b) => a + b, 0), selKey ? 460 : 0);
  const narrow = W > 0 && W < 520;

  const geo = useMemo(() => {
    if (!W) return null;
    const ds = discs(layers, selKey, W, selKey ? rows.map(() => H / rows.length) : rows);
    const pts = layers.flatMap((l, i) => place(l, ds[i], on));
    return { ds, pts, wedge: cur ? wedges(cur, on) : [] };
  }, [layers, selKey, W, rows, H, on, cur]);

  // ---- D3: draw / transition whenever the geometry changes
  useEffect(() => {
    if (!geo || !svg.current) return;
    const root = select(svg.current);
    const still = first.current || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    first.current = false;
    const tr = (s: Target): Target => (still ? s : s.transition().duration(620).ease(easeCubicInOut));
    const { ds, pts, wedge } = geo;
    const flat = ds.find((d) => d.mode === "flat");

    const disc = (s: Target) => s.attr("cx", (d: Disc) => d.cx).attr("cy", (d: Disc) => d.cy).attr("rx", (d: Disc) => d.rx).attr("ry", (d: Disc) => d.ry);
    const g = root.select("g.discs").selectAll<SVGGElement, Disc>("g.disc").data(ds, (d) => d.key).join((enter) => {
      const e = enter.append("g").attr("class", "disc");
      e.append("ellipse").attr("class", "side").call(disc);
      e.append("ellipse").attr("class", "base").attr("fill", "#ffffff").call(disc);
      e.append("ellipse").attr("class", "top").call(disc);
      e.append("text").attr("class", "cap");
      return e;
    });
    g.attr("data-layer", (d) => d.key).attr("data-mode", (d) => d.mode).classed("empty", (d) => d.empty)
      .style("cursor", (d) => (d.empty ? "default" : "pointer"))
      .on("pointerenter", (_, d) => linkLayer(d.key)).on("pointerleave", () => linkLayer(null))
      .on("click", (ev: MouseEvent, d) => { ev.stopPropagation(); if (!d.empty) pick.current(d.key === selKey ? null : d.key); });
    tr(g.select<SVGEllipseElement>("ellipse.side")).call(disc).attr("transform", (d: Disc) => `translate(0,${d.mode === "flat" ? 0 : d.mode === "slab" ? 3 : 6})`)
      .attr("fill", (d: Disc) => (d.empty ? "none" : color(d.i))).attr("fill-opacity", (d: Disc) => (d.mode === "flat" ? 0 : 0.45));
    tr(g.select<SVGEllipseElement>("ellipse.base")).call(disc).attr("fill-opacity", (d: Disc) => (d.empty ? 0 : 1));
    tr(g.select<SVGEllipseElement>("ellipse.top")).call(disc)
      .attr("fill", (d: Disc) => (d.empty ? "#ffffff" : color(d.i))).attr("fill-opacity", (d: Disc) => (d.empty ? 0 : d.mode === "flat" ? 0.06 : d.mode === "slab" ? 0.3 : 0.14))
      .attr("stroke", (d: Disc) => (d.empty ? "#b9b9b9" : color(d.i))).attr("stroke-dasharray", (d: Disc) => (d.empty ? "4 4" : null))
      .attr("stroke-width", (d: Disc) => (d.mode === "flat" ? 1.5 : 1.2));
    // in-drawing captions: slabs always (so folded layers stay readable), tilted discs only when the side rail is hidden
    g.select<SVGTextElement>("text.cap").text((d) => (d.mode === "slab" || (d.mode === "iso" && narrow) ? d.label : ""))
      .attr("font-size", 11).attr("fill", INK).attr("text-anchor", (d) => (d.mode === "slab" ? "start" : "start"))
      .attr("x", (d) => (d.mode === "slab" ? d.cx + d.rx + 8 : 6)).attr("y", (d) => (d.mode === "slab" ? d.cy + 4 : d.cy - d.ry + 2));

    // spine: the entity itself, passing through every layer
    const segs = ds.slice(0, -1).map((d, i) => ({ key: d.key, x: d.cx, y1: d.mode === "flat" ? d.cy + d.ry : d.cy, y2: ds[i + 1].cy - ds[i + 1].ry }));
    const seg = (s: Target) => s.attr("x1", (d: Target) => d.x).attr("x2", (d: Target) => d.x).attr("y1", (d: Target) => d.y1).attr("y2", (d: Target) => Math.max(d.y1, d.y2));
    const sp = root.select("g.spine").selectAll<SVGLineElement, (typeof segs)[number]>("line").data(segs, (d) => d.key)
      .join((enter) => enter.append("line").call(seg));
    tr(sp).call(seg);
    const hub = (s: Target) => s.attr("cx", (d: Disc) => d.cx).attr("cy", (d: Disc) => d.cy).attr("r", (d: Disc) => (d.mode === "slab" ? 2 : 4));
    const hubs = root.select("g.hubs").selectAll<SVGCircleElement, Disc>("circle").data(ds, (d) => d.key).join((enter) => enter.append("circle").call(hub));
    tr(hubs).call(hub);

    // evidence wedges of the open layer
    const wl = root.select("g.wedges").selectAll<SVGLineElement, (typeof wedge)[number]>("line").data(flat && wedge.length > 1 ? wedge : [], (d) => d.ev)
      .join((enter) => enter.append("line").attr("opacity", 0));
    if (flat) tr(wl.attr("x1", flat.cx).attr("y1", flat.cy)).attr("opacity", 1)
      .attr("x2", (d: Target) => flat.cx + flat.rx * Math.cos(d.a0)).attr("y2", (d: Target) => flat.cy + flat.ry * Math.sin(d.a0));
    const wm = root.select("g.wedges").selectAll<SVGGElement, (typeof wedge)[number]>("g.mark").data(flat ? wedge : [], (d) => d.ev)
      .join((enter) => {
        const e = enter.append("g").attr("class", "mark");
        e.append("circle").attr("r", 9).attr("fill", "#ffffff").attr("stroke", "#d4d4d4");
        e.append("path");
        e.append("text").attr("font-size", 11).attr("fill", INK).attr("stroke", "none").attr("y", 4);
        return e;
      });
    // the wedge's evidence type and marker count, written outwards from the rim when there is room beside the disc
    const room = flat ? flat.cx - flat.rx : 0;
    wm.select("text").text((d) => (room > 120 ? `${EVIDENCE_STYLE[d.ev].label} · ${d.n}` : ""))
      .attr("text-anchor", (d) => (Math.cos(d.a0 + d.span / 2) >= 0 ? "start" : "end")).attr("x", (d) => (Math.cos(d.a0 + d.span / 2) >= 0 ? 14 : -14));
    wm.select("path").attr("d", (d) => symbol(SHAPES[EVIDENCE_STYLE[d.ev].shape], 46)() ?? "")
      .attr("fill", (d) => (d.ev === "predicted" ? "#ffffff" : INK)).attr("stroke", INK).attr("stroke-width", (d) => (d.ev === "predicted" ? 1.6 : 0));
    if (flat) wm.attr("transform", (d) => `translate(${flat.cx + flat.rx * Math.cos(d.a0 + d.span / 2)},${flat.cy + flat.ry * Math.sin(d.a0 + d.span / 2)})`);

    // links (hub -> node) and nodes
    const link = (s: Target) => s.attr("x1", (p: Pt) => p.hx).attr("y1", (p: Pt) => p.hy).attr("x2", (p: Pt) => p.x).attr("y2", (p: Pt) => p.y);
    const ln = root.select("g.links").selectAll<SVGLineElement, Pt>("line").data(pts, (p) => p.key).join(
      (enter) => enter.append("line").attr("x1", (p) => p.hx).attr("y1", (p) => p.hy).attr("x2", (p) => p.hx).attr("y2", (p) => p.hy).attr("opacity", 0),
      (update) => update,
      (exit) => { tr(exit).attr("opacity", 0).remove(); });
    ln.attr("stroke", (p) => color(p.i)).attr("stroke-dasharray", (p) => EVIDENCE_STYLE[p.node.ev].dash || null).attr("data-id", (p) => p.node.id);
    tr(ln).call(link).attr("opacity", flat ? 0.3 : 0.45);

    const nd = root.select("g.nodes").selectAll<SVGGElement, Pt>("g.node").data(pts, (p) => p.key).join(
      (enter) => {
        const e = enter.append("g").attr("class", "node").attr("transform", (p) => `translate(${p.hx},${p.hy})`).attr("opacity", 0);
        e.append("circle").attr("r", 6).attr("fill", "transparent");   // a slightly larger pointer target
        e.append("circle").attr("class", "pin").attr("fill", "none").attr("stroke", INK).attr("stroke-width", 1.6);
        e.append("path");
        e.append("text");
        return e;
      },
      (update) => update,
      (exit) => { tr(exit).attr("opacity", 0).attr("transform", (p: Pt) => `translate(${p.hx},${p.hy})`).remove(); });
    nd.attr("data-id", (p) => p.node.id)
      .on("pointerenter", (_, p) => setHover(p)).on("pointerleave", () => setHover(null))
      .on("click", (ev: MouseEvent, p) => { ev.stopPropagation(); go(entityHref(p.node.id)); });
    nd.select("circle.pin").attr("r", (p) => Math.sqrt(p.size) * 0.75 + 4);
    nd.select("path").attr("d", glyph)
      .attr("fill", (p) => (p.node.flag ? INK : EVIDENCE_STYLE[p.node.ev].shape === "ring" ? "#ffffff" : color(p.i)))
      .attr("stroke", (p) => (p.node.flag ? INK : EVIDENCE_STYLE[p.node.ev].shape === "ring" ? color(p.i) : "#ffffff"))
      .attr("stroke-width", (p) => (EVIDENCE_STYLE[p.node.ev].shape === "ring" && !p.node.flag ? 2 : 0.8));
    nd.select("text").text((p) => (p.label ? clip(p.node.name) : "")).attr("x", (p) => p.label?.x ?? 0).attr("y", 3.5)
      .attr("text-anchor", (p) => p.label?.anchor ?? "start");
    nd.sort((a, b) => (a.label ? 1 : 0) - (b.label ? 1 : 0));           // labelled markers are drawn last, on top
    tr(nd).attr("transform", (p: Pt) => `translate(${p.x},${p.y})`).attr("opacity", 1);
    root.on("click", () => { if (selKey) pick.current(null); });
  }, [geo, narrow, selKey]);

  // ---- hover ring (kept apart from the layout effect so a hover never restarts a transition)
  const hot = hover && geo?.pts.find((p) => p.key === hover.key);
  useEffect(() => {
    if (!svg.current) return;
    const root = select(svg.current);
    root.select("circle.halo").attr("display", hot ? null : "none").attr("cx", hot?.x ?? 0).attr("cy", hot?.y ?? 0).attr("r", hot ? Math.sqrt(hot.size) * 0.8 + 5 : 0);
    root.select("g.links").selectAll<SVGLineElement, Pt>("line").attr("stroke-width", (p) => (hot && p.key === hot.key ? 2.4 : 1));
  }, [hot, geo]);

  // ---- linked highlights: pinned entities are ringed; the layer pointed at in another view is outlined
  useEffect(() => {
    if (!svg.current) return;
    const ids = new Set(pins.map((p) => p.id));
    const root = select(svg.current);
    root.select("g.nodes").selectAll<SVGGElement, Pt>("g.node").classed("pinned", (p) => ids.has(p.node.id));
    root.select("g.discs").selectAll<SVGGElement, Disc>("g.disc").classed("linked", (d) => d.key === linked);
  }, [pins, linked, geo]);

  const toggle = (e: Evidence) => { const n = new Set(on); if (n.has(e)) n.delete(e); else n.add(e); if (n.size) setOn(n); };
  const listed = cur ? cur.nodes.filter((n) => on.has(n.ev)) : [];
  const sources = useMemo(() => (cur ? [...new Set(cur.nodes.flatMap((n) => n.sources))].sort() : []), [cur]);
  const pinned = new Set(pins.map((p) => p.id));
  const view = `layer-stack:${name}`;
  const curCounts = cur ? Object.fromEntries(EVIDENCE.map((e, k) => [e, cur.counts[k]])) : {};
  const summary = `Layer stack for ${name}: ${layers.map((l) => `${l.label} ${l.total ? fmt(l.total) + " links" : "no evidence"}`).join("; ")}.`;

  return (
    <div data-testid="layer-stack" className="grid gap-0 md:grid-cols-[13.5rem_minmax(0,1fr)] xl:grid-cols-[13.5rem_minmax(0,1fr)_19rem]">
      {/* rail: one button per layer, aligned with its disc while the stack is closed */}
      <ul aria-label="Layers" className="flex gap-1.5 overflow-x-auto border-b border-line p-2 md:block md:overflow-visible md:border-b-0 md:border-r md:p-0">
        {layers.map((l, i) => {
          const off = l.total === 0;
          return (
            <li key={l.key} className={`shrink-0 md:flex md:items-stretch ${linked === l.key && !off ? "bg-accent/8" : ""}`} style={{ height: narrow || !W ? undefined : selKey ? H / rows.length : rows[i] }}
              onPointerEnter={() => linkLayer(l.key)} onPointerLeave={() => linkLayer(null)}>
              <button type="button" disabled={off} aria-pressed={selKey === l.key} onClick={() => onSel(selKey === l.key ? null : l.key)}
                className={`group flex w-full items-center gap-2.5 rounded-lg border px-2.5 py-1.5 text-left text-sm transition-colors md:rounded-none md:border-0 md:border-l-[3px] md:px-3
                  ${selKey === l.key ? "border-accent bg-accent/8 md:border-l-accent" : "border-line md:border-l-transparent"} ${off ? "text-ink2" : "hover:bg-panel"}`}>
                <span aria-hidden className="h-3 w-3 shrink-0 rounded-full ring-2 ring-white" style={off ? { border: "1.5px dashed #b9b9b9" } : { background: color(i) }} />
                <span className="min-w-0">
                  <span className="block truncate font-medium">{l.label}</span>
                  <span className="tabular block text-xs text-ink2">{off ? "no evidence" : `${fmt(l.total)} link${l.total === 1 ? "" : "s"}`}</span>
                  {!off && <span aria-hidden className="mt-1 hidden h-1 w-24 overflow-hidden rounded-full bg-panel md:flex">
                    {l.counts.map((n, k) => n > 0 && <span key={k} style={{ flexGrow: n, background: INK, opacity: [1, 0.62, 0.36, 0.16][k] }} />)}</span>}
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      <div ref={wrap} className="relative min-w-0 overflow-hidden bg-[radial-gradient(circle_at_50%_40%,#f6f9fe_0%,#ffffff_70%)]" style={{ height: H }}>
        <svg ref={svg} width={W} height={H} role="img" aria-label={summary} className="layer-stack block select-none">
          <g className="spine" stroke={INK} strokeWidth={1.4} strokeLinecap="round" />
          <g className="discs" />
          <g className="wedges" stroke="#d4d4d4" strokeWidth={1} />
          <g className="links" fill="none" />
          <g className="hubs" fill={INK} />
          <g className="nodes" />
          <circle className="halo" fill="none" stroke={INK} strokeWidth={1.5} display="none" pointerEvents="none" />
        </svg>
        {hot && (
          <div role="presentation" className="pointer-events-none absolute z-10 w-max max-w-[15rem] rounded-lg border border-line bg-white/95 px-2.5 py-1.5 text-xs shadow-lg backdrop-blur"
            style={{ left: Math.min(Math.max(hot.x, 8), W - 8), top: hot.y, transform: `translate(${hot.x > W / 2 ? "calc(-100% - 12px)" : "12px"}, -50%)` }}>
            <div className="font-medium">{hot.node.name}</div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-ink2">
              <EvidenceBadge ev={hot.node.ev} /><span>{hot.node.rels.map(predLabel).join(", ")}</span>
              {hot.node.score !== null && <span className="tabular">score {hot.node.score.toFixed(2)}</span>}
            </div>
            {hot.node.sources.length > 0 && <div className="mt-0.5 text-[11px] text-ink2">Source: {hot.node.sources.slice(0, 3).join(", ")}{hot.node.sources.length > 3 && ` +${hot.node.sources.length - 3}`}</div>}
          </div>
        )}
        {cur && (
          <button type="button" onClick={() => onSel(null)}
            className="absolute left-2 top-2 inline-flex items-center gap-1 rounded-full border border-line bg-white/90 px-2.5 py-1 text-xs shadow-sm backdrop-blur hover:border-accent hover:text-accent">
            <ArrowLeft size={13} aria-hidden /> All layers</button>
        )}
      </div>

      <aside aria-live="polite" className="border-t border-line p-3 text-sm md:col-span-2 xl:col-span-1 xl:border-l xl:border-t-0">
        <div role="group" aria-label="Evidence filter" className="mb-3 flex flex-wrap gap-1">
          {EVIDENCE.map((e) => <Chip key={e} on={on.has(e)} label={`${EVIDENCE_STYLE[e].label} evidence`} onClick={() => toggle(e)}><EvidenceBadge ev={e} /></Chip>)}
        </div>
        {cur ? (
          <>
            <h3 className="flex items-center gap-2 text-[15px] font-semibold">
              <span aria-hidden className="h-3 w-3 rounded-full" style={{ background: color(layers.indexOf(cur)) }} />{cur.label}</h3>
            <EvidenceLadder className="mt-2" counts={curCounts} unit="links" label={`${fmt(cur.total)} link${cur.total === 1 ? "" : "s"} in the graph`}
              sources={sources.length ? sources : undefined}
              sourcesNote={sources.length ? "Sources named on the links listed for this layer; links not listed here may cite others." : undefined} />
            <p className="mt-2 text-xs leading-relaxed text-ink2">
              {cur.nodes.length === 0 ? "None are listed in this page's file; the full table has them."
                : `Drawn: the ${fmt(Math.min(listed.length, CAP.flat))} strongest of the ${fmt(cur.nodes.length)} linked entities this page lists, one wedge per evidence type, strongest nearest the centre.`}</p>
            {listed.length > 0 && (
              <ul className="mt-2 max-h-72 divide-y divide-line overflow-y-auto rounded-lg border border-line text-xs">
                {listed.slice(0, CAP.flat).map((n) => {
                  const p = geo?.pts.find((x) => x.key === `${cur.key}|${n.id}`) ?? null;
                  return (
                    <li key={n.id} onPointerEnter={() => setHover(p)} onPointerLeave={() => setHover(null)}
                      className={`flex items-center justify-between gap-2 px-2 py-1 ${hot && hot.key === p?.key ? "bg-accent/8" : ""}`}>
                      <a className="link min-w-0 truncate" href={entityHref(n.id)} onFocus={() => setHover(p)} onBlur={() => setHover(null)}>{n.name}</a>
                      <span className="flex shrink-0 items-center gap-1.5 text-ink2">
                        <button type="button" aria-pressed={pinned.has(n.id)} aria-label={`${pinned.has(n.id) ? "Unpin" : "Pin"} ${n.name}`} onClick={() => togglePin(n.id, n.name, view)}
                          className={`rounded p-0.5 hover:bg-panel ${pinned.has(n.id) ? "text-ink" : "text-ink2/70"}`}><PinIcon size={12} aria-hidden fill={pinned.has(n.id) ? "currentColor" : "none"} /></button>
                        {n.flag && <span className="rounded bg-amber-50 px-1 text-[10px] text-amber-900 ring-1 ring-amber-200">contraindicated</span>}
                        <ShapeIcon shape={EVIDENCE_STYLE[n.ev].shape} size={9} title={EVIDENCE_STYLE[n.ev].label} />
                        {n.score !== null && <span className="tabular">{n.score.toFixed(2)}</span>}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              {cur.more && <a className="link inline-flex items-center gap-1 text-sm" href={cur.more.href}>{cur.more.label} <ArrowRight size={14} aria-hidden /></a>}
              {listed.length > 0 && <button type="button" className="rounded-md border border-line px-2 py-1 text-xs text-ink2 hover:border-accent hover:text-accent"
                onClick={() => downloadCsv(["id", "name", "relation", "evidence", "score", "sources", "flag"],
                  listed.map((n) => [n.id, n.name, n.rels.join("; "), n.ev, n.score, n.sources, n.flag ?? ""]), `${name}_${cur.key}_layer`.replace(/\W+/g, "_"))}>CSV</button>}
            </div>
          </>
        ) : (
          <>
            <h3 className="flex items-center gap-2 text-[15px] font-semibold"><Layers size={16} aria-hidden /> How to read this</h3>
            <p className="mt-1 text-xs leading-relaxed text-ink2">Each disc is one layer of evidence about {name}. The dark line through the middle is {name} itself.
              A marker on a disc is one linked entity; the strongest links sit nearest the centre. Select a layer to open it; select a marker to go to that entity.</p>
            <ul className="mt-2 space-y-1 text-xs">
              {EVIDENCE.map((e) => (
                <li key={e} className="flex items-start gap-2"><span className="mt-0.5"><ShapeIcon shape={EVIDENCE_STYLE[e].shape} size={10} /></span>
                  <span><b className="font-medium">{EVIDENCE_STYLE[e].label}</b> <span className="text-ink2">· {EVIDENCE_NOTE[e]}</span></span></li>))}
              <li className="flex items-start gap-2"><span aria-hidden className="w-2.5 text-center font-bold leading-none">×</span>
                <span><b className="font-medium">contraindicated</b> <span className="text-ink2">· a drug that must not be used</span></span></li>
            </ul>
            <p className="mt-2 text-xs leading-relaxed text-ink2">Colour only tells the layers apart. A dashed, empty disc is a layer with no evidence in this graph.
              {note && <> {note}</>}</p>
          </>
        )}
      </aside>
    </div>
  );
}
