// The five-second disease summary (v3 Phase 8d) on synthetic fixtures. MONDO:9990003 has every part; MONDO:9990001
// has genes only, so the other cells must say that nothing is there. Selection rules: src/lib/glance.ts.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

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
const cell = (page: Page, title: string) => page.locator(`[data-glance='${title}']`);

test("at a glance: five cells with the known top items, above the deep panels", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990003");
  await ready(page);
  const g = page.getByTestId("glance");
  await expect(g.locator("[data-glance]")).toHaveCount(5);
  // genes: curated first whatever its score, then statistical by score, one row per gene, text-mined left out
  await expect(cell(page, "Top genes").locator("p a")).toHaveText(["TESTGENE1", "TESTGENE2", "TESTGENE4"]);
  await expect(cell(page, "Top genes")).not.toContainText("TESTGENE3");
  // cell types: genetics-weighted file wins over the enrichment file; q >= 0.05 is left out even with the highest z
  await expect(cell(page, "Cell types")).toContainText("test cell A z 4.0");
  await expect(cell(page, "Cell types")).toContainText("test cell B z 2.5");
  await expect(cell(page, "Cell types")).not.toContainText("test cell weak");
  await expect(cell(page, "Cell types")).not.toContainText("test cell expression");
  await expect(cell(page, "Tissues").locator("p").first()).toHaveText("Test tissue two z 2.4");
  await expect(cell(page, "Tissues").locator("p").nth(1)).toHaveText("Test tissue three z 1.1");
  // comorbidities: by odds ratio; the peak age counts significant age groups only (9.0 at 50-59 is not significant)
  const co = cell(page, "Comorbidities by age");
  await expect(co.locator("p").first()).toHaveText("test partner high OR 4.2, strongest at 30-39");
  await expect(co.locator("p").nth(1)).toHaveText("test partner mid OR 2.8");
  await expect(co.getByRole("link", { name: "test partner high" })).toHaveAttribute("href", "#/disease/MONDO:9990002");
  await expect(co).toContainText("ICD-10 T01 (broader category); association, not cause.");
  // hypotheses: most negative z first, two shown, labelled as hypotheses
  const hy = cell(page, "Drug hypotheses");
  await expect(hy.locator("p").first()).toHaveText("TESTDRUG-B z -3.5 · in clinical trials");
  await expect(hy.locator("p").nth(1)).toHaveText("TESTDRUG-A z -2.1 · no trial record here");
  await expect(hy).not.toContainText("TESTDRUG-C");
  await expect(hy).toContainText("not evidence of benefit");
  const order = await page.getByRole("heading", { level: 2 }).allInnerTexts();
  expect(order.indexOf("At a glance")).toBeGreaterThanOrEqual(0);
  expect(order.indexOf("At a glance")).toBeLessThan(order.indexOf("What the graph says"));
  await cell(page, "Top genes").getByRole("link", { name: /All genes/ }).click();
  await expect(page).toHaveURL(/MONDO:9990003\?tab=genes$/);
  await page.goBack();
  const r = await new AxeBuilder({ page }).include("[data-testid='glance']").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
});

test("at a glance: a disease with genes only says what is missing instead of leaving cells empty", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990001");
  await ready(page);
  await expect(cell(page, "Top genes").locator("p a")).toHaveText(["TESTGENE1", "TESTGENE2"]);
  await expect(cell(page, "Cell types")).toContainText("No cell type stands out");
  await expect(cell(page, "Tissues")).toContainText("No tissue profile");
  await expect(cell(page, "Comorbidities by age")).toContainText("No ICD-10 code in the hospital data maps to this disease.");
  await expect(cell(page, "Drug hypotheses")).toContainText("No repurposing hypothesis for this disease.");
});
