// Semantic similarity against one network layer, pair by pair (dig/multiplex/concordance.py). A sample of pairs.
import { useMemo } from "react";
import { DataTable } from "../../components/DataTable";
import { Empty, ErrorBox, Loading, Panel, useAsync } from "../../components/ui";
import { entityHref, href, setParams, useRoute } from "../../lib/router";
import { CAT, fmt } from "../../lib/style";
import { v4Concordance, v4Diseases, type ConcPair, type Quadrant } from "../../lib/v4";
import { Note, num, SaveButton, Scroll, type ViewProps } from "./common";

const QS: Quadrant[] = ["A", "B", "C", "D"];
const QCOL: Record<Quadrant, string> = { A: CAT[2], B: CAT[0], C: CAT[1], D: "#9a9a9a", U: "#ffffff" };
const ORIGINS = ["both", "semantic", "network", "background"];
const W = 520, H = 420, M = { l: 48, r: 14, t: 14, b: 40 };

export default function Concordance({ reg }: ViewProps) {
  const { params } = useRoute();
  const con = useAsync(v4Concordance, []);
  const dis = useAsync(v4Diseases, []);
  const c = con.data, d = dis.data;
  const keys = c ? Object.keys(c.layers) : [];
  const key = keys.includes(params.get("layer") ?? "") ? params.get("layer")! : keys[0];
  const quads = useMemo(() => new Set((params.get("quad") ?? "ABCD").split("") as Quadrant[]), [params]);
  const origins = useMemo(() => new Set((params.get("origin") ?? ORIGINS.join(",")).split(",")), [params]);
  const L = c && key ? c.layers[key] : null;
  // A pair whose value is not known in one of the two measures has no quadrant ("U"): it is counted, never plotted.
  const shown = useMemo(() => (L ? L.pairs.filter((p) => p[5] !== "U" && p[2] !== null && p[3] !== null && quads.has(p[5]) && origins.has(p[4])) : []), [L, quads, origins]);

  if (!reg.concordance) return <div data-ready="1"><Empty>The semantic-against-network comparison is not part of this build.</Empty></div>;
  const err = con.error ?? dis.error;
  if (err) return <ErrorBox error={err} retry={() => { con.retry(); dis.retry(); }} what="the semantic and network comparison" />;
  if (!c || !d) return <Loading what="pairs" />;
  if (!L) return <div data-ready="1"><Empty>No network layer was compared in this build.</Empty></div>;
  const label = (k: string) => reg.layers.find((l) => l.key === k)?.label ?? k;
  const ts = c.thresholds.semantic, tn = c.thresholds.network;
  const x = (v: number) => M.l + v * (W - M.l - M.r), y = (v: number) => H - M.b - v * (H - M.t - M.b);
  const toggleQ = (q: Quadrant) => { const n = new Set(quads); if (n.has(q)) n.delete(q); else n.add(q); setParams({ quad: QS.filter((z) => n.has(z)).join("") || "ABCD" }); };
  const toggleO = (o: string) => { const n = new Set(origins); if (n.has(o)) n.delete(o); else n.add(o); setParams({ origin: n.size === ORIGINS.length || !n.size ? null : ORIGINS.filter((z) => n.has(z)).join(",") }); };
  const s = L.summary;

  return (
    <div data-ready="1" className="space-y-4">
      <p className="max-w-3xl text-sm">Each point is a pair of diseases: how alike their descriptions read ({label(c.semantic)}) against how strongly a network layer links them.
        “High” means at or above the {ts} percentile mark on each axis.</p>
      <Note tone="warn"><strong>A pair in B or C is an outlier of two measures, not a finding.</strong> B (similar text, weak network link) can mean shared wording or
        missing graph coverage; C (strong link, dissimilar text) can mean a link the descriptions do not mention. Either way it is a pair to look at, with the evidence.</Note>
      <div className="flex flex-wrap items-end gap-4">
        <label className="text-xs font-medium text-ink2">Network layer
          <select value={key} onChange={(e) => setParams({ layer: e.target.value })} className="mt-1 block rounded-lg border border-ink2/40 bg-white px-2 py-2 text-sm font-normal text-ink">
            {keys.map((k) => <option key={k} value={k}>{label(k)}</option>)}
          </select>
        </label>
        <SaveButton item={{ id: `view:concordance:${key}`, kind: "view", title: `Semantic vs ${label(key)}`, href: href("intelligence", "concordance", { layer: key }) }} />
      </div>
      {s && (
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-4" data-testid="quadrant-counts">
          {QS.map((q) => (
            <div key={q} className="card px-3.5 py-2.5" data-quadrant={q}>
              <dt className="text-[11px] uppercase tracking-wide text-ink2"><span aria-hidden className="mr-1 inline-block h-2.5 w-2.5 rounded-full" style={{ background: QCOL[q] }} />{q} · {c.reading[q]}</dt>
              <dd className="tabular text-xl font-semibold">{fmt(s.by_quadrant[q])}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="text-xs text-ink2" data-testid="sample-note">
        {s ? <>Counts are over all {fmt(s.pairs)} pairs compared (top-k neighbours in either layer plus random background pairs, among {fmt(s.diseases_with_both)} diseases with data in both). </> : null}
        The chart and table show a sample of {fmt(L.sampled)} of {fmt(L.total)} pairs (up to a fixed number per quadrant).
        {s && (s.unresolved_pairs ?? 0) > 0 && <span data-testid="unresolved-note"> {fmt(s.unresolved_pairs!)} pairs are in no quadrant: one of the two values was never retained and cannot be recomputed, so nothing is said about them.</span>}
        {s && s.unresolved_pairs === undefined && s.approximate_pairs > 0 && <> For {fmt(s.approximate_pairs)} pairs the network score was approximated as 0, because the pair is in neither disease's stored neighbour list; they are marked “approx.”. This build predates the rule that leaves such pairs out of the quadrants.</>}
        {s && s.background_spearman !== null && <> Rank correlation among background pairs: {num(s.background_spearman, 2)}.</>}
      </p>
      <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
        <div role="group" aria-label="Quadrants shown" className="flex flex-wrap items-center gap-1.5"><span className="text-xs text-ink2">Quadrant</span>
          {QS.map((q) => <button key={q} type="button" aria-pressed={quads.has(q)} onClick={() => toggleQ(q)} className={`rounded-full border px-2.5 py-1 text-xs ${quads.has(q) ? "border-accent bg-accent/10" : "border-line text-ink2 line-through"}`}>{q}</button>)}</div>
        <div role="group" aria-label="Pair origins shown" className="flex flex-wrap items-center gap-1.5"><span className="text-xs text-ink2">Pair comes from</span>
          {ORIGINS.map((o) => <button key={o} type="button" aria-pressed={origins.has(o)} onClick={() => toggleO(o)} className={`rounded-full border px-2.5 py-1 text-xs ${origins.has(o) ? "border-accent bg-accent/10" : "border-line text-ink2 line-through"}`}>{o === "both" ? "both top-k lists" : o === "background" ? "random background" : `${o} top-k`}</button>)}</div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,540px)_minmax(0,1fr)]">
        <Panel title="Pairs by quadrant" name={`concordance_${key}`} svg>
          <Scroll label="Scatter of disease pairs" min="min-w-[420px]">
            <svg viewBox={`0 0 ${W} ${H}`} role="img" className="w-full"
              aria-label={`Scatter of ${shown.length} sampled disease pairs: text similarity percentile on the horizontal axis, ${label(key)} percentile on the vertical axis. The table lists the same pairs.`}>
              <rect x={M.l} y={M.t} width={W - M.l - M.r} height={H - M.t - M.b} fill="#fafafa" stroke="#e2e2e2" />
              <line x1={x(ts)} x2={x(ts)} y1={M.t} y2={H - M.b} stroke="#5c5c5c" strokeDasharray="4 3" />
              <line x1={M.l} x2={W - M.r} y1={y(tn)} y2={y(tn)} stroke="#5c5c5c" strokeDasharray="4 3" />
              {([["C", 0.02, 0.97], ["A", 0.95, 0.97], ["D", 0.02, 0.03], ["B", 0.95, 0.03]] as [Quadrant, number, number][]).map(([q, qx, qy]) =>
                <text key={q} x={x(qx)} y={y(qy) + 4} fontSize="13" fontWeight="600" fill="#5c5c5c">{q}</text>)}
              {[0, 0.25, 0.5, 0.75, 1].map((t) => (
                <g key={t} fontSize="10" fill="#5c5c5c">
                  <text x={x(t)} y={H - M.b + 14} textAnchor="middle">{t}</text><text x={M.l - 6} y={y(t) + 3} textAnchor="end">{t}</text>
                </g>
              ))}
              <text x={(M.l + W - M.r) / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="#191919">text similarity (percentile)</text>
              <text transform={`translate(13 ${(M.t + H - M.b) / 2}) rotate(-90)`} textAnchor="middle" fontSize="11" fill="#191919">{label(key)} (percentile)</text>
              {shown.map((p, i) => (
                <circle key={i} cx={x(p[2]!)} cy={y(p[3]!)} r={3.2} fill={QCOL[p[5]]} fillOpacity={0.65} stroke={p[6] ? "#191919" : "none"} strokeWidth={0.6}>
                  <title>{`${d.names[p[0]]} / ${d.names[p[1]]}: text ${p[2]}, ${label(key)} ${p[3]}${p[6] ? " (approx.)" : ""}`}</title>
                </circle>
              ))}
            </svg>
          </Scroll>
        </Panel>
        <Panel title={`Pairs (${fmt(shown.length)} shown)`}>
          <DataTable<ConcPair> data={shown} caption="Sampled disease pairs with their semantic and network percentiles" pageSize={12} placeholder="Filter pairs"
            initialSort={[{ id: "q", desc: false }]}
            columns={[
              { id: "a", header: "Disease", accessorFn: (r) => d.names[r[0]], cell: (cx) => <a className="link" href={entityHref(d.ids[cx.row.original[0]])}>{d.names[cx.row.original[0]]}</a> },
              { id: "b", header: "Disease", accessorFn: (r) => d.names[r[1]], cell: (cx) => <a className="link" href={entityHref(d.ids[cx.row.original[1]])}>{d.names[cx.row.original[1]]}</a> },
              { id: "q", header: "Quadrant", accessorFn: (r) => r[5] },
              { id: "s", header: "Text", accessorFn: (r) => r[2], cell: (cx) => num(cx.row.original[2], 2) },
              { id: "n", header: "Network", accessorFn: (r) => r[3], cell: (cx) => <>{num(cx.row.original[3], 2)}{cx.row.original[6] ? <span className="text-ink2"> approx.</span> : null}</> },
              { id: "o", header: "From", accessorFn: (r) => r[4] },
              { id: "l", header: "Layers", enableSorting: false, accessorFn: () => "", cell: (cx) => <a className="tap link" href={href("intelligence", "similarity", { a: d.ids[cx.row.original[0]], b: d.ids[cx.row.original[1]] })} aria-label={`Compare ${d.names[cx.row.original[0]]} and ${d.names[cx.row.original[1]]} layer by layer`}>compare</a> },
            ]}
            csv={{ name: `concordance_${key}`, header: ["a", "a_name", "b", "b_name", "semantic_percentile", "network_percentile", "origin", "quadrant", "network_approximated"],
              row: (r) => [d.ids[r[0]], d.names[r[0]], d.ids[r[1]], d.names[r[1]], r[2], r[3], r[4], r[5], r[6] ? "yes" : "no"] }} />
        </Panel>
      </div>
    </div>
  );
}
