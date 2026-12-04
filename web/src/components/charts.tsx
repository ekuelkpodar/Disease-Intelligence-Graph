// Small SVG charts: tissue expression bars and an UpSet plot for 2-4 gene sets.
import { useState } from "react";
import { CAT, divColor, fmt, INK, INK2 } from "../lib/style";

/** Mean expression z of a disease's genes per tissue, sorted; diverging blue-grey-red with printed values. */
export function TissueBars({ z, tissues, first = 15 }: { z: number[]; tissues: string[]; first?: number }) {
  const [all, setAll] = useState(false);
  const rows = z.map((v, i) => ({ v, t: tissues[i] })).sort((a, b) => b.v - a.v);
  const shown = all ? rows : [...rows.slice(0, first), ...rows.slice(-5)];
  const lim = Math.max(0.6, ...rows.map((r) => Math.abs(r.v)));
  const W = 520, L = 190, RH = 16, mid = L + (W - L - 40) / 2, half = (W - L - 40) / 2;
  return (
    <div>
      {/* On a phone the chart keeps a readable size and scrolls sideways instead of shrinking its labels. */}
      <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="Tissue expression chart; scrolls sideways on a narrow screen">
      <svg viewBox={`0 0 ${W} ${shown.length * RH + 24}`} className="block h-auto w-full min-w-[460px] max-w-[640px]" role="img"
        aria-label="Mean expression z-score per tissue, highest first">
        <line x1={mid} x2={mid} y1={0} y2={shown.length * RH} stroke="#d4d4d4" />
        {shown.map((r, i) => {
          const gap = !all && i === first;
          const y = i * RH + (gap ? 6 : 0);
          const w = (Math.abs(r.v) / lim) * half;
          return (
            <g key={r.t + i}>
              {gap && <text x={L - 6} y={y - 2} fontSize={9} fill={INK2} textAnchor="end">…</text>}
              <text x={L - 6} y={y + 11} fontSize={10.5} fill={INK} textAnchor="end">{r.t.length > 30 ? r.t.slice(0, 29) + "…" : r.t}</text>
              <rect x={r.v >= 0 ? mid : mid - w} y={y + 3} width={Math.max(w, 1)} height={RH - 5} fill={divColor(r.v, lim)} stroke="#00000018" />
              <text x={r.v >= 0 ? mid + w + 4 : mid - w - 4} y={y + 11} fontSize={9.5} fill={INK2} textAnchor={r.v >= 0 ? "start" : "end"}>
                {r.v > 0 ? "+" : ""}{r.v.toFixed(2)}</text>
            </g>
          );
        })}
        <text x={mid} y={shown.length * RH + 18} fontSize={10} fill={INK2} textAnchor="middle">
          ← below the genes' own average · mean z · above →</text>
      </svg>
      </div>
      <button type="button" className="link text-xs" onClick={() => setAll(!all)}>
        {all ? "Show top and bottom only" : `Show all ${rows.length} tissues`}</button>
    </div>
  );
}

/** UpSet plot: every non-empty intersection of 2-4 sets, as bars with a membership matrix below. */
export function UpSet({ sets }: { sets: { name: string; items: Set<string> }[] }) {
  const n = sets.length;
  const all = new Set(sets.flatMap((s) => [...s.items]));
  const counts = new Map<number, number>();
  for (const x of all) {
    let mask = 0;
    sets.forEach((s, i) => { if (s.items.has(x)) mask |= 1 << i; });
    counts.set(mask, (counts.get(mask) ?? 0) + 1);
  }
  const combos = [...counts.entries()].sort((a, b) => (popcount(b[0]) - popcount(a[0])) || b[1] - a[1]);
  const max = Math.max(1, ...combos.map((c) => c[1]));
  const CW = 40, L = 190, TOP = 120, RH = 22, W = Math.max(L + combos.length * CW + 10, 300), H = TOP + n * RH + 10;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block h-auto max-w-full" role="img"
      aria-label={`Overlap of gene sets: ${combos.map(([m, c]) => `${sets.filter((_, i) => m & (1 << i)).map((s) => s.name).join(" & ")} ${c}`).join("; ")}`}>
      {combos.map(([m, c], k) => {
        const x = L + k * CW + CW / 2, h = (c / max) * (TOP - 30);
        return (
          <g key={m}>
            <rect x={x - 10} y={TOP - 10 - h} width={20} height={h} fill={popcount(m) > 1 ? INK : "#9a9a9a"} />
            <text x={x} y={TOP - 14 - h} fontSize={10} textAnchor="middle" fill={INK}>{fmt(c)}</text>
            {sets.map((_, i) => (
              <circle key={i} cx={x} cy={TOP + i * RH + RH / 2} r={5} fill={m & (1 << i) ? INK : "#e2e2e2"} />
            ))}
            {popcount(m) > 1 && <line x1={x} x2={x} y1={TOP + lowest(m) * RH + RH / 2} y2={TOP + highest(m) * RH + RH / 2} stroke={INK} strokeWidth={2} />}
          </g>
        );
      })}
      {sets.map((s, i) => (
        <g key={s.name}>
          <rect x={4} y={TOP + i * RH + 6} width={8} height={8} fill={CAT[i]} />
          <text x={16} y={TOP + i * RH + 14} fontSize={11} fill={INK}>{s.name.length > 22 ? s.name.slice(0, 21) + "…" : s.name} ({fmt(s.items.size)})</text>
        </g>
      ))}
      <text x={4} y={12} fontSize={10} fill={INK2}>genes in exactly this combination (dark = shared)</text>
    </svg>
  );
}
const popcount = (m: number) => m.toString(2).replace(/0/g, "").length;
const lowest = (m: number) => Math.log2(m & -m);
const highest = (m: number) => Math.floor(Math.log2(m));
