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

// The test server's origin: port 4174 unless PW_PORT says otherwise (playwright.config.ts).
const ORIGIN = `http://localhost:${process.env.PW_PORT ?? 4174}`;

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
  page.on("request", (q) => { if (!(q.url().startsWith(ORIGIN) || /^(data:|blob:)/.test(q.url()))) external.push(q.url()); });
  return { errors, external };
}
const settled = (page: Page) => page.locator("[data-ready='1'], [data-testid='not-found'], [role='alert']").first().waitFor({ timeout: 20_000 });

// Routes with a fixture behind them render; the others must end in a readable message.
const WITH_DATA = ["#/", "#/evidence", "#/disease/MONDO:9990001", "#/disease/MONDO:9990001?tab=genes", "#/disease/MONDO:9990002?layer=genes",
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

// ---------------------------------------------------------------------------------------------------- phones and tablets
// Each size gets its own touch context (pointer: coarse), so the touch-only styles in index.css apply.
const SIZES: [string, number, number][] = [["small phone", 320, 568], ["phone", 390, 844], ["phone sideways", 844, 390], ["tablet", 768, 1024], ["small laptop", 1024, 768]];
const TOUCH_ROUTES = ["#/", "#/disease/MONDO:9990001?tab=genes", "#/disease/MONDO:9990002?layer=genes", "#/disease/MONDO:9990003", "#/disease/MONDO:9990003?tab=cells",
  "#/gene/ENSG99910000001", "#/gene/ENSG99910000001?tab=layers", "#/compare?ids=MONDO:9990001,MONDO:9990002", "#/hypotheses", "#/hypotheses?tab=repurposing",
  "#/methods", "#/tools", "#/builder", "#/sandbox", "#/lifecourse?code=E11", "#/map"];

for (const [label, width, height] of SIZES) {
  test(`touch layout at ${width}x${height} (${label}): nothing wider than the screen, no field that makes iOS zoom`, async ({ browser }) => {
    test.setTimeout(240_000);
    const ctx = await browser.newContext({ viewport: { width, height }, hasTouch: true, isMobile: true });
    const page = await ctx.newPage();
    const w = watch(page);
    await serve(page);
    for (const r of TOUCH_ROUTES) {
      await page.goto(ORIGIN + "/" + r);
      await settled(page);
      await page.waitForTimeout(400);
      const m = await page.evaluate(() => {
        const vw = document.documentElement.clientWidth;
        const seen = (e: Element) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && getComputedStyle(e).visibility !== "hidden"; };
        const scrolls = (e: Element) => { for (let p = e.parentElement; p; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if ((o === "auto" || o === "scroll") && p.scrollWidth > p.clientWidth) return true; } return false; };
        return {
          overflow: document.documentElement.scrollWidth - vw,
          // an element may be wider than the screen only inside a region that scrolls sideways on purpose
          wide: [...document.querySelectorAll("main *")].filter((e) => seen(e) && !scrolls(e) && e.getBoundingClientRect().right > vw + 1).length,
          smallFields: [...document.querySelectorAll("input:not([type=range]):not([type=radio]):not([type=checkbox]), select, textarea")]
            .filter((e) => seen(e) && parseFloat(getComputedStyle(e).fontSize) < 16).length,
          header: document.querySelector("header")!.scrollWidth - vw,
        };
      });
      expect(m, `${r} at ${width}px`).toEqual({ overflow: expect.any(Number), wide: 0, smallFields: 0, header: expect.any(Number) });
      expect(m.overflow, `${r} at ${width}px`).toBeLessThanOrEqual(1);
      expect(m.header, `header on ${r} at ${width}px`).toBeLessThanOrEqual(1);
    }
    expect(w.errors).toEqual([]);
    await ctx.close();
  });
}

test("navigation: the Menu button is used up to tablet width and the full bar from laptop width", async ({ browser }) => {
  for (const [width, menu] of [[390, true], [768, true], [844, true], [1024, false], [1440, false]] as [number, boolean][]) {
    const ctx = await browser.newContext({ viewport: { width, height: 800 } });
    const page = await ctx.newPage();
    await serve(page);
    await page.goto(ORIGIN + "/#/tools");
    await settled(page);
    await expect(page.getByRole("button", { name: "Menu" }), `Menu at ${width}`).toBeVisible({ visible: menu });
    await expect(page.locator("header nav").first().getByRole("link", { name: "Hypotheses" }), `bar at ${width}`).toBeVisible({ visible: !menu });
    await ctx.close();
  }
});

test("touch: small controls have a finger-sized hit area and a wide table says that it scrolls", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await ctx.newPage();
  await serve(page);
  await page.goto(ORIGIN + "/#/hypotheses?tab=repurposing");
  await settled(page);
  // hit area = the control's box plus its ::after overlay
  const hit = (sel: string) => page.locator(sel).first().evaluate((e) => {
    const b = e.getBoundingClientRect(), a = getComputedStyle(e, "::after");
    const grow = a.content !== "none" && a.position === "absolute" ? -2 * parseFloat(a.top) : 0;
    return { w: b.width + grow, h: b.height + grow };
  });
  for (const sel of ["th button.tap", "main button.tap[aria-label], main button.tap"]) {
    const s = await hit(sel);
    expect(Math.min(s.w, s.h), sel).toBeGreaterThanOrEqual(24);       // WCAG 2.2 target size (minimum)
  }
  expect((await page.getByRole("tab").first().boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await expect(page.getByTestId("table-scroll-hint")).toBeVisible();
  // the table scrolls inside its card, by touch or keyboard, and the page itself does not move sideways
  const region = page.getByRole("group", { name: /scrolls sideways/ });
  await region.evaluate((e) => { e.scrollLeft = 200; });
  expect(await region.evaluate((e) => e.scrollLeft)).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollX)).toBe(0);
  // a tap on a sort header sorts
  await page.locator("th button.tap").first().tap();
  await expect(page.locator("th[aria-sort='ascending'], th[aria-sort='descending']")).toHaveCount(1);
  await ctx.close();
});

test("touch: charts keep readable labels and scroll sideways instead of shrinking", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await ctx.newPage();
  await serve(page);
  for (const [r, name] of [["#/disease/MONDO:9990003?tab=cells", /Tissue expression chart/], ["#/lifecourse", /Communities by age group/]] as [string, RegExp][]) {
    await page.goto(ORIGIN + "/" + r);
    await settled(page);
    const region = page.getByRole("group", { name });
    await expect(region).toBeVisible();
    const m = await region.evaluate((e) => ({ scrolls: e.scrollWidth > e.clientWidth,
      smallest: Math.min(...[...e.querySelectorAll("svg text")].map((t) => t.getBoundingClientRect().height).filter((h) => h > 0)) }));
    expect(m.scrolls, r).toBe(true);
    expect(m.smallest, `smallest label on ${r}`).toBeGreaterThanOrEqual(9);
  }
  await ctx.close();
});

test("the Evidence key floats on a wide screen and sits in the page on a phone, where it would cover the text", async ({ browser }) => {
  for (const [width, floating] of [[390, false], [1280, true]] as [number, boolean][]) {
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, hasTouch: !floating, isMobile: !floating });
    const page = await ctx.newPage();
    await serve(page);
    await page.goto(ORIGIN + "/#/disease/MONDO:9990003");
    await settled(page);
    const key = page.getByRole("complementary", { name: "Evidence key" });
    await expect(key).toBeAttached();
    expect(await key.evaluate((e) => getComputedStyle(e).position), `at ${width}`).toBe(floating ? "fixed" : "static");
    if (!floating) {
      // in the flow: below the page content, above the footer, and it still opens
      const [k, m, f] = await Promise.all([key, page.locator("main"), page.locator("footer")].map((l) => l.boundingBox()));
      expect(k!.y).toBeGreaterThanOrEqual(m!.y + m!.height - 1);
      expect(k!.y + k!.height).toBeLessThanOrEqual(f!.y + 1);
      await key.getByRole("button").tap();
      await expect(key.getByRole("listitem")).toHaveCount(4);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    }
    await ctx.close();
  }
});

test("touch: a status pill in the hypotheses table stays on one line", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await ctx.newPage();
  await serve(page);
  await page.goto(ORIGIN + "/#/hypotheses?tab=repurposing");
  await settled(page);
  const pill = page.locator("td").getByText("approved for a related disease");
  await expect(pill).toHaveCount(1);
  expect((await pill.boundingBox())!.height).toBeLessThan(26);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await ctx.close();
});

// ---- visual polish pass: behaviour that must survive a restyle ----

test("links in a table are underlined on hover only; links in prose keep their underline", async ({ page }) => {
  await serve(page);
  await page.goto(ORIGIN + "/#/hypotheses?tab=repurposing");
  await settled(page);
  const cell = page.locator("td a.link").first();
  await expect(cell).toBeVisible();
  expect(await cell.evaluate((el) => getComputedStyle(el).textDecorationLine)).toBe("none");
  await cell.hover();
  expect(await cell.evaluate((el) => getComputedStyle(el).textDecorationLine)).toBe("underline");
  // a link inside a sentence is told apart by more than colour
  const prose = page.locator("footer a.link").first();
  expect(await prose.evaluate((el) => getComputedStyle(el).textDecorationLine)).toBe("underline");
});

test("hypotheses table: full width with a hint until a row is opened, then the explainer sits beside it", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await serve(page);
  await page.goto(ORIGIN + "/#/hypotheses?tab=repurposing");
  await settled(page);
  await expect(page.getByTestId("why-hint")).toContainText("on any row to see the protein-network routes behind it");
  const table = page.locator("table").first();
  const full = (await table.boundingBox())!.width;
  expect(full).toBeGreaterThan(1100);
  await expect(page.getByTestId("table-scroll-hint")).toHaveCount(0);            // every column fits at this width
  await page.getByRole("button", { name: "why?" }).first().click();
  await expect(page.getByTestId("why-hint")).toHaveCount(0);
  await expect.poll(async () => (await table.boundingBox())!.width).toBeLessThan(full - 200);
});

test("@mobile disease header: a long definition is clamped on a phone and one control shows it all, with the identifiers", async ({ browser }) => {
  const long = "A synthetic definition written for this test. ".repeat(12).trim();
  const patch = async (page: Page) => {
    await serve(page);
    await page.route("**/data/e/disease/MONDO_9990001.json.gz", (route) => {
      const d = JSON.parse(readFileSync(FIXTURES + "e__disease__MONDO_9990001.json", "utf8"));
      d.def = long; d.xrefs = ["TEST:1", "TEST:2"];
      return route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(Buffer.from(JSON.stringify(d))) });
    });
  };
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await phone.newPage();
  await patch(page);
  await page.goto(ORIGIN + "/#/disease/MONDO:9990001");
  await settled(page);
  const def = page.getByTestId("disease-def");
  const short = (await def.boundingBox())!.height;
  await expect(page.getByText("TEST:1 · TEST:2")).toBeHidden();
  const more = page.getByRole("button", { name: "Show the full description and identifiers" });
  await expect(more).toHaveAttribute("aria-expanded", "false");
  await more.click();
  await expect(page.getByRole("button", { name: "Show less" })).toHaveAttribute("aria-expanded", "true");
  expect((await def.boundingBox())!.height).toBeGreaterThan(short);
  await expect(page.getByText("TEST:1 · TEST:2")).toBeVisible();
  await phone.close();
  // on a wide screen nothing is clamped and there is no control
  const wide = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const w = await wide.newPage();
  await patch(w);
  await w.goto(ORIGIN + "/#/disease/MONDO:9990001");
  await settled(w);
  await expect(w.getByText("TEST:1 · TEST:2")).toBeVisible();
  await expect(w.getByRole("button", { name: "Show the full description and identifiers" })).toBeHidden();
  await wide.close();
});

test("methods: the section list jumps to a section and keeps the route", async ({ page }) => {
  await serve(page);
  await page.goto(ORIGIN + "/#/methods");
  await settled(page);
  const toc = page.getByTestId("methods-toc");
  await expect(toc.getByRole("link")).not.toHaveCount(0);
  await toc.getByRole("link", { name: "Caveats" }).click();
  await expect(page).toHaveURL(/#\/methods#caveats$/);
  await expect(page.locator("#caveats")).toBeInViewport();
  await expect(page.locator("h1")).toHaveText("Methods, sources and glossary");     // still the Methods page
});
