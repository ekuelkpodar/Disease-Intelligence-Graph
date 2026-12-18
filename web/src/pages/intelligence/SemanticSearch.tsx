// Semantic search. Static mode cannot embed a query (no model in the browser): the query is matched against disease
// names, and "more like this" reads the neighbour lists computed at build time. With VITE_API_BASE set, the
// deployment's own backend is also asked, after the reader submits, and its results are shown with their basis.
import { useEffect, useState } from "react";
import { Empty, ErrorBox, Loading, Panel, Pill, useAsync } from "../../components/ui";
import { neighboursOf } from "../../lib/multiplex";
import { entityHref, href, setParams, useRoute } from "../../lib/router";
import { API_BASE, apiSearch, isSemantic, matchDiseases, v4Diseases, v4Layer, type ApiSearch } from "../../lib/v4";
import { catOf, LayerEvidence, Note, num, rowOfId, SaveButton, type ViewProps, Examples, exampleRows } from "./common";

export default function SemanticSearch({ reg }: ViewProps) {
  const { params } = useRoute();
  const q = params.get("q") ?? "";
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]);
  const dis = useAsync(v4Diseases, []);
  const d = dis.data;
  const hits = d && q ? matchDiseases(d, q, 20) : [];
  const like = d ? (rowOfId(d, params.get("like")) >= 0 ? rowOfId(d, params.get("like")) : hits[0] ?? -1) : -1;
  const keys = reg.layers.map((l) => l.key);
  const lay = useAsync(() => (like >= 0 ? Promise.all(keys.map(v4Layer)) : Promise.resolve(null)), [like >= 0, keys.join(",")]);
  const [api, setApi] = useState<{ q: string; data: ApiSearch | null; error: string | null } | null>(null);
  useEffect(() => {
    if (!API_BASE || !q) { setApi(null); return; }
    let live = true;
    setApi({ q, data: null, error: null });
    apiSearch(q).then((data) => live && setApi({ q, data, error: null })).catch((e: unknown) => live && setApi({ q, data: null, error: String(e) }));
    return () => { live = false; };
  }, [q]);

  if (dis.error) return <ErrorBox error={dis.error} retry={dis.retry} what="the disease list" />;
  if (!d) return <Loading what="the disease list" />;
  return (
    <div data-ready="1" className="space-y-4">
      <Note>
        <span data-testid="search-mode"><strong>{API_BASE ? "Backend mode." : "Static mode."}</strong>{" "}
          {API_BASE ? "Your query is matched by name here and also sent to this deployment's own search backend, which embeds it and returns results with the reason for each. Nothing is sent anywhere else."
            : "No model runs in your browser, so a free-text query cannot be embedded here: it is matched against disease names. “More like this” then uses similarity computed when the site was built."}</span>
      </Note>
      <form role="search" className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); setParams({ q: text.trim() || null, like: null }, false); }}>
        <label className="min-w-0 flex-1 text-xs font-medium text-ink2">Search diseases
          <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. cardiomyopathy, or MONDO:0005015"
            className="mt-1 block w-full rounded-lg border border-ink2/40 bg-white px-3 py-2 text-sm font-normal text-ink outline-none focus:border-accent focus:ring-4 focus:ring-accent/15" />
        </label>
        <button type="submit" className="rounded-lg bg-ink px-4 py-2 text-sm font-medium text-white">Search</button>
        {q && <SaveButton item={{ id: `search:${q}`, kind: "search", title: `Search: ${q}`, href: href("intelligence", "search", { q }) }} />}
      </form>
      {!q ? <Empty>Type a disease name, or part of one, and press Search.
        <Examples label="or try" items={exampleRows(d, () => true).map((r) => ({ text: d.names[r], onPick: () => { setText(d.names[r]); setParams({ q: d.names[r], like: null }, false); } }))} /></Empty> : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel title={`Name matches for “${q}”`} subtitle="Basis: the words of your query appear in the disease name, or the identifier matches.">
            {!hits.length ? <div className="p-3"><Empty>No disease name contains “{q}”. {API_BASE ? "" : "Static mode cannot search by meaning; try another word or a MONDO identifier."}</Empty></div> : (
              <ol className="divide-y divide-line text-sm" data-testid="name-matches">
                {hits.map((r) => (
                  <li key={r} className={`flex flex-wrap items-baseline justify-between gap-2 px-3 py-2 ${r === like ? "bg-accent/5" : ""}`} data-row={d.ids[r]}>
                    <span className="min-w-0"><a className="link font-medium" href={entityHref(d.ids[r])}>{d.names[r]}</a>
                      <span className="ml-2 text-xs text-ink2">{d.ids[r]} · {catOf(d, r).replace(/_/g, " ")}</span></span>
                    <span className="flex shrink-0 items-center gap-2"><Pill>name match</Pill>
                      <button type="button" className="link text-xs" aria-pressed={r === like} onClick={() => setParams({ like: d.ids[r] })}>more like this</button></span>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
          <Panel title={like >= 0 ? <>More like <a className="link" href={entityHref(d.ids[like])}>{d.names[like]}</a></> : "More like this"}
            subtitle="Each list is one layer, with what a high score in it means. Lists are not merged here; use the similarity laboratory to fuse them."
            actions={like >= 0 ? <a className="rounded-md border border-line px-2 py-1 text-xs hover:border-accent" href={href("intelligence", "similarity", { a: d.ids[like] })}>Open in the laboratory</a> : undefined}>
            {like < 0 ? <div className="p-3"><Empty>Pick a name match to see what is similar to it.</Empty></div>
              : lay.error ? <ErrorBox error={lay.error} retry={lay.retry} what="the similarity layers" />
              : !lay.data ? <Loading what="similarity layers" /> : (
                <div className="divide-y divide-line" data-testid="more-like-this">
                  {lay.data.map((la) => {
                    const nb = neighboursOf(la, like).slice(0, 6);
                    const has = la.has.charCodeAt(like) === 49;
                    return (
                      <section key={la.key} className="px-3 py-2" data-layer={la.key}>
                        <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold">{la.label}<LayerEvidence ev={la.evidence} /></h3>
                        {!has ? <p className="text-xs text-ink2">No data for this disease in this layer (not the same as no similarity).</p>
                          : !nb.length ? <p className="text-xs text-ink2">Data exists, and no neighbour is stored.</p> : (
                            <ol className="mt-1 space-y-0.5 text-sm">
                              {nb.map((n) => (
                                <li key={n.row} className="flex items-baseline justify-between gap-2">
                                  <a className="link min-w-0" href={entityHref(d.ids[n.row])}>{d.names[n.row]}</a>
                                  <span className="shrink-0 text-xs text-ink2">{isSemantic(la.key) ? "text similarity" : la.evidence.replace(/_/g, " ")} · <span className="tabular">{num(n.raw, 2)}</span></span>
                                </li>
                              ))}
                            </ol>
                          )}
                      </section>
                    );
                  })}
                </div>
              )}
          </Panel>
        </div>
      )}
      {API_BASE && q && (
        <Panel title="Results from the search backend" subtitle="Hybrid search: identifier, exact name, keywords, embedding similarity and graph links, fused by rank.">
          {!api || (!api.data && !api.error) ? <Loading what="backend results" />
            : api.error ? <p role="status" className="p-3 text-sm text-ink2" data-testid="api-error">The search backend could not be reached ({api.error}). The name matches above still apply.</p>
            : (
              <>
                {Object.entries(api.data!.notes).map(([k, v]) => <p key={k} className="border-b border-line px-3 py-1.5 text-xs text-ink2">{k}: {v}</p>)}
                <ol className="divide-y divide-line text-sm" data-testid="api-results">
                  {api.data!.results.map((r) => (
                    <li key={r.id} className="px-3 py-2">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <a className="link font-medium" href={entityHref(r.id)}>{r.name ?? r.id}</a>
                        <Pill tone={r.basis === "semantic similarity only" ? "warn" : "neutral"}>{r.basis}</Pill>
                      </div>
                      <p className="text-xs text-ink2">{r.type} · {r.why}{r.cosine !== null && r.cosine !== undefined ? ` · cosine ${num(r.cosine, 2)}` : ""}</p>
                      {r.relations.length > 0 && <p className="text-xs text-ink2">{r.relations.slice(0, 3).map((x) => `${x.predicate} ${x.with} (${x.evidence_type})`).join("; ")}</p>}
                    </li>
                  ))}
                </ol>
                {!api.data!.results.length && <p className="p-3 text-sm text-ink2">The backend found nothing for this query.</p>}
              </>
            )}
        </Panel>
      )}
    </div>
  );
}
