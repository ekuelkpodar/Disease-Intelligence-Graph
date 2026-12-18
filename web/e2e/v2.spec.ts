import { expect, test } from "@playwright/test";

const ready = (page: import("@playwright/test").Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });

// Hypothesis cards are compact by default; most checks below read the details, so open them on every card.
test.beforeEach(async ({ page }) => { await page.addInitScript(() => localStorage.setItem("dig-hyp-detail", "1")); });

test("sandbox: analysis runs locally and the gene list never leaves the browser", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", (r) => sent.push(`${r.method()} ${r.url()} ${r.postData() ?? ""}`));
  await page.goto("./#/sandbox");
  await ready(page);
  const genes = "NLRP3 PYCARD CASP1 IL1B IL18 NLRC4 AIM2 GSDMD";
  await page.getByLabel("Gene list").fill(genes);
  const before = sent.length;
  await page.getByRole("button", { name: "Analyse" }).click();
  await expect(page.getByRole("heading", { name: "Nearest disease modules" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("heading", { name: "Shared mechanisms (endophenotypes)" })).toBeVisible();
  // nothing the page requested after the input was typed carries any of the genes, and the URL never holds them
  for (const g of genes.split(" ")) {
    for (const s of sent) expect(s).not.toContain(g);
  }
  expect(page.url()).not.toContain("NLRP3");
  expect(sent.slice(before).every((s) => !s.startsWith("POST"))).toBe(true);
});

test("GWAS builder: type 2 diabetes module test runs in the browser", async ({ page }) => {
  await page.goto("./#/builder");
  await ready(page);
  await expect(page.getByText(/Loci kept/)).toBeVisible();
  await page.getByRole("button", { name: /Test module/ }).click();
  await expect(page.getByText(/200 permutations/).last()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/Reference \(reports\/v2\/gwas_builder.json/)).toBeVisible();
});

test("disease comorbidity tab shows Austrian ICD-10 partners", async ({ page }) => {
  await page.goto("./#/disease/MONDO:0005148?tab=comorbidity");
  await ready(page);
  await expect(page.getByText(/ICD-10 E11/).first()).toBeVisible();
  await expect(page.getByText(/Clinical comorbidity, not shared biology/)).toBeVisible();
});

test("drug safety tab separates evidence types", async ({ page }) => {
  await page.goto("./#/drug/CHEMBL248702?tab=safety");
  await ready(page);
  await expect(page.getByText("Regulatory warnings")).toBeVisible();
  await expect(page.getByText(/Withdrawn/).first()).toBeVisible();
  await expect(page.getByText("FDA adverse event reports")).toBeVisible();
});

test("repurposing cards carry the hypothesis label and safety line", async ({ page }) => {
  await page.goto("./#/hypotheses");
  await ready(page);
  await expect(page.getByText("Hypothesis, not a recommendation").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^Safety:/).first()).toBeVisible();
});

test("home shows the PAH story with the withdrawn-drug warning", async ({ page }) => {
  await page.goto("./");
  await page.locator("article").first().waitFor();
  await expect(page.getByText(/why a hypothesis is not a lead/)).toBeVisible();
  await expect(page.getByText(/causes/).first()).toBeVisible();
});

for (const [url, h] of [["./#/tools", "Tools"], ["./#/foods", "Foodome"], ["./#/attention", "Research attention"]] as const) {
  test(`tool page ${url}`, async ({ page }) => {
    await page.goto(url);
    await ready(page);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(h);
  });
}
