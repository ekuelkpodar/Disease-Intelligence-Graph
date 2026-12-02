import { lazy, Suspense, useEffect } from "react";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { PageTabs, rowColumns, rowCsv } from "../components/rows";
import { Empty, ErrorBox, Loading, Panel, Pill, Stat, useAsync } from "../components/ui";
import { entity, type Drug } from "../lib/data";
import { entityHref, setParams, useRoute } from "../lib/router";
import { fmt, stageLabel } from "../lib/style";
import { visit } from "../lib/trail";

const PathExplainer = lazy(() => import("../components/PathExplainer").then((m) => ({ default: m.PathExplainer })));

export default function DrugPage() {
  const { id, params } = useRoute();
  const { data: d, error, retry } = useAsync(() => entity("drug", id!), [id]);
  useEffect(() => { if (d) { visit({ id: d.id, name: d.name }); document.title = `${d.name} · Disease Intelligence Graph`; } }, [d]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what={id ?? "this drug"} /></div>;
  if (!d) return <Loading what="drug" />;
  const ind = d.indications;
  return (
    <div className="mx-auto max-w-7xl px-4 pb-24 pt-4 sm:px-5" data-ready="1">
      <header className="mb-4">
        <div className="text-xs uppercase tracking-wide text-ink2">Drug</div>
        <h1 className="text-2xl font-semibold tracking-tight">{d.name}</h1>
        <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-ink2"><span>{d.id}</span>{d.type && <Pill>{d.type}</Pill>}
          {d.stage && <Pill>{stageLabel(d.stage)}</Pill>}</div>
        <div className="mt-3 grid max-w-3xl grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label="Targets" value={d.targets.length} /><Stat label="Approved for" value={ind.approved.length} />
          <Stat label="In trials for" value={ind.trials.length} /><Stat label="Hypotheses" value={d.hyps.length} />
        </div>
      </header>
      <PageTabs value={params.get("tab") ?? "targets"} tabs={[
        { key: "targets", label: `Targets (${d.targets.length})`, content: () => d.targets.length ? (
          <Panel title="Targets" subtitle="Intended (mechanism-of-action) targets only; off-target activity is planned for v2 Phase 2B">
            <DataTable data={d.targets} columns={rowColumns({ nameHeader: "Gene", relation: false })} caption="Targets" csv={rowCsv(`${d.name}_targets`)} />
          </Panel>) : <Empty>No mechanism-of-action targets are recorded for this drug, so it has no network proximity scores.</Empty> },
        { key: "indications", label: "Indications", content: () => (
          <div className="grid gap-4 xl:grid-cols-2">
            {([["Approved", ind.approved], ["In clinical trials", ind.trials], ["Contraindicated", ind.contraindicated], ["Off-label", ind.offLabel]] as const)
              .filter(([, r]) => r.length).map(([t, r]) => (
                <Panel key={t} title={`${t} (${r.length})`}>
                  <DataTable data={[...r]} columns={rowColumns({ nameHeader: "Disease", relation: false })} caption={t} pageSize={10} csv={rowCsv(`${d.name}_${t}`)} />
                </Panel>))}
            {!ind.approved.length && !ind.trials.length && !ind.contraindicated.length && !ind.offLabel.length && <Empty>No indications recorded.</Empty>}
          </div>) },
        { key: "proximity", label: "Network proximity", hidden: !d.proximity.length, content: () => <Proximity d={d} /> },
        { key: "hypotheses", label: `Hypotheses (${d.hyps.length})`, hidden: !d.hyps.length, content: () => <Hyps d={d} why={params.get("why")} /> },
      ]} />
    </div>
  );
}

function Proximity({ d }: { d: Drug }) {
  return (
    <Panel title="Closest disease modules" subtitle={<>The {d.proximity.length} most proximal of {fmt(d.nScored)} module-tested diseases
      (<Metric k="proxZ">proximity z</Metric>, more negative = closer). Known indications are marked.</>}>
      <DataTable data={d.proximity} caption="Proximity" initialSort={[{ id: "z", desc: false }]}
        columns={[
          { id: "d", header: "Disease", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0])}>{c.row.original[1]}</a> },
          { id: "z", header: "z", accessorFn: (r) => r[2], cell: (c) => <Metric k="proxZ" value={c.row.original[2]}>{c.row.original[2].toFixed(2)}</Metric> },
          { id: "dc", header: "d_c", accessorFn: (r) => r[3], cell: (c) => <Metric k="dc" value={c.row.original[3]}>{c.row.original[3].toFixed(2)}</Metric> },
          { id: "s", header: "Status", accessorFn: (r) => (r[4] ? "approved" : r[5] ? "in trials" : ""),
            cell: (c) => c.row.original[4] ? <Pill tone="good">approved</Pill> : c.row.original[5] ? <Pill>in trials</Pill> : null },
        ]}
        csv={{ name: `${d.name}_proximity`, header: ["disease", "name", "z", "d_c", "approved", "in_trials"], row: (r) => [...r] }} />
    </Panel>
  );
}

function Hyps({ d, why }: { d: Drug; why: string | null }) {
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
      <Panel title="Repurposing hypotheses" subtitle="Proximal (z ≤ −2) diseases with no approved indication for this drug: hypotheses, not recommendations">
        <ul className="divide-y divide-line text-sm">
          {d.hyps.map(([dis, n, z, trials]) => (
            <li key={dis} className={`flex items-center justify-between gap-2 px-4 py-1.5 ${why === dis ? "bg-accent/5" : ""}`}>
              <span><a className="link" href={entityHref(dis)}>{n}</a> <span className="text-xs text-ink2"><Metric k="proxZ" value={z}>z {z.toFixed(2)}</Metric></span>
                {trials && <Pill tone="good">in trials</Pill>}</span>
              <button type="button" aria-pressed={why === dis} onClick={() => setParams({ why: why === dis ? null : dis })}
                className="rounded border border-line px-2 py-1 text-xs hover:border-accent hover:text-accent">why?</button>
            </li>
          ))}
        </ul>
      </Panel>
      {why ? <Suspense fallback={<Loading what="path explainer" />}><PathExplainer from={d.id} fromKind="drug" disease={why} /></Suspense>
        : <Empty>Choose “why?” to see how this drug's targets reach the disease's genes.</Empty>}
    </div>
  );
}
