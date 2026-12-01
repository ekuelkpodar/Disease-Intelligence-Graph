// Hash router: every piece of view state lives in the URL (#/view?key=value), so any screen
// can be deep-linked and works on GitHub Pages without server rewrites.
import { useEffect, useState } from "react";

export const VIEWS = ["hub", "explorer", "diseasome", "modules", "repurposing", "tissue", "embedding", "about"] as const;
export type View = (typeof VIEWS)[number];

export interface Route { view: View; params: URLSearchParams }

export function parse(hash = location.hash): Route {
  const [path, q = ""] = hash.replace(/^#\/?/, "").split("?");
  const view = (VIEWS as readonly string[]).includes(path) ? (path as View) : "hub";
  return { view, params: new URLSearchParams(q) };
}

export function href(view: View, params: Record<string, string | number | undefined | null> = {}): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  // ":" is legal in a query string; keep MONDO:0004979 readable in shared links
  const q = p.toString().replace(/%3A/gi, ":").replace(/%2C/gi, ",");
  return `#/${view}${q ? "?" + q : ""}`;
}

export function go(view: View, params: Record<string, string | number | undefined | null> = {}, replace = false) {
  const h = href(view, params);
  if (replace) history.replaceState(null, "", h);
  else location.hash = h;
  if (replace) window.dispatchEvent(new HashChangeEvent("hashchange"));
}

/** Update some params of the current view, keeping the rest. */
export function setParams(update: Record<string, string | number | undefined | null>, replace = true) {
  const r = parse();
  const merged: Record<string, string | number | undefined | null> = Object.fromEntries(r.params.entries());
  Object.assign(merged, update);
  go(r.view, merged, replace);
}

export function useRoute(): Route {
  const [r, setR] = useState(parse);
  useEffect(() => {
    const on = () => setR(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return r;
}
