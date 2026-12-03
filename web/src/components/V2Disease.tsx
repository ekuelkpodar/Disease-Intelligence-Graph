// Phase 2 (v2) panels for the disease page. Each reads v2/disease/<ID>.json.gz, which exists only for diseases with
// at least one v2 result; a missing file is "no data", not an error.
import { useMemo, type ReactNode } from "react";
import { DataTable } from "./DataTable";
import { Metric } from "./Metric";
import { Empty, Loading, Panel, Pill, useAsync } from "./ui";
import { v2Disease, type ComorbCode, type ComorbPartner, type V2Disease } from "../lib/data";
import { entityHref, href } from "../lib/router";
import { ACCENT, fmt, INK2 } from "../lib/style";

/** data is null while loading; data.v is null when the disease has no v2 results. */
export const useV2 = (id: string) => useAsync(() => v2Disease(id).then((v) => ({ v })), [id]);

const ENDO_ORDER = ["inflammation", "thrombosis", "fibrosis", "oxidative"];
const ENDO_LABEL: Record<string, string> = { inflammation: "Inflammation", thrombosis: "Thrombosis", fibrosis: "Fibrosis", oxidative: "Oxidative stress" };

/** Extra overview bullets from v2 analyses. */
export function V2Facts({ id, name }: { id: string; name: string }) {
  const { data } = useV2(id);
  const v = data?.v;
  if (!v) return null;
  const out: ReactNode[] = [];
  const link = (tab: string, t: ReactNode) => <a className="link" href={href("disease", id, { tab })}>{t}</a>;
  const close = v.endo ? ENDO_ORDER.filter((k) => v.endo![k] && v.endo![k][0] <= -2) : [];
  if (v.endo) out.push(<>{close.length ? <>Its genes sit close to the {link("genes", close.map((k) => ENDO_LABEL[k].toLowerCase()).join(", "))} module{close.length > 1 ? "s" : ""}</>
    : <>Its genes are not unusually close to the inflammation, thrombosis, fibrosis or oxidative-stress modules</>} (<Metric k="endoZ">endophenotype proximity</Metric>).</>);
  const cm = v.comorb?.[0];
  if (cm?.partners.length) out.push(<>In Austrian hospital data, {cm.match === "exact" ? `ICD-10 ${cm.icd}` : `the broader ICD-10 category ${cm.icd}`} co-occurs most strongly with{" "}
    {cm.partners.slice(0, 3).map((p, i) => <span key={p[0]}>{i > 0 && ", "}{p[1].toLowerCase()} (<Metric k="comorbOR" value={p[2]}>OR {p[2].toFixed(1)}</Metric>)</span>)};{" "}
    {link("comorbidity", "see all comorbidities")}.</>);
  if (v.cells?.length && v.cells[0][4] < 0.05) out.push(<>Its genes are most specific to {link("cells", v.cells.filter((c) => c[4] < 0.05).slice(0, 2).map((c) => c[0]).join(" and "))} (<Metric k="cellFold" value={v.cells[0][3]}>{v.cells[0][3].toFixed(1)}× enriched</Metric>, HPA single-cell).</>);
  if (v.attention) {
    const a = v.attention;
    out.push(<>{fmt(a.papers)} papers mention {name} (PubTator3){a.residual != null && <>, <Metric k="attention" value={a.residual}>{Math.abs(a.residual) < 0.3 ? "about as many as" : a.residual < 0 ? "fewer than" : "more than"}</Metric> diseases with similar genetic evidence get</>}.</>);
  }
  return <>{out.map((s, i) => <li key={"v2" + i}>{s}</li>)}</>;
}

export function EndoPanel({ v }: { v: V2Disease | null }) {
  if (!v?.endo) return null;
  const lim = Math.max(4, ...ENDO_ORDER.map((k) => Math.abs(v.endo![k]?.[0] ?? 0)));
  return (
    <Panel title="Shared disease mechanisms" subtitle={<>Proximity of this module to four endophenotype modules (<Metric k="endoZ">z</Metric>; ≤ −2 is close). Shared genes make it close by construction.</>}>
      <ul className="space-y-1.5 p-4 text-sm">
        {ENDO_ORDER.filter((k) => v.endo![k]).map((k) => {
          const [z, ov] = v.endo![k];
          const w = (Math.abs(z) / lim) * 45;
          return (
            <li key={k} className="grid grid-cols-[8.5rem_1fr_5rem] items-center gap-2">
              <span>{ENDO_LABEL[k]}</span>
              <span className="relative h-3 rounded-sm bg-panel" aria-hidden>
                <span className="absolute top-0 h-3 rounded-sm" style={{ left: z < 0 ? `${50 - w}%` : "50%", width: `${w}%`, background: z <= -2 ? ACCENT : "#b9b9b9" }} />
                <span className="absolute left-1/2 top-0 h-3 w-px bg-ink2/40" />
              </span>
              <span className="tabular text-right text-xs">z {z.toFixed(1)}{ov ? <span className="text-ink2"> · {ov} shared</span> : null}</span>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

function AgeSpark({ or, sig }: { or: (number | null)[]; sig: boolean[] }) {
  const vals = or.map((x) => (x == null || x <= 0 ? null : Math.log10(x)));
  const max = Math.max(0.5, ...vals.map((x) => Math.abs(x ?? 0)));
  return (
    <svg width={64} height={18} role="img" aria-label={`odds ratio by age group: ${or.map((x) => (x == null ? "n/a" : x.toFixed(1))).join(", ")}`}>
      <line x1={0} x2={64} y1={9} y2={9} stroke="#ddd" />
      {vals.map((x, i) => x == null ? null : <rect key={i} x={i * 8 + 1} width={6} y={x >= 0 ? 9 - (x / max) * 9 : 9} height={Math.max(1, (Math.abs(x) / max) * 9)}
        fill={sig[i] ? ACCENT : "#c4c4c4"} />)}
    </svg>
  );
}

function geneticLabel(p: ComorbPartner) {
  if (p[9] == null) return <span className="text-ink2">no gene data</span>;
  if (p[9] > 0) return <Pill tone="good">{p[9]} shared gene{p[9] > 1 ? "s" : ""}</Pill>;
  if (p[10] != null && p[10] < 0) return <Pill>overlapping modules</Pill>;
  return <Pill tone="warn">no genetic link</Pill>;
}

function CodeBlock({ c, ages }: { c: ComorbCode; ages: string[] }) {
  const withGenes = c.partners.filter((p) => p[9] != null);
  const nonGen = withGenes.filter((p) => p[9] === 0 && !(p[10] != null && p[10] < 0)).length;
  const maxPrev = Math.max(...c.prev, 1e-9);
  return (
    <Panel title={<>ICD-10 {c.icd} · {c.name}</>} subtitle={c.match === "exact" ? "Exact match: a MONDO class carries this code"
      : "The ICD-10 category is broader than this disease (mapped through finer codes); results describe the whole category"}>
      <div className="grid gap-4 p-4 lg:grid-cols-[minmax(0,14rem)_1fr]">
        <div className="text-xs">
          <div className="font-medium">Hospital prevalence by age</div>
          <svg viewBox="0 0 160 60" className="mt-1 w-full max-w-[220px]" role="img" aria-label={`prevalence by age group: ${c.prev.map((x, i) => `${ages[i]} ${(100 * x).toFixed(2)}%`).join(", ")}`}>
            {c.prev.map((x, i) => <rect key={i} x={i * 20 + 2} width={16} y={50 - (x / maxPrev) * 45} height={(x / maxPrev) * 45} fill="#9dc8f7" />)}
            {ages.map((a, i) => i % 2 === 0 && <text key={a} x={i * 20 + 10} y={59} fontSize={7} fill={INK2} textAnchor="middle">{a}</text>)}
          </svg>
          <p className="mt-2 text-ink2">{fmt(c.nPartners)} significant backbone partners. Of {withGenes.length} with gene data, {nonGen} {nonGen === 1 ? "has" : "have"} no shared gene and no module overlap
            (<a className="link" href={href("methods") + "#v2-comorbidity"}>non-genetic share</a>).</p>
        </div>
        <DataTable data={c.partners} caption={`Comorbidities of ICD-10 ${c.icd}`} pageSize={10} initialSort={[{ id: "or", desc: true }]}
          columns={[
            { id: "n", header: "Co-occurring diagnosis", accessorFn: (p) => p[1],
              cell: (x) => { const p = x.row.original; return <span>{p[12][0] ? <a className="link" href={entityHref(p[12][0], { tab: "comorbidity" })}>{p[1]}</a> : p[1]} <span className="text-ink2">({p[0]})</span></span>; } },
            { id: "or", header: "OR (95% CI)", accessorFn: (p) => p[2], cell: (x) => { const p = x.row.original; return <Metric k="comorbOR" value={p[2]}>{p[2].toFixed(1)} ({p[3].toFixed(1)}–{p[4].toFixed(1)})</Metric>; } },
            { id: "pt", header: "Patients", accessorFn: (p) => p[6], cell: (x) => fmt(x.row.original[6]) },
            { id: "age", header: "By age", enableSorting: false, accessorFn: () => 0, cell: (x) => <AgeSpark or={x.row.original[7]} sig={x.row.original[8]} /> },
            { id: "ord", header: "Typically", accessorFn: (p) => p[11], cell: (x) => { const d = x.row.original[11]; return Math.abs(d) >= 1 ? <span className="text-xs">{d < 0 ? "diagnosed earlier" : "diagnosed later"}</span> : <span className="text-xs text-ink2">similar age</span>; } },
            { id: "g", header: "Genetics", accessorFn: (p) => p[9] ?? -1, cell: (x) => geneticLabel(x.row.original) },
          ]}
          csv={{ name: `comorbidity_${c.icd}`, header: ["icd", "name", "or", "ci_lo", "ci_hi", "q", "patients", "shared_genes", "s_ab", "mean_age_diff"],
            row: (p) => [p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[9], p[10], p[11]] }} />
      </div>
    </Panel>
  );
}

export const AGES = ["0-9", "10-19", "20-29", "30-39", "40-49", "50-59", "60-69", "70-79"];

export function ComorbidityTab({ id, name }: { id: string; name: string }) {
  const { data, error } = useV2(id);
  if (error) return <Empty>Could not load comorbidity data.</Empty>;
  if (!data) return <Loading what="comorbidity" />;
  const v = data.v;
  if (!v?.comorb?.length) return <Empty>No ICD-10 code in the Austrian hospital data maps to {name}. The data covers three-character ICD-10 codes,
    mostly common conditions; <a className="link" href={href("methods") + "#v2-comorbidity"}>see the mapping</a>.</Empty>;
  return (
    <div className="space-y-4">
      <div className="rounded-md border border-line bg-panel px-4 py-2.5 text-sm">
        <b>Clinical comorbidity, not shared biology.</b> Pairs of diagnoses that occur together in the same hospital patients more often than chance, in Austria
        2003–2014 (8.9M patients; Dervić et al., Sci Data 2025, CC BY 4.0). Odds ratios are adjusted for age, sex and period; only the backbone of strongest links is shown.
        Associations, not causes. The age bars show the odds ratio in each age group (blue: significant).
      </div>
      {v.comorb.map((c) => <CodeBlock key={c.icd} c={c} ages={AGES} />)}
    </div>
  );
}

export function CellTypes({ v }: { v: V2Disease | null }) {
  if (!v?.cells?.length) return <Empty>Fewer than 5 of this disease's genes are in the Human Protein Atlas single-cell data, so there is no cell-type profile.</Empty>;
  const max = Math.max(...v.cells.map((c) => c[3]));
  return (
    <Panel title="Cell-type lens" subtitle={<>Cell types whose specific genes are over-represented among this disease's genes (<Metric k="cellFold">enrichment</Metric>; HPA 26.0 single-cell types)</>}>
      <ul className="divide-y divide-line text-sm">
        {v.cells.map(([cell, k, n, fold, q]) => (
          <li key={cell} className="grid grid-cols-[minmax(0,12rem)_1fr_7rem] items-center gap-2 px-4 py-1.5">
            <span className="truncate" title={cell}>{cell}</span>
            <span className="h-2.5 rounded-sm" style={{ width: `${(fold / max) * 100}%`, background: q < 0.05 ? ACCENT : "#c4c4c4" }} aria-hidden />
            <span className="tabular text-right text-xs">{fold.toFixed(1)}× · {k}/{n}{q < 0.05 ? "" : <span className="text-ink2"> · n.s.</span>}</span>
          </li>
        ))}
      </ul>
      <p className="px-4 pb-3 text-[11px] text-ink2">Blue: FDR &lt; 0.05. Expression specificity is not evidence that the cell type causes the disease.</p>
    </Panel>
  );
}

export function FoodsPanel({ v }: { v: V2Disease | null }) {
  if (!v?.foods?.length) return null;
  return (
    <Panel title="Food compounds near this disease" subtitle={<>Polyphenols whose measured targets sit close to this disease's module (<Metric k="proxZ">z ≤ −2</Metric>). Predictions about molecules, not dietary advice.</>}>
      <ul className="divide-y divide-line text-sm">
        {v.foods.map(([cid, n, z, t]) => <li key={cid} className="flex justify-between px-4 py-1.5"><span>{n ?? cid}</span><span className="tabular text-xs text-ink2">z {z.toFixed(2)} · {t} targets</span></li>)}
      </ul>
      <p className="px-4 pb-3 text-xs"><a className="link" href={href("foods")}>All polyphenols and the EGCG check →</a></p>
    </Panel>
  );
}

const SAFETY_LABELS = ["drug warnings", "target safety liabilities", "label adverse events", "adverse-event modules nearby"];

export function HypFullPanel({ v }: { v: V2Disease | null }) {
  const rows = useMemo(() => (v as V2Disease & { hypsFull?: [string, string, number, number, number, number, boolean, number[]][] })?.hypsFull ?? [], [v]);
  if (!rows.length) return null;
  return (
    <Panel title="Hypotheses with measured off-targets" subtitle={<>Proximity recomputed with each drug's mechanism targets plus measured off-targets (<Metric k="proxZFull">z with off-targets</Metric>).
      Safety flags count what is known; open the drug for details.</>}>
      <DataTable data={rows} caption="Hypotheses with off-targets" pageSize={10} initialSort={[{ id: "zf", desc: false }]}
        columns={[
          { id: "d", header: "Drug", accessorFn: (r) => r[1], cell: (x) => <a className="link" href={entityHref(x.row.original[0], { tab: "safety" })}>{x.row.original[1]}</a> },
          { id: "zf", header: "z (+off-targets)", accessorFn: (r) => r[3], cell: (x) => x.row.original[3].toFixed(2) },
          { id: "zm", header: "z (mechanism)", accessorFn: (r) => r[2], cell: (x) => x.row.original[2].toFixed(2) },
          { id: "t", header: "Targets", accessorFn: (r) => r[5], cell: (x) => `${x.row.original[4]} → ${x.row.original[5]}` },
          { id: "tr", header: "Trials", accessorFn: (r) => (r[6] ? 1 : 0), cell: (x) => (x.row.original[6] ? <Pill tone="good">in trials</Pill> : "") },
          { id: "s", header: "Safety flags", accessorFn: (r) => r[7].reduce((a, b) => a + (b ? 1 : 0), 0),
            cell: (x) => <span className="text-xs" title={x.row.original[7].map((n, i) => `${n} ${SAFETY_LABELS[i]}`).join("; ")}>
              {x.row.original[7].map((n, i) => (n ? `${fmt(n)} ${SAFETY_LABELS[i].split(" ").slice(-2).join(" ")}` : null)).filter(Boolean).join(" · ") || "none recorded"}</span> },
        ]}
        csv={{ name: "hypotheses_offtargets", header: ["drug", "name", "z_mechanism", "z_full", "targets_mechanism", "targets_full", "in_trials"], row: (r) => r.slice(0, 7) }} />
    </Panel>
  );
}
