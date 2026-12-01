// Ego network of one disease, drawn in SVG so edge style can encode evidence type
// (solid = curated, dashed = statistical, dash-dot = text-mined, dotted = predicted).
// Layout is deterministic: each relation group gets an angular sector; items sit on 1-3 rings.
import { useMemo, useState } from "react";
import type { Item } from "../lib/data";
import { EVIDENCE_DASH, GROUP_STYLE, INK, INK2 } from "../lib/style";

export interface EgoGroup { group: keyof typeof GROUP_STYLE; items: Item[] }

interface Placed { x: number; y: number; item: Item; group: string; angle: number }

export default function EgoGraph({ centerName, groups, height = 620, evidence }: {
  centerName: string; groups: EgoGroup[]; height?: number; evidence: Set<string>;
}) {
  const [hover, setHover] = useState<Placed | null>(null);
  const W = 900;
  const H = height;
  const cx = W / 2;
  const cy = H / 2;
  const placed = useMemo(() => {
    const vis = groups.map((g) => ({ ...g, items: g.items.filter((it) => evidence.has(it.evidence)) }))
      .filter((g) => g.items.length > 0);
    const total = vis.reduce((a, g) => a + g.items.length, 0);
    const out: Placed[] = [];
    let a0 = -Math.PI / 2;
    const gap = vis.length > 1 ? 0.06 : 0;
    const avail = 2 * Math.PI - gap * vis.length;
    for (const g of vis) {
      const span = Math.max(avail * (g.items.length / total), 0.25);
      // every node gets its own angle; rings alternate so neighbouring labels sit at different radii
      const rings = g.items.length > 24 ? 3 : g.items.length > 8 ? 2 : 1;
      g.items.forEach((item, k) => {
        const ang = a0 + span * ((k + 0.5) / g.items.length);
        const r = Math.min(W, H) * (0.22 + (k % rings) * 0.085);
        out.push({ x: cx + r * Math.cos(ang), y: cy + r * Math.sin(ang), item, group: g.group, angle: ang });
      });
      a0 += span + gap;
    }
    return out;
  }, [groups, evidence, cx, cy, H]);

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full" role="img"
        aria-label={`Ego network of ${centerName}`}>
        {placed.map((p, i) => (
          <line key={`e${i}`} x1={cx} y1={cy} x2={p.x} y2={p.y} stroke={GROUP_STYLE[p.group].color}
            strokeOpacity={hover && hover !== p ? 0.15 : 0.55} strokeWidth={1.5}
            strokeDasharray={EVIDENCE_DASH[p.item.evidence] || undefined} />
        ))}
        {placed.map((p, i) => {
          const right = Math.cos(p.angle) >= 0;
          const label = p.item.name.length > 22 ? p.item.name.slice(0, 21) + "…" : p.item.name;
          return (
            <g key={`n${i}`} onMouseEnter={() => setHover(p)} onMouseLeave={() => setHover(null)} className="cursor-default">
              <circle cx={p.x} cy={p.y} r={14} fill="transparent" />
              <circle cx={p.x} cy={p.y} r={5} fill={GROUP_STYLE[p.group].color} stroke="#fff" strokeWidth={1.5} />
              {(placed.length <= 110 || hover === p) && (
                <text x={p.x + (right ? 8 : -8)} y={p.y + 3.5} fontSize={10.5} fill={INK}
                  textAnchor={right ? "start" : "end"} opacity={hover && hover !== p ? 0.35 : 1}>{label}</text>
              )}
            </g>
          );
        })}
        <circle cx={cx} cy={cy} r={11} fill={INK} stroke="#fff" strokeWidth={2} />
        <text x={cx} y={cy - 18} fontSize={13} fontWeight={600} fill={INK} textAnchor="middle">
          {centerName.length > 46 ? centerName.slice(0, 45) + "…" : centerName}
        </text>
        {placed.length === 0 && <text x={cx} y={cy + 40} textAnchor="middle" fontSize={12} fill={INK2}>
          No edges match the evidence filter.</text>}
      </svg>
      {hover && (
        <div className="pointer-events-none absolute left-3 top-3 max-w-sm rounded-md border border-line bg-white/95 p-2.5 text-xs shadow">
          <div className="font-semibold">{hover.item.name}</div>
          <div className="text-ink2">{hover.item.id}</div>
          <div className="mt-1">{hover.item.predicate} · <b>{hover.item.evidence.replace("_", "-")}</b>
            {hover.item.score !== null && <> · score {hover.item.score}</>}</div>
          {hover.item.detail && <div>{hover.item.detail}</div>}
          <div className="mt-1 text-ink2">Sources: {hover.item.sources.join(", ")}</div>
        </div>
      )}
    </div>
  );
}
