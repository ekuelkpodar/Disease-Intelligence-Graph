// Guided entry points on the Intelligence overview (M8), on the synthetic v4 fixtures. Also covers the conditions the
// milestone names for every new view: direct link, refresh, phone width, a bundle that is not there, an old release
// (a registry without the newer fields) and a slow response.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const ORIGIN = `http://localhost:${process.env.PW_PORT ?? 4174}`;
const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));

type Opt = { absent?: (path: string) => boolean; delay?: number; edit?: (path: string, doc: Record<string, unknown>) => void };
async function serve(page: Page, o: Opt = {}) {
  await page.route("**/data/**", async (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (o.absent?.(path) || !existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    if (o.delay) await new Promise((r) => setTimeout(r, o.delay));
    let body = readFileSync(file);
    if (o.edit) { const doc = JSON.parse(body.toString()); o.edit(path, doc); body = Buffer.from(JSON.stringify(doc)); }
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
function watch(page: Page) {
  const errors: string[] = [], outside: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (r) => { const u = r.url(); if (!u.startsWith(ORIGIN + "/") && !u.startsWith("data:") && !u.startsWith("blob:")) outside.push(u); });
  return { errors, outside };
}
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
async function axe(page: Page) {
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
}

test("the four reasons lead to existing views, the choice is in the URL and survives a reload", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("./#/intelligence");
  const guide = page.getByTestId("guide");
  await expect(guide.getByRole("button")).toHaveText(["Learn", "Explore", "Investigate", "Monitor"]);
  await expect(page.getByTestId("guide-panel")).toHaveCount(0);
  await guide.getByRole("button", { name: "Monitor" }).click();
  await expect(page).toHaveURL(/for=monitor/);
  await expect(page.getByTestId("guide-caveat")).toContainText("There are no alerts");
  await page.reload();
  await expect(page.getByTestId("guide-panel")).toHaveAttribute("data-for", "monitor");
  await expect(guide.getByRole("button", { name: "Monitor" })).toHaveAttribute("aria-pressed", "true");
  // every link of every reason opens a page that renders (no menu was added: they are existing routes)
  for (const id of ["learn", "explore", "investigate", "monitor"]) {
    await page.goto(`./#/intelligence?for=${id}`);
    const links = await page.getByTestId("guide-links").locator("a").evaluateAll((as) => as.map((a) => a.getAttribute("href") as string));
    expect(links.length).toBeGreaterThanOrEqual(2);
    for (const to of links) {
      await page.goto("./" + to);
      await expect(page.locator("main").getByRole("heading").first()).toBeVisible();     // the attention page has no h1 without its v2 file
    }
  }
  await page.goto("./#/intelligence?for=nonsense");
  await expect(page.getByTestId("guide-panel")).toHaveCount(0);
  expect(w.errors).toEqual([]);
  expect(w.outside).toEqual([]);
});

test("guided comparison by keyboard: two diseases, then a link that opens the comparison with its explanation", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("./#/intelligence?for=investigate");
  const g = page.getByTestId("guided-comparison");
  await expect(g.getByTestId("guide-open")).toHaveCount(0);
  await g.getByRole("combobox", { name: "First disease" }).fill("alpha");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(g.getByTestId("guide-a")).toBeVisible();
  const first = (await g.getByTestId("guide-a").locator("strong").textContent()) as string;
  await g.getByRole("combobox", { name: "Second disease" }).fill(first.slice(0, 8));
  await page.keyboard.press("Enter");
  // the same disease twice gives a message and no link
  if ((await g.getByTestId("guide-b").locator("strong").textContent()) === first) {
    await expect(g.getByRole("status")).toHaveText("Choose two different diseases.");
    await expect(g.getByTestId("guide-open")).toHaveCount(0);
  }
  await g.getByRole("button", { name: / and / }).click();
  const open = g.getByTestId("guide-open");
  await expect(open).toHaveAttribute("href", /#\/intelligence\/similarity\?a=MONDO.*b=MONDO.*why=1/);
  await open.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("why-related")).toBeVisible();
  await expect(page.getByTestId("pair-layers")).toBeVisible();
  // refresh on the direct link keeps the comparison
  await page.reload();
  await expect(page.getByTestId("why-related")).toBeVisible();
  expect(w.errors).toEqual([]);
  expect(w.outside).toEqual([]);
});

test("definitions: plain language first, the technical statement behind a disclosure, and no clinical claim", async ({ page }) => {
  await serve(page);
  await page.goto("./#/intelligence");
  const t = page.getByTestId("guide-terms");
  await t.locator("summary").first().click();
  await expect(t).toContainText("It is a rank, not a probability.");
  await expect(t).toContainText("left out, not counted as zero");
  await expect(t).toContainText("none is for clinical decisions");
  await expect(t.getByText("Included weight divided by requested positive weight.")).toBeHidden();
  await t.locator("dd details summary").nth(3).click();
  await expect(t.getByText("Included weight divided by requested positive weight.")).toBeVisible();
  await axe(page);
});

test("an older release: a registry without the newer fields still gives a working overview and comparison", async ({ page }) => {
  const w = watch(page);
  await serve(page, {
    absent: (p) => p.startsWith("v4/pairs/") || p === "v4/gaps.json.gz" || p === "v4/overlap.json.gz",
    edit: (p, doc) => {
      if (p === "v4/registry.json.gz") { for (const k of ["ids_digest", "comparison", "gaps", "overlap"]) delete doc[k]; doc.schema = "dig-v4/1"; }
      if (p.startsWith("v4/layers/") || p === "v4/diseases.json.gz") { for (const k of ["ids_digest", "schema", "class", "absent_means", "outside_table", "cutoff", "pairs"]) delete doc[k]; }
    },
  });
  await page.goto("./#/intelligence?for=investigate");
  await expect(page.getByTestId("guide")).toBeVisible();
  await page.goto("./#/intelligence/similarity?a=MONDO:9990001&b=MONDO:9990002&why=1");
  await expect(page.getByTestId("why-related")).toBeVisible();
  await expect(page.getByTestId("why-unverified")).toBeVisible();          // the page says the ordering could not be verified
  await page.goto("./#/intelligence/sensitivity");
  await expect(page.getByTestId("overlap-status")).toBeVisible();          // a message, not a spinner
  expect(w.errors).toEqual([]);
});

test("no bundle at all: the section ends in a message and the guide's routes do not crash", async ({ page }) => {
  const w = watch(page);
  await serve(page, { absent: () => true });
  for (const r of ["#/intelligence?for=investigate", "#/intelligence/sensitivity", "#/intelligence/answer", "#/evidence", "#/attention"]) {
    await page.goto("./" + r);
    await expect(page.locator("[data-testid='not-found'], [role='status'], [role='alert']").first()).toBeVisible();
    await expect(page.locator(".skeleton:visible, [data-loading]:visible")).toHaveCount(0, { timeout: 15_000 });
  }
  expect(w.errors).toEqual([]);
  expect(w.outside).toEqual([]);
});

test("slow responses: the overview shows a loading state first and then the guide, without an error", async ({ page }) => {
  const w = watch(page);
  await serve(page, { delay: 1200 });
  await page.goto("./#/intelligence?for=investigate");
  await expect(page.getByTestId("guide")).toHaveCount(0);
  await expect(page.getByTestId("guide")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("combobox", { name: "First disease" })).toBeVisible({ timeout: 20_000 });
  expect(w.errors).toEqual([]);
});

for (const width of [320, 390]) {
  test(`@mobile the guide and the guided comparison fit ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 780 });
    await serve(page);
    await page.goto("./#/intelligence?for=investigate");
    await expect(page.getByTestId("guided-comparison")).toBeVisible();
    expect(await overflow(page)).toBeLessThanOrEqual(1);
    for (const b of await page.getByTestId("guide").locator("[data-intent]").all()) {
      const box = await b.boundingBox();
      expect(box && box.height).toBeGreaterThanOrEqual(44);
    }
    await page.getByTestId("guided-comparison").getByRole("button", { name: / and / }).click();
    await expect(page.getByTestId("guide-open")).toBeVisible();
    expect(await overflow(page)).toBeLessThanOrEqual(1);
    await axe(page);
  });
}
