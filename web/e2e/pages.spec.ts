import { expect, test } from "@playwright/test";

const ready = (page: import("@playwright/test").Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });

test("disease page: every tab renders", async ({ page }) => {
  await page.goto("./#/disease/MONDO:0004979");
  await ready(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("asthma");
  await expect(page.getByText("What the graph says")).toBeVisible();
  for (const t of [/Genes & module/, /Phenotypes/, /Treatments/, /Related diseases/, /Comorbidity/, /Cells & tissues/, /Evidence & sources/]) {
    await page.getByRole("tab", { name: t }).click();
    await expect(page.getByRole("tab", { name: t, selected: true })).toBeVisible();
  }
  await expect(page.getByText(/Every edge touching this disease/)).toBeVisible();
});

test("metric tooltip explains the value", async ({ page }) => {
  await page.goto("./#/disease/MONDO:0004975?tab=genes");
  await ready(page);
  await page.getByRole("button", { name: /What is Module z-score/ }).first().click();
  await expect(page.getByRole("dialog")).toContainText("Menche");
});

test("treatments: why? opens the path explainer", async ({ page }) => {
  await page.goto("./#/disease/MONDO:0015924?tab=treatments");
  await ready(page);
  await page.getByRole("button", { name: "why?" }).first().click();
  await expect(page.getByText(/Why is .* connected\?/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/Route 1/)).toBeVisible();
});

for (const [url, h] of [["./#/gene/ENSG00000130203", "APOE"], ["./#/drug/CHEMBL1431", "METFORMIN"],
  ["./#/phenotype/HP:0001250", "Seizure"], ["./#/pathway/REACT:R-HSA-162582", "Signal Transduction"]] as const) {
  test(`entity page ${url}`, async ({ page }) => {
    await page.goto(url);
    await ready(page);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(h);
  });
}

test("compare shows separation for two module-tested diseases", async ({ page }) => {
  await page.goto("./#/compare?ids=MONDO:0004979,MONDO:0005011");
  await ready(page);
  await expect(page.getByText(/modules (overlap|are separated)/).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Shared disease genes")).toBeVisible();
});

test("map renders the similarity map and a network layer", async ({ page }) => {
  await page.goto("./#/map");
  await ready(page);
  await expect(page.locator("canvas").first()).toBeVisible();
  await page.getByRole("button", { name: "Shared genes" }).click();
  await expect(page.getByText(/links kept/)).toBeVisible({ timeout: 30_000 });
});

test("hypotheses: three prediction tables", async ({ page }) => {
  await page.goto("./#/hypotheses");
  await ready(page);
  for (const t of [/Drug repurposing/, /Gene–disease links/, /DIAMOnD candidates/]) {
    await page.getByRole("tab", { name: t }).click();
    await expect(page.getByRole("table")).toBeVisible();
  }
});

test("hypotheses: v3 direction badge and signed path", async ({ page }) => {
  await page.goto("./#/hypotheses?tab=repurposing&why=" + encodeURIComponent("CHEMBL900|MONDO:0037871"));
  await ready(page);
  await expect(page.getByRole("columnheader", { name: /Direction \(v3/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Direction on signed paths/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/net effect: MET activity/)).toBeVisible();
});

test("disease page: where does the genetics act (v3)", async ({ page }) => {
  await page.goto("./#/disease/MONDO:0005011?tab=cells");
  await ready(page);
  await expect(page.getByRole("heading", { name: "Where does the genetics act?" })).toBeVisible({ timeout: 30_000 });
  for (const s of ["Cell types", "Enhancer biosamples", "Enhancer-linked genes"])
    await expect(page.getByRole("region", { name: s })).toBeVisible();
});

test("disease page: multi-omics factor membership (v3)", async ({ page }) => {
  await page.goto("./#/disease/MONDO:0005010?tab=cells");
  await ready(page);
  await expect(page.getByRole("heading", { name: "Shared multi-omics axes" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^Factor \d+/).first()).toBeVisible();
});

test("v1 links redirect", async ({ page }) => {
  await page.goto("./#/explorer?d=MONDO:0009061");
  await expect(page).toHaveURL(/#\/disease\/MONDO:0009061/);
  await page.goto("./#/repurposing");
  await expect(page).toHaveURL(/#\/hypotheses/);
  await page.goto("./#/diseasome?layer=drugs");
  await expect(page).toHaveURL(/#\/map\?layer=drugs/);
});

test("unknown entity shows a helpful empty state", async ({ page }) => {
  await page.goto("./#/disease/MONDO:9999999");
  await expect(page.getByText(/Nothing is stored for/)).toBeVisible();
});
