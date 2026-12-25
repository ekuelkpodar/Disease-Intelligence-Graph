// Same-profile measurement of one app build on the disease-comparison view, for before/after comparison (M8).
// Usage: node scripts/measure_compare.mjs <distDir> <dataDir> <label> [runs] [port]
//   distDir  a built app (web/dist of the commit being measured)
//   dataDir  the data bundle both builds read (web/public/data); served under /data/, .gz files as stored
// Prints one JSON object. It records what was observed in this run and nothing else; a view whose marker never
// appears is reported as "not_rendered" with the reason, never as a time.
// What is measured, per cold load (fresh browser context, cache empty), median of `runs`:
//   transferred_bytes     encoded bytes of every response (CDP Network.loadingFinished), app and data separately
//   in_page_ms            the page's own clock: navigation start to the first frame with the marker in the document
//   ready_ms              the same moment as the test tool reports it (can lag in_page_ms by several hundred ms)
//   js_heap_mb            JS heap in use after a forced collection (CDP), once the view is ready
//   interaction_ms        from changing the first layer weight to the score text changing (when both exist)
// Vector-index timing is not part of this: the comparison view loads no index.
import { chromium } from "playwright";
import { createServer } from "node:http";
import { createReadStream, statSync } from "node:fs";
import { extname, join, normalize, resolve } from "node:path";
import { createGzip } from "node:zlib";

const [dist, data, label, runsArg, portArg] = process.argv.slice(2);
if (!dist || !data || !label) { console.error("usage: measure_compare.mjs <distDir> <dataDir> <label> [runs] [port]"); process.exit(2); }
const RUNS = Number(runsArg ?? 5), PORT = Number(portArg ?? 4199);
const DIST = resolve(dist) + "/", DATA = resolve(data) + "/";
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml",
  ".png": "image/png", ".gz": "application/octet-stream" };
const VIEWS = [
  { name: "similarity_pair", hash: "#/intelligence/similarity?a=MONDO:0004979&b=MONDO:0004975", marker: "[data-testid='fused-score']" },
  { name: "similarity_pair_related", hash: "#/intelligence/similarity?a=MONDO:0004979&b=MONDO:0011786", marker: "[data-testid='fused-score']", interact: true },
  { name: "similarity_one_disease", hash: "#/intelligence/similarity?a=MONDO:0004979", marker: "[data-testid='fused-neighbours']" },
  { name: "intelligence_overview", hash: "#/intelligence", marker: "[data-ready='1']" },
];

const server = createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const isData = url.startsWith("/data/");
  const root = isData ? DATA : DIST;
  let file = normalize(join(root, isData ? url.slice(6) : url.endsWith("/") ? url + "index.html" : url));
  if (!file.startsWith(root)) { res.writeHead(403).end(); return; }
  let st;
  try { st = statSync(file); } catch { res.writeHead(404).end("not found"); return; }
  if (st.isDirectory()) { res.writeHead(404).end("not found"); return; }
  const ext = extname(file), headers = { "Content-Type": TYPES[ext] ?? "application/octet-stream", "Cache-Control": "no-store" };
  if (!isData && [".html", ".js", ".css", ".svg", ".json"].includes(ext) && /\bgzip\b/.test(req.headers["accept-encoding"] ?? "")) {
    res.writeHead(200, { ...headers, "Content-Encoding": "gzip" });
    createReadStream(file).pipe(createGzip({ level: 6 })).pipe(res);
  } else {
    res.writeHead(200, { ...headers, "Content-Length": st.size });
    createReadStream(file).pipe(res);
  }
});
await new Promise((r) => server.listen(PORT, "127.0.0.1", r));

const median = (a) => { const s = [...a].sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : null; };
const browser = await chromium.launch(process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {});
const out = { label, runs: RUNS, viewport: "1280x800", device_scale_factor: 1, cpu_throttling: "none", network: "loopback, no throttling",
  views: {} };
for (const v of VIEWS) {
  const rows = [], errors = new Set(), outside = new Set();
  let failed = null;
  for (let r = 0; r < RUNS; r++) {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
    const page = await ctx.newPage();
    const cdp = await ctx.newCDPSession(page);
    await cdp.send("Network.enable");
    const urls = new Map();
    let app = 0, dat = 0, requests = 0;
    cdp.on("Network.requestWillBeSent", (e) => {
      urls.set(e.requestId, e.request.url);
      if (!e.request.url.startsWith(`http://127.0.0.1:${PORT}/`) && !e.request.url.startsWith("data:") && !e.request.url.startsWith("blob:")) outside.add(new URL(e.request.url).host);
    });
    cdp.on("Network.loadingFinished", (e) => {
      const u = urls.get(e.requestId) ?? "";
      requests++;
      if (u.includes("/data/")) dat += e.encodedDataLength; else app += e.encodedDataLength;
    });
    page.on("pageerror", (e) => errors.add(String(e).slice(0, 200)));
    // The page's own clock: milliseconds from navigation start to the first frame in which the marker is in the document.
    // The test tool's wait (ready_ms) can report later than this, so in_page_ms is the number to compare.
    await page.addInitScript((sel) => {
      const tick = () => { if (document.querySelector(sel)) window.__markerAt = performance.now(); else requestAnimationFrame(tick); };
      requestAnimationFrame(tick);
    }, v.marker);
    const t0 = Date.now();
    await page.goto(`http://127.0.0.1:${PORT}/${v.hash}`, { waitUntil: "commit" });
    try {
      await page.waitForSelector(v.marker, { state: "attached", timeout: 30000 });
    } catch {
      failed = `marker ${v.marker} did not appear within 30 s`;
      await ctx.close();
      break;
    }
    const ready = Date.now() - t0;
    const inPage = Math.round(await page.evaluate(() => window.__markerAt ?? -1));
    await page.waitForLoadState("networkidle").catch(() => {});
    await cdp.send("HeapProfiler.collectGarbage").catch(() => {});
    const heap = (await cdp.send("Runtime.getHeapUsage")).usedSize / 1048576;
    let interaction = null;
    const weight = page.locator("input[type='range']:not([disabled])").first();
    const score = page.locator("[data-testid='fused-score']").first();
    if (v.interact && await weight.count() && await score.count()) {
      const before = await score.textContent();
      const t1 = Date.now();
      await weight.focus();
      await page.keyboard.press("End");          // the weight goes to its maximum, so the weighted mean changes
      try {
        await page.waitForFunction((b) => document.querySelector("[data-testid='fused-score']")?.textContent !== b, before, { timeout: 5000 });
        interaction = Date.now() - t1;
      } catch { interaction = null; }
    }
    rows.push({ ready, inPage, app, dat, requests, heap, interaction });
    await ctx.close();
  }
  if (failed) { out.views[v.name] = { status: "not_rendered", reason: failed }; continue; }
  const inter = rows.map((x) => x.interaction).filter((x) => x !== null);
  out.views[v.name] = { status: "measured", url: v.hash, marker: v.marker,
    in_page_ms: { median: median(rows.map((x) => x.inPage)), min: Math.min(...rows.map((x) => x.inPage)), max: Math.max(...rows.map((x) => x.inPage)) },
    ready_ms: { median: median(rows.map((x) => x.ready)), min: Math.min(...rows.map((x) => x.ready)), max: Math.max(...rows.map((x) => x.ready)) },
    transferred_bytes: { app: median(rows.map((x) => x.app)), data: median(rows.map((x) => x.dat)), requests: median(rows.map((x) => x.requests)) },
    js_heap_mb: Number(median(rows.map((x) => x.heap)).toFixed(1)),
    interaction_ms: inter.length ? { median: median(inter), n: inter.length } : { status: "not measured", reason: "no weight control or the score did not change" },
    page_errors: [...errors], hosts_outside_the_test_server: [...outside] };
}
await browser.close();
server.close();
console.log(JSON.stringify(out, null, 1));
