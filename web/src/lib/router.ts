// Hash router. Every piece of page state lives in the URL, so any screen can be shared and works on GitHub
// Pages without server rewrites.  #/<page>[/<id>][?key=value...]
//   #/                         home
//   #/disease/MONDO:0004979    entity pages: disease, gene, drug, phenotype, pathway
//   #/compare?ids=a,b          cross-cutting tools: compare, map, hypotheses, methods
//   #/lifecourse?c=3&code=G20  life-course view: selected community and ICD-10 code
//   #/intelligence[/<view>]    v4 Biomedical Intelligence section; the sub-view (atlas, similarity, concordance,
//                              search, evaluation, registry, workspace) is the route id
// v1 links (#/explorer?d=..., #/modules?a=..., ...) are redirected to their v2 equivalents.
import { useEffect, useState } from "react";

export const ENTITY_PAGES = ["disease", "gene", "drug", "phenotype", "pathway"] as const;
export const TOOL_PAGES = ["compare", "map", "hypotheses", "methods", "tools", "builder", "sandbox", "foods", "attention", "lifecourse", "evidence"] as const;
export type EntityPage = (typeof ENTITY_PAGES)[number];
export type Page = "home" | EntityPage | (typeof TOOL_PAGES)[number] | "intelligence";

export interface Route { page: Page; id: string | null; params: URLSearchParams }

type Params = Record<string, string | number | undefined | null>;

/** Which entity page a CURIE belongs to. */
export function pageOf(id: string): EntityPage {
  if (id.startsWith("MONDO:")) return "disease";
  if (id.startsWith("ENSG")) return "gene";
  if (id.startsWith("CHEMBL")) return "drug";
  if (id.startsWith("HP:")) return "phenotype";
  return "pathway";
}

function legacy(path: string, q: URLSearchParams): string | null {
  const d = q.get("d") ?? q.get("a");
  switch (path) {
    case "hub": case "explorer": return `#/disease/${d ?? "MONDO:0004979"}`;
    case "modules": return q.get("b") && d ? `#/compare?ids=${d},${q.get("b")}` : `#/disease/${d ?? "MONDO:0004979"}?tab=genes`;
    case "repurposing": return "#/hypotheses";
    case "tissue": return d ? `#/disease/${d}?tab=cells` : "#/map";
    case "diseasome": return `#/map?layer=${["drugs", "symptoms"].includes(q.get("layer") ?? "") ? q.get("layer") : "genes"}`;
    case "embedding": return "#/map";
    case "about": return "#/methods";
    default: return null;
  }
}

export function parse(hash = location.hash): Route {
  // a second "#" is an in-page anchor (#/methods#moduleZ), not part of the route
  const [path, q = ""] = hash.replace(/^#\/?/, "").split("#")[0].split("?");
  const params = new URLSearchParams(q);
  const [head, ...rest] = path.split("/");
  const id = rest.length ? decodeURIComponent(rest.join("/")) : null;
  if ((ENTITY_PAGES as readonly string[]).includes(head) && id) return { page: head as EntityPage, id, params };
  if (head === "intelligence") return { page: "intelligence", id, params };
  if ((TOOL_PAGES as readonly string[]).includes(head)) return { page: head as Page, id: null, params };
  return { page: "home", id: null, params };
}

/** Rewrite v1 hashes in place (replaceState) so back/forward history stays clean. */
export function redirectLegacy(): void {
  const [path, q = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const to = legacy(path.split("/")[0], new URLSearchParams(q));
  if (to) history.replaceState(null, "", to);
}

function query(params: Params): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  // ":" and "," are legal in a query string; keep MONDO:0004979 readable in shared links
  const s = p.toString().replace(/%3A/gi, ":").replace(/%2C/gi, ",");
  return s ? "?" + s : "";
}

export function href(page: Page, id?: string | null, params: Params = {}): string {
  if (page === "home") return "#/" + query(params);
  return `#/${page}${id ? "/" + id : ""}${query(params)}`;
}

/** Link to any entity by CURIE. */
export const entityHref = (id: string, params: Params = {}) => href(pageOf(id), id, params);

export function go(to: string, replace = false) {
  if (replace) {
    history.replaceState(null, "", to);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  } else location.hash = to;
}

/** Update some params of the current route, keeping the rest. */
export function setParams(update: Params, replace = true) {
  const r = parse();
  const merged: Params = Object.fromEntries(r.params.entries());
  Object.assign(merged, update);
  go(href(r.page, r.id, merged), replace);
}

export function useRoute(): Route {
  const [r, setR] = useState(() => { redirectLegacy(); return parse(); });
  useEffect(() => {
    const on = () => { redirectLegacy(); setR(parse()); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return r;
}
