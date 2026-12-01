// Interaction smoke test against the production build (npm run preview must be running).
// Checks: search -> navigation, evidence filter -> URL, deep link restores state, PNG export from
// an SVG view and from a WebGL (sigma) view, lasso selection. Exit code 1 on any failure.
import { chromium } from "playwright";
import { statSync } from "node:fs";

const BASE = process.env.DIG_URL ?? "http://localhost:4173/";
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
const results = [];
const check = (name, ok, detail = "") => { results.push({ name, ok, detail }); console.log(ok ? "PASS" : "FAIL", name, detail); };

// 1. search -> explorer
await page.goto(BASE + "#/explorer");
await page.waitForSelector("[data-ready='1']");
await page.getByLabel("Search diseases").fill("cystic fibr");
await page.getByRole("button", { name: /^cystic fibrosis\s*MONDO:0009061/ }).click();
await page.waitForFunction(() => location.hash.includes("MONDO:0009061"));
await page.waitForSelector("text=Autosomal recessive disorder caused by pathogenic variants in the CFTR gene");
check("search navigates to disease", true, await page.evaluate(() => location.hash));

// 2. evidence filter -> URL, and genes ring starts with the causal gene
await page.getByRole("checkbox", { name: /predicted/ }).uncheck();
await page.waitForFunction(() => location.hash.includes("ev="));
check("evidence filter in URL", (await page.evaluate(() => location.hash)).includes("ev="));
const firstGene = (await page.locator("details:has-text('Genes') li").first().textContent()) ?? "";
check("causal gene listed first", firstGene.startsWith("CFTR"), firstGene.split("\n")[0]);

// 3. deep link restores state after reload
const before = await page.evaluate(() => location.hash);
await page.reload();
await page.waitForSelector("[data-ready='1']");
const unchecked = !(await page.getByRole("checkbox", { name: /predicted/ }).isChecked());
check("deep link restores filter", unchecked && (await page.evaluate(() => location.hash)) === before);

// 4. PNG export from an SVG view
await page.goto(BASE + "#/hub?d=MONDO:0004979&layer=genomics");
await page.waitForSelector("[data-ready='1']");
let [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export PNG" }).first().click()]);
let path = await dl.path();
check("export PNG (SVG view)", statSync(path).size > 20000, `${dl.suggestedFilename()} ${statSync(path).size} bytes`);

// 5. PNG export from a WebGL (sigma) view
await page.goto(BASE + "#/diseasome?layer=drugs");
await page.waitForSelector("[data-ready='1']");
await page.waitForTimeout(800);
[dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export PNG" }).click()]);
path = await dl.path();
check("export PNG (sigma view)", statSync(path).size > 20000, `${dl.suggestedFilename()} ${statSync(path).size} bytes`);

// 6. lasso on the embedding
await page.goto(BASE + "#/embedding");
await page.waitForSelector("[data-ready='1']");
const box = await page.locator("canvas").boundingBox();
const cx = box.x + box.width * 0.45, cy = box.y + box.height * 0.3;
await page.mouse.move(cx - 80, cy - 60);
await page.mouse.down();
for (const [dx, dy] of [[80, -60], [80, 60], [-80, 60], [-80, -60]]) await page.mouse.move(cx + dx, cy + dy, { steps: 8 });
await page.mouse.up();
const lassoText = await page.locator("aside").innerText();
check("lasso selects diseases", /diseases in lasso/.test(lassoText), lassoText.split("\n")[0]);

check("no page errors", errors.length === 0, errors.join(" | "));
await browser.close();
process.exit(results.every((r) => r.ok) ? 0 : 1);
