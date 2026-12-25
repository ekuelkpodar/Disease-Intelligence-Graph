// v4 Biomedical Intelligence views on the synthetic fixtures written by dig/web_v4.py fixture() (e2e/fixtures/v4__*.json),
// so this spec runs without the data bundle and without any model. Every request under data/ is answered from a
// fixture or with 404. The fusion expectations below were worked out by hand from the fixture layer files:
//   genes       data for rows 0,1,2,4,8,9    pairs 0-1 (0.75), 1-2 (0.5), 4-9 (0.5), 8-9 (1.0)
//   phenotypes  data for rows 0,3,4,5,6,8    pairs 0-3 (1.0), 4-5 (0.75), 5-6 (0.5), 0-8 (0.25)
// (row n is MONDO:99900<n+1>; scores are percentiles). S = Σ w·m·s / Σ w·m, coverage = Σ w·m / Σ w.
// The similarity tests below that carry `mode=legacy&off=ontology` hold the first published rule (dig-fusion/1) to the
// numbers it gave before dig-comparison/2 and the ontology fixture layer existed; e2e/comparison.spec.ts tests the new rule.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

// The test server's origin: port 4174 unless PW_PORT says otherwise (playwright.config.ts).
const ORIGIN = `http://localhost:${process.env.PW_PORT ?? 4174}`;

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const D = (n: number) => `MONDO:999${String(n + 1).padStart(4, "0")}`;

async function serve(page: Page, absent: string[] = []) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (absent.includes(path) || !existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
async function axe(page: Page) {
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
function watch(page: Page) {
  const errors: string[] = [], outside: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (r) => { const u = r.url(); if (!u.startsWith(ORIGIN + "/") && !u.startsWith("data:") && !u.startsWith("blob:")) outside.push(u); });
  return { errors, outside };
}

const VIEWS = ["#/intelligence", "#/intelligence/search?q=alpha", "#/intelligence/atlas?sel=MONDO:9990001", `#/intelligence/similarity?a=${D(0)}`,
  `#/intelligence/similarity?a=${D(0)}&b=${D(1)}`, "#/intelligence/concordance", "#/intelligence/evaluation", "#/intelligence/registry", "#/intelligence/workspace"];

for (const r of VIEWS) {
  test(`renders with the synthetic banner, no error, overflow, outside request or serious a11y violation: ${r}`, async ({ page }) => {
    const w = watch(page);
    await serve(page);
    await page.goto("./" + r);
    await ready(page);
    await expect(page.getByTestId("synthetic-banner")).toContainText("Synthetic demonstration data — not real biomedical results");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(await overflow(page)).toBeLessThanOrEqual(1);
    await axe(page);
    expect(w.errors).toEqual([]);
    expect(w.outside).toEqual([]);
  });
}

test("navigation: the header links to the section and the hub lists every view and the model status", async ({ page }) => {
  await serve(page);
  await page.goto("./");
  await page.getByRole("navigation", { name: "Tools" }).getByRole("link", { name: "Intelligence" }).click();
  await expect(page).toHaveURL(/#\/intelligence$/);
  await ready(page);
  await expect(page.getByText("Semantic similarity is not evidence of a biological relationship.")).toBeVisible();
  await expect(page.getByTestId("mode-line")).toContainText("Static mode: precomputed files, no model runs in your browser");
  for (const v of ["Semantic search", "Disease atlas", "Similarity laboratory", "Semantic vs network", "Model evaluation", "Data & model registry", "Research workspace"])
    await expect(page.getByRole("main").getByRole("heading", { level: 2, name: v })).toBeVisible();
  const gemma = page.locator("[data-testid='model-status'] tr[data-model='embeddinggemma-biomed']");
  await expect(gemma).toContainText("pending model access");
  await expect(gemma).toContainText("Health AI Developer Foundations Terms of Use");
  await expect(page.locator("[data-testid='model-status'] tr[data-model='fixture']")).toContainText("built");
  await page.getByRole("main").getByRole("link", { name: /Disease atlas A 2-D picture/ }).click();
  await expect(page).toHaveURL(/#\/intelligence\/atlas/);
});

test("registry file absent: the section ends in a message, not a spinner; an unknown view says so", async ({ page }) => {
  await serve(page, ["v4/registry.json.gz"]);
  await page.goto("./#/intelligence/similarity");
  await expect(page.getByTestId("not-found")).toContainText("not part of this build");
  await expect(page.locator("[role='status']", { hasText: "Loading" })).toHaveCount(0);
  await page.unroute("**/data/**");
  await serve(page);
  await page.goto("./#/intelligence/nothing");
  await page.reload();
  await ready(page);
  await expect(page.getByText("There is no view called “nothing”")).toBeVisible();
});

test("similarity laboratory: fused neighbours keep missing layers apart from zero and show coverage", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&sem=none&mode=legacy&off=ontology`);
  await ready(page);
  const row = (n: number) => page.locator(`[data-testid='fused-neighbours'] tr[data-row='${D(n)}']`);
  const cell = (n: number, c: string) => row(n).locator(`[data-cell='${c}']`);
  // row 3: phenotypes 1.0, no gene data -> S = 1.0, coverage 1/2
  await expect(cell(3, "score")).toHaveText("1.000");
  await expect(cell(3, "coverage")).toHaveText("50%");
  await expect(cell(3, "layers")).toHaveText("1 of 2");
  await expect(row(3)).toContainText("no data: Shared causal genes");
  // row 1: genes 0.75, no phenotype data
  await expect(cell(1, "score")).toHaveText("0.750");
  await expect(row(1)).toContainText("no data: Shared phenotypes");
  // row 8: both layers have data; genes pair is below top-k (0), phenotypes 0.25 -> (0 + 0.25) / 2
  await expect(cell(8, "score")).toHaveText("0.125");
  await expect(cell(8, "coverage")).toHaveText("100%");
  await expect(cell(8, "layers")).toHaveText("2 of 2");
  await expect(row(8)).toContainText("below top-k (approximated as 0): Shared causal genes");
  const order = await page.locator("[data-testid='fused-neighbours'] tbody tr").evaluateAll((els) => els.map((e) => e.getAttribute("data-row")));
  expect(order).toEqual([D(3), D(1), D(8)]);
  await expect(page.getByTestId("exploratory")).toHaveCount(0);
  // weight of phenotypes 2: row 8 -> (0 + 2·0.25) / 3; row 3 keeps 1.0 with coverage 2/3
  await page.getByRole("slider", { name: "Weight of Shared phenotypes" }).fill("2");
  await expect(page).toHaveURL(/w=phenotypes:2/);
  await expect(cell(8, "score")).toHaveText("0.167");
  await expect(cell(3, "coverage")).toHaveText("67%");
  await expect(cell(1, "coverage")).toHaveText("33%");
  await expect(page.getByTestId("exploratory")).toContainText("exploratory, not validated");
  // switching the gene layer off removes its candidates and its share of the weight
  await page.getByRole("checkbox", { name: "Use Shared causal genes" }).uncheck();
  await expect(row(1)).toHaveCount(0);
  await expect(cell(8, "score")).toHaveText("0.250");
  await expect(cell(8, "layers")).toHaveText("1 of 1");
});

test("similarity laboratory: a pair layer by layer, insufficient evidence, one text layer at a time, rank fusion", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(1)}&sem=none&mode=legacy&off=ontology`);
  await ready(page);
  await expect(page.getByTestId("fused-score")).toHaveText("0.750");
  await expect(page.getByTestId("coverage")).toHaveText("50%");
  await expect(page.getByTestId("layers-available")).toHaveText("1 of 2");
  const layer = (k: string) => page.locator(`[data-testid='pair-layers'] tr[data-layer='${k}']`);
  await expect(layer("phenotypes").locator("[data-status]")).toHaveText("no data");
  await expect(layer("genes").locator("[data-status]")).toHaveText("in a top-k list");
  // no enabled layer has data for both diseases: no score, and the page says it is not zero
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(10)}&sem=none&mode=legacy&off=ontology`);
  await expect(page.getByTestId("fused-score")).toHaveText("insufficient evidence");
  await expect(page.getByTestId("coverage")).toHaveText("0%");
  await expect(page.getByText("This is missing evidence, not zero similarity.")).toBeVisible();
  // with the text layer on, the pair has a score and the layer is labelled as text similarity
  await page.getByRole("radio", { name: "Text similarity (synthetic fixture)" }).check();
  await expect(page).toHaveURL(/sem=semantic_fixture/);
  await expect(layer("semantic_fixture")).toContainText("text similarity, not evidence");
  await expect(page.getByTestId("layers-available")).toHaveText("1 of 3");
  await expect(page.locator("input[name='sem']")).toHaveCount(2);     // the fixture has one text layer, plus "none"
  // 0-8 with both network layers: genes below top-k
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(8)}&sem=none&mode=legacy&off=ontology`);
  await expect(layer("genes").locator("[data-status]")).toHaveText("below top-k (approximated as 0)");
  await expect(page.getByTestId("fused-score")).toHaveText("0.125");
  // rank fusion: row 3 is first in phenotypes (1/61), row 1 first in genes (1/61), row 8 second in phenotypes (1/62)
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&sem=none&rrf=1&mode=legacy&off=ontology`);
  const rr = page.locator("[data-testid='rank-fusion'] tbody tr");
  await expect(rr).toHaveCount(3);
  await expect(rr.nth(0)).toContainText("0.0164");
  await expect(rr.nth(2)).toContainText("0.0161");
  await expect(rr.nth(2)).toHaveAttribute("data-row", D(8));
});

test("semantic vs network: quadrant counts equal the file's summary; filters and the sample note work", async ({ page }) => {
  await serve(page);
  const con = JSON.parse(readFileSync(FIXTURES + "v4__concordance.json", "utf8"));
  await page.goto("./#/intelligence/concordance?layer=genes");
  await ready(page);
  for (const q of ["A", "B", "C", "D"])
    await expect(page.locator(`[data-testid='quadrant-counts'] [data-quadrant='${q}'] dd`)).toHaveText(String(con.layers.genes.summary.by_quadrant[q]));
  await expect(page.getByTestId("sample-note")).toContainText(`a sample of ${con.layers.genes.sampled} of ${con.layers.genes.total} pairs`);
  await expect(page.getByText("A pair in B or C is an outlier of two measures, not a finding.")).toBeVisible();
  await expect(page.locator("svg[role='img'] circle")).toHaveCount(con.layers.genes.pairs.length);
  for (const q of ["B", "C", "D"]) await page.getByRole("group", { name: "Quadrants shown" }).getByRole("button", { name: q, exact: true }).click();
  await expect(page).toHaveURL(/quad=A/);
  await expect(page.locator("svg[role='img'] circle")).toHaveCount(con.layers.genes.pairs.filter((p: unknown[]) => p[5] === "A").length);
  await page.getByLabel("Network layer").selectOption("phenotypes");
  await expect(page).toHaveURL(/layer=phenotypes/);
  await expect(page.locator("[data-testid='quadrant-counts'] [data-quadrant='A'] dd")).toHaveText(String(con.layers.phenotypes.summary.by_quadrant.A));
});

test("atlas: picker selects a disease, neighbours come from the model's text layer, filters change the count", async ({ page }) => {
  await serve(page);
  await page.goto("./#/intelligence/atlas");
  await ready(page);
  await expect(page.getByText(/distorts distances/)).toBeVisible();
  await expect(page.getByTestId("atlas-count")).toHaveText("12 of 12 diseases shown");
  await page.getByRole("combobox", { name: "Find and select a disease" }).fill("gamma neuro");
  await page.getByRole("option", { name: /gamma neuropathy/ }).click();
  await expect(page).toHaveURL(/sel=MONDO:9990011/);
  const side = page.getByTestId("atlas-selected");
  await expect(side.getByRole("heading", { level: 2 })).toHaveText("gamma neuropathy");
  await expect(page.locator("[data-testid='atlas-neighbours'] li")).toHaveCount(5);
  await expect(side).toContainText("Text similarity, not evidence of a shared mechanism");
  await page.getByRole("checkbox", { name: "Rare diseases only" }).check();
  await expect(page.getByTestId("atlas-count")).toHaveText("6 of 12 diseases shown");
  await page.getByRole("group", { name: "Categories shown" }).getByRole("button", { name: "alpha" }).click();
  await expect(page.getByTestId("atlas-count")).toHaveText("4 of 12 diseases shown");
  await side.getByRole("link", { name: "Similarity laboratory" }).click();
  await expect(page).toHaveURL(/#\/intelligence\/similarity\?a=MONDO:9990011/);
});

test("search (static mode): name matches, then more-like-this per layer with its basis; no backend call", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("./#/intelligence/search");
  await ready(page);
  await expect(page.getByTestId("search-mode")).toContainText("Static mode.");
  await page.getByRole("searchbox", { name: "Search diseases" }).fill("beta fever");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page).toHaveURL(/q=beta\+fever/);
  const hits = page.locator("[data-testid='name-matches'] li");
  await expect(hits).toHaveCount(2);
  await expect(hits.first()).toContainText("beta fever");
  await expect(hits.first()).toContainText("name match");
  const more = page.getByTestId("more-like-this");
  await expect(more.locator("[data-layer='semantic_fixture']")).toContainText("text similarity, not evidence");
  await expect(more.locator("[data-layer='genes']")).toContainText("gamma myopathy, late onset");      // 4-9 in the gene layer
  await expect(more.locator("[data-layer='genes']")).toContainText("curated");
  await hits.nth(1).getByRole("button", { name: "more like this" }).click();
  await expect(page).toHaveURL(/like=MONDO:9990006/);
  await expect(more.locator("[data-layer='genes']")).toContainText("No data for this disease in this layer");
  await page.getByRole("searchbox", { name: "Search diseases" }).fill("zzz");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText(/No disease name contains “zzz”/)).toBeVisible();
  expect(w.outside).toEqual([]);
});

test("evaluation: statuses, baselines, verdicts and the synthetic warning come from the benchmark file", async ({ page }) => {
  await serve(page);
  await page.goto("./#/intelligence/evaluation");
  await ready(page);
  await expect(page.getByTestId("synthetic-eval")).toHaveText("Synthetic demonstration, not scientific evidence.");
  await expect(page.locator("[data-testid='eval-models'] tr[data-model='embeddinggemma-biomed']")).toContainText("Pending model access");
  await expect(page.getByTestId("experiments")).toContainText("Pending data");
  const task = page.getByTestId("task-category");
  await expect(task.locator("thead")).toContainText("random (baseline)");
  await expect(task.locator("thead")).toContainText("tfidf (word-overlap baseline)");
  await expect(task.locator("tbody tr").first()).toContainText("0.700 [0.650, 0.750]");
  await expect(page.getByTestId("paired-category").locator("tbody tr")).toContainText("better");
  // "no difference shown" is plain text: only a "better" verdict gets the positive mark
  const none = page.getByTestId("paired-sibling").locator("tbody tr").first();
  await expect(none).toContainText("no difference shown");
  await expect(none.locator(".bg-emerald-50")).toHaveCount(0);
  await expect(page.getByTestId("leakage")).toContainText("No prospective task was run.");
});

test("registry: models, collections, layers and pending layers with reasons", async ({ page }) => {
  await serve(page);
  await page.goto("./#/intelligence/registry");
  await ready(page);
  await expect(page.getByTestId("registry-models")).toContainText("google/embeddinggemma-biomed");
  await expect(page.getByTestId("registry-models")).toContainText("not decided");
  await expect(page.getByTestId("registry-collections")).toContainText("disease/name@1");
  await expect(page.locator("[data-testid='registry-layers'] tr[data-layer='genes']")).toContainText("50%");     // 6 of 12 diseases
  await expect(page.locator("[data-testid='registry-layers'] tr[data-layer='semantic_fixture']")).toContainText("text similarity, not evidence");
  await expect(page.getByTestId("registry-pending")).toContainText("Pending model access");
});

test("workspace: a saved comparison survives a reload and can be removed", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(1)}&sem=none&mode=legacy&off=ontology`);
  await ready(page);
  await page.getByRole("button", { name: "Save to workspace" }).click();
  await expect(page.getByRole("button", { name: "Saved to workspace ✓" })).toBeVisible();
  await page.goto("./#/intelligence/workspace");
  await page.reload();
  await ready(page);
  const items = page.locator("[data-testid='workspace-items'] li");
  await expect(items).toHaveCount(1);
  await expect(items.first()).toContainText("alpha syndrome type 1 and alpha syndrome type 2");
  await expect(page.getByText(/stay in this browser/)).toBeVisible();
  await items.first().getByRole("link").click();
  await expect(page).toHaveURL(/#\/intelligence\/similarity\?a=MONDO:9990001&b=MONDO:9990002&sem=none/);
  await page.goBack();
  await page.getByRole("button", { name: /^Remove alpha syndrome/ }).click();
  await expect(page.getByText("Nothing saved yet.")).toBeVisible();
  await page.reload();
  await ready(page);
  await expect(page.getByText("Nothing saved yet.")).toBeVisible();
});

test("phone: the menu reaches the section and the views fit a 390px screen @mobile", async ({ page }) => {
  await serve(page);
  await page.goto("./");
  await page.getByRole("button", { name: "Menu" }).click();
  await page.locator("#mobile-nav").getByRole("link", { name: "Intelligence" }).click();
  await ready(page);
  await expect(page.getByTestId("synthetic-banner")).toBeVisible();
  for (const r of VIEWS) {
    await page.goto("./" + r);
    await ready(page);
    await page.waitForTimeout(150);
    expect(await overflow(page), r).toBeLessThanOrEqual(1);
  }
});

test("phone: weights and the layer table stay usable, the pair view shows no-data plainly @mobile", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(1)}&sem=none&mode=legacy&off=ontology`);
  await ready(page);
  await expect(page.getByTestId("fused-score")).toHaveText("0.750");
  await expect(page.getByRole("group", { name: /Layer by layer comparison/ })).toBeVisible();
  await page.getByRole("slider", { name: "Weight of Shared causal genes" }).fill("3");
  await expect(page.getByTestId("exploratory")).toBeVisible();
  await axe(page);
});

test("first use: the overview offers a disease to start from, and empty forms offer examples", async ({ page }) => {
  await serve(page);
  await page.goto("./#/intelligence");
  const start = page.getByTestId("hub-start");
  await expect(start.getByRole("heading", { name: "Start with a disease" })).toBeVisible();
  const first = start.getByTestId("examples").getByRole("button").first();
  const name = (await first.textContent())!;
  await first.click();
  await expect(page).toHaveURL(/#\/intelligence\/similarity\?a=MONDO/);
  await expect(page.locator("[data-picked]").first()).toContainText(name);
  // the similarity page with nothing chosen offers examples that have data in every layer
  await page.goto("./#/intelligence/similarity");
  await page.getByTestId("examples").getByRole("button").first().click();
  await expect(page).toHaveURL(/a=MONDO/);
  // and so does search
  await page.goto("./#/intelligence/search");
  await page.getByTestId("examples").getByRole("button").first().click();
  await expect(page.getByTestId("name-matches").locator("li").first()).toBeVisible();
});
