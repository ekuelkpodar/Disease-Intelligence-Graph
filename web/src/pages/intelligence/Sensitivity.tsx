// Layer overlap and sensitivity: which layers cover the same diseases, how far their neighbour lists agree on matched
// diseases, and how much a ranking moves when one layer is removed or a table's threshold is raised. The tables are read
// from v4/overlap.json.gz (dig/v4/overlap.py); the one-disease block recomputes a ranking in the browser with the
// same rule as the Similarity laboratory. Overlap is description, never validation of a layer.
import { Grid3x3 } from "lucide-react";
import { useMemo } from "react";
import { Empty, ErrorBox, Loading, Panel, Pill, useAsync } from "../../components/ui";
import { classOf, evidenceClass, METHOD, type PairInput } from "../../lib/comparison";
import { NotFound } from "../../lib/data";
import { byMeanJaccard, leaveOneOutFor, sharedWhy, v4Overlap, type OverlapFile, type Removal } from "../../lib/gaps";
import { entityHref, setParams, useRoute } from "../../lib/router";
import { fmt, pct, SEQ } from "../../lib/style";
import { v4CompareData, type V4Diseases, type V4Registry } from "../../lib/v4";
import { DiseasePicker, Examples, exampleRows, Note, num, pc, rowOfId, Scroll, TD, TH, type ViewProps } from "./common";

/** The entry of this view in the section's navigation and on its overview (the shared list lives in common.tsx). */
export const SENSITIVITY_VIEW = {
  icon: Grid3x3, id: "sensitivity" as string | null, label: "Layer overlap and sensitivity",
  what: "Which layers cover the same diseases, how far they agree on matched diseases, and how much a ranking moves when one layer is removed or a threshold is raised.",
};

const TOP = 10;
const shade = (share: number) => SEQ[Math.max(0, Math.min(6, Math.round(share * 6)))];

export default function Sensitivity({ reg }: ViewProps) {
  const { data: o, error, retry } = useAsync(v4Overlap, []);
  const declared = (reg as V4Registry & { overlap?: boolean }).overlap === true;
  return (
    <div data-ready="1" className="space-y-4">
      {error instanceof NotFound ? (
        <p role="status" data-testid="overlap-status" className="rounded-lg border border-dashed border-line p-5 text-sm text-ink2">
          The layer-overlap file is not part of this build of the site{declared ? ", although the registry lists it" : ""}, so the overlap, leave-one-out and threshold tables cannot be shown. Nothing is estimated in their place.</p>)
        : error ? <ErrorBox error={error} retry={retry} what="the layer-overlap file" />
        : !o ? <Loading what="layer overlap" />
        : <Tables o={o} regSynthetic={reg.synthetic} />}
      <OneDisease reg={reg} o={o} />
    </div>
  );
}

function Tables({ o, regSynthetic }: { o: OverlapFile; regSynthetic: boolean }) {
  const label = (k: string) => o.layers.find((l) => l.key === k)?.label ?? k;
  const cc = o.co_coverage, lo = o.leave_one_out;
  const pairs = useMemo(() => byMeanJaccard(o.neighbour_overlap), [o]);
  return (
    <>
      {o.synthetic && !regSynthetic && (
        <div role="note" data-testid="overlap-synthetic-banner" className="rounded-lg border-2 border-amber-400 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-950">
          Synthetic demonstration data, not real biomedical results. The numbers on this page are invented test fixtures.</div>
      )}
      <Note tone="warn"><span data-testid="overlap-reading">{o.reading}</span></Note>

      <Panel title="Layers built from the same records" subtitle="Declared by the build, not discovered from the numbers.">
        <div className="space-y-2 p-3 text-sm" data-testid="shared-input">
          {o.shared_input.length === 0 ? <p>None is declared for this build's layers.</p> : (
            <ul className="list-disc space-y-1 pl-5">
              {o.shared_input.map((s) => <li key={s.layers.join("|")} data-shared={s.layers.join("|")}><strong>{label(s.layers[0])}</strong> and <strong>{label(s.layers[1])}</strong>: {s.why}.</li>)}
            </ul>
          )}
          <p className="text-ink2">Agreement between layers built from the same records is not independent support: they agree by construction.</p>
        </div>
      </Panel>

      <Panel title="Diseases with data in both layers" subtitle="The diagonal is the number of diseases with data in that layer. Shading: the share of the smaller of the two layers that is covered by both; the same share is written in the cell.">
        <Scroll label="Co-coverage of layers" min="min-w-[640px]">
          <table className="w-full text-xs" data-testid="co-coverage">
            <caption className="sr-only">Number of diseases with data in both layers, for every pair of layers</caption>
            <thead className="bg-panel text-ink2"><tr><td className={TH} />{cc.keys.map((k) => <th key={k} scope="col" className={TH}>{label(k)}</th>)}</tr></thead>
            <tbody>
              {cc.keys.map((a, i) => (
                <tr key={a} className="border-t border-line">
                  <th scope="row" className={`${TD} text-left font-medium`}>{label(a)}</th>
                  {cc.keys.map((b, j) => {
                    const v = cc.counts[i][j], small = Math.min(cc.counts[i][i], cc.counts[j][j]);
                    return (
                      <td key={b} className={`${TD} tabular text-ink ${i === j ? "font-semibold" : ""}`} data-cell={`${a}|${b}`} data-diag={i === j ? a : undefined}
                        style={small > 0 ? { background: shade(v / small) } : undefined}>
                        <span data-v>{fmt(v)}</span>
                        {i !== j && <div className="whitespace-nowrap font-normal">{small > 0 ? `${pct(v / small)} of the smaller` : "no data in one"}</div>}
                        {i === j && <div className="font-normal">with data</div>}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </Panel>

      <Panel title="Overlap of neighbour lists, matched diseases only" subtitle="Sorted by mean Jaccard. A value near 0 is not a finding that two layers disagree; a high value is not validation.">
        <Scroll label="Neighbour-list overlap" min="min-w-[760px]">
          <table className="w-full text-xs" data-testid="neighbour-overlap">
            <caption className="sr-only">Jaccard overlap of the stored neighbour lists of two layers, over diseases with data in both</caption>
            <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Layer A</th><th scope="col" className={TH}>Layer B</th><th scope="col" className={TH}>Diseases in both</th>
              <th scope="col" className={TH}>Compared</th><th scope="col" className={TH}>No matched neighbour</th><th scope="col" className={TH}>Mean Jaccard</th><th scope="col" className={TH}>Median Jaccard</th><th scope="col" className={TH}>Note</th></tr></thead>
            <tbody>
              {pairs.map((r) => {
                const why = sharedWhy(o, r.a, r.b);
                return (
                  <tr key={`${r.a}|${r.b}`} className="border-t border-line" data-pair={`${r.a}|${r.b}`}>
                    <th scope="row" className={`${TD} text-left font-medium`}>{label(r.a)}</th>
                    <td className={TD}>{label(r.b)}</td>
                    <td className={`${TD} tabular`}>{fmt(r.diseases_in_both)}</td>
                    <td className={`${TD} tabular`}>{fmt(r.diseases_compared)}</td>
                    <td className={`${TD} tabular`}>{fmt(r.no_matched_neighbour)}</td>
                    <td className={`${TD} tabular`}>{r.mean_jaccard === null ? "not available" : num(r.mean_jaccard, 2)}</td>
                    <td className={`${TD} tabular`}>{r.median_jaccard === null ? "not available" : num(r.median_jaccard, 2)}</td>
                    <td className={TD}>{why && <span title={why}><Pill tone="warn">shared input</Pill></span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Scroll>
        <p className="border-t border-line px-3 py-2 text-xs text-ink2">Only diseases with data in both layers are compared, and only neighbours that also have data in both are counted, so a neighbour one layer could never return is not a disagreement.
          “Compared” leaves out diseases with no such neighbour in either list. The lists hold each layer's top neighbours only, so a low overlap can also come from truncation.</p>
      </Panel>

      <Panel title="Removing one layer" subtitle="How far the fused ranking of the same diseases moves when one biological layer is left out.">
        {lo.status !== "computed" ? <p role="status" className="p-3 text-sm text-ink2" data-testid="loo-status">Not available: {lo.reason}.</p> : (
          <>
            <p className="px-3 pt-3 text-sm" data-testid="loo-method">Method <code>{lo.method}</code>, {lo.weights} weights, biological layers only ({lo.layers.map(label).join(", ")}).{" "}
              {fmt(lo.sampled)} diseases sampled (seed {lo.seed}) from the {fmt(lo.eligible_diseases)} with at least two biological layers. Top {lo.k}.</p>
            <p className="px-3 pb-2 pt-1 text-sm text-ink2" data-testid="loo-population">{lo.population.charAt(0).toUpperCase() + lo.population.slice(1)}.</p>
            <Scroll label="Leave one layer out" min="min-w-[720px]">
              <table className="w-full text-xs" data-testid="leave-one-out">
                <caption className="sr-only">Change in the fused ranking when one biological layer is removed</caption>
                <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Layer removed</th><th scope="col" className={TH}>Diseases</th><th scope="col" className={TH}>Mean top-list overlap</th>
                  <th scope="col" className={TH}>Top result changed</th><th scope="col" className={TH}>Median rank move</th><th scope="col" className={TH}>Top entries no longer ranked</th></tr></thead>
                <tbody>
                  {lo.rows.map((r) => (
                    <tr key={r.removed} className="border-t border-line" data-removed={r.removed}>
                      <th scope="row" className={`${TD} text-left font-medium`}>{label(r.removed)}</th>
                      <td className={`${TD} tabular`} data-cell="diseases">{fmt(r.diseases)}</td>
                      <td className={`${TD} tabular`} data-cell="overlap">{r.mean_top_overlap === null ? "not available" : num(r.mean_top_overlap, 2)}</td>
                      <td className={`${TD} tabular`} data-cell="top1">{r.share_top1_changed === null ? "not available" : pc(r.share_top1_changed)}</td>
                      <td className={`${TD} tabular`} data-cell="move">{r.median_rank_move === null ? "not available" : num(r.median_rank_move, 1)}</td>
                      <td className={`${TD} tabular`} data-cell="left">{fmt(r.top_entries_no_longer_ranked)} of {fmt(r.top_entries_followed)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Scroll>
            <p className="border-t border-line px-3 py-2 text-xs text-ink2">A small “Diseases” count means the row is weak: it rests on few diseases. A ranking that hardly moves may only mean the removed layer covers few of them.
              An entry “no longer ranked” had no other layer to score it.</p>
          </>
        )}
      </Panel>

      <Panel title="Raising a table's threshold" subtitle="How many pairs and diseases remain in a layer as its own threshold is raised. Thresholds are fixed in the build.">
        {o.threshold.length === 0 ? <p role="status" className="p-3 text-sm text-ink2">No layer in this build keeps a pair table.</p> : (
          <div className="grid gap-4 p-3 md:grid-cols-2" data-testid="thresholds">
            {o.threshold.map((t) => (
              <div key={t.layer} data-layer={t.layer} className="min-w-0">
                <h3 className="text-sm font-semibold">{label(t.layer)}</h3>
                {t.status !== "computed" ? <p className="mt-1 text-sm text-ink2">Not available: {t.reason}.</p> : (
                  <>
                    <p className="text-xs text-ink2">{t.measure}; the source's own threshold is {t.source_cutoff ?? "not stated"}.</p>
                    <table className="mt-1 w-full text-xs">
                      <caption className="sr-only">{label(t.layer)}: pairs and diseases left at each threshold</caption>
                      <thead className="text-ink2"><tr><th scope="col" className={TH}>Threshold</th><th scope="col" className={TH}>Pairs</th><th scope="col" className={TH}>Diseases</th></tr></thead>
                      <tbody>{t.rows.map((r) => (
                        <tr key={r.threshold} className="border-t border-line"><th scope="row" className={`${TD} tabular text-left font-medium`}>at least {r.threshold}</th>
                          <td className={`${TD} tabular`}>{fmt(r.pairs)}</td><td className={`${TD} tabular`}>{fmt(r.diseases)}</td></tr>))}</tbody>
                    </table>
                  </>
                )}
              </div>
            ))}
          </div>
        )}
      </Panel>
    </>
  );
}

/** One disease: its neighbours ranked with every biological layer of the build, and with each one removed in turn. */
function OneDisease({ reg, o }: { reg: V4Registry; o: OverlapFile | null }) {
  const { params } = useRoute();
  const keys = useMemo(() => reg.layers.filter((l) => (l.class ?? evidenceClass(l.evidence)) === "biological").map((l) => l.key), [reg]);
  const { data: cd, error, retry } = useAsync(() => v4CompareData(reg, keys), [reg, keys.join(",")]);
  const d: V4Diseases | null = cd?.d ?? null;
  const row = d ? rowOfId(d, params.get("d")) : -1;
  const bio = useMemo(() => (cd?.layers ?? []).filter((la) => classOf(la) === "biological"), [cd]);
  const res = useMemo(() => {
    if (!cd || cd.stale || row < 0 || !bio.length) return null;
    const inp: PairInput = { ids: cd.d.ids, names: cd.d.names, digest: cd.digest, pairsOf: (k) => cd.pairs[k] ?? null };
    return leaveOneOutFor(bio, inp, row, TOP);
  }, [cd, bio, row]);
  const pick = (r: number | null) => d && setParams({ d: r === null ? null : d.ids[r] }, false);
  return (
    <Panel title="Try it for one disease" subtitle={`Ranks the disease's neighbours with every biological layer of this build (equal weights, ${METHOD}) and with each layer removed in turn. Computed in your browser from the same files as the Similarity laboratory.`}>
      <div className="space-y-3 p-3" data-testid="one-disease">
        {!keys.length ? <Empty>This build has no biological layer, so there is nothing to remove.</Empty>
          : error ? <ErrorBox error={error} retry={retry} what="the similarity layers" />
          : !cd || !d ? <Loading what="similarity layers" />
          : cd.stale ? <p role="status" className="text-sm text-amber-950">{cd.stale} Nothing is ranked.</p>
          : (
            <>
              <div className="max-w-xl">
                <DiseasePicker d={d} label="Disease" value={row} onPick={pick} />
                {row < 0 && <Examples items={exampleRows(d, (r) => bio.filter((la) => la.has.charCodeAt(r) === 49).length >= 2).map((r) => ({ text: d.names[r], onPick: () => pick(r) }))} />}
              </div>
              {params.get("d") && row < 0 && <p role="status" className="text-sm text-ink2">“{params.get("d")}” is not a disease in this build.</p>}
              {res && row >= 0 && (
                <div className="space-y-4" data-testid="one-result" data-disease={d.ids[row]}>
                  <p className="text-sm" data-testid="one-summary">
                    <a className="link" href={entityHref(d.ids[row])}>{d.names[row]}</a> has data in {res.layersWithData.length} of {bio.length} biological layers.{" "}
                    {res.base.length ? `With all of them, ${fmt(res.base.length)} ${res.base.length === 1 ? "neighbour is" : "neighbours are"} ranked; the top ${res.top} ${res.top === 1 ? "is" : "are"} followed below.`
                      : "No biological layer holds a neighbour for it, so nothing can be ranked. That is missing data, not a finding of no similarity."}
                  </p>
                  {res.base.length > 0 && res.removals.map((r) => <RemovalBlock key={r.key} r={r} d={d} top={res.top} o={o} others={bio.filter((la) => la.key !== r.key).map((la) => ({ key: la.key, label: la.label }))} />)}
                  {res.base.length > 0 && <p className="text-xs text-ink2">Candidates are the diseases in the stored neighbour lists of the layers in use, so removing a layer also removes the candidates only it proposed.
                    A layer that cannot be measured for a pair is left out of that pair's score and never counted as zero. One disease is an example, not a result.</p>}
                </div>
              )}
            </>
          )}
      </div>
    </Panel>
  );
}

function RemovalBlock({ r, d, top, o, others }: { r: Removal; d: V4Diseases; top: number; o: OverlapFile | null; others: { key: string; label: string }[] }) {
  const shared = o ? others.filter((x) => sharedWhy(o, r.key, x.key) !== null) : [];
  if (r.status === "no_data") {
    return <p className="text-sm" data-removal={r.key} data-status="no_data"><strong>{r.label}</strong>: no data for this disease: removing it changes nothing. Not computed.</p>;
  }
  return (
    <section data-removal={r.key} data-status="computed" aria-label={`Without ${r.label}`}>
      <h3 className="text-sm font-semibold">Without {r.label}</h3>
      <p className="text-sm" data-testid="stay"><span className="tabular font-medium">{r.stay} of the top {top}</span> stay in the top {TOP}.{" "}
        {r.rankedAfter === 0 ? "No other biological layer holds a neighbour for this disease, so nothing is ranked without it." : `${fmt(r.rankedAfter)} ${r.rankedAfter === 1 ? "neighbour is" : "neighbours are"} ranked without it.`}
        {shared.length > 0 && <> Shares input with {shared.map((x) => x.label).join(", ")}: part of what it adds stays in the ranking through {shared.length === 1 ? "that layer" : "those layers"}.</>}</p>
      <Scroll label={`Rank movement without ${r.label}`} min="min-w-[480px]">
        <table className="mt-1 w-full text-xs" data-testid="rank-moves">
          <caption className="sr-only">The top {top} with all layers, and where each stands without {r.label}</caption>
          <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Disease</th><th scope="col" className={TH}>Rank with all layers</th><th scope="col" className={TH}>Rank without it</th><th scope="col" className={TH}>Movement</th></tr></thead>
          <tbody>
            {r.top.map((x) => {
              const mv = x.after === null ? null : x.after - x.before;
              return (
                <tr key={x.row} className="border-t border-line" data-row={d.ids[x.row]}>
                  <th scope="row" className={`${TD} text-left font-medium`}><a className="link" href={entityHref(d.ids[x.row])}>{d.names[x.row]}</a></th>
                  <td className={`${TD} tabular`} data-cell="before">{x.before}</td>
                  <td className={`${TD} tabular`} data-cell="after">{x.after ?? "not ranked"}</td>
                  <td className={TD} data-cell="move">{mv === null ? "dropped out" : mv === 0 ? "same" : mv < 0 ? `up ${-mv}` : `down ${mv}`}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Scroll>
    </section>
  );
}
