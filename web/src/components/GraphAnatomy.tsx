// What the graph is made of: one bubble per node type, area proportional to the number of nodes (D3 circle packing).
// Every count is also in the list next to it, so the drawing never carries a number on its own.
import { hierarchy, pack } from "d3-hierarchy";
import { select } from "d3-selection";
import "d3-transition";
import { useEffect, useMemo, useRef, useState } from "react";
import { CAT, fmt, OTHER, pct, pretty } from "../lib/style";

const SIZE = 250;
interface Leaf { type: string; n: number; color: string }

export function GraphAnatomy({ nodesByType }: { nodesByType: Record<string, number> }) {
  const ref = useRef<SVGSVGElement>(null);
  const [hot, setHot] = useState<string | null>(null);
  const leaves = useMemo<Leaf[]>(() => Object.entries(nodesByType).sort((a, b) => b[1] - a[1])
    .map(([type, n], i) => ({ type, n, color: CAT[i] ?? OTHER })), [nodesByType]);
  const total = leaves.reduce((a, l) => a + l.n, 0);

  useEffect(() => {
    if (!ref.current || !leaves.length) return;
    const root = pack<{ children: Leaf[] } | Leaf>().size([SIZE, SIZE]).padding(4)(
      hierarchy<{ children: Leaf[] } | Leaf>({ children: leaves }).sum((d) => ("n" in d ? d.n : 0)));
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const g = select(ref.current).selectAll<SVGGElement, (typeof root.children & object)[number]>("g").data(root.leaves(), (d) => (d.data as Leaf).type)
      .join((enter) => {
        const e = enter.append("g");
        e.append("circle").attr("r", 0);
        e.append("text").attr("class", "name").attr("text-anchor", "middle");
        e.append("text").attr("class", "n tabular").attr("text-anchor", "middle");
        return e;
      })
      .attr("transform", (d) => `translate(${d.x},${d.y})`)
      .on("pointerenter", (_, d) => setHot((d.data as Leaf).type)).on("pointerleave", () => setHot(null));
    const c = g.select("circle").attr("fill", (d) => (d.data as Leaf).color).attr("fill-opacity", 0.2).attr("stroke", (d) => (d.data as Leaf).color).attr("stroke-width", 1.5);
    if (still) c.attr("r", (d) => d.r); else c.transition().duration(700).delay((_, i) => i * 45).attr("r", (d) => d.r);
    g.select("text.name").text((d) => (d.r > 26 ? pretty((d.data as Leaf).type) : "")).attr("y", -2).attr("font-size", (d) => Math.max(10, Math.min(13, d.r / 3.2))).attr("font-weight", 600);
    g.select("text.n").text((d) => (d.r > 26 ? fmt((d.data as Leaf).n) : "")).attr("y", 12).attr("font-size", 10.5);
  }, [leaves]);

  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3" data-testid="graph-anatomy">
      <svg ref={ref} width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" className="bubbles h-auto max-w-full shrink-0"
        aria-label={`Nodes by type: ${leaves.map((l) => `${pretty(l.type)} ${fmt(l.n)}`).join(", ")}.`} />
      <ul className="min-w-[12rem] flex-1 space-y-1 text-sm" aria-label="Nodes by type">
        {leaves.map((l) => (
          <li key={l.type} onPointerEnter={() => setHot(l.type)} onPointerLeave={() => setHot(null)}
            className={`flex items-center justify-between gap-3 rounded-md px-1.5 py-0.5 ${hot === l.type ? "bg-panel" : ""}`}>
            <span className="flex min-w-0 items-center gap-2"><span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: l.color }} />
              <span className="truncate">{pretty(l.type)}</span></span>
            <span className="tabular shrink-0 text-ink2">{fmt(l.n)} <span className="text-xs">({pct(l.n / total, l.n / total < 0.1 ? 1 : 0)})</span></span>
          </li>
        ))}
      </ul>
    </div>
  );
}
