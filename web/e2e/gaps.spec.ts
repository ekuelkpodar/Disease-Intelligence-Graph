// The research-gaps view on the Attention page and the "Layer overlap and sensitivity" page of the Intelligence
// section, on the synthetic fixtures (e2e/fixtures/v4__gaps.json, v4__overlap.json and the v4 layer files). Every
// expected number is computed here from the fixture JSON, never typed by hand. Requests under data/ are answered from a
// fixture, from an override given by the test, or with 404.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const read = (name: string) => JSON.parse(readFileSync(FIXTURES + name, "utf8"));
const GAPS = read("v4__gaps.json"), OVERLAP = read("v4__overlap.json"), DIS = read("v4__diseases.json");
const D = (n: number) => `MONDO:999${String(n + 1).padStart(4, "0")}`;
const N: number = DIS.ids.length;
const FAM: string[] = GAPS.family.map((f: string | null) => f ?? "uncategorised");
const FAMILIES = [...new Set(FAM)].sort();
const BIO = GAPS.layers.filter((l: { class: string }) => l.class === "biological");
const rows = (keep: (i: number) => boolean) => Array.from({ length: N }, (_, i) => i).filter(keep);
const noBio = (i: number) => BIO.every((l: { has: string }) => l.has[i] === "0");
const fmt = (n: number) => n.toLocaleString("en-US");

async function serve(page: Page, opt: { absent?: string[]; replace?: Record<string, unknown> } = {}) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    const swap = opt.replace?.[path];
    if (opt.absent?.includes(path) || (!swap && !existsSync(file))) return route.fulfill({ status: 404, body: "not found" });
    const body = swap ? Buffer.from(JSON.stringify(swap)) : readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
function watch(page: Page) {
  const errors: string[] = [], urls: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (r) => urls.push(r.url()));
  return { errors, outside: () => { const o = new URL(page.url()).origin; return urls.filter((u) => !u.startsWith(o + "/") && !u.startsWith("data:") && !u.startsWith("blob:")); } };
}
async function axe(page: Page) {
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const gapsReady = (page: Page) => page.locator("[data-gaps-ready='1']").waitFor({ timeout: 30_000 });
const pageReady = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
const listed = (page: Page) => page.getByTestId("gap-records").locator("tbody tr").evaluateAll((trs) => trs.map((t) => t.getAttribute("data-row")));
const ids = (r: number[]) => r.map((i) => DIS.ids[i]);

// ------------------------------------------------------------------------------------------------ research gaps
test("gaps view renders on the Attention page, beside whatever the attention file gives", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("/#/attention");
  await gapsReady(page);
  const gaps = page.getByTestId("research-gaps");
  await expect(gaps.getByRole("heading", { level: 2, name: "Research gaps: coverage and attention" })).toBeVisible();
  // the fixtures hold no attention file: the scatter says so and the gaps section still appears
  if (!existsSync(FIXTURES + "v2__attention.json")) await expect(page.getByText(/The data for research attention is not part of this build/)).toBeVisible();
  await expect(page.getByTestId("gaps-reading")).toHaveText(GAPS.reading);
  await expect(gaps.getByText("Few papers is not proof of novelty.", { exact: true })).toBeVisible();
  await expect(gaps.getByText("A layer with data is not evidence strength.", { exact: true })).toBeVisible();
  await expect(page.getByTestId("gaps-synthetic-banner")).toContainText("Synthetic demonstration data");
  await expect(page.getByTestId("gap-records-empty")).toBeVisible();
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  await axe(page);
  expect(w.errors).toEqual([]);
  expect(w.outside()).toEqual([]);
});

test("matrix: every cell equals the fixture, 'no mapped count' is its own column, and a cell opens exactly its diseases", async ({ page }) => {
  await serve(page);
  await page.goto("/#/attention");
  await gapsReady(page);
  const matrix = page.getByTestId("gaps-matrix");
  await expect(matrix.locator("thead th[data-bin]")).toHaveText(GAPS.paper_bins);
  await expect(matrix.locator("thead th[data-bin='0']")).toHaveText("no mapped count");
  let unmapped = 0;
  let pick: { f: string; k: number; want: number[] } | null = null;
  for (const f of FAMILIES) {
    for (let k = 0; k < GAPS.paper_bins.length; k++) {
      const want = rows((i) => FAM[i] === f && GAPS.attention.bin[i] === k);
      const cell = matrix.locator(`tr[data-family="${f}"] td[data-cell="bin:${k}"]`);
      await expect(cell.locator(`[data-sel="bin:${k}|${f}"]`)).toHaveText(fmt(want.length));
      if (want.length) await expect(cell.locator(`[data-sel="binx:${k}|${f}"]`)).toHaveText(fmt(want.filter(noBio).length));
      if (k === 0) unmapped += want.length;
      if (want.length > 1 && (!pick || want.length > pick.want.length)) pick = { f, k, want };
    }
    await expect(matrix.locator(`tr[data-family="${f}"] td[data-cell="tot"] [data-sel="tot|${f}"]`)).toHaveText(fmt(rows((i) => FAM[i] === f).length));
  }
  expect(unmapped).toBe(GAPS.attention.denominators.no_mapped_count);
  expect(pick).not.toBeNull();
  await matrix.locator(`button[data-sel="bin:${pick!.k}|${pick!.f}"]`).click();
  await expect(page.getByTestId("gap-records-total")).toHaveText(fmt(pick!.want.length));
  await expect(page.getByTestId("gap-records").locator("tbody tr")).toHaveCount(pick!.want.length);
  expect(await listed(page)).toEqual(ids(pick!.want));
  await expect(page).toHaveURL(new RegExp(`gsel=bin:${pick!.k}`));
});

test("family table: counts equal the fixture, attention and coverage are separate column groups, and a count opens its records", async ({ page }) => {
  await serve(page);
  await page.goto("/#/attention");
  await gapsReady(page);
  const table = page.getByTestId("gaps-families");
  await expect(table.getByRole("columnheader", { name: /^Evidence coverage/ })).toBeVisible();
  await expect(table.getByRole("columnheader", { name: /^Publication attention/ })).toBeVisible();
  await expect(page.getByTestId("research-gaps").getByText(/gap score/)).toHaveText(/gives no gap score and ranks nothing/);
  for (const f of FAMILIES) {
    const inF = rows((i) => FAM[i] === f), tr = table.locator(`tr[data-family="${f}"]`);
    await expect(tr.locator(`[data-sel="n|${f}"]`)).toHaveText(fmt(inF.length));
    await expect(tr.locator(`[data-sel="nobio|${f}"]`)).toHaveText(fmt(inF.filter(noBio).length));
    await expect(tr.locator(`[data-sel="allbio|${f}"]`)).toHaveText(fmt(inF.filter((i) => BIO.every((l: { has: string }) => l.has[i] === "1")).length));
    for (const l of GAPS.layers) await expect(tr.locator(`[data-sel="L:${l.key}|${f}"]`)).toHaveText(fmt(inF.filter((i) => l.has[i] === "1").length));
    await expect(tr.locator(`[data-sel="nopap|${f}"]`)).toHaveText(fmt(inF.filter((i) => GAPS.attention.papers[i] === 0).length));
    const counted = inF.map((i) => GAPS.attention.papers[i] as number).filter((p) => p > 0).sort((a, b) => a - b);
    const med = counted.length ? (counted.length % 2 ? counted[counted.length >> 1] : (counted[counted.length / 2 - 1] + counted[counted.length / 2]) / 2) : null;
    await expect(tr.locator("td[data-cell='median']")).toContainText(med === null ? "none counted" : med.toLocaleString("en-US", { maximumFractionDigits: 1 }));
  }
  // a family with at least one disease without a biological layer and at least one without a mapped count
  const f = FAMILIES.find((x) => rows((i) => FAM[i] === x && noBio(i)).length > 0)!;
  const want = rows((i) => FAM[i] === f && noBio(i));
  await table.locator(`button[data-sel="nobio|${f}"]`).click();
  await expect(page.getByTestId("gap-records").locator("tbody tr")).toHaveCount(want.length);
  expect(await listed(page)).toEqual(ids(want));
  await expect(page.getByTestId("gap-records-title")).toContainText(`${fmt(want.length)} ${want.length === 1 ? "disease" : "diseases"}`);
  for (const i of want) {
    const tr = page.getByTestId("gap-records").locator(`tr[data-row="${DIS.ids[i]}"]`);
    await expect(tr.getByRole("link", { name: DIS.names[i] })).toHaveAttribute("href", `#/disease/${DIS.ids[i]}`);
    const p = GAPS.attention.papers[i];
    await expect(tr.locator("td[data-cell='papers']")).toHaveText(p > 0 ? fmt(p) : "no mapped count");
    const labels = GAPS.layers.filter((l: { has: string }) => l.has[i] === "1").map((l: { label: string }) => l.label).join(", ");
    await expect(tr.locator("td[data-cell='layers']")).toHaveText(labels || "none");
  }
  // every disease is listed once under "all families" when rows are not grouped
  await page.getByTestId("gaps-group").uncheck();
  await table.locator('button[data-sel="n|*"]').click();
  await expect(page.getByTestId("gap-records").locator("tbody tr")).toHaveCount(Math.min(N, 50));
  await expect(page.getByTestId("gap-records-total")).toHaveText(fmt(N));
});

test("what is not available is shown with its reason, and the disclosure explains denominators and mapping gaps", async ({ page }) => {
  await serve(page);
  await page.goto("/#/attention");
  await gapsReady(page);
  const na = page.getByTestId("gaps-not-available");
  await expect(na.getByRole("heading", { name: "Not available in this build" })).toBeVisible();
  await expect(na).toContainText(/source diversity by database/i);
  await expect(na).toContainText(/age of evidence/i);
  for (const x of GAPS.not_available) await expect(na).toContainText(x.reason);
  const more = page.getByTestId("gaps-meaning");
  await more.locator("summary").click();
  const den = GAPS.attention.denominators;
  await expect(more).toContainText(`Of ${fmt(den.diseases)} diseases, ${fmt(den.with_a_mapped_count)} have a mapped paper count and ${fmt(den.no_mapped_count)} have none`);
  for (const t of GAPS.attention.notes) await expect(more).toContainText(t);
  await expect(more).toContainText("not known: no input, or nothing above the table threshold");
  await expect(more).toContainText("powers of ten");
});

test("the view is in the URL: coverage rule, paper filter, grouping and the open list survive a reload", async ({ page }) => {
  await serve(page);
  await page.goto("/#/attention");
  await gapsReady(page);
  const layer = BIO[0];
  await page.getByTestId("gaps-coverage").selectOption(layer.key);
  const bin = GAPS.paper_bins.findIndex((_: string, k: number) => rows((i) => GAPS.attention.bin[i] === k && layer.has[i] === "1").length > 0);
  await page.getByTestId("gaps-bin").selectOption(String(bin));
  await page.getByTestId("gaps-group").uncheck();
  const want = rows((i) => GAPS.attention.bin[i] === bin && layer.has[i] === "1");
  const count = page.getByTestId("gaps-families").locator(`[data-sel="L:${layer.key}|*"]`);
  await expect(count).toHaveText(fmt(want.length));
  await count.click();
  expect(await listed(page)).toEqual(ids(want));
  for (const p of [`gcov=${layer.key}`, `gbin=${bin}`, "gfam=0", "gsel=L:"]) expect(page.url()).toContain(p);
  // the matrix follows the coverage rule: "without" is now "without data in <layer>"
  const cellWant = rows((i) => GAPS.attention.bin[i] === bin && layer.has[i] === "0").length;
  const x = page.getByTestId("gaps-matrix").locator(`td[data-cell="bin:${bin}"] [data-sel="binx:${bin}|*"]`);
  await expect(x).toHaveText(fmt(cellWant));
  await page.reload();
  await gapsReady(page);
  await expect(page.getByTestId("gaps-coverage")).toHaveValue(layer.key);
  await expect(page.getByTestId("gaps-bin")).toHaveValue(String(bin));
  await expect(page.getByTestId("gaps-group")).not.toBeChecked();
  await expect(page.getByTestId("gaps-table-scope")).toContainText("Only diseases with");
  expect(await listed(page)).toEqual(ids(want));
});

test("a gaps file built on another disease order is refused and no number is shown", async ({ page }) => {
  const w = watch(page);
  await serve(page, { replace: { "v4/gaps.json.gz": { ...GAPS, ids_digest: "0".repeat(64) } } });
  await page.goto("/#/attention");
  await expect(page.getByTestId("gaps-refused")).toContainText("This file was built on another disease order and is not shown.");
  await expect(page.getByTestId("gaps-matrix")).toHaveCount(0);
  await expect(page.getByTestId("gaps-families")).toHaveCount(0);
  await expect(page.getByTestId("research-gaps").locator("[data-sel]")).toHaveCount(0);
  expect(w.errors).toEqual([]);
});

test("a build without the gaps file shows a status message, not a spinner", async ({ page }) => {
  const w = watch(page);
  await serve(page, { absent: ["v4/gaps.json.gz"] });
  await page.goto("/#/attention");
  await expect(page.getByTestId("gaps-status")).toContainText("The research-gaps file is not part of this build");
  await expect(page.getByTestId("research-gaps").getByText(/Loading/)).toHaveCount(0);
  expect(w.errors).toEqual([]);
});

test("without the attention table no paper count is shown or assumed, and coverage still is", async ({ page }) => {
  const { family: _family, ...rest } = GAPS;
  await serve(page, { replace: { "v4/gaps.json.gz": { ...rest, attention: { status: "not available", reason: "reports/v2/attention.parquet is not part of this build" } } } });
  await page.goto("/#/attention");
  await gapsReady(page);
  await expect(page.getByTestId("gaps-no-attention")).toContainText("Publication attention is not available in this build");
  await expect(page.getByTestId("gaps-matrix").locator("thead th[data-bin]")).toHaveCount(0);
  await expect(page.getByTestId("gaps-bin")).toHaveCount(0);
  await expect(page.getByTestId("gaps-families").locator("td[data-cell='median']")).toHaveCount(0);
  await expect(page.getByTestId("gaps-families").locator('[data-sel^="nobio|"]').first()).toBeVisible();
  await expect(page.getByTestId("gaps-not-available")).toContainText("Publication attention");
});

// ---------------------------------------------------------------------------------- layer overlap and sensitivity
const SENS = "/#/intelligence/sensitivity";
const label = (k: string) => OVERLAP.layers.find((l: { key: string }) => l.key === k).label as string;

test("sensitivity page: tables equal the overlap fixture", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto(SENS);
  await pageReady(page);
  await expect(page.getByRole("heading", { level: 1, name: "Layer overlap and sensitivity" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Biomedical Intelligence views" }).getByRole("link", { name: "Layer overlap and sensitivity" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByTestId("synthetic-banner")).toBeVisible();
  await expect(page.getByTestId("overlap-reading")).toHaveText(OVERLAP.reading);
  // co-coverage: the diagonal is each layer's number of diseases with data; every cell equals the file
  const cc = page.getByTestId("co-coverage");
  for (const l of OVERLAP.layers) await expect(cc.locator(`td[data-diag="${l.key}"] [data-v]`)).toHaveText(fmt(l.with_data));
  const keys: string[] = OVERLAP.co_coverage.keys;
  for (let i = 0; i < keys.length; i++) for (let j = 0; j < keys.length; j++)
    await expect(cc.locator(`td[data-cell="${keys[i]}|${keys[j]}"] [data-v]`)).toHaveText(fmt(OVERLAP.co_coverage.counts[i][j]));
  // neighbour overlap: sorted by mean Jaccard, "in both" and "compared" in every row
  const sorted = [...OVERLAP.neighbour_overlap].sort((x, y) => (y.mean_jaccard ?? -1) - (x.mean_jaccard ?? -1));
  const no = page.getByTestId("neighbour-overlap").locator("tbody tr");
  await expect(no).toHaveCount(sorted.length);
  const shown = await no.evaluateAll((trs) => trs.map((t) => [...t.querySelectorAll("th,td")].map((c) => c.textContent)));
  expect(shown.map((r) => r[5])).toEqual(sorted.map((r) => (r.mean_jaccard === null ? "not available" : r.mean_jaccard.toFixed(2))));
  for (const r of OVERLAP.neighbour_overlap) {
    const tr = page.getByTestId("neighbour-overlap").locator(`tr[data-pair="${r.a}|${r.b}"]`);
    await expect(tr.locator("td").nth(1)).toHaveText(fmt(r.diseases_in_both));
    await expect(tr.locator("td").nth(2)).toHaveText(fmt(r.diseases_compared));
  }
  // leave one out
  const lo = OVERLAP.leave_one_out;
  expect(lo.status).toBe("computed");
  await expect(page.getByTestId("loo-method")).toContainText(`Method ${lo.method}`);
  await expect(page.getByTestId("loo-method")).toContainText(`${fmt(lo.sampled)} diseases sampled (seed ${lo.seed})`);
  await expect(page.getByTestId("loo-population")).toContainText(lo.population.slice(1));
  const loo = page.getByTestId("leave-one-out");
  await expect(loo.locator("tbody tr")).toHaveCount(lo.rows.length);
  for (const r of lo.rows) {
    const tr = loo.locator(`tr[data-removed="${r.removed}"]`);
    await expect(tr.locator("th")).toHaveText(label(r.removed));
    await expect(tr.locator("[data-cell='diseases']")).toHaveText(fmt(r.diseases));
    await expect(tr.locator("[data-cell='overlap']")).toHaveText(r.mean_top_overlap.toFixed(2));
    await expect(tr.locator("[data-cell='top1']")).toHaveText(`${(100 * r.share_top1_changed).toFixed(0)}%`);
    await expect(tr.locator("[data-cell='move']")).toHaveText(r.median_rank_move.toFixed(1));
    await expect(tr.locator("[data-cell='left']")).toHaveText(`${fmt(r.top_entries_no_longer_ranked)} of ${fmt(r.top_entries_followed)}`);
  }
  await expect(page.getByText(/A small “Diseases” count means the row is weak/)).toBeVisible();
  // thresholds
  for (const t of OVERLAP.threshold) {
    const box = page.getByTestId("thresholds").locator(`[data-layer="${t.layer}"]`);
    if (t.status === "computed") await expect(box.locator("tbody tr")).toHaveCount(t.rows.length);
    else await expect(box).toContainText(t.reason);
  }
  // shared input
  const si = page.getByTestId("shared-input");
  if (OVERLAP.shared_input.length === 0) await expect(si).toContainText("None is declared for this build's layers.");
  else await expect(si.locator("li")).toHaveCount(OVERLAP.shared_input.length);
  await expect(si).toContainText("not independent support");
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  await axe(page);
  expect(w.errors).toEqual([]);
  expect(w.outside()).toEqual([]);
});

test("layers declared as built from the same records are named and marked in the overlap table", async ({ page }) => {
  const [a, b] = [OVERLAP.neighbour_overlap.at(-1).a, OVERLAP.neighbour_overlap.at(-1).b];
  await serve(page, { replace: { "v4/overlap.json.gz": { ...OVERLAP, shared_input: [{ layers: [b, a], why: "test: both read the same table" }] } } });
  await page.goto(SENS);
  await pageReady(page);
  await expect(page.getByTestId("shared-input").locator("li")).toHaveText(`${label(b)} and ${label(a)}: test: both read the same table.`);
  const marked = page.getByTestId("neighbour-overlap").locator("tbody tr").filter({ hasText: "shared input" });
  await expect(marked).toHaveCount(1);
  await expect(marked).toHaveAttribute("data-pair", `${a}|${b}`);
});

test("one disease: ranks with each layer removed, 'no data' for a layer it lacks, and the link restores it", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  const lg = read("v4__layers__genes.json"), lp = read("v4__layers__phenotypes.json");
  // a disease with data in both biological fixture layers, and one with genes only
  const both = rows((i) => lg.has[i] === "1" && lp.has[i] === "1")[0], genesOnly = rows((i) => lg.has[i] === "1" && lp.has[i] === "0")[0];
  await page.goto(`${SENS}?d=${D(both)}`);
  await pageReady(page);
  const res = page.getByTestId("one-result");
  await expect(res).toHaveAttribute("data-disease", D(both));
  await expect(page.getByTestId("one-summary")).toContainText(`${DIS.names[both]} has data in 2 of 2 biological layers`);
  for (const k of ["genes", "phenotypes"]) {
    const block = res.locator(`[data-removal="${k}"]`);
    await expect(block).toHaveAttribute("data-status", "computed");
    await expect(block.getByTestId("stay")).toContainText(/\d+ of the top \d+ stay in the top 10/);
    const trs = block.getByTestId("rank-moves").locator("tbody tr");
    await expect(trs.first().locator("[data-cell='before']")).toHaveText("1");
    // a neighbour that only the removed layer stores drops out; every other one keeps a rank
    const nbr = (la: { k: number; nbr: number[] }) => new Set(la.nbr.slice(both * la.k, (both + 1) * la.k).filter((j) => j >= 0));
    const mine = nbr(k === "genes" ? lg : lp), other = nbr(k === "genes" ? lp : lg);
    for (const j of mine) {
      const cell = block.locator(`tr[data-row="${DIS.ids[j]}"] [data-cell='after']`);
      if (other.has(j)) await expect(cell).toHaveText(/^\d+$/);
    }
    for (const j of other) await expect(block.locator(`tr[data-row="${DIS.ids[j]}"] [data-cell='after']`)).toHaveText(/^\d+$/);
  }
  // deep link survives a reload
  await page.reload();
  await pageReady(page);
  await expect(page.getByTestId("one-result")).toHaveAttribute("data-disease", D(both));
  // genes only: the phenotype layer is not computed; without genes nothing is ranked
  await page.goto(`${SENS}?d=${D(genesOnly)}`);
  await expect(page.getByTestId("one-result")).toHaveAttribute("data-disease", D(genesOnly));
  const none = page.getByTestId("one-result").locator('[data-removal="phenotypes"]');
  await expect(none).toHaveAttribute("data-status", "no_data");
  await expect(none).toContainText("no data for this disease: removing it changes nothing");
  await expect(none.locator("table")).toHaveCount(0);
  const g = page.getByTestId("one-result").locator('[data-removal="genes"]');
  await expect(g.getByTestId("stay")).toContainText("0 of the top");
  for (const cell of await g.locator("[data-cell='after']").all()) await expect(cell).toHaveText("not ranked");
  // clearing and choosing an example writes ?d= again
  await page.getByRole("button", { name: "Clear Disease" }).click();
  await expect(page).not.toHaveURL(/[?&]d=/);
  await page.getByTestId("one-disease").getByTestId("examples").getByRole("button").first().click();
  await expect(page).toHaveURL(/[?&]d=MONDO:/);
  await expect(page.getByTestId("one-result")).toBeVisible();
  await axe(page);
  expect(w.errors).toEqual([]);
  expect(w.outside()).toEqual([]);
});

test("a build without the overlap file says so and still offers the one-disease block", async ({ page }) => {
  const w = watch(page);
  await serve(page, { absent: ["v4/overlap.json.gz"] });
  await page.goto(`${SENS}?d=${D(0)}`);
  await pageReady(page);
  await expect(page.getByTestId("overlap-status")).toContainText("The layer-overlap file is not part of this build");
  await expect(page.getByTestId("co-coverage")).toHaveCount(0);
  await expect(page.getByTestId("one-result")).toBeVisible();
  expect(w.errors).toEqual([]);
});

test("the Intelligence overview links to the page", async ({ page }) => {
  await serve(page);
  await page.goto("/#/intelligence");
  await pageReady(page);
  await page.getByRole("main").getByRole("link", { name: /Layer overlap and sensitivity/ }).last().click();
  await expect(page).toHaveURL(/#\/intelligence\/sensitivity$/);
});

// --------------------------------------------------------------------------------------------------------- phone
for (const width of [320, 390]) {
  for (const r of ["/#/attention", `/#/attention?gsel=n|${FAMILIES[0]}`, SENS, `${SENS}?d=${D(0)}`]) {
    test(`@mobile ${width}px: no sideways overflow of the page, wide tables scroll in a labelled region: ${r}`, async ({ page }) => {
      const w = watch(page);
      await page.setViewportSize({ width, height: 800 });
      await serve(page);
      await page.goto(r);
      if (r.includes("attention")) await gapsReady(page); else { await pageReady(page); await page.getByTestId("one-disease").locator("input,table").first().waitFor(); }
      await page.waitForTimeout(300);
      expect(await overflow(page)).toBeLessThanOrEqual(1);
      // every table wider than the screen sits in a focusable, labelled scrolling region
      const loose = await page.locator("main table").evaluateAll((ts) => ts.filter((t) => {
        if (t.getBoundingClientRect().width <= document.documentElement.clientWidth) return false;
        const s = t.closest("[role='group'][tabindex='0'][aria-label]");
        return !s || getComputedStyle(s).overflowX !== "auto";
      }).length);
      expect(loose).toBe(0);
      await axe(page);
      expect(w.errors).toEqual([]);
      expect(w.outside()).toEqual([]);
    });
  }
}
