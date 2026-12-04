// v3 direction-of-effect badge for a repurposing hypothesis (SIGNOR signed propagation x genetic risk direction).
import type { Direction } from "../lib/data";

const STYLE: Record<Direction, { text: string; cls: string; title: string }> = {
  likely_therapeutic: { text: "↓ risk: likely therapeutic", cls: "bg-emerald-50 text-emerald-900 ring-emerald-200",
    title: "The drug's signed effect pushes the disease's genetic risk genes in the protective direction" },
  likely_harmful: { text: "↑ risk: likely harmful", cls: "bg-rose-50 text-rose-900 ring-rose-200",
    title: "The drug's signed effect pushes the disease's genetic risk genes in the risk-increasing direction" },
  direction_unknown: { text: "direction unknown", cls: "bg-panel text-ink2 ring-line",
    title: "No genetic risk direction reachable through the signed network, or the signals disagree" },
};

export function DirectionBadge({ d, score }: { d?: Direction | null; score?: number | null }) {
  const s = STYLE[d ?? "direction_unknown"] ?? STYLE.direction_unknown;
  return (
    <span title={s.title} className={`inline-block max-w-full rounded px-1.5 min-[400px]:whitespace-nowrap py-0.5 text-[11px] ring-1 ${s.cls}`}>
      {s.text}{score != null && d !== "direction_unknown" ? <span className="tabular"> ({score > 0 ? "+" : ""}{score.toFixed(2)})</span> : null}
    </span>
  );
}
