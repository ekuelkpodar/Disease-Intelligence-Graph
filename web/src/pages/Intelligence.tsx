// v4 Biomedical Intelligence section (static mode). One lazy chunk; the sub-view is the route id:
//   #/intelligence, #/intelligence/atlas, /similarity, /concordance, /search, /evaluation, /registry, /workspace
// Everything is read from the precomputed v4/*.json.gz files (dig/web_v4.py). No model runs in the browser.
import { useEffect } from "react";
import { Empty, ErrorBox, Loading, useAsync } from "../components/ui";
import { href, useRoute } from "../lib/router";
import { v4Registry } from "../lib/v4";
import Atlas from "./intelligence/Atlas";
import { VIEWS } from "./intelligence/common";
import Concordance from "./intelligence/Concordance";
import Evaluation from "./intelligence/Evaluation";
import Hub from "./intelligence/Hub";
import Registry from "./intelligence/Registry";
import SemanticSearch from "./intelligence/SemanticSearch";
import Similarity from "./intelligence/Similarity";
import Workspace from "./intelligence/Workspace";

export default function Intelligence() {
  const { id } = useRoute();
  const view = VIEWS.find((v) => v.id === id);
  useEffect(() => { document.title = `${view && view.id ? view.label + " · " : ""}Biomedical Intelligence · Disease Intelligence Graph`; }, [view]);
  const { data: reg, error, retry } = useAsync(v4Registry, []);
  return (
    <div className="mx-auto max-w-6xl px-4 pb-16 pt-6 sm:px-5">
      <p className="text-xs uppercase tracking-wide text-ink2"><a className="link" href={href("intelligence")}>Biomedical Intelligence</a></p>
      <h1 className="text-2xl font-semibold tracking-tight">{view && view.id ? view.label : "Biomedical Intelligence"}</h1>
      <nav aria-label="Biomedical Intelligence views" className="mt-3 flex gap-1 overflow-x-auto whitespace-nowrap border-b border-line pb-2 text-sm">
        {VIEWS.map((v) => (
          <a key={v.id ?? "hub"} href={href("intelligence", v.id)} aria-current={v.id === id ? "page" : undefined}
            className={`rounded-full px-3 py-1.5 ${v.id === id ? "bg-ink font-medium text-white" : "text-ink2 hover:bg-panel hover:text-ink"}`}>{v.label}</a>
        ))}
      </nav>
      {error ? <div className="mt-4"><ErrorBox error={error} retry={retry} what="the Biomedical Intelligence section" /></div>
        : !reg ? <Loading what="the model and layer registry" />
        : (
          <>
            {reg.synthetic && (
              <div role="note" data-testid="synthetic-banner" className="mt-3 rounded-lg border-2 border-amber-400 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-950">
                Synthetic demonstration data — not real biomedical results. The diseases, scores and benchmark numbers on these pages are invented test fixtures.
              </div>
            )}
            <div className="mt-4">
              {!view ? <div data-ready="1"><Empty action={<a className="link" href={href("intelligence")}>Go to the overview →</a>}>There is no view called “{id}” in this section.</Empty></div>
                : view.id === null ? <Hub reg={reg} />
                : view.id === "atlas" ? <Atlas reg={reg} />
                : view.id === "similarity" ? <Similarity reg={reg} />
                : view.id === "concordance" ? <Concordance reg={reg} />
                : view.id === "search" ? <SemanticSearch reg={reg} />
                : view.id === "evaluation" ? <Evaluation reg={reg} />
                : view.id === "registry" ? <Registry reg={reg} />
                : <Workspace />}
            </div>
          </>
        )}
    </div>
  );
}
