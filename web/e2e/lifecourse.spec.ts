// Life-course view (v3 Phase 6) on a synthetic fixture (e2e/fixtures/v3__lifecourse.json: four age layers, six
// made-up codes), so this spec runs without the data bundle. Known answers are in tests/test_web_v3.py:
// X03 is in community 1 at 10-19 and in community 2 from 20-29; Z01 sits alone in a community too small to report.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

// The test server's origin: port 4174 unless PW_PORT says otherwise (playwright.config.ts).
const ORIGIN = `http://localhost:${process.env.PW_PORT ?? 4174}`;

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));

async function serve(page: Page, absent: string[] = []) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (absent.includes(path) || !existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });

test("life-course: rows, headline numbers from the file, the caveat, and no third-party request", async ({ page }) => {
  const outside: string[] = [];
  page.on("request", (r) => { if (!r.url().startsWith(ORIGIN + "/")) outside.push(r.url()); });
  await serve(page);
  await page.goto("./#/lifecourse");
  await ready(page);
  await expect(page.getByRole("heading", { level: 1, name: "Life-course comorbidity" })).toBeVisible();
  await expect(page.getByRole("note")).toContainText("These are not patient trajectories");
  await expect(page.getByRole("note")).toContainText("ARI 0.90 (minimum 0.80)");
  await expect(page.locator("svg g[data-row]")).toHaveCount(3);                    // communities 1 and 2, and the rest
  await expect(page.locator("svg g[data-row='1'] circle")).toHaveCount(3);          // per_age 2, 3, 2, 0
  await expect(page.locator("svg g[data-row='-2'] circle")).toHaveCount(1);         // Z01 at 30-39
  await expect(page.getByText("17 code × age states")).toBeVisible();
  await expect(page.getByText("20%", { exact: true })).toBeVisible();
  await expect(page.getByText(/Sex-specific networks: no raw tables/)).toBeVisible();
  await expect(page.getByText(/Genetic share/)).toHaveCount(0);                     // run in the fixture, so not listed
  expect(outside).toEqual([]);
  await page.waitForTimeout(300);        // the page fades in; a contrast check taken mid-fade fails under load
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
});

test("life-course: selecting a community shows the code that moves, and the selection is in the URL", async ({ page }) => {
  await serve(page);
  await page.goto("./#/lifecourse");
  await ready(page);
  await page.getByRole("button", { name: /^Community 1 ·/ }).click();
  await expect(page).toHaveURL(/#\/lifecourse\?c=1$/);
  const detail = page.getByTestId("community-detail");
  await expect(detail).toContainText("Present in 3 consecutive age groups at most, so it counts as a population trajectory");
  await expect(detail).toContainText("10-19 → 20-29: 1 code to community 2");
  await expect(page.locator("svg path[data-flow]")).toHaveCount(1);
  await expect(detail.locator("[data-age='10-19']")).toContainText("3 codes, 1 entering");
  await detail.locator("[data-age='10-19'] button[data-code='X03']").click();
  await expect(page).toHaveURL(/c=1&code=X03$/);
  await expect(page.getByTestId("code-detail")).toContainText("10-19: community 1 · 20-29: community 2 · 30-39: community 2");
  await expect(page.locator("svg g[data-codepath='X03'] path")).toHaveCount(3);
  await page.reload();
  await ready(page);
  await expect(page.getByTestId("code-detail")).toContainText("X03");
  await page.getByRole("button", { name: "Clear selection" }).click();
  await expect(page.getByTestId("community-detail")).toHaveCount(0);
});

test("life-course: find a code by name, link to its MONDO disease, small communities are grouped", async ({ page }) => {
  await serve(page);
  await page.goto("./#/lifecourse");
  await ready(page);
  await page.getByLabel("Find an ICD-10 code").fill("disease one");
  await page.getByRole("button", { name: "Show" }).click();
  const code = page.getByTestId("code-detail");
  await expect(code).toContainText("X01 · synthetic disease one");
  await expect(code.getByRole("link", { name: "MONDO:9990001" })).toHaveAttribute("href", "#/disease/MONDO:9990001");
  await page.goto("./#/lifecourse?code=Z01");
  await expect(page.getByTestId("code-detail")).toContainText("30-39: a smaller community");
  await page.getByLabel("Find an ICD-10 code").fill("QQQ");
  await expect(page.getByText("No code matches.")).toBeVisible();
});

test("life-course: a bundle without the file says so and the Tools page links to the view", async ({ page }) => {
  await serve(page, ["v3/lifecourse.json.gz"]);
  await page.goto("./#/lifecourse");
  await ready(page);
  await expect(page.getByText(/This data bundle has no life-course file/)).toBeVisible();
  await page.goto("./#/tools");
  await expect(page.getByRole("link", { name: /Life-course comorbidity/ })).toHaveAttribute("href", "#/lifecourse");
});

test("life-course: the second-country check is shown with its caveats, per community and never as more than it is", async ({ page }) => {
  await serve(page);
  await page.goto("./#/lifecourse");
  await ready(page);
  const sec = page.getByTestId("second-country");
  await expect(sec.getByRole("heading", { level: 2 })).toHaveText("Seen in a second country?");
  await expect(sec).toContainText("Of 100 significant pairs here, 40 are listed in that table and 30 of those (75%) are also raised there");
  await expect(sec).toContainText("Of 2 communities with enough listed pairs to test (out of 3), 1 are reproduced, and 0 pass a stricter test");
  for (const caveat of ["60% of the pairs are not listed", "The comparison rate is high: 50%", "odds ratio 3", "no age strata",
    "The two statistics differ", "It is one country", "Not done: age layers"]) await expect(sec).toContainText(caveat);
  await expect(page.getByTestId("community-replication")).toHaveCount(0);            // nothing per community until one is selected
  await page.goto("./#/lifecourse?c=1");
  const one = page.getByTestId("community-replication");
  await expect(one).toHaveAttribute("data-status", "reproduced");
  await expect(one).toContainText("18 of 20 listed code pairs are also raised there");
  await expect(one).toContainText("It does not pass the stricter test");
  await page.goto("./#/lifecourse?c=2");
  await expect(one).toHaveAttribute("data-status", "not_reproduced");
  await expect(one).toContainText("6 of 15 listed code pairs");
  await expect(one).toContainText("not above the reference");
});

test("life-course: a file without the second-country block shows no such section", async ({ page }) => {
  const body = JSON.parse(readFileSync(FIXTURES + "v3__lifecourse.json", "utf8"));
  delete body.replication;
  await serve(page);
  await page.route("**/data/v3/lifecourse.json.gz", (route) => route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(JSON.stringify(body)) }));
  await page.goto("./#/lifecourse?c=1");
  await ready(page);
  await expect(page.getByTestId("community-detail")).toBeVisible();
  await expect(page.getByTestId("second-country")).toHaveCount(0);
  await expect(page.getByTestId("community-replication")).toHaveCount(0);
});
