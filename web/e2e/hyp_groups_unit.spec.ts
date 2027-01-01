// Known-answer tests of src/lib/hypGroups.ts and src/lib/trialStatus.ts (no browser, no bundle).
import { expect, test } from "@playwright/test";
import { groupByDrug } from "../src/lib/hypGroups";
import { TRIAL_LABEL, trialStatus } from "../src/lib/trialStatus";

test("groupByDrug: first row of each drug leads, order of arrival is kept, nothing is dropped", () => {
  const rows = [["A", 1], ["B", 2], ["A", 3], ["C", 4], ["A", 5], ["B", 6]] as [string, number][];
  const g = groupByDrug(rows, (r) => r[0]);
  expect(g.map((x) => x.lead)).toEqual([["A", 1], ["B", 2], ["C", 4]]);
  expect(g.map((x) => x.others.map((o) => o[1]))).toEqual([[3, 5], [6], []]);
  expect(g.reduce((n, x) => n + 1 + x.others.length, 0)).toBe(rows.length);
  expect(groupByDrug([], (r: string[]) => r[0])).toEqual([]);
});

test("trialStatus: an exact record wins, then an approval or a trial on a related term; never 'untested'", () => {
  expect(trialStatus(true, true, true)).toBe("trials");
  expect(trialStatus(false, true, true)).toBe("approved_related");
  expect(trialStatus(false, false, true)).toBe("related_trials");
  expect(trialStatus(false, false, false)).toBe("no_record");
  expect(trialStatus(false)).toBe("no_record");            // an older bundle without the field
  expect(Object.values(TRIAL_LABEL).join(" ")).not.toContain("untested");
});
