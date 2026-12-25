// v4 Biomedical Intelligence section (static mode). One lazy chunk; the sub-view is the route id:
//   #/intelligence, #/intelligence/atlas, /similarity, /concordance, /search, /evaluation, /registry, /sensitivity, /answer, /workspace
// Everything is read from the precomputed v4/*.json.gz files (dig/web_v4.py). No model runs in the browser.
import { useEffect, useRef } from "react";
import { Empty, ErrorBox, Loading, useAsync } from "../components/ui";
import { href, useRoute } from "../lib/router";
import { v4Registry } from "../lib/v4";
import Answer, { ANSWER_VIEW } from "./intelligence/Answer";
import Atlas from "./intelligence/Atlas";
import { VIEWS } from "./intelligence/common";
import Concordance from "./intelligence/Concordance";
import Evaluation from "./intelligence/Evaluation";
import Hub from "./intelligence/Hub";
import Registry from "./intelligence/Registry";
import SemanticSearch from "./intelligence/SemanticSearch";
import Sensitivity, { SENSITIVITY_VIEW } from "./intelligence/Sensitivity";
import Similarity from "./intelligence/Similarity";
import Workspace from "./intelligence/Workspace";

// the shared list, with the overlap and sensitivity view placed before the workspace
const NAV = [...VIEWS.filter((v) => v.id !== "workspace"), SENSITIVITY_VIEW, ANSWER_VIEW, ...VIEWS.filter((v) => v.id === "workspace")];

export default function Intelligence() {
  const { id } = useRoute();
  const view = NAV.find((v) => v.id === id);
  useEffect(() => { document.title = `${view && view.id ? view.label + " · " : ""}Biomedical Intelligence · Disease Intelligence Graph`; }, [view]);
  const { data: reg, error, retry } = useAsync(v4Registry, []);
  // on a phone the row of views scrolls sideways: keep the current one in sight
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = nav.current, on = el?.querySelector<HTMLElement>("[aria-current='page']");
    if (el && on && el.scrollWidth > el.clientWidth) el.scrollLeft = Math.max(0, on.offsetLeft - el.offsetLeft - 16);
  }, [id]);
  return (
    <div className="page">
      {view?.id !== null && <p className="text-xs uppercase tracking-wide text-ink2"><a className="link" href={href("intelligence")}>Biomedical Intelligence</a></p>}
      <h1 className="text-2xl font-semibold tracking-tight">{view && view.id ? view.label : "Biomedical Intelligence"}</h1>
      {view && view.id && <p className="mt-1 max-w-3xl text-sm text-ink2">{view.what}</p>}
      <div className="subnav-wrap mt-3 border-b border-line">
        <nav ref={nav} aria-label="Biomedical Intelligence views" className="subnav flex gap-1 overflow-x-auto whitespace-nowrap pb-2 text-sm lg:flex-wrap lg:overflow-visible">
          {NAV.map((v) => (
            <a key={v.id ?? "hub"} href={href("intelligence", v.id)} aria-current={v.id === id ? "page" : undefined}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 transition-colors ${v.id === id ? "bg-ink font-medium text-white" : "text-ink2 hover:bg-panel hover:text-ink"}`}>
              <v.icon size={14} aria-hidden />{v.label}</a>
          ))}
        </nav>
      </div>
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
                : view.id === "sensitivity" ? <Sensitivity reg={reg} />
                : view.id === "answer" ? <Answer reg={reg} />
                : <Workspace reg={reg} />}
            </div>
          </>
        )}
    </div>
  );
}
