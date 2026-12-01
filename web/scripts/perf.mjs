// Load-time measurement + screenshots for every view, against the production build.
// Usage: npm run build && npm run preview &  then  node scripts/perf.mjs [outDir]
// Writes ../reports/web_performance.json. Timings are cold loads (fresh browser context each).
import { chromium } from "playwright";
import { mkdirSync, writeFileSync } from "node:fs";

const BASE = process.env.DIG_URL ?? "http://localhost:4173/";
const OUT = process.argv[2] ?? "../reports/figures/app";
mkdirSync(OUT, { recursive: true });

const VIEWS = [
  ["hub", "#/hub?d=MONDO:0004979&layer=genomics"],
  ["explorer", "#/explorer?d=MONDO:0009061"],
  ["diseasome", "#/diseasome?layer=genes"],
  ["modules", "#/modules?a=MONDO:0004979&b=MONDO:0005011"],
  ["repurposing", "#/repurposing?maxTargets=5"],
  ["tissue", "#/tissue"],
  ["embedding", "#/embedding"],
  ["about", "#/about"],
];

const browser = await chromium.launch();
const results = {};
for (const [name, hash] of VIEWS) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  const t0 = Date.now();
  await page.goto(BASE + hash, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("[data-ready='1']", { timeout: 60000 }).catch(() => errors.push("data-ready timeout"));
  const ready = Date.now() - t0;
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(400);
  const full = Date.now() - t0;
  const fcp = await page.evaluate(() => performance.getEntriesByName("first-contentful-paint")[0]?.startTime ?? null);
  // Resource Timing: decoded (uncompressed) bytes of every fetched file, data files separately
  const res = await page.evaluate(() => performance.getEntriesByType("resource").map((r) => ({
    name: r.name, decoded: r.decodedBodySize })));
  const bytes = res.reduce((a, r) => a + r.decoded, 0);
  const dataFiles = res.filter((r) => r.name.includes("/data/")).map((r) => r.name.split("/data/")[1]);
  await page.screenshot({ path: `${OUT}/${name}.png` });
  results[name] = { url: hash, first_contentful_paint_ms: fcp && Math.round(fcp), data_rendered_ms: ready,
    full_load_ms: full, bytes_decoded: bytes, data_files: dataFiles, errors };
  console.log(name, JSON.stringify(results[name]));
  await ctx.close();
}
await browser.close();
writeFileSync("../reports/web_performance.json", JSON.stringify({
  measured: new Date().toISOString(), base: BASE, mode: "vite preview (production build), cold context per view",
  note: "data_rendered = until the view marks data-ready; full_load = network idle", views: results }, null, 2));
