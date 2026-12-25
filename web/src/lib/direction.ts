// Wording for the v3 direction-of-effect label (dig/v3/signed.py). The machine codes are historical and stay in the
// data files, URLs and CSV columns; the app never prints them as claims. The sign convention, checked against the code:
// consistency = mean over reachable risk genes of (propagated sign) x (-1) x (genetic risk direction), so a positive
// value means the signed paths push those genes the way that lowers genetic risk IN THE MODEL. Whether a person
// benefits is not what it measures: on the reported held-out outcomes (new late-phase indications, contraindications)
// the labels did not separate the two groups (reports/v3/signed_proximity.md).
import type { Direction } from "./data";

export const DIRECTION_LABEL: Record<Direction, string> = {
  likely_therapeutic: "signed paths: risk-lowering direction",
  likely_harmful: "signed paths: risk-raising direction",
  direction_unknown: "direction unresolved",
};
export const DIRECTION_SHORT: Record<Direction, string> = {
  likely_therapeutic: "↓ risk-lowering direction (model)",
  likely_harmful: "↑ risk-raising direction (model)",
  direction_unknown: "direction unresolved",
};
export const DIRECTION_TITLE: Record<Direction, string> = {
  likely_therapeutic: "In the signed network model, the drug's effect pushes the disease's genetic risk genes in the risk-lowering direction.",
  likely_harmful: "In the signed network model, the drug's effect pushes the disease's genetic risk genes in the risk-raising direction.",
  direction_unknown: "No genetic risk direction is reachable through the signed network, or the signals disagree.",
};
export const DIRECTION_CAVEAT = "A model output, not an outcome: these direction labels did not predict held-out outcomes in the reported tests, so they say nothing reliable about benefit or harm.";
export const directionLabel = (d: Direction | string | null | undefined): string => DIRECTION_LABEL[(d ?? "direction_unknown") as Direction] ?? DIRECTION_LABEL.direction_unknown;
/** For human-readable exports: the neutral label with the historical code beside it. */
export const directionExport = (d: Direction | string | null | undefined): string => `${directionLabel(d)} (data code: ${d ?? "direction_unknown"})`;
