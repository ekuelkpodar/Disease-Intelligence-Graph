import { BrainCircuit, FlaskConical, GitCompareArrows, Lightbulb, Map as MapIcon, Menu, Wrench, X, type LucideIcon } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { EvidenceLegend } from "./components/EvidenceLegend";
import { PinTray } from "./components/PinTray";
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
  lifecourse: lazy(() => import("./pages/LifeCourse")),
  intelligence: lazy(() => import("./pages/Intelligence")),
  evidence: lazy(() => import("./pages/Evidence")),
};

const NAV: { page: Page; label: string; icon: LucideIcon }[] = [
  { page: "compare", label: "Compare", icon: GitCompareArrows }, { page: "map", label: "Map", icon: MapIcon },
  { page: "hypotheses", label: "Hypotheses", icon: Lightbulb }, { page: "intelligence", label: "Intelligence", icon: BrainCircuit },
  { page: "tools", label: "Tools", icon: Wrench },
  { page: "methods", label: "Methods", icon: FlaskConical },
];

/** Three stacked layers: the mark of the app, drawn inline so it costs no request. */
const Logo = () => (
  <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden className="shrink-0">
    <rect width="26" height="26" rx="7" fill="#16181d" />
    <ellipse cx="13" cy="17.5" rx="8" ry="3" fill="#00b894" opacity="0.95" />
    <ellipse cx="13" cy="13" rx="8" ry="3" fill="#f2a600" opacity="0.95" />
    <ellipse cx="13" cy="8.5" rx="8" ry="3" fill="#519ced" />
    <line x1="13" y1="6" x2="13" y2="20" stroke="#ffffff" strokeWidth="1.4" strokeLinecap="round" />
  </svg>
);

const TOOLS: Page[] = ["builder", "sandbox", "foods", "attention", "lifecourse"];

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
      <header className="sticky top-0 z-40 border-b border-line bg-white/85 backdrop-blur-md">
        <div className="mx-auto flex h-[52px] max-w-[1600px] items-center gap-3 px-4 sm:px-5">
          <a href={href("home")} className="flex shrink-0 items-center gap-2 text-[15px] font-semibold tracking-tight">
            <Logo /><span className="hidden min-[420px]:inline">Disease Intelligence Graph</span><span className="sr-only min-[420px]:hidden">Disease Intelligence Graph</span><span aria-hidden className="min-[420px]:hidden">DIG</span></a>
          <nav aria-label="Tools" className="ml-3 hidden items-center gap-0.5 lg:flex">
            {NAV.map((n) => {
              const on = route.page === n.page || (n.page === "tools" && TOOLS.includes(route.page));
              return (
                <a key={n.page} href={href(n.page)} aria-current={on ? "page" : undefined}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm transition-colors ${on ? "bg-ink font-medium text-white" : "text-ink2 hover:bg-panel hover:text-ink"}`}>
                  <n.icon size={15} aria-hidden strokeWidth={on ? 2.2 : 1.8} />{n.label}</a>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <CommandPalette />
            <span className="hidden rounded-full bg-amber-50 px-3 py-1 text-xs text-amber-900 ring-1 ring-amber-200 xl:inline">
              Research tool · not for clinical decision-making</span>
            <button type="button" className="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1.5 text-sm lg:hidden" aria-expanded={menu}
              aria-controls="mobile-nav" onClick={() => setMenu(!menu)}>{menu ? <X size={15} aria-hidden /> : <Menu size={15} aria-hidden />}Menu</button>
          </div>
        </div>
        {menu && (
          <nav id="mobile-nav" aria-label="Tools" className="grid gap-0.5 border-t border-line px-3 py-2 lg:hidden">
            <a href={href("home")} className="rounded-lg px-2 py-2 text-sm hover:bg-panel">Home & search</a>
            {NAV.map((n) => <a key={n.page} href={href(n.page)} className="flex items-center gap-2 rounded-lg px-2 py-2 text-sm hover:bg-panel"><n.icon size={15} aria-hidden />{n.label}</a>)}
            <span className="px-2 py-1 text-xs text-amber-900">Research tool · not for clinical decision-making</span>
          </nav>
        )}
      </header>
      <Trail current={route.id} />
      <main id="main" tabIndex={-1} className="min-h-screen min-w-0 flex-1 outline-none">
        <Suspense fallback={<Loading what="page" />}>
          <div key={route.page + (route.id ?? "")} className="page-enter"><P /></div>
        </Suspense>
      </main>
      {entityPage && <EvidenceLegend />}
      <PinTray />
      <footer className="border-t border-line bg-panel/60 text-xs text-ink2">
        <div className="mx-auto flex max-w-[80rem] flex-wrap items-start justify-between gap-x-10 gap-y-4 px-4 py-6 sm:px-5">
          <div className="max-w-md">
            <p className="text-sm font-semibold text-ink">Disease Intelligence Graph</p>
            <p className="mt-1 leading-relaxed">A research tool, not for clinical decision-making. Every number comes from the build reports,
              and every link keeps its source and evidence type.</p>
          </div>
          <nav aria-label="Footer" className="flex flex-wrap gap-x-5 gap-y-2">
            <a className="link" href={href("methods")}>Methods, sources &amp; licences</a>
            <a className="link" href={href("hypotheses")}>Hypotheses</a>
            <a className="link" href={href("tools")}>Tools</a>
            <a className="link" href={href("intelligence")}>Intelligence</a>
          </nav>
        </div>
      </footer>
    </div>
  );
}
