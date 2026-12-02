import { expect, test } from "@playwright/test";

// @mobile: the main content must use the screen width (v1 left ~180px of 390px for content).
for (const url of ["./", "./#/disease/MONDO:0004979", "./#/hypotheses", "./#/compare?ids=MONDO:0004979,MONDO:0005011"]) {
  test(`@mobile content uses the viewport on ${url}`, async ({ page }) => {
    await page.goto(url);
    await page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
    const w = await page.locator("main").evaluate((m) => m.getBoundingClientRect().width);
    expect(w).toBeGreaterThanOrEqual(370);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });
}
