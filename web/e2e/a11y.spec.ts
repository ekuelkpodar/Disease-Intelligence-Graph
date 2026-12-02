import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const PAGES = ["./", "./#/disease/MONDO:0004975", "./#/disease/MONDO:0004975?tab=genes", "./#/disease/MONDO:0004975?tab=treatments",
  "./#/gene/ENSG00000130203", "./#/drug/CHEMBL1431", "./#/phenotype/HP:0001250", "./#/compare?ids=MONDO:0004979,MONDO:0005011",
  "./#/map", "./#/map?layer=genes", "./#/map?layer=multiplex", "./#/hypotheses", "./#/methods", "./#/tools", "./#/builder", "./#/sandbox", "./#/foods", "./#/attention",
  "./#/disease/MONDO:0005148?tab=comorbidity", "./#/disease/MONDO:0004975?tab=cells", "./#/drug/CHEMBL248702?tab=safety"];

for (const url of PAGES) {
  test(`axe: no serious or critical violations on ${url}`, async ({ page }) => {
    await page.goto(url);
    await page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
    await page.waitForTimeout(500);
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
  });
}
