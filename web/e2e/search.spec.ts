import { expect, test } from "@playwright/test";

// The four example queries from the v2 brief, plus a typo.
const CASES: [string, RegExp, RegExp][] = [
  ["T2D", /#\/disease\/MONDO:0005148/, /type 2 diabetes mellitus/i],
  ["OMIM:125853", /#\/disease\/MONDO:0005148/, /type 2 diabetes mellitus/i],
  ["Alzheimer", /#\/disease\/MONDO:0004975/, /Alzheimer disease/],
  ["APOE", /#\/gene\/ENSG00000130203/, /APOE/],
  ["alzhiemer", /#\/disease\/MONDO:0004975/, /Alzheimer disease/],
];

for (const [q, url, heading] of CASES) {
  test(`search "${q}" resolves`, async ({ page }) => {
    await page.goto("./");
    const box = page.getByRole("combobox", { name: /search diseases/i });
    await box.fill(q);
    await expect(page.getByRole("option").first()).toBeVisible();
    await box.press("Enter");
    await expect(page).toHaveURL(url);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
  });
}

test("command palette opens with Cmd/Ctrl+K", async ({ page }) => {
  await page.goto("./#/methods");
  await page.locator("[data-ready='1']").waitFor();
  await page.keyboard.press("ControlOrMeta+k");
  await expect(page.getByRole("dialog", { name: /jump to anything/i })).toBeVisible();
});
