import { expect, test } from "@playwright/test";

const ready = (page: import("@playwright/test").Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });

test("map: similarity map with labelled regions and region summary", async ({ page }) => {
  await page.goto("./#/map");
  await ready(page);
  await expect(page.getByRole("heading", { name: "Regions" })).toBeVisible();
  await page.getByRole("heading", { name: "Regions" }).locator("xpath=ancestor::section").getByRole("button").first().click();
  await expect(page.getByText(/diseases selected/)).toBeVisible();
  await expect(page.getByText("Top shared genes")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Enriched pathways")).toBeVisible();
  await expect(page.getByRole("link", { name: /Compare these/ })).toBeVisible();
});

test("map: fly to a disease shows gene and drug satellites", async ({ page }) => {
  await page.goto("./#/map?focus=MONDO:0004975");
  await ready(page);
  await expect.poll(async () => page.evaluate(() => {
    const s = (window as unknown as { __digMap?: { getGraph: () => { filterNodes: (f: (n: string) => boolean) => string[] } } }).__digMap;
    return s ? s.getGraph().filterNodes((n) => n.startsWith("sat:")).length : 0;
  }), { timeout: 30_000 }).toBeGreaterThan(0);
  await expect(page.getByRole("link", { name: "Open the disease page →" })).toBeVisible();
});

test("map: backbone slider updates the live link count", async ({ page }) => {
  await page.goto("./#/map?layer=genes&alpha=0.05");
  await ready(page);
  const count = page.getByText(/links kept/);
  const before = await count.innerText();
  await page.goto("./#/map?layer=genes&alpha=0.5");
  await ready(page);
  await expect(count).not.toHaveText(before);
});

test("map: endophenotype overlay with the 'only close' filter", async ({ page }) => {
  await page.goto("./#/map?overlay=fibrosis&only=1");
  await ready(page);
  await expect(page.getByText(/close \(z ≤ −2\)/).first()).toBeVisible();
  await expect(page.getByRole("checkbox", { name: /only diseases close to it/ })).toBeChecked();
});

test("map: sandbox result can be shown on the map without leaving the browser", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", (r) => sent.push(r.url() + (r.postData() ?? "")));
  await page.goto("./#/sandbox");
  await ready(page);
  await page.getByLabel("Gene list").fill("NLRP3 PYCARD CASP1 IL1B IL18 NLRC4 AIM2 GSDMD");
  await page.getByRole("button", { name: "Analyse" }).click();
  await page.getByRole("button", { name: /Show this result on the map/ }).click();
  await ready(page);
  await expect(page.getByRole("combobox", { name: /Colour \/ overlay/ })).toHaveValue("sandbox");
  for (const s of sent) expect(s).not.toContain("NLRP3");
});

test("map: multiplex and comorbidity layers show labelled communities", async ({ page }) => {
  await page.goto("./#/map?layer=multiplex");
  await ready(page);
  await expect(page.getByText(/backbone links in at least two layers/)).toBeVisible();
  await expect(page.getByText(/[1-9]\d* labelled regions/)).toBeVisible();
  const regions = page.getByRole("heading", { name: "Regions" }).locator("xpath=ancestor::section").getByRole("button");
  await expect(regions.first()).toBeVisible();
  // small layer: communities of >= 10 diseases are labelled, not only >= 20
  await page.goto("./#/map?layer=comorbidity");
  await ready(page);
  await expect.poll(async () => regions.count()).toBeGreaterThanOrEqual(5);
});
