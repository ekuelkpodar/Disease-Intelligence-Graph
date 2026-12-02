import { lazy, Suspense, useEffect, useState } from "react";
import { EvidenceLegend } from "./components/EvidenceLegend";
import { CommandPalette } from "./components/Search";
import { Loading } from "./components/ui";
import { entityHref, href, useRoute, type Page } from "./lib/router";
import { useTrail } from "./lib/trail";

// Each page is its own chunk; heavy libraries (sigma, graphology) load only with the pages that use them.
const pages: Record<Page, React.LazyExoticComponent<() => React.JSX.Element>> = {
  home: lazy(() => import("./pages/Home")),
  disease: lazy(() => import("./pages/Disease")),
  gene: lazy(() => import("./pages/Gene")),
  drug: lazy(() => import("./pages/Drug")),
  phenotype: lazy(() => import("./pages/Phenotype")),
  pathway: lazy(() => import("./pages/Pathway")),
  compare: lazy(() => import("./pages/Compare")),
  map: lazy(() => import("./pages/Map")),
  hypotheses: lazy(() => import("./pages/Hypotheses")),
  methods: lazy(() => import("./pages/Methods")),
  tools: lazy(() => import("./pages/Tools")),
  builder: lazy(() => import("./pages/Builder")),
  sandbox: lazy(() => import("./pages/Sandbox")),
  foods: lazy(() => import("./pages/Foodome")),
  attention: lazy(() => import("./pages/Attention")),
};

const NAV: { page: Page; label: string }[] = [
  { page: "compare", label: "Compare" }, { page: "map", label: "Map" },
  { page: "hypotheses", label: "Hypotheses" }, { page: "tools", label: "Tools" }, { page: "methods", label: "Methods" },
];

const TOOLS: Page[] = ["builder", "sandbox", "foods", "attention"];

function Trail({ current }: { current: string | null }) {
  const t = useTrail().filter((c) => c.id !== current);
  if (!t.length) return null;
  return (
    <nav aria-label="Recently visited" className="flex min-w-0 items-center gap-1 overflow-x-auto whitespace-nowrap border-b border-line bg-panel px-4 py-1 text-xs text-ink2 sm:px-5">
      <span className="shrink-0">Recent:</span>
      {t.slice(-5).map((c, i) => (
        <span key={c.id} className="shrink-0">{i > 0 && <span aria-hidden> › </span>}<a className="hover:text-accent hover:underline" href={entityHref(c.id)}>{c.name}</a></span>
      ))}
    </nav>
  );
}

export default function App() {
  const route = useRoute();
  const P = pages[route.page];
  const [menu, setMenu] = useState(false);
  useEffect(() => { setMenu(false); window.scrollTo(0, 0); }, [route.page, route.id]);
  const entityPage = ["disease", "gene", "drug", "phenotype", "pathway"].includes(route.page);
  return (
    <div className="flex min-h-full flex-col">
      <a href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2">
        Skip to content</a>
      <header className="sticky top-0 z-40 border-b border-line bg-white/95 backdrop-blur">
        <div className="flex items-center gap-3 px-4 py-2 sm:px-5">
          <a href={href("home")} className="shrink-0 text-[15px] font-semibold tracking-tight">Disease Intelligence Graph</a>
          <nav aria-label="Tools" className="ml-2 hidden items-center gap-1 md:flex">
            {NAV.map((n) => (
              <a key={n.page} href={href(n.page)} aria-current={route.page === n.page || (n.page === "tools" && TOOLS.includes(route.page)) ? "page" : undefined}
                className={`rounded-md px-2.5 py-1 text-sm ${route.page === n.page || (n.page === "tools" && TOOLS.includes(route.page)) ? "bg-panel font-medium text-ink" : "text-ink2 hover:text-ink"}`}>{n.label}</a>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <CommandPalette />
            <span className="hidden rounded-full bg-amber-50 px-3 py-1 text-xs text-amber-900 ring-1 ring-amber-200 lg:inline">
              Research tool · not for clinical decision-making</span>
            <button type="button" className="rounded border border-line px-2.5 py-1 text-sm md:hidden" aria-expanded={menu}
              aria-controls="mobile-nav" onClick={() => setMenu(!menu)}>Menu</button>
          </div>
        </div>
        {menu && (
          <nav id="mobile-nav" aria-label="Tools" className="grid gap-1 border-t border-line px-4 py-2 md:hidden">
            <a href={href("home")} className="py-1.5 text-sm">Home & search</a>
            {NAV.map((n) => <a key={n.page} href={href(n.page)} className="py-1.5 text-sm">{n.label}</a>)}
            <span className="py-1 text-xs text-amber-900">Research tool · not for clinical decision-making</span>
          </nav>
        )}
      </header>
      <Trail current={route.id} />
      <main id="main" tabIndex={-1} className="min-h-screen min-w-0 flex-1 outline-none">
        <Suspense fallback={<Loading what="page" />}>
          <P key={route.page + (route.id ?? "")} />
        </Suspense>
      </main>
      {entityPage && <EvidenceLegend />}
      <footer className="border-t border-line px-5 py-3 text-xs text-ink2">
        Disease Intelligence Graph · a research tool, not for clinical decision-making · every number comes from the
        build reports · <a className="link" href={href("methods")}>Methods, sources & licences</a>
      </footer>
    </div>
  );
}
