import { lazy, Suspense, useEffect } from "react";
import { href, useRoute, type View } from "./lib/router";
import { Loading } from "./components/ui";

// Each view is its own chunk; heavy libraries (sigma, graphology, d3-force) load only with the
// views that need them.
const views: Record<View, React.LazyExoticComponent<() => React.JSX.Element>> = {
  hub: lazy(() => import("./views/Hub")),
  explorer: lazy(() => import("./views/Explorer")),
  diseasome: lazy(() => import("./views/Diseasome")),
  modules: lazy(() => import("./views/Modules")),
  repurposing: lazy(() => import("./views/Repurposing")),
  tissue: lazy(() => import("./views/TissueLens")),
  embedding: lazy(() => import("./views/Embedding")),
  about: lazy(() => import("./views/About")),
};

const NAV: { view: View; label: string; hint: string }[] = [
  { view: "hub", label: "Multi-omics hub", hint: "Evidence per omics layer" },
  { view: "explorer", label: "Disease explorer", hint: "Ego network + sources" },
  { view: "diseasome", label: "Diseasome map", hint: "Disease-disease networks" },
  { view: "modules", label: "Interactome modules", hint: "Modules, DIAMOnD, s_AB" },
  { view: "repurposing", label: "Drug repurposing", hint: "Proximity hypotheses" },
  { view: "tissue", label: "Tissue lens", hint: "GTEx expression" },
  { view: "embedding", label: "Embedding space", hint: "UMAP + lasso" },
  { view: "about", label: "About / Methods", hint: "Sources, licences, caveats" },
];

export default function App() {
  const route = useRoute();
  const V = views[route.view];
  useEffect(() => {
    performance.mark("dig-first-render");
    document.title = `${NAV.find((n) => n.view === route.view)?.label} · Disease Intelligence Graph`;
  }, [route.view]);
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-line px-5 py-2.5">
        <a href={href("hub")} className="text-[15px] font-semibold tracking-tight">Disease Intelligence Graph</a>
        <span className="rounded-full bg-amber-50 px-3 py-1 text-xs text-amber-900 ring-1 ring-amber-200">
          Research tool · not for clinical decision-making
        </span>
      </header>
      <div className="flex min-h-0 flex-1">
        <nav aria-label="Views" className="w-52 shrink-0 overflow-y-auto border-r border-line bg-panel p-2">
          {NAV.map((n) => (
            <a key={n.view} href={href(n.view)} aria-current={route.view === n.view ? "page" : undefined}
              className={`mb-0.5 block rounded-md px-3 py-2 text-sm ${route.view === n.view
                ? "bg-white font-medium text-ink shadow-sm ring-1 ring-line" : "text-ink2 hover:bg-white"}`}>
              {n.label}
              <span className="block text-[11px] font-normal text-ink2">{n.hint}</span>
            </a>
          ))}
        </nav>
        <main className="min-w-0 flex-1 overflow-y-auto">
          <Suspense fallback={<Loading what="view" />}>
            <V key={route.view} />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
