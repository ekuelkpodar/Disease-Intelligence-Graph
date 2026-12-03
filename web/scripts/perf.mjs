// Load-time measurement + screenshots for every page, against the production build served with gzip.
// Usage: npm run build && npm run serve &  then  node scripts/perf.mjs [outDir]
// Writes ../reports/web_performance.json. Timings are cold loads (fresh browser context each).
import { chromium } from "playwright";
import { mkdirSync, writeFileSync } from "node:fs";

const BASE = process.env.DIG_URL ?? "http://localhost:4174/";
const OUT = process.argv[2] ?? "../reports/figures/app";
mkdirSync(OUT, { recursive: true });

const VIEWS = [
  ["home", "#/"],
  ["disease", "#/disease/MONDO:0004975"],
  ["disease-genes", "#/disease/MONDO:0004975?tab=genes"],
  ["disease-treatments", "#/disease/MONDO:0015924?tab=treatments&why=CHEMBL491473"],
  ["gene", "#/gene/ENSG00000130203"],
  ["drug", "#/drug/CHEMBL1431?tab=proximity"],
  ["compare", "#/compare?ids=MONDO:0004979,MONDO:0005011"],
  ["map", "#/map"],
  ["map-close", "#/map?focus=MONDO:0004975"],
  ["map-genes-backbone", "#/map?layer=genes&alpha=0.2"],
  ["map-comorbidity", "#/map?layer=comorbidity&alpha=0.5"],
  ["map-multiplex", "#/map?layer=multiplex"],
  ["map-fibrosis", "#/map?overlay=fibrosis&only=1"],
  ["map-nongenetic", "#/map?overlay=nonGenetic"],
  ["hypotheses", "#/hypotheses"],
  ["hypotheses-signed", "#/hypotheses?tab=repurposing&why=CHEMBL900%7CMONDO%3A0037871"],
  ["methods", "#/methods"],
  ["tools", "#/tools"],
  ["builder", "#/builder"],
  ["sandbox", "#/sandbox"],
  ["foods", "#/foods"],
  ["attention", "#/attention"],
  ["disease-comorbidity", "#/disease/MONDO:0005148?tab=comorbidity"],
  ["disease-cells", "#/disease/MONDO:0004975?tab=cells"],
  ["drug-safety", "#/drug/CHEMBL248702?tab=safety"],
  ["drug-targets", "#/drug/CHEMBL491473?tab=targets"],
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
  measured: new Date().toISOString(), base: BASE, mode: "scripts/serve.mjs (production build, gzip), cold context per page",
  note: "data_rendered = until the view marks data-ready; full_load = network idle", views: results }, null, 2));
