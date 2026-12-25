import { EntityClaims } from "../components/EntityClaims";
import { lazy, Suspense, useEffect, useMemo } from "react";
import { LayerPanelFallback } from "../components/LayerFallback";
import { drugLayers } from "../lib/layers";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { PageTabs, rowColumns, rowCsv } from "../components/rows";
import { Empty, ErrorBox, Loading, Panel, Pill, Stat, useAsync } from "../components/ui";
import { entity, v2Drug, type Drug, type V2Drug } from "../lib/data";
import { entityHref, setParams, useRoute } from "../lib/router";
import { EVIDENCE_STYLE, fmt, stageLabel } from "../lib/style";
import { visit } from "../lib/trail";

const LayerPanel = lazy(() => import("../components/LayerPanel"));
const PathExplainer = lazy(() => import("../components/PathExplainer").then((m) => ({ default: m.PathExplainer })));

export default function DrugPage() {
  const { id, params } = useRoute();
  const { data: d, error, retry } = useAsync(() => entity("drug", id!), [id]);
  const { data: x2 } = useAsync(() => v2Drug(id!).then((v) => ({ v })), [id]);
  const v = x2?.v ?? null;
  useEffect(() => { if (d) { visit({ id: d.id, name: d.name }); document.title = `${d.name} · Disease Intelligence Graph`; } }, [d]);
  const layers = useMemo(() => (d ? drugLayers(d) : []), [d]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what={id ?? "this drug"} /></div>;
  if (!d) return <Loading what="drug" />;
  const ind = d.indications;
  return (
    <div className="page" data-ready="1">
      <header className="mb-4">
        <div className="text-xs uppercase tracking-wide text-ink2">Drug</div>
        <h1 className="text-3xl font-semibold tracking-tight">{d.name}</h1>
        <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-ink2"><span>{d.id}</span>{d.type && <Pill>{d.type}</Pill>}
          {d.stage && <Pill>{stageLabel(d.stage)}</Pill>}</div>
        <div className="mt-3 grid max-w-3xl grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label="Targets" value={d.targets.length} sub={v?.targetsFull ? `${new Set(v.targetsFull.map((t) => t[0])).size} incl. measured off-targets` : undefined} /><Stat label="Approved for" value={ind.approved.length} />
          <Stat label="In trials for" value={ind.trials.length} /><Stat label="Hypotheses" value={d.hyps.length} />
        </div>
      </header>
      <PageTabs value={params.get("tab") ?? "targets"} tabs={[
        { key: "targets", label: `Targets (${d.targets.length})`, content: () => (
          <div className="space-y-4">
            {d.targets.length ? (
              <Panel title="Mechanism-of-action targets" subtitle="The intended targets (ChEMBL / Open Targets mechanisms)">
                <DataTable data={d.targets} columns={rowColumns({ nameHeader: "Gene", relation: false })} caption="Targets" csv={rowCsv(`${d.name}_targets`)} />
              </Panel>) : <Empty>No mechanism-of-action targets are recorded for this drug, so it has no network proximity scores.</Empty>}
            <OffTargets v={v} />
          </div>) },
        { key: "indications", label: "Indications", content: () => (
          <div className="grid gap-4 xl:grid-cols-2">
            {([["Approved", ind.approved], ["In clinical trials", ind.trials], ["Contraindicated", ind.contraindicated], ["Off-label", ind.offLabel]] as const)
              .filter(([, r]) => r.length).map(([t, r]) => (
                <Panel key={t} title={`${t} (${r.length})`}>
                  <DataTable data={[...r]} columns={rowColumns({ nameHeader: "Disease", relation: false })} caption={t} pageSize={10} csv={rowCsv(`${d.name}_${t}`)} />
                </Panel>))}
            {!ind.approved.length && !ind.trials.length && !ind.contraindicated.length && !ind.offLabel.length && <Empty>No indications recorded.</Empty>}
          </div>) },
        { key: "proximity", label: "Network proximity", hidden: !d.proximity.length && !v?.proxFull, content: () => <Proximity d={d} v={v} /> },
        { key: "safety", label: "Safety", content: () => <Safety v={v} name={d.name} /> },
        { key: "hypotheses", label: `Hypotheses (${d.hyps.length})`, hidden: !d.hyps.length, content: () => <Hyps d={d} why={params.get("why")} /> },
        { key: "layers", label: "Layer view", content: () => (
          <Suspense fallback={<LayerPanelFallback n={layers.length} />}>
            <LayerPanel name={d.name} layers={layers} note="Hypotheses and network proximity are predictions, not graph links; they have their own tabs." />
          </Suspense>) },
      ]} />
      <EntityClaims id={d.id} name={d.name} />
    </div>
  );
}

function OffTargets({ v }: { v: V2Drug | null }) {
  const rows = (v?.targetsFull ?? []).filter((t) => t[2] !== "mechanism");
  if (!rows.length) return <Empty>No measured off-target activity (≤ 1 µM) in DrugCentral or ChEMBL for this drug.</Empty>;
  return (
    <Panel title={`Measured binding (${rows.length})`} subtitle="Human targets with activity ≤ 1 µM (−log10 M ≥ 6) in DrugCentral or ChEMBL assays: off-targets as well as intended targets. Binding in an assay is not the same as an effect in patients.">
      <DataTable data={rows} caption="Measured binding" pageSize={15} initialSort={[{ id: "a", desc: true }]}
        columns={[
          { id: "g", header: "Gene", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0])}>{c.row.original[1]}</a> },
          { id: "a", header: "Activity (−log10 M)", accessorFn: (r) => r[3] ?? 0, cell: (c) => c.row.original[3]?.toFixed(2) ?? "" },
          { id: "s", header: "Source", accessorFn: (r) => r[2] },
        ]}
        csv={{ name: "measured_binding", header: ["gene", "symbol", "source", "activity"], row: (r) => [...r] }} />
    </Panel>
  );
}

function Proximity({ d, v }: { d: Drug; v: V2Drug | null }) {
  return (
    <div className="space-y-4">
      {v?.proxFull && v.nTargets && (
        <Panel title="Closest disease modules, with off-targets" subtitle={<>Proximity recomputed with {v.nTargets[1]} targets (mechanism {v.nTargets[0]} + measured off-targets;
          {" "}<Metric k="proxZFull">z with off-targets</Metric>). Both z-scores are shown so you can see what off-targets change.</>}>
          <DataTable data={v.proxFull} caption="Proximity with off-targets" pageSize={10} initialSort={[{ id: "zf", desc: false }]}
            columns={[
              { id: "d", header: "Disease", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0])}>{c.row.original[1]}</a> },
              { id: "zf", header: "z (+off-targets)", accessorFn: (r) => r[3], cell: (c) => c.row.original[3].toFixed(2) },
              { id: "zm", header: "z (mechanism)", accessorFn: (r) => r[2], cell: (c) => c.row.original[2].toFixed(2) },
              { id: "s", header: "Status", accessorFn: (r) => (r[4] ? "approved" : r[5] ? "in trials" : ""),
                cell: (c) => c.row.original[4] ? <Pill tone="good">approved</Pill> : c.row.original[5] ? <Pill>in trials</Pill> : null },
            ]}
            csv={{ name: `${d.name}_proximity_full`, header: ["disease", "name", "z_mechanism", "z_full", "approved", "in_trials"], row: (r) => [...r] }} />
        </Panel>
      )}
      {d.proximity.length > 0 && (
    <Panel title="Closest disease modules (mechanism targets)" subtitle={<>The {d.proximity.length} most proximal of {fmt(d.nScored)} module-tested diseases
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
    </Panel>)}
    </div>
  );
}

function EvHead({ ev, children }: { ev: string; children: React.ReactNode }) {
  return <span className="inline-flex items-center gap-1.5">{children}<span className="rounded bg-panel px-1.5 py-0.5 text-[10px] font-normal text-ink2">{EVIDENCE_STYLE[ev].label}</span></span>;
}

function Safety({ v, name }: { v: V2Drug | null; name: string }) {
  const s = v?.safety;
  if (!s) return <Empty>No safety records for {name} in this build (no warnings, label adverse events, FAERS signals or target liabilities were found).</Empty>;
  return (
    <div className="space-y-4">
      <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-950">
        <b>What is known about harms, by evidence type.</b> Kept separate on purpose: a curated withdrawal, a model-extracted label term and a reporting
        signal mean different things. This is a research summary, not prescribing information; dosing and clinical use are out of scope.
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title={<EvHead ev="curated">Regulatory warnings</EvHead>} subtitle="Withdrawals and boxed warnings (ChEMBL via Open Targets)">
          {s.warnings?.length ? <ul className="divide-y divide-line text-sm">{s.warnings.map((w, i) => (
            <li key={i} className="px-4 py-1.5">{w.type}{w.class ? ` · ${w.class}` : ""}<span className="text-xs text-ink2">{w.country ? ` · ${w.country}` : ""}{w.year ? ` · ${w.year}` : ""}</span></li>))}</ul>
            : <p className="p-4 text-sm text-ink2">None recorded.</p>}
        </Panel>
        <Panel title={<EvHead ev="curated">Target safety liabilities</EvHead>} subtitle={`Known safety events for this drug's targets and measured off-targets (Open Targets)${s.targetLiabilitiesTotal ? `; ${s.targetLiabilitiesTotal} in total` : ""}`}>
          {s.targetLiabilities?.length ? <ul className="max-h-72 divide-y divide-line overflow-y-auto text-sm">{s.targetLiabilities.map((t, i) => (
            <li key={i} className="px-4 py-1.5"><a className="link" href={entityHref(t.gene)}>{t.symbol}</a>{t.offTarget && <span className="ml-1"><Pill tone="warn">off-target</Pill></span>}
              <span className="text-xs text-ink2"> · {t.event} · {t.source}</span></li>))}</ul>
            : <p className="p-4 text-sm text-ink2">None recorded.</p>}
        </Panel>
        <Panel title={<EvHead ev="text_mined">Adverse events on drug labels</EvHead>} subtitle={s.labelEffects ? `Extracted from ${s.labelEffects.labels} labels (US/EU/UK/JP) by a language model (OnSIDES v3.1.1); ${fmt(s.labelEffects.total)} distinct terms; most frequent first` : "OnSIDES v3.1.1"}>
          {s.labelEffects?.top.length ? <ul className="columns-1 gap-4 px-4 py-2 text-sm sm:columns-2">{s.labelEffects.top.map(([n, k, bw]) => (
            <li key={n} className="break-inside-avoid py-0.5">{n} <span className="text-xs text-ink2">({k} label{k > 1 ? "s" : ""}){bw ? " · boxed warning" : ""}</span></li>))}</ul>
            : <p className="p-4 text-sm text-ink2">No label found for this drug in OnSIDES.</p>}
        </Panel>
        <Panel title={<EvHead ev="statistical">FDA adverse event reports</EvHead>} subtitle={s.faers ? `${fmt(s.faers.total)} events reported more often than expected (FAERS disproportionality via Open Targets); strongest first` : "FAERS via Open Targets"}>
          {s.faers?.top.length ? <ul className="columns-1 gap-4 px-4 py-2 text-sm sm:columns-2">{s.faers.top.map(([n, k, llr]) => (
            <li key={n} className="break-inside-avoid py-0.5">{n} <span className="text-xs text-ink2">({fmt(k)} reports, LLR {llr.toFixed(0)})</span></li>))}</ul>
            : <p className="p-4 text-sm text-ink2">No significant FAERS signals.</p>}
          <p className="px-4 pb-3 text-[11px] text-ink2">Voluntary reports, confounded by what the drug is used for. A signal is not proof of harm.</p>
        </Panel>
      </div>
      <Panel title={<EvHead ev="predicted">Close to adverse-event disease modules</EvHead>} subtitle={<>Adverse events whose disease module sits near this drug's targets (<Metric k="proxZFull">z ≤ −2</Metric>).
        A weak predictor of label adverse events (see Methods); a prompt to check, not a prediction.</>}>
        {s.aeProximity?.length ? <ul className="flex flex-wrap gap-2 p-4 text-sm">{s.aeProximity.map(([lab, id, z]) => (
          <li key={id}><a className="link" href={entityHref(id)}>{lab}</a> <span className="text-xs text-ink2">z {z.toFixed(1)}</span></li>))}</ul>
          : <p className="p-4 text-sm text-ink2">Not close to any of the adverse-event modules tested.</p>}
      </Panel>
    </div>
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
