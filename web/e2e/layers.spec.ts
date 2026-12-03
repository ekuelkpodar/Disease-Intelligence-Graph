// The layer stack (components/LayerStack.tsx) and the home bubble view on in-repo fixtures: runs without the data
// bundle, like v3_fixtures.spec.ts. Every drug, gene, disease and score here is synthetic.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));

async function serve(page: Page) {
  await page.route("**/data/**", (route) => {
    const path = decodeURIComponent(new URL(route.request().url()).pathname.split("/data/")[1]);
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (!existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
async function axe(page: Page) {
  await page.waitForTimeout(900); // let the D3 transition finish
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}
const errorsOf = (page: Page) => { const e: string[] = []; page.on("pageerror", (x) => e.push(String(x))); return e; };

test("disease overview: one disc per layer, counts from the fingerprint, empty layers marked", async ({ page }) => {
  const errors = errorsOf(page);
  await serve(page);
  await page.goto("./#/disease/MONDO:9990002");
  await ready(page);
  const stack = page.getByTestId("layer-stack");
  await expect(stack).toBeVisible();
  await expect(stack.locator("g.disc")).toHaveCount(8);
  await expect(stack.locator("g.disc.empty")).toHaveCount(3);
  // the rail repeats every count as text: 60 listed genes, but the fingerprint total is what is reported
  const genes = stack.getByRole("button", { name: /^Genes/ });
  await expect(genes).toContainText("200 links");
  await expect(stack.getByRole("button", { name: /^Pathogens/ })).toBeDisabled();
  await expect(stack.getByRole("button", { name: /^Pathogens/ })).toContainText("no evidence");
  // closed stack: at most 36 markers per layer
  await expect(stack.locator("g.nodes g.node[data-id^='ENSG']")).toHaveCount(36);
  await expect(stack.getByRole("img", { name: /Layer stack for test disease beta: Genes 200 links; Phenotypes 25 links;/ })).toBeVisible();
  await axe(page);
  expect(errors).toEqual([]);
});

test("opening a layer: URL state, wedges per evidence type, list of links, evidence filter, back", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990002");
  await ready(page);
  const stack = page.getByTestId("layer-stack");
  await stack.getByRole("button", { name: /^Genes/ }).click();
  await expect(page).toHaveURL(/layer=genes/);
  await expect(stack.locator("g.disc[data-layer='genes']")).toHaveAttribute("data-mode", "flat");
  await expect(stack.locator("g.disc[data-mode='slab']")).toHaveCount(7);
  await expect(stack.locator("g.nodes g.node[data-id^='ENSG']")).toHaveCount(60);
  await expect(stack.locator("g.wedges g.mark")).toHaveCount(4);
  const side = stack.getByRole("complementary");
  await expect(side.getByRole("heading", { name: "Genes" })).toBeVisible();
  await expect(side).toContainText("200 links in the graph");
  await expect(side).toContainText("the 60 strongest of the 60 linked entities this page lists");
  await expect(side.getByRole("link", { name: "LGENE1", exact: true })).toHaveAttribute("href", "#/gene/ENSG99910000001");
  await expect(side.getByRole("link", { name: /Open the Genes & module tab/ })).toHaveAttribute("href", /tab=genes/);
  // evidence filter: switching curated off removes exactly the curated markers
  const curated = await stack.locator("g.wedges g.mark").count();
  expect(curated).toBe(4);
  const before = await side.getByRole("listitem").count();
  await side.getByRole("button", { name: "curated evidence" }).click();
  await expect(stack.locator("g.wedges g.mark")).toHaveCount(3);
  expect(await side.getByRole("listitem").count()).toBeLessThan(before);
  await side.getByRole("button", { name: "curated evidence" }).click();
  await axe(page);
  // a shared link opens the same layer
  await page.reload();
  await ready(page);
  await expect(stack.locator("g.disc[data-layer='genes']")).toHaveAttribute("data-mode", "flat");
  await stack.getByRole("button", { name: "All layers" }).click();
  await expect(page).not.toHaveURL(/layer=/);
  await expect(stack.locator("g.disc[data-mode='iso']")).toHaveCount(8);
});

test("markers: contraindicated drugs are flagged in text, a marker opens its entity", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990002?layer=drugs");
  await ready(page);
  const stack = page.getByTestId("layer-stack");
  const side = stack.getByRole("complementary");
  await expect(side.getByText("contraindicated", { exact: true })).toHaveCount(2);
  await page.goto("./#/disease/MONDO:9990002?layer=genes");
  await ready(page);
  await page.waitForTimeout(900); // markers are moving while the layer opens
  const node = stack.locator("g.node[data-id='ENSG99910000001']");
  await node.locator("path").hover({ force: true });
  await expect(stack.getByRole("presentation")).toContainText("LGENE1");
  await node.locator("path").click({ force: true });
  await expect(page).toHaveURL(/#\/gene\/ENSG99910000001/);
  await ready(page);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("LGENE1");
});

test("gene page: Layer view tab, totals larger than the listed links are stated", async ({ page }) => {
  await serve(page);
  await page.goto("./#/gene/ENSG99910000001?tab=layers&layer=interactions");
  await ready(page);
  const stack = page.getByTestId("layer-stack");
  await expect(stack.locator("g.disc")).toHaveCount(4);
  await expect(stack.getByRole("button", { name: /^Protein interactions/ })).toContainText("57 links");
  await expect(stack.getByRole("complementary")).toContainText("the 20 strongest of the 20 linked entities this page lists");
  await expect(stack.getByRole("button", { name: /^Pathways/ })).toBeDisabled();
  await axe(page);
});

test("home: bubble view of node types with the same counts as text", async ({ page }) => {
  await serve(page);
  await page.goto("./");
  await ready(page);
  const a = page.getByTestId("graph-anatomy");
  await expect(a.getByRole("img", { name: /Nodes by type: gene 900, disease 100\./ })).toBeVisible();
  await expect(a.locator("svg g")).toHaveCount(2);
  await expect(a.getByRole("list", { name: "Nodes by type" })).toContainText("900 (90%)");
});

test("layer stack on a phone: layer buttons scroll sideways, the drawing fits @mobile", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990002");
  await ready(page);
  const stack = page.getByTestId("layer-stack");
  await expect(stack.locator("g.disc")).toHaveCount(8);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await stack.getByRole("button", { name: /^Phenotypes/ }).click();
  await expect(stack.locator("g.disc[data-layer='phenotypes']")).toHaveAttribute("data-mode", "flat");
  await axe(page);
});

test("linked selection: a pinned gene follows the reader, is ringed where drawn, and exports", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990002?layer=genes");
  await ready(page);
  const stack = page.getByTestId("layer-stack");
  const side = stack.getByRole("complementary");
  await expect(page.getByTestId("pin-tray")).toHaveCount(0);
  await side.getByRole("button", { name: "Pin LGENE1", exact: true }).click();
  await expect(side.getByRole("button", { name: "Unpin LGENE1", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(stack.locator("g.node.pinned")).toHaveCount(1);
  await expect(stack.locator("g.node.pinned")).toHaveAttribute("data-id", "ENSG99910000001");
  const tray = page.getByTestId("pin-tray");
  await tray.getByRole("button", { name: /Pinned/ }).click();
  await expect(tray.getByRole("link", { name: "LGENE1" })).toHaveAttribute("href", "#/gene/ENSG99910000001");
  // the export states the selection contract: versioned, typed, by identifier
  const [dl] = await Promise.all([page.waitForEvent("download"), tray.getByRole("button", { name: "JSON" }).click()]);
  const out = JSON.parse(readFileSync((await dl.path())!, "utf8"));
  expect(out.schema_version).toBe("1.0");
  expect(out.selections).toEqual([{ v: 1, entityType: "gene", entityIds: ["ENSG99910000001"], sourceView: "pins" }]);
  // the pin survives a reload and a change of page, and is still ringed when the stack is closed
  await page.goto("./#/disease/MONDO:9990002");
  await page.reload();
  await ready(page);
  await expect(page.getByTestId("layer-stack").locator("g.node.pinned")).toHaveCount(1);
  await page.getByTestId("pin-tray").getByRole("button", { name: /Pinned/ }).click();
  await page.getByTestId("pin-tray").getByRole("button", { name: "Unpin LGENE1" }).click();
  await expect(page.getByTestId("pin-tray")).toHaveCount(0);
  await expect(page.getByTestId("layer-stack").locator("g.node.pinned")).toHaveCount(0);
});

test("linked views and provenance: fingerprint row and disc highlight together; open layer names its sources", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990002");
  await ready(page);
  const stack = page.getByTestId("layer-stack");
  await expect(stack.locator("g.disc")).toHaveCount(8);
  await page.getByRole("list", { name: /Evidence fingerprint/ }).getByRole("listitem").filter({ hasText: "Phenotypes" }).hover();
  await expect(stack.locator("g.disc.linked")).toHaveAttribute("data-layer", "phenotypes");
  await stack.getByRole("button", { name: /^Genes/ }).click();
  const side = stack.getByRole("complementary");
  await expect(side.getByRole("img", { name: /200 links in the graph: 12 curated, 70 statistical, 112 text-mined, 6 predicted links\./ })).toBeVisible();
  await side.getByRole("button", { name: "Why believe this?" }).click();
  const pop = page.getByRole("dialog", { name: "Why believe this?" });
  await expect(pop).toContainText("TEST SOURCE A");
  await expect(pop).toContainText("TEST-LICENCE-1");
  await page.keyboard.press("Escape");
  const [dl] = await Promise.all([page.waitForEvent("download"), side.getByRole("button", { name: "CSV" }).click()]);
  const csv = readFileSync((await dl.path())!, "utf8").split("\n");
  expect(csv[0]).toBe("id,name,relation,evidence,score,sources,flag");
  expect(csv).toHaveLength(61);
});
