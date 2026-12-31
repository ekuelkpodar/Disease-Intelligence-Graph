// Pathway enrichment map on the disease page (roadmap R9 item 2). Reads v3/enrichment/<disease>.json.gz and draws
// what it holds: enriched Reactome pathways as circles, linked when their gene sets overlap. It computes no
// statistic. The caveat under the chart must stay: enrichment follows research attention and is not mechanism.
import { useMemo, useState } from "react";
import { v3Enrichment, type Enrichment } from "../lib/data";
import { groups, heightFor, place, qText, type Placed } from "../lib/enrichment";
import { entityHref } from "../lib/router";
import { usePins } from "../lib/selection";
import { CAT, fmt, INK, INK2, OTHER, pct } from "../lib/style";
import { Metric } from "./Metric";
import { ErrorBox, Panel, useAsync } from "./ui";

const W = 720, LABELS = 8;
const colour = (g: number) => (g < CAT.length ? CAT[g] : OTHER);
const short = (s: string, n = 34) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export function EnrichmentMap({ id, name }: { id: string; name: string }) {
  const { data, error, retry } = useAsync(() => v3Enrichment(id), [id]);
  if (error) return <ErrorBox error={error} retry={retry} what="the pathway map" />;
  if (!data || data.nodes.length === 0) return null;     // no file for this disease, or nothing enriched: say nothing
  return <PathwayMap d={data} id={id} name={name} />;
}

function PathwayMap({ d, id, name }: { d: Enrichment; id: string; name: string }) {
  const H = heightFor(d.nodes.length);
  const nodes = useMemo(() => place(d, W, H), [d, H]);
  const gs = useMemo(() => groups(d), [d]);
  const [sel, setSel] = useState<number | null>(null);
  const pinned = new Set(usePins().map((p) => p.id));
  const labelled = new Set([...gs.values()].slice(0, LABELS).map((g) => g[0]));   // strongest pathway of each large group
  const cur = sel === null ? null : nodes[sel];
  const r = d.rules;
  return (
    <Panel title="Pathway themes" name={`${id.replace(":", "_")}_pathways`} svg
      subtitle={<>{fmt(d.pathways)} Reactome {d.pathways === 1 ? "pathway holds" : "pathways hold"} more of this disease's genes than{" "}
        <Metric k="pathwayEnrichment">chance</Metric>
        {d.groups != null && <>, in {fmt(d.groups)} {d.groups === 1 ? "group" : "groups"} of overlapping pathways</>}.
        {d.pathways > d.nodes.length && <> The {d.nodes.length} strongest are drawn.</>}</>}>
      <div data-testid="enrichment-map" className="px-4 py-3">
        <div className="overflow-x-auto" tabIndex={0} role="group" aria-label={`Pathway map for ${name}; the same pathways are listed below`}>
          <svg viewBox={`0 0 ${W} ${H}`} className="min-w-[560px]" role="img"
            aria-label={`${d.nodes.length} enriched pathways drawn as circles; linked circles share genes`}>
            {d.links.map(([a, b, c]) => (
              <line key={`${a}-${b}`} x1={nodes[a].x} y1={nodes[a].y} x2={nodes[b].x} y2={nodes[b].y}
                stroke={INK2} strokeOpacity={0.25 + 0.4 * c} strokeWidth={0.6 + 2 * c} data-link={`${a}-${b}`} />
            ))}
            {nodes.map((n) => (
              <g key={n.id} data-node={n.id} data-group={n.group} className="cursor-pointer" onClick={() => setSel(sel === n.i ? null : n.i)}>
                <circle cx={n.x} cy={n.y} r={n.r} fill={colour(n.group)} fillOpacity={0.85}
                  stroke={pinned.has(n.id) ? "#f2a600" : sel === n.i ? INK : "#fff"} strokeWidth={pinned.has(n.id) || sel === n.i ? 3 : 1}>
                  <title>{`${n.name}: ${n.overlap} of ${n.size} genes, ${n.expected} expected, q ${qText(n.q)}`}</title>
                </circle>
              </g>
            ))}
            {nodes.filter((n) => labelled.has(n.i) || sel === n.i).map((n) => (
              <text key={n.id} x={n.x} y={n.y - n.r - 5 < 12 ? n.y + n.r + 13 : n.y - n.r - 5} textAnchor="middle" fontSize={11} fill={INK}
                stroke="#fff" strokeWidth={3} paintOrder="stroke" pointerEvents="none">{short(n.name)}</text>
            ))}
          </svg>
        </div>
        <p className="mt-1 text-xs text-ink2">Circle size: how many of the disease's genes are in the pathway. Colour: group of overlapping pathways
          (grey beyond the eighth). A line joins two pathways when the smaller shares at least {pct(r.min_coef)} of its genes with the other.
          Select a circle or a row for its genes.</p>
        {cur && <Detail n={cur} />}
        <div className="mt-3 max-h-72 overflow-auto rounded-lg border border-line" tabIndex={0} role="group" aria-label="Enriched pathways, strongest first">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-white text-left text-xs text-ink2">
              <tr><th className="px-2 py-1.5 font-medium">Pathway</th><th className="px-2 py-1.5 font-medium">Group</th>
                <th className="px-2 py-1.5 text-right font-medium">Disease genes</th><th className="px-2 py-1.5 text-right font-medium">Expected</th>
                <th className="px-2 py-1.5 text-right font-medium">q</th></tr>
            </thead>
            <tbody>
              {nodes.map((n) => (
                <tr key={n.id} className={`border-t border-line ${sel === n.i ? "bg-accent/5" : ""}`} data-row={n.id}>
                  <td className="px-2 py-1"><button type="button" className="tap text-left hover:text-accent" aria-pressed={sel === n.i}
                    onClick={() => setSel(sel === n.i ? null : n.i)}>{n.name}</button></td>
                  <td className="px-2 py-1"><span className="inline-block h-2.5 w-2.5 rounded-full align-middle" style={{ background: colour(n.group) }} aria-hidden="true" />
                    {" "}{n.group + 1}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{n.overlap} of {fmt(n.size)}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{n.expected}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{qText(n.q)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-sm text-ink2" data-testid="enrichment-caveat"><span className="font-medium text-ink">Read this with care.</span> Enrichment
          is not mechanism. Pathways and disease genes are both better annotated where more research has been done, so a well-studied disease
          in a well-studied pathway looks enriched partly for that reason. Tested: pathways with {r.min_size} to {fmt(r.max_size)} genes, kept at
          q &lt; {r.q_max} with at least {r.min_overlap} disease genes{d.genes != null && <>; {fmt(d.genes)} of this disease's curated and GWAS genes
          have any pathway annotation</>}. Predicted genes are not used.</p>
      </div>
    </Panel>
  );
}

function Detail({ n }: { n: Placed }) {
  return (
    <div className="mt-2 rounded-lg border border-line p-3 text-sm" data-testid="enrichment-detail" role="status">
      <a className="link font-medium" href={entityHref(n.id)}>{n.name}</a>
      <span className="text-ink2"> · {n.overlap} of {fmt(n.size)} genes, {n.expected} expected by chance, q {qText(n.q)}</span>
      <p className="mt-1 text-ink2">Disease genes in it: {n.genes.join(", ")}</p>
    </div>
  );
}
