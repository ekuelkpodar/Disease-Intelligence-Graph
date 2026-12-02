import { expect, test } from "@playwright/test";

test("home shows story cards with numbers from reports", async ({ page }) => {
  await page.goto("./");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const cards = page.getByRole("article");
  await expect(cards.first()).toBeVisible();
  expect(await cards.count()).toBeGreaterThanOrEqual(1);
  await expect(page.getByText(/What this graph is/)).toBeVisible();
});

test("Alzheimer story: card -> module -> gene", async ({ page }) => {
  await page.goto("./");
  const card = page.getByRole("article").filter({ hasText: "Alzheimer disease as a network module" });
  await expect(card).toContainText(/z = \d/);
  await card.getByRole("link", { name: /Module & genes/ }).click();
  await expect(page).toHaveURL(/MONDO:0004975\?tab=genes/);
  await expect(page.getByRole("tab", { name: /Genes & module/, selected: true })).toBeVisible();
  await expect(page.getByText(/Interactome module/).first()).toBeVisible();
  await page.getByRole("link", { name: "APOE", exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("APOE");
});

test("obesity / L2G story: card -> gene loci", async ({ page }) => {
  await page.goto("./");
  await page.getByRole("article").first().waitFor();
  const card = page.getByRole("article").filter({ hasText: "top-ranked gene is not the nearest gene" });
  test.skip(await card.count() === 0, "locus_to_gene report not built");
  await expect(card).toContainText(/confident obesity loci/);
  await card.getByRole("link", { name: /loci/ }).first().click();
  await expect(page).toHaveURL(/#\/gene\/ENSG\d+\?tab=gwas/);
  await expect(page.getByRole("tab", { name: /GWAS loci/, selected: true })).toBeVisible();
});
