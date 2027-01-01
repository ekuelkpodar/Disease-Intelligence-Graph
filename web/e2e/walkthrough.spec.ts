// Worked example (roadmap R9 item 1) on the synthetic fixtures. Every number in the walk-through must be one the
// disease files hold; the module outcomes are tested by swapping the module block of a fixture.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
async function serve(page: Page, patch?: (d: Record<string, unknown>) => void) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (!existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    let body: Buffer = readFileSync(file);
    if (patch && path === "e/disease/MONDO_9990003.json.gz") { const d = JSON.parse(body.toString()); patch(d); body = Buffer.from(JSON.stringify(d)); }
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
const step = (page: Page, n: number) => page.locator(`[data-testid='walkthrough'] [data-step='${n}']`);
const tested = (z: number, fdr: number, lcc: number) => (d: Record<string, unknown>) => {
  d.module = { tested: true, nGenes: 40, genes: [], edges: [], lcc, lccRandom: 6.5, z, fdr, diamondRun: false };
};

test("walk-through: five steps with the files' numbers, and a caveat on every step", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await serve(page);
  await page.goto("./#/disease/MONDO:9990003?tab=walkthrough");
  await ready(page);
  const w = page.getByTestId("walkthrough");
  await expect(w.getByRole("heading", { level: 2 })).toHaveText("From genes to drugs: test disease gamma");
  await expect(w.locator("[data-step]")).toHaveCount(5);
  await expect(w.locator("[data-caveat]")).toHaveCount(5);
  await expect(step(page, 1)).toContainText("1 curated, 5 statistical, 14 text-mined and 0 predicted gene links recorded for this disease itself.");
  await expect(step(page, 1).locator("p a").first()).toHaveText("TESTGENE1");            // curated first, as in the summary strip
  await expect(step(page, 2).locator("[data-module='none']")).toHaveText("The main module view of this build has no result for it.");
  await expect(page.getByTestId("walk-networks")).not.toContainText("separate run from the figure above");
  await expect(step(page, 3)).toContainText("4 Reactome pathways hold more of its genes than chance, in 2 groups of overlapping pathways. Strongest: Synthetic pathway three; Synthetic pathway one; Synthetic pathway six.");
  await expect(step(page, 4)).toContainText("0 approved drugs, 0 in trials and 0 contraindicated.");
  const h = step(page, 5);
  await expect(h).toContainText("3 hypotheses. Of these, 1 is already in trials for it and 1 is approved for a related disease; those are rediscoveries");
  await expect(h.locator("li")).toHaveCount(3);
  await expect(h.locator("li").first()).toContainText("TESTDRUG-B");                       // most negative z first
  await expect(h.locator("li").first()).toContainText("proximity z = -3.50");
  await expect(h.locator("li").first()).toContainText("already in trials");
  await expect(h.locator("li").nth(2)).toContainText("approved for a related disease");
  for (const li of await h.locator("li").all()) await expect(li).toContainText("hypothesis");
  await expect(h.locator("[data-caveat]")).toContainText("These are hypotheses, not recommendations.");
  await expect(h.locator("[data-caveat]")).toContainText("no network method ranked newly approved indications better than simply ranking drugs by how well studied they are");
  await expect(h.locator("[data-caveat]")).toContainText("could worsen the disease");
  await expect(w).toContainText("nothing here is advice about treatment");
  await expect(w.getByRole("link", { name: "asthma" })).toHaveAttribute("href", /#\/disease\/MONDO:0004979\?tab=walkthrough$/);
  expect(errors).toEqual([]);
});

test("walk-through: a significant module and a non-significant one are worded differently, from the same fields", async ({ page }) => {
  await serve(page, tested(6.23, 0.0024, 21));
  await page.goto("./#/disease/MONDO:9990003?tab=walkthrough");
  await ready(page);
  const yes = step(page, 2).locator("[data-module='significant']");
  await expect(yes).toContainText("Of 40 genes in the network, the largest connected group has 21; random gene sets of the same size and connectivity give about 6.5 (z = 6.2, FDR 0.002).");
  await expect(yes).toContainText("more connected than chance");
  await page.unrouteAll();
  await serve(page, tested(0.59, 0.3245, 7));
  await page.reload();
  await ready(page);
  const no = step(page, 2).locator("[data-module='not_significant']");
  await expect(no).toContainText("(z = 0.6, FDR 0.325)");
  await expect(no).toContainText("do not form a module in this network");
  await expect(step(page, 2).locator("[data-module='significant']")).toHaveCount(0);
});

test("walk-through: the module test on each network is shown from the file, with the count of networks that agree", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990003?tab=walkthrough");
  await ready(page);
  const n = page.getByTestId("walk-networks");
  await expect(n).toContainText("The same test on each of the 4 networks it could be run on: more connected than chance on 1 of 4, and on 2 of 4 when the random gene sets are also matched");
  await expect(n.locator("tbody tr")).toHaveCount(4);
  // values that three decimals would print as the threshold get more digits: "no" at 0.0504, "yes" at 0.0496
  await expect(n.locator("[data-net='consensus']")).toContainText("0.0504");
  await expect(n.locator("[data-net='consensus']")).toContainText("yes (z 2.20, FDR 0.0496)");
  await expect(n.locator("[data-net='consensus']")).toHaveAttribute("data-significant", "0");
  await expect(n.locator("[data-net='string']")).toHaveAttribute("data-significant", "1");
  await expect(n.locator("[data-net='string']")).toContainText("6.21");
  await expect(n.locator("[data-net='string']")).toContainText("<0.001");
  await expect(n.locator("[data-net='string']")).toContainText("yes (z 3.58, FDR <0.001)");
  await expect(n.locator("[data-net='huri']")).toHaveAttribute("data-significant", "0");          // FDR 0.069 is not below 0.05
  await expect(n.locator("[data-net='huri']")).toContainText("0.069");
  await expect(n.locator("[data-net='huri']")).toContainText("no (z 2.33, FDR 0.145)");
  await expect(n.locator("[data-net='bioplex']")).toContainText("-0.69");
  // the same table sits under the module panel on the Genes tab when the disease has a tested module
  await page.unrouteAll();
  await serve(page, tested(6.23, 0.0024, 21));
  await page.goto("./#/disease/MONDO:9990003?tab=genes");
  await page.reload();
  await ready(page);
  await expect(page.getByTestId("walk-networks").locator("tbody tr")).toHaveCount(4);
  await page.unrouteAll();
  await serve(page);
  // a disease whose file has no per-network rows shows no table
  await page.goto("./#/disease/MONDO:9990001?tab=walkthrough");
  await ready(page);
  await expect(page.getByTestId("walkthrough")).toBeVisible();
  await expect(page.getByTestId("walk-networks")).toHaveCount(0);
  await expect(step(page, 2).locator("[data-module='none']")).toContainText("None of its genes is in the protein interaction network");
});

test("walk-through: a missing pathway file and an empty hypothesis list are said plainly", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990001?tab=walkthrough");
  await ready(page);
  await expect(step(page, 3).locator("[data-pathways='absent']")).toContainText("That is a missing file, not a finding.");
  await expect(step(page, 5).locator("[data-hyps='0']")).toHaveText("The graph holds no repurposing hypothesis for this disease.");
  await expect(step(page, 5).locator("[data-caveat]")).toBeVisible();                       // the caveat stays even with nothing to list
});

test("walk-through: a tested disease with nothing enriched is a finding, and too few annotated genes is said as such", async ({ page }) => {
  const file = (genes: number) => ({ rules: { min_size: 5, max_size: 500, min_overlap: 3, q_max: 0.05, min_coef: 0.5 }, genes, pathways: 0, groups: 0, nodes: [], links: [] });
  for (const [genes, key, text] of [[40, "0", "Tested: no pathway holds more of its genes than chance (40 of its curated and GWAS genes have a pathway annotation)."],
    [2, "too-few", "Only 2 of its curated and GWAS genes have a pathway annotation, fewer than the 3 a pathway needs"]] as const) {
    await page.unrouteAll();
    await serve(page);
    await page.route("**/data/v3/enrichment/MONDO_9990001.json.gz", (r) => r.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(Buffer.from(JSON.stringify(file(genes)))) }));
    await page.goto("./#/disease/MONDO:9990001?tab=walkthrough");
    await page.reload();
    await ready(page);
    await expect(step(page, 3).locator(`[data-pathways='${key}']`)).toContainText(text);
    await expect(step(page, 3).locator("[data-pathways='absent']")).toHaveCount(0);
    // and the Genes tab draws no empty map
    await page.goto("./#/disease/MONDO:9990001?tab=genes");
    await ready(page);
    await expect(page.getByTestId("enrichment-map")).toHaveCount(0);
  }
});

test("walk-through: a pathway file that fails to load is not called missing", async ({ page }) => {
  await serve(page);
  await page.route("**/data/v3/enrichment/MONDO_9990001.json.gz", (r) => r.fulfill({ status: 500, body: "boom" }));
  await page.goto("./#/disease/MONDO:9990001?tab=walkthrough");
  await ready(page);
  await expect(step(page, 3).locator("[data-pathways='error']")).toContainText("could not be loaded");
  await expect(step(page, 3).locator("[data-pathways='absent']")).toHaveCount(0);
});

test("walk-through: reachable from the Tools page, no serious accessibility violation, no sideways overflow on a phone", async ({ page }) => {
  await serve(page);
  await page.goto("./#/tools");
  await ready(page);
  await expect(page.getByRole("link", { name: /Worked example: from genes to drugs/ })).toHaveAttribute("href", /#\/disease\/MONDO:0004979\?tab=walkthrough$/);
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("./#/disease/MONDO:9990003?tab=walkthrough");
  await ready(page);
  await expect(page.getByTestId("walkthrough")).toBeVisible();
  await expect(step(page, 3).locator("[data-pathways='4']")).toBeVisible();          // the pathway file has arrived
  await page.waitForTimeout(500);                                      // the page fade-in has finished
  const r = await new AxeBuilder({ page }).include("[data-testid='walkthrough']").analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id}: ${v.nodes.map((n) => `${n.html.slice(0, 120)} | ${n.failureSummary?.replace(/\s+/g, " ").slice(0, 200)}`).join(" || ")}`)).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});
