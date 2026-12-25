// The disease comparison ("Why are these diseases related?") on the synthetic fixtures, without the data bundle.
// Fixture facts used below (row n is MONDO:99900<n+1>; worked out from the layer and pair files, see comparison_unit.spec.ts):
//   0-1   text 0.933, ancestry 1.0, genes 0.75 measured; phenotypes: row 1 is not in the table -> coverage unknown, left out
//         dig-comparison/2 = (0.933 + 1 + 0.75) / 3 = 0.894, coverage 3/4; with genes weight 2: (0.933 + 1 + 1.5) / 4 = 0.858, coverage 4/5
//   0-8   text not computed (outside both lists, vectors do not ship); ancestry 0 (recomputed from sets); genes measured zero
//         (complete table); phenotypes 0.25 -> 0.25 / 3 = 0.083, coverage 3/4. dig-fusion/1 counts the text layer as 0: 0.0625
//   0-10  only ancestry measured -> no biological comparison
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

// The test server's origin: port 4174 unless PW_PORT says otherwise (playwright.config.ts).
const ORIGIN = `http://localhost:${process.env.PW_PORT ?? 4174}`;

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const D = (n: number) => `MONDO:999${String(n + 1).padStart(4, "0")}`;
const fx = (name: string) => JSON.parse(readFileSync(FIXTURES + name, "utf8"));

async function serve(page: Page, opt: { absent?: string[]; patch?: Record<string, (j: Record<string, unknown>) => unknown> } = {}) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (opt.absent?.some((a) => path.startsWith(a)) || !existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    let body: Buffer = readFileSync(file);
    const fn = opt.patch?.[path];
    if (fn) body = Buffer.from(JSON.stringify(fn(JSON.parse(body.toString("utf8")))));
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const why = (page: Page) => page.getByTestId("why-related");
const layer = (page: Page, k: string) => page.locator(`[data-testid='pair-layers'] tr[data-layer='${k}']`);
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const CLAIMS = /likely therapeutic|likely harmful|efficac|effective|will (help|work|treat)|should be (used|treated|prescribed)|recommended (treatment|therapy)|diagnos(is|e) of/i;
function watch(page: Page) {
  const errors: string[] = [], outside: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (r) => { const u = r.url(); if (!u.startsWith(ORIGIN + "/") && !u.startsWith("data:") && !u.startsWith("blob:")) outside.push(u); });
  return { errors, outside };
}

test("the whole flow: pick two diseases, read the first screen, change a weight, inspect exclusions, reload, export", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("./#/intelligence/similarity");
  await page.locator("[data-ready='1']").first().waitFor();
  await page.getByRole("combobox", { name: "Disease A" }).fill("alpha syndrome 1");
  await page.getByRole("option").first().click();
  await expect(page).toHaveURL(new RegExp(`a=${D(0).replace(":", "(:|%3A)")}`));
  await page.getByRole("combobox", { name: /Disease B/ }).fill(D(1));
  await page.getByRole("option").first().click();
  await expect(why(page)).toHaveAttribute("data-state", "ready");

  // first screen: contributing layers, coverage as included against requested, strongest evidence, biggest limitation, sources
  await expect(page.getByTestId("fused-score")).toHaveText("0.894");
  await expect(page.getByTestId("shown-method")).toContainText("dig-comparison/2");
  await expect(page.getByTestId("shown-method")).toContainText("not a probability");
  await expect(page.getByTestId("coverage")).toHaveText("75%");
  await expect(page.getByTestId("why-summary")).toContainText("weight included 3.00 of 4.00 requested");
  await expect(page.getByTestId("layers-available")).toHaveText("3 of 4");
  await expect(page.getByTestId("why-strongest")).toContainText("Ancestry");
  await expect(page.getByTestId("why-limitation")).toContainText("1 of 4 requested layers could not be used (Shared phenotypes)");
  await expect(page.getByTestId("why-sources")).toHaveAttribute("href", "#/intelligence/registry");
  await expect(page.getByTestId("why-biology")).toHaveText("1 of 2 biological layers were measured for this pair; the others are listed under exclusions.");

  // the layer table keeps coverage, measurement and evidence kind apart
  await expect(layer(page, "genes")).toHaveAttribute("data-measurement", "exact");
  await expect(layer(page, "genes").locator("[data-status]")).toHaveText("measured (in a top-k list)");
  await expect(layer(page, "phenotypes")).toHaveAttribute("data-measurement", "unknown");
  await expect(layer(page, "phenotypes").locator("[data-cov='a']")).toHaveText("has data");
  await expect(layer(page, "phenotypes").locator("[data-cov='b']")).toHaveText("not known");
  await expect(layer(page, "phenotypes").locator("[data-cell='contribution']")).toHaveText("–");
  await expect(layer(page, "semantic_fixture")).toContainText("text similarity, not evidence");
  // exclusions, with the reason
  await expect(page.locator("[data-testid='exclusions'] [data-excluded]")).toHaveCount(1);
  await expect(page.locator("[data-excluded='phenotypes']")).toContainText("does not say whether the disease had no input or nothing above its threshold");

  // change a weight: the score, the coverage and the URL follow, and the weights are labelled exploratory
  await page.getByRole("slider", { name: "Weight of Shared causal genes" }).fill("2");
  await expect(page).toHaveURL(/w=genes(:|%3A)2/);
  await expect(page.getByTestId("fused-score")).toHaveText("0.858");
  await expect(page.getByTestId("coverage")).toHaveText("80%");
  await expect(page.getByTestId("weights-are")).toHaveText("exploratory, not validated");

  // a reload restores the same state from the URL
  const url = page.url();
  await page.reload();
  await expect(why(page)).toHaveAttribute("data-state", "ready");
  expect(page.url()).toBe(url);
  await expect(page.getByTestId("fused-score")).toHaveText("0.858");
  await expect(page.getByRole("slider", { name: "Weight of Shared causal genes" })).toHaveValue("2");

  // export: the saved file holds the same record
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("export-json").click()]);
  expect(dl.suggestedFilename()).toBe("comparison_MONDO_9990001_MONDO_9990002.json");
  const saved = JSON.parse(readFileSync((await dl.path())!, "utf8"));
  expect(saved).toMatchObject({ schema: "dig-comparison-export/1", method: "dig-comparison/2", a: { id: D(0) }, b: { id: D(1) }, shown_method: "dig-comparison/2",
    weights_are: "exploratory (chosen by hand, not validated)", bundle: { synthetic: true, ids_digest: fx("v4__diseases.json").ids_digest } });
  expect(saved.result.score).toBeCloseTo(0.858, 3);
  expect(saved.result.coverage).toBeCloseTo(0.8, 9);
  expect(saved.settings.weights.genes).toBe(2);
  expect(saved.result.exclusions.map((e: { layer: string }) => e.layer)).toEqual(["phenotypes"]);
  const g = saved.layers.find((r: { key: string }) => r.key === "genes");
  expect(g).toMatchObject({ measurement: "exact", class: "biological", coverage_a: "present", coverage_b: "present", weight: 2, included: true, top_k: 5,
    direction: "higher means more similar", normalisation: { kind: "percentile" }, full_pair_table: true, ordering_verified: true });
  expect(saved.layers.find((r: { key: string }) => r.key === "phenotypes")).toMatchObject({ measurement: "unknown", included: false, contribution: null, score: null, raw: null });
  expect(saved.legacy.method).toBe("dig-fusion/1");
  expect(saved.notes.join(" ")).toContain("SYNTHETIC FIXTURE DATA");
  expect(saved.url).toBe(url);
  const [csv] = await Promise.all([page.waitForEvent("download"), page.getByTestId("export-csv").click()]);
  const text = readFileSync((await csv.path())!, "utf8");
  expect(text.split("\n")[0]).toContain("coverage_a,coverage_b,measurement");
  expect(text).toMatch(/phenotypes,biological,[^\n]*unknown,unknown|phenotypes,biological,[^\n]*present,unknown,unknown/);

  // reset brings the equal weights back
  await page.getByTestId("reset-weights").click();
  await expect(page.getByTestId("fused-score")).toHaveText("0.894");
  expect(w.errors).toEqual([]);
  expect(w.outside).toEqual([]);
});

test("missing data never becomes a biological disagreement or an efficacy claim", async ({ page }) => {
  await serve(page);
  for (const [a, b] of [[0, 1], [0, 8], [0, 10], [4, 9], [0, 4]]) {
    await page.goto(`./#/intelligence/similarity?a=${D(a)}&b=${D(b)}`);
    await expect(why(page)).toHaveAttribute("data-state", "ready");
    const text = await why(page).innerText();
    expect(text, `${a}-${b}`).not.toMatch(CLAIMS);
    expect(text).toContain("Research use only");
    await expect(page.getByTestId("why-disagreement")).toHaveCount(0);
  }
  // 0-10: only the ontology layer is measured. No biological statement beyond the fixed sentence, and the limitation says the same
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(10)}`);
  await expect(page.getByTestId("why-biology")).toHaveText("No biological comparison available for these layers.");
  await expect(page.getByTestId("why-limitation")).toHaveText("No biological comparison available for these layers.");
  await expect(page.getByTestId("coverage")).toHaveText("25%");
  // nothing measured at all: no score, and it is not shown as zero
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(10)}&off=ontology`);
  await expect(page.getByTestId("fused-score")).toHaveText("insufficient evidence");
  await expect(page.getByTestId("why-insufficient")).toContainText("missing evidence, not zero similarity");
  await expect(page.getByTestId("score-v2")).toHaveText("no score");
});

test("beyond top-k: sets and tables resolve the pair, the text layer is left out, and the first method is one click away", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(8)}`);
  await expect(why(page)).toHaveAttribute("data-state", "ready");
  await expect(layer(page, "ontology").locator("[data-status]")).toHaveText("measured zero");
  await expect(layer(page, "genes").locator("[data-status]")).toHaveText("measured zero");
  await expect(layer(page, "semantic_fixture")).toHaveAttribute("data-measurement", "not_computed");
  await expect(layer(page, "semantic_fixture")).toContainText("raw value at most");
  await expect(page.getByTestId("fused-score")).toHaveText("0.083");
  await expect(page.getByTestId("why-biology")).toHaveText("All 2 requested biological layers were measured for this pair.");
  await expect(page.getByTestId("score-legacy")).toHaveText("0.063");
  await expect(page.getByTestId("sensitivity-diff")).toContainText("+0.021");
  await page.getByRole("radio", { name: /dig-fusion\/1/ }).check();
  await expect(page).toHaveURL(/mode=legacy/);
  await expect(page.getByTestId("fused-score")).toHaveText("0.063");
  await expect(page.getByTestId("shown-method")).toContainText("dig-fusion/1");
  await expect(layer(page, "semantic_fixture").locator("[data-status]")).toHaveText("below top-k (approximated as 0)");
  // 4-8: phenotypes computed and under the source's cut-off -> counted as 0, with the bound shown
  await page.goto(`./#/intelligence/similarity?a=${D(4)}&b=${D(8)}`);
  await expect(layer(page, "phenotypes")).toHaveAttribute("data-measurement", "below_cutoff");
  await expect(layer(page, "phenotypes")).toContainText("raw value at most 0.300");
  // without the pair files the same pair is "not computed", never a silent zero
  await page.unrouteAll();
  await serve(page, { absent: ["v4/pairs/"] });
  await page.goto(`./#/intelligence/similarity?a=${D(4)}&b=${D(9)}&x=1`);
  await page.reload();
  await expect(why(page)).toHaveAttribute("data-state", "ready");
  await expect(layer(page, "ontology")).toHaveAttribute("data-measurement", "not_computed");
});

test("stale or mismatched files are refused, a legacy build loads with a notice, a failed load offers a retry", async ({ page }) => {
  // one layer built on another disease list
  await serve(page, { patch: { "v4/layers/genes.json.gz": (j) => ({ ...j, ids_digest: "0".repeat(64) }) } });
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(1)}`);
  await expect(page.getByTestId("why-incompatible")).toContainText("Shared causal genes");
  await expect(layer(page, "genes")).toHaveAttribute("data-measurement", "incompatible_version");
  await expect(page.getByTestId("why-biology")).toHaveText("No biological comparison available for these layers.");
  // the disease list does not match the registry
  await page.unrouteAll();
  await serve(page, { patch: { "v4/registry.json.gz": (j) => ({ ...j, ids_digest: "1".repeat(64) }) } });
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(1)}&x=2`);
  await page.reload();
  await expect(page.getByTestId("why-stale")).toContainText("do not describe the same ordering");
  // a build from before the pair contract: no digests, no pair files, no coverage meaning
  const strip = (j: Record<string, unknown>) => { const o = { ...j }; for (const k of ["schema", "ids_digest", "class", "absent_means", "outside_table", "cutoff", "pairs", "comparison"]) delete o[k]; return o; };
  await page.unrouteAll();
  await serve(page, { absent: ["v4/pairs/"], patch: Object.fromEntries(["v4/registry.json.gz", "v4/diseases.json.gz", ...["semantic_fixture", "ontology", "genes", "phenotypes"].map((k) => `v4/layers/${k}.json.gz`)]
    .map((p) => [p, p.endsWith("registry.json.gz") ? (j: Record<string, unknown>) => ({ ...strip(j), layers: (j.layers as Record<string, unknown>[]).map((l) => { const o = { ...l }; delete o.pairsFile; return o; }) }) : strip])) });
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(8)}&x=3`);
  await page.reload();
  await expect(page.getByTestId("why-unverified")).toContainText("not verified");
  await expect(layer(page, "genes")).toHaveAttribute("data-measurement", "not_computed");          // was a silent 0 under the first rule
  await expect(layer(page, "phenotypes")).toHaveAttribute("data-measurement", "exact");
  await expect(page.getByTestId("fused-score")).toHaveText("0.250");
  // a layer file that fails to load: an error with a retry, not a spinner
  await page.unrouteAll();
  await serve(page, { absent: ["v4/layers/genes.json.gz"] });
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&b=${D(1)}&x=4`);
  await page.reload();
  await expect(page.getByTestId("not-found").or(page.getByRole("alert")).first()).toBeVisible();
  // an identifier that is not in the build
  await page.unrouteAll();
  await serve(page);
  await page.goto(`./#/compare?ids=${D(0)},MONDO:0000001&why=1`);
  await expect(page.getByTestId("why-unmapped")).toContainText("mapping gap");
});

test("compare page: the section opens by keyboard, has its own controls, and keeps its state in the link", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/compare?ids=${D(0)},${D(1)}`);
  const toggle = page.getByTestId("why-toggle");
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await toggle.focus();
  await page.keyboard.press("Enter");
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(page).toHaveURL(/why=1/);
  await expect(page.getByTestId("fused-score")).toHaveText("0.894");
  // keyboard only: tab to the gene weight, type a new one
  const weight = page.getByRole("spinbutton", { name: "Weight of Shared causal genes" });
  await weight.focus();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type("2");
  await expect(page.getByTestId("fused-score")).toHaveText("0.858");
  // an invalid weight is not applied
  await weight.fill("-1");
  await expect(page).toHaveURL(/w=genes(:|%3A)2/);
  await page.getByRole("checkbox", { name: "Shared causal genes" }).uncheck();
  await expect(page).toHaveURL(/off=genes/);
  await expect(page.getByTestId("why-biology")).toHaveText("No biological comparison available for these layers.");
  await expect(layer(page, "genes")).toContainText("switched off");
  await page.keyboard.press("Tab");
  await page.getByTestId("reset-weights").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("fused-score")).toHaveText("0.894");
  await expect(page).not.toHaveURL(/off=|w=/);
  const r = await new AxeBuilder({ page }).include("[data-testid='why-related']").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
});

test("ranking under the new method names what was left out; the first method is still available", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/intelligence/similarity?a=${D(0)}&sem=none&off=ontology`);
  const row = (n: number) => page.locator(`[data-testid='fused-neighbours'] tr[data-row='${D(n)}']`);
  await expect(page.getByTestId("neighbour-method")).toHaveText("dig-comparison/2");
  // row 8: genes is a measured zero in the complete table (not an approximation), phenotypes 0.25
  await expect(row(8).locator("[data-cell='score']")).toHaveText("0.125");
  await expect(row(8).locator("[data-cell='coverage']")).toHaveText("100%");
  await expect(row(8)).not.toContainText("approximated");
  await expect(row(3)).toContainText("left out: Shared causal genes");
  await page.getByRole("button", { name: "Show the first published method" }).click();
  await expect(page.getByTestId("neighbour-method")).toHaveText("dig-fusion/1");
  await expect(row(8)).toContainText("below top-k (approximated as 0): Shared causal genes");
});

test("semantic vs network: pairs with an unknown value are counted apart and never plotted", async ({ page }) => {
  await serve(page);
  const con = fx("v4__concordance.json");
  await page.goto("./#/intelligence/concordance");
  await page.locator("[data-ready='1']").first().waitFor();
  for (const [key, L] of Object.entries(con.layers) as [string, { summary: { unresolved_pairs: number; by_quadrant: Record<string, number>; pairs: number }; pairs: unknown[][] }][]) {
    expect(L.summary.by_quadrant.A + L.summary.by_quadrant.B + L.summary.by_quadrant.C + L.summary.by_quadrant.D + L.summary.unresolved_pairs, key).toBe(L.summary.pairs);
    for (const p of L.pairs) expect(p[5] === "U", key).toBe(p[2] === null || p[3] === null);
  }
});

test("phone: the comparison fits 390 px, the table scrolls inside its card and can be reached by keyboard @mobile", async ({ page }) => {
  await serve(page);
  await page.goto(`./#/compare?ids=${D(0)},${D(8)}&why=1`);
  await expect(why(page)).toHaveAttribute("data-state", "ready");
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  const table = page.getByRole("group", { name: /Layer by layer comparison/ });
  await table.focus();
  await expect(table).toBeFocused();
  await expect(page.getByTestId("why-limitation")).toBeVisible();
  await page.getByRole("spinbutton", { name: "Weight of Shared phenotypes" }).fill("3");
  await expect(page.getByTestId("weights-are")).toHaveText("exploratory, not validated");
  const sizes = await page.locator("[data-testid='why-controls'] input").evaluateAll((els) => els.map((e) => parseFloat(getComputedStyle(e).fontSize)));
  expect(Math.min(...sizes.filter((s, i) => i >= 0 && s > 0))).toBeGreaterThanOrEqual(13);
  const r = await new AxeBuilder({ page }).include("[data-testid='why-related']").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
});
