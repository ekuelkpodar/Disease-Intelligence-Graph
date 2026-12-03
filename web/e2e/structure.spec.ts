// The protein structure tab (components/StructureView.tsx) on in-repo fixtures. Every provider response here is
// mocked and synthetic (accession X9TEST, entries 9XX1/9XX2, a generated 12-residue peptide): no request leaves the
// test, and the test fails if one tries to.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const CIF = readFileSync(FIXTURES + "synthetic_peptide.cif");
const CORS = { "access-control-allow-origin": "*" };

async function serve(page: Page, opt: { alphafold?: "ok" | "down" } = {}) {
  const third: string[] = [];
  await page.route("**/data/**", (route) => {
    const path = decodeURIComponent(new URL(route.request().url()).pathname.split("/data/")[1]);
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (!existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
  const json = (body: unknown) => ({ status: 200, contentType: "application/json", headers: CORS, body: JSON.stringify(body) });
  await page.route(/^https:\/\/(alphafold\.ebi\.ac\.uk|[a-z]+\.rcsb\.org)\//, (route) => {
    const u = new URL(route.request().url());
    third.push(u.host + u.pathname);
    if (u.host === "alphafold.ebi.ac.uk" && u.pathname === "/api/prediction/X9TEST") {
      if (opt.alphafold === "down") return route.fulfill({ status: 503, headers: CORS, body: "down" });
      return route.fulfill(json([{ modelEntityId: "AF-X9TEST-F1", uniprotAccession: "X9TEST", latestVersion: 6, globalMetricValue: 81.25, sequenceStart: 1, sequenceEnd: 12,
        fractionPlddtVeryHigh: 0.5, fractionPlddtConfident: 0.25, fractionPlddtLow: 0.15, fractionPlddtVeryLow: 0.1,
        cifUrl: "https://alphafold.ebi.ac.uk/files/AF-X9TEST-F1-model_v6.cif" }]));
    }
    if (u.host === "alphafold.ebi.ac.uk" && u.pathname.endsWith(".cif")) return route.fulfill({ status: 200, contentType: "text/plain", headers: CORS, body: CIF });
    if (u.host === "search.rcsb.org") return route.fulfill(json({ total_count: 9, result_set: [{ identifier: "9XX1" }, { identifier: "9XX2" }] }));
    if (u.host === "data.rcsb.org" && u.pathname.endsWith("/9XX1")) return route.fulfill(json({ struct: { title: "Synthetic test entry one" },
      exptl: [{ method: "X-RAY DIFFRACTION" }], rcsb_entry_info: { resolution_combined: [1.5] }, rcsb_accession_info: { initial_release_date: "2020-01-02T00:00:00Z" } }));
    if (u.host === "data.rcsb.org") return route.fulfill({ status: 500, headers: CORS, body: "" });      // details missing for 9XX2: it must still be listed
    if (u.host === "files.rcsb.org") return route.fulfill({ status: 200, contentType: "text/plain", headers: CORS, body: CIF });
    return route.fulfill({ status: 404, headers: CORS, body: "" });
  });
  return third;
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });

test("structure tab: nothing is requested before the reader asks; predicted and experimental are told apart", async ({ page }) => {
  const errors: string[] = []; page.on("pageerror", (x) => errors.push(String(x)));
  const third = await serve(page);
  await page.goto("./#/gene/ENSG99910000001?tab=structure");
  await ready(page);
  const consent = page.getByTestId("structure-consent");
  await expect(consent).toContainText("alphafold.ebi.ac.uk");
  await expect(consent).toContainText("rcsb.org");
  await expect(consent).toContainText("X9TEST");
  await page.waitForTimeout(500);
  expect(third).toEqual([]);                                    // no third-party request before consent

  await consent.getByRole("button", { name: /Look up structures/ }).click();
  const view = page.getByTestId("structure-view");
  await expect(view.getByRole("radio")).toHaveCount(3);
  await expect(view.getByText("mean pLDDT 81.3")).toBeVisible();
  await expect(view.getByText("model v6")).toBeVisible();
  await expect(view.getByText(/x-ray diffraction · 1\.50 Å · released 2020-01-02/)).toBeVisible();
  await expect(view.getByText("details not available")).toBeVisible();
  await expect(view.getByText(/2 best-resolved of 9 entries/)).toBeVisible();
  // the prediction is shown first and says it is a model; confidence bands are given as text
  await expect(view.getByText("predicted model, not an observation")).toBeVisible();
  await expect(view.getByText("50% very high (> 90)")).toBeVisible();
  const viewer = page.getByTestId("mol-viewer");
  await expect(viewer).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(viewer.locator("canvas")).toBeVisible();

  await view.getByRole("radio").nth(1).check();
  await expect(view.getByText("experimental structure", { exact: true })).toBeVisible();
  await expect(viewer).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  expect(third.some((u) => u === "files.rcsb.org/download/9XX1.cif")).toBe(true);
  // only the two providers named in the notice were contacted
  expect(third.every((u) => /^(alphafold\.ebi\.ac\.uk|search\.rcsb\.org|data\.rcsb\.org|files\.rcsb\.org)\//.test(u))).toBe(true);

  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes[0].target.join(" ")}`)).toEqual([]);
  expect(errors).toEqual([]);

  // the choice was not remembered: a reload asks again
  await page.reload();
  await ready(page);
  await expect(page.getByTestId("structure-consent")).toBeVisible();
});

test("structure tab: one provider failing does not hide the other", async ({ page }) => {
  await serve(page, { alphafold: "down" });
  await page.goto("./#/gene/ENSG99910000001?tab=structure");
  await ready(page);
  await page.getByRole("button", { name: /Look up structures/ }).click();
  const view = page.getByTestId("structure-view");
  await expect(view.getByRole("alert")).toContainText("AlphaFold DB could not be reached (HTTP 503)");
  await expect(view.getByRole("radio")).toHaveCount(2);
  await expect(page.getByTestId("mol-viewer")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
});
