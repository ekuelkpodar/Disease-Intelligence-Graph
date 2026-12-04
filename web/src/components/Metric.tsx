// A metric value with an "i" popover: plain-English reading, formula, reference, and where the value sits in
// the distribution of the same metric across the graph (tiny histogram with a marker).
import * as Popover from "@radix-ui/react-popover";
import type { ReactNode } from "react";
import { dist, type Hist } from "../lib/data";
import { GLOSSARY } from "../lib/glossary";
import { ACCENT, fmt, INK } from "../lib/style";
import { useAsync } from "./ui";

export function Histogram({ h, value, width = 240, height = 54, label }: { h: Hist; value?: number; width?: number; height?: number; label?: string }) {
  const max = Math.max(...h.counts, 1);
  const bw = width / h.counts.length;
  const x = value === undefined ? null : ((Math.min(Math.max(value, h.lo), h.hi) - h.lo) / (h.hi - h.lo || 1)) * width;
  const below = value === undefined ? null : h.counts.reduce((a, c, i) => a + ((h.lo + (i + 0.5) * (h.hi - h.lo) / h.counts.length) < value ? c : 0), 0) / h.n;
  return (
    <figure className="m-0">
      <svg width={width} height={height + 14} role="img" aria-label={label ?? "distribution"}>
        {h.counts.map((c, i) => (
          <rect key={i} x={i * bw + 0.5} y={height - (c / max) * height} width={Math.max(bw - 1, 1)} height={(c / max) * height}
            fill="#c9d6e6" />
        ))}
        {x !== null && <g><line x1={x} x2={x} y1={0} y2={height} stroke={INK} strokeWidth={2} />
          <circle cx={x} cy={2} r={3} fill={ACCENT} /></g>}
        <text x={0} y={height + 12} fontSize={10} fill="#5c5c5c">{fmt(h.lo, 2)}</text>
        <text x={width} y={height + 12} fontSize={10} fill="#5c5c5c" textAnchor="end">{fmt(h.hi, 2)}</text>
      </svg>
      <figcaption className="text-[11px] text-ink2">
        {fmt(h.n)} values · median {fmt(h.median, 2)}{below !== null && <> · this value is above {Math.round(100 * below)}%</>}
      </figcaption>
    </figure>
  );
}

function Body({ k, value }: { k: string; value?: number }) {
  const t = GLOSSARY[k];
  const { data } = useAsync(dist, []);
  const h = t.dist ? data?.[t.dist] : undefined;
  return (
    <div className="space-y-2 text-xs leading-relaxed">
      <div className="text-sm font-semibold">{t.term}</div>
      <p className="text-sm">{t.plain(value)}</p>
      <p><span className="text-ink2">Formula: </span><code className="text-[11px]">{t.formula}</code></p>
      {h && <Histogram h={h} value={value} label={`distribution of ${t.term}`} />}
      <p className="text-ink2">{t.ref}</p>
      <a className="link" href={`#/methods#${k}`}>All definitions →</a>
    </div>
  );
}

/** <Metric k="moduleZ" value={6.1}>z = 6.1</Metric> */
export function Metric({ k, value, children }: { k: string; value?: number; children?: ReactNode }) {
  const t = GLOSSARY[k];
  if (!t) return <>{children}</>;
  return (
    <span className="inline-flex items-baseline gap-1">
      {children}
      <Popover.Root>
        <Popover.Trigger aria-label={`What is ${t.term}?`}
          className="tap relative top-[1px] inline-flex h-4 w-4 items-center justify-center rounded-full border border-ink2/50 text-[10px] font-semibold text-ink2 hover:border-accent hover:text-accent">
          i
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content sideOffset={6} collisionPadding={12}
            className="z-50 w-[300px] rounded-lg border border-line bg-white p-3 shadow-xl">
            <Body k={k} value={value} />
            <Popover.Arrow className="fill-white" />
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </span>
  );
}
