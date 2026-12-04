// Whole-app UX checks that run without the data bundle (fixtures in e2e/fixtures, everything else 404).
// What this can show: no page crashes on any route, a missing data file gives a readable message instead of a blank
// page or an endless skeleton, nothing overflows sideways, no serious accessibility violation, and the shared
// controls (search, command palette, phone menu, skip link, back button, old links) work.
// What it cannot show: anything about the real data. The bundle-backed specs (pages, search, map, v2, a11y, mobile,
// stories) still have to run after `make web`.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
// a three-entry search index (the shared fixture is empty); ids match the entity fixtures
const SEARCH = { d: { ids: ["MONDO:9990001", "MONDO:9990002"], names: ["test disease alpha", "test disease beta"], syn: [["TDA"], []], cat: [0, 0], rare: [0, 0], core: [1, 1] },
  categories: ["test category"], g: { ids: ["ENSG99910000001"], sym: ["LGENE1"], name: ["layer test gene 1"] },
  c: { ids: [], names: [] }, p: { ids: [], names: [] }, w: { ids: [], names: [] } };

async function serve(page: Page, opts: { none?: boolean; search?: boolean } = {}) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    if (opts.search && path === "search.json.gz") return route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(JSON.stringify(SEARCH)) });
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (opts.none || !existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
/** Collect uncaught errors and requests that leave the site. 404s for data files are expected here. */
function watch(page: Page) {
  const errors: string[] = [], external: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/404|Failed to load resource/.test(m.text())) errors.push(m.text()); });
  page.on("request", (q) => { if (!/^(http:\/\/localhost:4174|data:|blob:)/.test(q.url())) external.push(q.url()); });
  return { errors, external };
}
const settled = (page: Page) => page.locator("[data-ready='1'], [data-testid='not-found'], [role='alert']").first().waitFor({ timeout: 20_000 });

// Routes with a fixture behind them render; the others must end in a readable message.
const WITH_DATA = ["#/", "#/disease/MONDO:9990001", "#/disease/MONDO:9990001?tab=genes", "#/disease/MONDO:9990002?layer=genes",
  "#/disease/MONDO:9990003", "#/disease/MONDO:9990003?tab=treatments", "#/disease/MONDO:9990003?tab=comorbidity", "#/disease/MONDO:9990003?tab=cells",
  "#/gene/ENSG99910000001", "#/gene/ENSG99910000001?tab=layers", "#/gene/ENSG99910000001?tab=structure", "#/compare",
  "#/compare?ids=MONDO:9990001,MONDO:9990002", "#/hypotheses", "#/hypotheses?tab=genes", "#/methods", "#/tools", "#/lifecourse", "#/lifecourse?code=E11"];
const WITHOUT_DATA: [string, RegExp][] = [
  ["#/disease/MONDO:0000000", /Nothing is stored for MONDO:0000000\. The identifier may be obsolete/],
  ["#/drug/CHEMBL999", /Nothing is stored for CHEMBL999/], ["#/phenotype/HP:0000001", /Nothing is stored for HP:0000001/],
  ["#/pathway/REACT:R-HSA-1", /Nothing is stored for REACT:R-HSA-1/],
  ["#/map", /The data for the map is not part of this build/], ["#/foods", /The data for the foodome is not part of this build/],
  ["#/attention", /The data for research attention is not part of this build/]];

for (const r of WITH_DATA) {
  test(`renders without errors, overflow or serious a11y violations: ${r}`, async ({ page }) => {
    const w = watch(page);
    await serve(page);
    await page.goto("./" + r);
    await page.locator("[data-ready='1']").first().waitFor({ timeout: 20_000 });
    await page.waitForTimeout(500);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    expect(await page.evaluate(() => [...document.querySelectorAll("button")].filter((b) => !(b.innerText.trim() || b.getAttribute("aria-label") || b.getAttribute("title"))).length)).toBe(0);
    const ax = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(ax.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0].target.join(" ")}`)).toEqual([]);
    expect(w.errors).toEqual([]);
    expect(w.external).toEqual([]);
  });
}

for (const [r, message] of WITHOUT_DATA) {
  test(`missing data gives a message that fits the page: ${r}`, async ({ page }) => {
    const w = watch(page);
    await serve(page);
    await page.goto("./" + r);
    const box = page.getByTestId("not-found");
    await expect(box).toContainText(message);
    await expect(box.getByRole("link", { name: /Go to search/ })).toHaveAttribute("href", "#/");
    await expect(page.locator("header").getByRole("link", { name: /Disease Intelligence Graph/ })).toBeVisible();   // the header still works
    expect(w.errors).toEqual([]);
  });
}

test("a tool page never blames an identifier, and an entity page never blames the build", async ({ page }) => {
  await serve(page);
  await page.goto("./#/map");
  await expect(page.getByTestId("not-found")).not.toContainText(/identifier/);
  await page.goto("./#/drug/CHEMBL999");
  await expect(page.getByTestId("not-found")).not.toContainText(/this build/);
});

test("with no data at all every route still ends in a page or a message, never a crash", async ({ page }) => {
  test.setTimeout(180_000);
  const w = watch(page);
  await serve(page, { none: true });
  for (const r of [...WITH_DATA, ...WITHOUT_DATA.map(([x]) => x), "#/builder", "#/sandbox"]) {
    await page.goto("./" + r);
    // home, compare, tools, builder and sandbox have static content; the rest must show the message
    await page.locator("[data-ready='1'], [data-testid='not-found'], [role='alert'], h1").first().waitFor({ timeout: 20_000 });
    expect((await page.locator("main").innerText()).trim().length, r).toBeGreaterThan(40);
  }
  expect(w.errors).toEqual([]);
  expect(w.external).toEqual([]);
});

test("a failed load ends in a message, not an endless spinner or skeleton", async ({ page }) => {
  await serve(page, { none: true });
  await page.goto("./");
  await expect(page.getByTestId("not-found")).toContainText(/The data for the example stories is not part of this build/);
  await expect(page.locator(".skeleton")).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: /search diseases/i })).toBeVisible();     // the page above it still works
  await page.goto("./#/sandbox");
  await expect(page.getByTestId("not-found")).toContainText(/the protein network/);
  await page.unrouteAll();
  await serve(page);        // the two diseases load, the separation matrix does not
  await page.goto("./#/compare?ids=MONDO:9990001,MONDO:9990002");
  await expect(page.getByTestId("not-found")).toContainText(/the separation matrix/);
  await expect(page.getByText(/Loading separation matrix/)).toHaveCount(0);
});

test("search: type, arrow to a result, Enter opens it; no match says so; Back returns", async ({ page }) => {
  await serve(page, { search: true });
  await page.goto("./");
  const box = page.getByRole("combobox", { name: /search diseases/i });
  await box.fill("beta");
  await expect(page.getByRole("option").first()).toContainText(/test disease beta/);
  await box.press("Enter");
  await expect(page).toHaveURL(/#\/disease\/MONDO:9990002/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/test disease beta/);
  await page.goBack();
  await expect(page).toHaveURL(/\/#?\/?$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/What is known about a disease/);
  await page.getByRole("combobox", { name: /search diseases/i }).fill("LGENE1");
  await page.getByRole("option").first().click();
  await expect(page).toHaveURL(/#\/gene\/ENSG99910000001/);
  await page.goto("./");
  await page.getByRole("combobox", { name: /search diseases/i }).fill("zzzzqqqq");
  await expect(page.getByText(/No match for “zzzzqqqq”/)).toBeVisible();
});

test("command palette: opens from the keyboard, Escape closes it and focus is not lost", async ({ page }) => {
  await serve(page, { search: true });
  await page.goto("./#/methods");
  await settled(page);
  await page.keyboard.press("ControlOrMeta+k");
  const dialog = page.getByRole("dialog", { name: /jump to anything/i });
  await expect(dialog).toBeVisible();
  await page.keyboard.type("alpha");
  await expect(dialog.getByRole("option").first()).toContainText(/test disease alpha/);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.keyboard.press("ControlOrMeta+k");
  await page.keyboard.type("alpha");
  await expect(dialog.getByRole("option").first()).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/disease\/MONDO:9990001/);
});

test("keyboard: the first Tab stop is the skip link and it moves focus to the content", async ({ page }) => {
  await serve(page);
  await page.goto("./#/methods");
  await settled(page);
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  expect(await page.evaluate(() => document.activeElement?.id)).toBe("main");
});

test("old v1 links and unknown routes land somewhere sensible", async ({ page }) => {
  await serve(page);
  await page.goto("./#/explorer?d=MONDO:9990001");
  await expect(page).toHaveURL(/#\/disease\/MONDO:9990001/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/test disease alpha/);
  await page.goto("./#/about");
  await expect(page).toHaveURL(/#\/methods/);
  await page.goto("./#/nonsense");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/What is known about a disease/);
});

test("disease tabs: clicking a tab updates the URL and Back restores the previous tab", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990003");
  await settled(page);
  await page.getByRole("tab", { name: /Genes & module/ }).click();
  await expect(page).toHaveURL(/tab=genes/);
  await expect(page.getByRole("tab", { name: /Genes & module/ })).toHaveAttribute("aria-selected", "true");
  await page.goBack();
  await expect(page.getByRole("tab", { name: /Overview/ })).toHaveAttribute("aria-selected", "true");
});

test("@mobile phone menu opens, lists every tool and closes after choosing one", async ({ page }) => {
  await serve(page);
  await page.goto("./");
  await settled(page);
  const menu = page.getByRole("button", { name: "Menu" });
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await menu.click();
  const nav = page.locator("#mobile-nav");
  for (const name of [/Home & search/, /Compare/, /Map/, /Hypotheses/, /Tools/, /Methods/]) await expect(nav.getByRole("link", { name })).toBeVisible();
  await expect(nav).toContainText(/not for clinical decision-making/);
  await nav.getByRole("link", { name: /Tools/ }).click();
  await expect(page).toHaveURL(/#\/tools/);
  await expect(nav).toBeHidden();
});

for (const r of ["#/disease/MONDO:9990003", "#/gene/ENSG99910000001?tab=layers", "#/compare?ids=MONDO:9990001,MONDO:9990002", "#/lifecourse", "#/tools", "#/disease/MONDO:0000000", "#/map"]) {
  test(`@mobile fits a phone and passes the a11y check: ${r}`, async ({ page }) => {
    const w = watch(page);
    await serve(page);
    await page.goto("./" + r);
    await settled(page);
    await page.waitForTimeout(500);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    const ax = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(ax.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0].target.join(" ")}`)).toEqual([]);
    expect(w.errors).toEqual([]);
  });
}
