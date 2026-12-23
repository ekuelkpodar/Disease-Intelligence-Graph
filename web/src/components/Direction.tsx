// v3 direction-of-effect badge for a repurposing hypothesis (SIGNOR signed propagation x genetic risk direction).
import type { Direction } from "../lib/data";
import { DIRECTION_CAVEAT, DIRECTION_SHORT, DIRECTION_TITLE } from "../lib/direction";

// Neutral colours on purpose: green and red would read as "good" and "bad", which the label has not earned.
const CLS: Record<Direction, string> = {
  likely_therapeutic: "bg-sky-50 text-sky-950 ring-sky-200", likely_harmful: "bg-amber-50 text-amber-950 ring-amber-200",
  direction_unknown: "bg-panel text-ink2 ring-line",
};

export function DirectionBadge({ d, score }: { d?: Direction | null; score?: number | null }) {
  const k: Direction = d && CLS[d] ? d : "direction_unknown";
  return (
    <span title={`${DIRECTION_TITLE[k]} ${DIRECTION_CAVEAT}`} data-direction={k} className={`inline-block max-w-full rounded px-1.5 min-[400px]:whitespace-nowrap py-0.5 text-[11px] ring-1 ${CLS[k]}`}>
      {DIRECTION_SHORT[k]}{score != null && d !== "direction_unknown" ? <span className="tabular"> ({score > 0 ? "+" : ""}{score.toFixed(2)})</span> : null}
    </span>
  );
}
