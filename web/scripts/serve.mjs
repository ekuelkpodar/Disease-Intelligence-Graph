// Static server for the production build with gzip, like GitHub Pages (vite preview does not compress,
// which makes load-time measurements pessimistic). Usage: node scripts/serve.mjs [port]
import { createServer } from "node:http";
import { createReadStream, statSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { createGzip } from "node:zlib";

import { resolve } from "node:path";
const ROOT = process.env.PW_DIST ? resolve(process.env.PW_DIST) + "/" : new URL("../dist/", import.meta.url).pathname;
const PORT = Number(process.argv[2] ?? process.env.PORT ?? 4174);
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".svg": "image/svg+xml", ".png": "image/png", ".bin": "application/octet-stream", ".ico": "image/x-icon" };
const COMPRESS = new Set([".html", ".js", ".css", ".json", ".svg", ".bin"]);

createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  let file = normalize(join(ROOT, url.endsWith("/") ? url + "index.html" : url));
  if (!file.startsWith(ROOT)) { res.writeHead(403).end(); return; }
  let st;
  try { st = statSync(file); } catch { res.writeHead(404).end("not found"); return; }
  if (st.isDirectory()) { file = join(file, "index.html"); }
  const ext = extname(file);
  const headers = { "Content-Type": TYPES[ext] ?? "application/octet-stream",
    "Cache-Control": ext === ".html" ? "no-cache" : "public, max-age=600" };
  if (COMPRESS.has(ext) && /\bgzip\b/.test(req.headers["accept-encoding"] ?? "")) {
    res.writeHead(200, { ...headers, "Content-Encoding": "gzip", Vary: "Accept-Encoding" });
    createReadStream(file).pipe(createGzip({ level: 6 })).pipe(res);
  } else {
    res.writeHead(200, { ...headers, "Content-Length": statSync(file).size });
    createReadStream(file).pipe(res);
  }
}).listen(PORT, () => console.log(`serving dist on http://localhost:${PORT}/`));
