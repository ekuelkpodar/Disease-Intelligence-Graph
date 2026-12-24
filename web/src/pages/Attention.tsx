// Research attention vs genetic evidence: a log-log scatter with the fitted line, and a sortable table.
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { ErrorBox, Loading, Panel, useAsync } from "../components/ui";
import { attention } from "../lib/data";
import { entityHref, go, href } from "../lib/router";
import { ACCENT, fmt, INK2 } from "../lib/style";

const ResearchGaps = lazy(() => import("../components/ResearchGaps"));

/** The scatter and table, then the research-gaps view, which loads its own files and so appears even when the
 *  attention file of this build is missing. */
export default function Attention() {
  return (
    <>
      <AttentionScatter />
      <div className="page pt-0"><Suspense fallback={<Loading what="research gaps" />}><ResearchGaps /></Suspense></div>
    </>
  );
}

function AttentionScatter() {
  useEffect(() => { document.title = "Research attention · Disease Intelligence Graph"; }, []);
  const { data, error, retry } = useAsync(attention, []);
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = 420, L = 56, B = 40;
  const pts = useMemo(() => {
    if (!data) return null;
    const xs = data.rows.map((r) => Math.log10(r[3] + 1)), ys = data.rows.map((r) => Math.log10(r[2] + 1));
    const xmax = Math.max(...xs), ymax = Math.max(...ys);
    return { xs, ys, xmax, ymax, sx: (x: number) => L + (x / xmax) * (W - L - 10), sy: (y: number) => H - B - (y / ymax) * (H - B - 10) };
  }, [data]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what="research attention" /></div>;
  if (!data || !pts) return <Loading what="research attention" />;
  const { fit } = data;
  const h = hover !== null ? data.rows[hover] : null;
  return (
    <div className="page pb-6" data-ready="1">
      <h1 className="text-2xl font-semibold tracking-tight">Research attention vs genetic evidence</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink2">Papers mentioning each disease (PubTator3) against its number of curated causal and GWAS genes. The line is the
        typical relationship (Spearman ρ = {fit.spearman_papers_genes.toFixed(2)}); diseases far below it get fewer papers than their genetics would suggest.
        {" "}<a className="link" href={href("methods") + "#v2-attention"}>Method and caveats</a></p>
      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Panel title="Papers vs genes" subtitle={`${fmt(data.rows.length)} diseases, log scales; hover a point, click to open`} name="attention_scatter" svg>
          <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full" role="img" aria-label="Scatter of papers against disease genes, log scales">
            {[0, 1, 2, 3].filter((k) => k <= pts.xmax).map((k) => <g key={"x" + k}><line x1={pts.sx(k)} x2={pts.sx(k)} y1={10} y2={H - B} stroke="#eee" />
              <text x={pts.sx(k)} y={H - B + 14} fontSize={10} fill={INK2} textAnchor="middle">{fmt(10 ** k)}</text></g>)}
            {[0, 1, 2, 3, 4, 5, 6].filter((k) => k <= pts.ymax).map((k) => <g key={"y" + k}><line x1={L} x2={W - 10} y1={pts.sy(k)} y2={pts.sy(k)} stroke="#eee" />
              <text x={L - 6} y={pts.sy(k) + 3} fontSize={10} fill={INK2} textAnchor="end">{fmt(10 ** k)}</text></g>)}
            {data.rows.map((r, i) => (
              <circle key={r[0]} cx={pts.sx(pts.xs[i])} cy={pts.sy(pts.ys[i])} r={hover === i ? 4.5 : 2.2}
                fill={r[4] < -1 ? ACCENT : "#9a9a9a"} fillOpacity={hover === i ? 1 : 0.45}
                onMouseEnter={() => setHover(i)} onClick={() => go(entityHref(r[0]))} style={{ cursor: "pointer" }} />))}
            <line x1={pts.sx(0)} y1={pts.sy(fit.fit_intercept)} x2={pts.sx(pts.xmax)} y2={pts.sy(fit.fit_intercept + fit.fit_slope * pts.xmax)} stroke={ACCENT} strokeWidth={2} />
            <text x={(W + L) / 2} y={H - 6} fontSize={11} fill={INK2} textAnchor="middle">disease genes (curated causal + GWAS L2G ≥ 0.5)</text>
            <text x={14} y={H / 2} fontSize={11} fill={INK2} textAnchor="middle" transform={`rotate(-90 14 ${H / 2})`}>papers</text>
          </svg>
          <p className="min-h-[2.5rem] px-4 pb-3 text-xs">{h ? <><b>{h[1]}</b>: {fmt(h[2])} papers, {h[3]} genes, residual <Metric k="attention" value={h[4]}>{h[4].toFixed(2)}</Metric></>
            : <span className="text-ink2">Blue points have at least 10× fewer papers than expected (residual below −1).</span>}</p>
        </Panel>
        <Panel title="Diseases" subtitle="Sort by residual to find the least and most studied for their genetics">
          <DataTable data={data.rows} caption="Research attention" pageSize={15} initialSort={[{ id: "res", desc: false }]}
            columns={[
              { id: "n", header: "Disease", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0])}>{c.row.original[1]}</a> },
              { id: "p", header: "Papers", accessorFn: (r) => r[2], cell: (c) => fmt(c.row.original[2]) },
              { id: "g", header: "Genes", accessorFn: (r) => r[3] },
              { id: "res", header: "Residual", accessorFn: (r) => r[4], cell: (c) => c.row.original[4].toFixed(2) },
            ]}
            csv={{ name: "research_attention", header: ["id", "name", "papers", "genes", "residual"], row: (r) => r.slice(0, 5) }} />
        </Panel>
      </div>
      <p className="mt-3 text-xs text-ink2">A disease missing here has no MeSH or OMIM cross-reference linking it to PubTator, or no genes; that is a mapping gap, not a lack of research.</p>
    </div>
  );
}
