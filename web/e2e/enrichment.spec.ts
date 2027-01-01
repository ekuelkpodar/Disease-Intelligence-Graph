// Pathway enrichment map (roadmap R9 item 2) on a synthetic fixture (e2e/fixtures/v3__enrichment__MONDO_9990003.json:
// four made-up pathways in two groups, written with dig.web_v3.enrichment_payload). Runs without the data bundle.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const ORIGIN = `http://localhost:${process.env.PW_PORT ?? 4174}`;
const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
async function serve(page: Page) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (!existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });

test("pathway map: the file's pathways, links and numbers are drawn, with the caveat, and nothing is requested outside", async ({ page }) => {
  const outside: string[] = [], errors: string[] = [];
  page.on("request", (r) => { if (!r.url().startsWith(ORIGIN + "/")) outside.push(r.url()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  await serve(page);
  await page.goto("./#/disease/MONDO:9990003?tab=genes");
  await ready(page);
  const map = page.getByTestId("enrichment-map");
  await expect(map).toBeVisible();
  const panel = page.locator("section", { has: map });
  await expect(panel).toContainText("4 Reactome pathways hold more of this disease's genes than");
  await expect(panel).toContainText("in 2 groups of overlapping pathways.");
  await panel.getByRole("button", { name: /Enriched pathway/ }).click();               // the glossary entry explains "chance" and q
  await expect(page.getByText("well-studied genes have more pathway annotations")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(map.locator("svg [data-node]")).toHaveCount(4);
  await expect(map.locator("svg [data-link]")).toHaveCount(2);
  // groups from the file: three and one together, six and four together
  await expect(map.locator("svg [data-node='REACT:R-SYN-3']")).toHaveAttribute("data-group", "0");
  await expect(map.locator("svg [data-node='REACT:R-SYN-1']")).toHaveAttribute("data-group", "0");
  await expect(map.locator("svg [data-node='REACT:R-SYN-6']")).toHaveAttribute("data-group", "1");
  // the table is the same list, strongest first, with a q that is never shown as 0
  const rows = map.locator("tbody tr");
  await expect(rows).toHaveCount(4);
  await expect(rows.first()).toContainText("Synthetic pathway three");
  await expect(rows.first()).toContainText("8 of 8");
  await expect(rows.first()).toContainText("1.9e-7");
  await expect(rows.nth(3)).toContainText("0.025");
  const caveat = page.getByTestId("enrichment-caveat");
  for (const t of ["Enrichment is not mechanism", "more research has been done", "pathways with 5 to 500 genes", "q < 0.05",
    "at least 3 disease genes", "14 of this disease's curated and GWAS genes", "Predicted genes are not used"]) await expect(caveat).toContainText(t);
  expect(outside).toEqual([]);
  expect(errors).toEqual([]);
});

test("pathway map: a row or a circle opens the pathway's genes, and the layout is the same on every load", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990003?tab=genes");
  await ready(page);
  const map = page.getByTestId("enrichment-map");
  await expect(page.getByTestId("enrichment-detail")).toHaveCount(0);
  await map.getByRole("button", { name: "Synthetic pathway six" }).click();
  const detail = page.getByTestId("enrichment-detail");
  await expect(detail).toContainText("5 of 8 genes, 1.22 expected by chance, q 0.004");
  await expect(detail).toContainText("SYN44, SYN45, SYN46, SYN47, SYN48");
  await expect(detail.getByRole("link", { name: "Synthetic pathway six" })).toHaveAttribute("href", /#\/pathway\/REACT:R-SYN-6$/);
  await map.locator("svg [data-node='REACT:R-SYN-1']").click();
  await expect(detail).toContainText("9 of 12 genes");
  await map.locator("svg [data-node='REACT:R-SYN-1']").click();                       // again: closes
  await expect(detail).toHaveCount(0);
  const at = () => map.locator("svg [data-node] circle").evaluateAll((cs) => cs.map((c) => `${c.getAttribute("cx")},${c.getAttribute("cy")}`));
  const first = await at();
  await page.reload();
  await ready(page);
  await expect(map).toBeVisible();
  expect(await at()).toEqual(first);
  // circles stay inside the drawing
  for (const p of first) { const [x, y] = p.split(",").map(Number); expect(x).toBeGreaterThan(0); expect(x).toBeLessThan(720); expect(y).toBeGreaterThan(0); expect(y).toBeLessThan(220); }
});

test("pathway map: no file for the disease means no panel, and no error", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await serve(page);
  await page.goto("./#/disease/MONDO:9990001?tab=genes");
  await ready(page);
  await expect(page.getByRole("heading", { name: "Genes" }).first()).toBeVisible();
  await expect(page.getByTestId("enrichment-map")).toHaveCount(0);
  await expect(page.getByText("Pathway themes")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("pathway map: no serious accessibility violation, and no sideways overflow on a phone", async ({ page }) => {
  await serve(page);
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("./#/disease/MONDO:9990003?tab=genes");
  await ready(page);
  await expect(page.getByTestId("enrichment-map")).toBeVisible();
  await page.waitForTimeout(500);                                      // the page fade-in has finished
  const r = await new AxeBuilder({ page }).include("[data-testid='enrichment-map']").analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});
