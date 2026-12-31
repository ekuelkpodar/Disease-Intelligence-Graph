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
  // v3 views (added 2026-12-04, never measured: each needs the bundle from `make web`). The third element is a
  // marker the view itself must show; where the page wrapper is ready before a lazy chunk has drawn,
  // view_rendered_ms (not data_rendered_ms) is the number to hold against the budget.
  ["disease-glance", "#/disease/MONDO:0004975", "[data-testid='glance']"],
  ["disease-walkthrough", "#/disease/MONDO:0004979?tab=walkthrough", "[data-testid='walkthrough']"],
  ["disease-pathway-map", "#/disease/MONDO:0004979?tab=genes", "[data-testid='enrichment-map']"],
  ["disease-layer", "#/disease/MONDO:0004975?layer=genes", "[data-testid='layer-stack']"],
  ["gene-layers", "#/gene/ENSG00000130203?tab=layers", "[data-testid='layer-stack']"],
  ["drug-layers", "#/drug/CHEMBL1431?tab=layers", "[data-testid='layer-stack']"],
  // consent notice only: the script never clicks it, so no third-party request is made
  ["gene-structure", "#/gene/ENSG00000130203?tab=structure", "[data-testid='structure-consent']"],
  ["lifecourse", "#/lifecourse"],
  ["lifecourse-code", "#/lifecourse?code=E11", "[data-testid='code-detail']"],
  ["hypotheses-novelty", "#/hypotheses?tab=repurposing", "[data-testid='novelty']"],
  // v4 Intelligence section (needs make v4-web). Not measured through this script yet.
  ["v4-hub", "#/intelligence"],
  ["v4-atlas", "#/intelligence/atlas"],
  ["v4-similarity", "#/intelligence/similarity?a=MONDO:0009061"],
  ["v4-pair", "#/intelligence/similarity?a=MONDO:0009061&b=MONDO:0005413"],
  ["v4-concordance", "#/intelligence/concordance"],
  ["v4-evaluation", "#/intelligence/evaluation"],
  // Milestones M1 to M8 (2026-12). Not measured on the full bundle yet; the pair view's before/after on the v4 files
  // alone is in reports/web_performance_comparison.json (scripts/measure_compare.mjs).
  ["v4-pair-why", "#/intelligence/similarity?a=MONDO:0004979&b=MONDO:0011786&why=1", "[data-testid='why-related'][data-state='ready']"],
  ["v4-sensitivity", "#/intelligence/sensitivity", "[data-testid='leave-one-out']"],
  ["v4-sensitivity-one", "#/intelligence/sensitivity?d=MONDO:0004979", "[data-testid='one-result']"],
  ["v4-answer", "#/intelligence/answer?q=how%20are%20asthma%20and%20Alzheimer%20disease%20related%3F", "[data-testid='answer-record']"],
  ["v4-guide", "#/intelligence?for=investigate", "[data-testid='guided-comparison']"],
  ["v4-workspace", "#/intelligence/workspace"],
  ["attention-gaps", "#/attention", "[data-gaps-ready='1']"],
  ["hypothesis-dossier", "#/hypotheses?tab=repurposing", "[data-testid='dossier-button']"],
  ["evidence", "#/evidence"],
];
const BUDGET_MS = 1000;   // docs/v3_plan.md: data rendered within 1,000 ms for every view

// PW_CHROMIUM_PATH: an already-installed Chromium, as in playwright.config.ts and measure_compare.mjs
const browser = await chromium.launch(process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {});
const results = {};
for (const [name, hash, marker] of VIEWS) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  // A data file the build does not carry (an older bundle, or an optional file) is answered 404 and the view says so:
  // that is recorded as missing_data, not as an error. Any other failed request or console error is an error.
  const missing = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("response", (r) => { if (r.status() === 404 && r.url().includes("/data/")) missing.push(r.url().split("/data/")[1]); });
  page.on("console", (m) => { if (m.type() === "error" && !(/status of 404/.test(m.text()) && m.location().url.includes("/data/"))) errors.push(m.text()); });
  const t0 = Date.now();
  await page.goto(BASE + hash, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("[data-ready='1']", { timeout: 60000 }).catch(() => errors.push("data-ready timeout"));
  const ready = Date.now() - t0;
  let view = null;
  if (marker) {
    await page.waitForSelector(marker, { timeout: 30000 }).then(() => { view = Date.now() - t0; })
      .catch(() => errors.push(`marker not shown: ${marker}`));
  }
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
    ...(marker ? { marker, view_rendered_ms: view } : {}), full_load_ms: full, bytes_decoded: bytes, data_files: dataFiles, missing_data: missing, errors };
  console.log(name, JSON.stringify(results[name]));
  await ctx.close();
}
await browser.close();
const overBudget = Object.entries(results)
  .filter(([, r]) => Math.max(r.data_rendered_ms, r.view_rendered_ms ?? 0) > BUDGET_MS || r.errors.length).map(([n]) => n);
console.log(overBudget.length ? `over budget or with errors: ${overBudget.join(", ")}` : `all ${VIEWS.length} views within ${BUDGET_MS} ms`);
// PERF_OUT and PERF_NOTE: write a measurement taken somewhere other than the data machine to its own file, with a
// line saying where and on what data, instead of over the record in reports/web_performance.json.
writeFileSync(process.env.PERF_OUT ?? "../reports/web_performance.json", JSON.stringify({
  ...(process.env.PERF_NOTE ? { context: process.env.PERF_NOTE } : {}),
  measured: new Date().toISOString(), base: BASE, mode: "scripts/serve.mjs (production build, gzip), cold context per page",
  note: "data_rendered = until the view marks data-ready; full_load = network idle; view_rendered = until the view's own marker is shown",
  budget_ms: BUDGET_MS, over_budget_or_errors: overBudget, views: results }, null, 2));
