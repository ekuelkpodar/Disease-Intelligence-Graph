import { EntityClaims } from "../components/EntityClaims";
import { TRIAL_LABEL, TRIAL_NOTE, trialStatus } from "../lib/trialStatus";
import { lazy, Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { EvidenceLadder } from "../components/EvidenceLadder";
import { DataTable } from "../components/DataTable";
import { DiseaseGlance } from "../components/DiseaseGlance";
import { FactorPanel } from "../components/Factors";
import { Fingerprint } from "../components/Fingerprint";
import { GeneticsActs } from "../components/GeneticsActs";
import { Metric } from "../components/Metric";
import { PageTabs, rowColumns, rowCsv, scoreKeyOf } from "../components/rows";
import { TissueBars } from "../components/charts";
import { Chip, Empty, ErrorBox, EvidenceBadge, Loading, Panel, Pill, Stat, useAsync } from "../components/ui";
import { diseaseEv, entity, EVIDENCE, vocab, type Disease, type Evidence, type Hyp, type Row, type Vocab } from "../lib/data";
import { entityHref, href, setParams, useRoute } from "../lib/router";
import { EVIDENCE_STYLE, fmt, pct, predLabel, pretty } from "../lib/style";
import { diseaseLayers } from "../lib/layers";
import { LayerPanelFallback } from "../components/LayerFallback";
import { visit } from "../lib/trail";
import { EnrichmentMap } from "../components/EnrichmentMap";
import { ModuleNetworks } from "../components/ModuleByNetwork";
import { Walkthrough } from "../components/Walkthrough";
import { CellTypes, ComorbidityTab, EndoPanel, FoodsPanel, HypFullPanel, useV2, V2Facts } from "../components/V2Disease";

const ModuleGraph = lazy(() => import("../components/ModuleGraph").then((m) => ({ default: m.ModuleGraph })));
const LayerPanel = lazy(() => import("../components/LayerPanel"));
const PathExplainer = lazy(() => import("../components/PathExplainer").then((m) => ({ default: m.PathExplainer })));

export default function DiseasePage() {
  const { id, params } = useRoute();
  const { data, error, retry } = useAsync(() => Promise.all([entity("disease", id!), vocab()]), [id]);
  useEffect(() => { if (data) { visit({ id: data[0].id, name: data[0].name }); document.title = `${data[0].name} · Disease Intelligence Graph`; } }, [data]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what={id ?? "this disease"} /></div>;
  if (!data) return <Loading what="disease" />;
  const [d, v] = data;
  const tab = params.get("tab") ?? "overview";
  return (
    <div className="page" data-ready="1">
      <Header d={d} />
      <PageTabs value={tab} tabs={[
        { key: "overview", label: "Overview", content: () => <Overview d={d} v={v} /> },
        { key: "genes", label: <>Genes & module <Count n={(d.counts.causal ?? 0) + (d.counts.gwasConf ?? 0)} /></>, content: () => <Genes d={d} /> },
        { key: "phenotypes", label: <>Phenotypes <Count n={d.counts.phenotypes} /></>, content: () => <Phenotypes d={d} v={v} /> },
        { key: "treatments", label: <>Treatments <Count n={(d.counts.approved ?? 0) + d.hyps.length} /></>, content: () => <Treatments d={d} why={params.get("why")} /> },
        { key: "related", label: "Related diseases", content: () => <Related d={d} /> },
        { key: "comorbidity", label: "Comorbidity", content: () => <ComorbidityTab id={d.id} name={d.name} /> },
        { key: "cells", label: "Cells & tissues", content: () => <Cells d={d} v={v} /> },
        { key: "walkthrough", label: "Walk-through", content: () => <Walkthrough d={d} /> },
        { key: "evidence", label: <>Evidence & sources <Count n={d.evTotal} /></>, content: () => <EvidenceTab d={d} /> },
      ]} />
      <EntityClaims id={d.id} name={d.name} />
    </div>
  );
}

const Count = ({ n }: { n?: number }) => (n ? <span className="ml-1 rounded-full bg-panel px-1.5 text-[11px] text-ink2">{fmt(n)}</span> : null);

function Header({ d }: { d: Disease }) {
  const [allSyn, setAllSyn] = useState(false);
  const [moreHead, setMoreHead] = useState(false);       // phone only: the full definition and identifier line
  return (
    <section className="mb-4 grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
      <div>
        <nav aria-label="MONDO ancestry" className="text-xs text-ink2">
          {d.lineage.map(([a, n], k) => <span key={a}>{k > 0 && <span aria-hidden> › </span>}<a className="hover:text-accent hover:underline" href={entityHref(a)}>{n}</a></span>)}
        </nav>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight">{d.name}</h1>
        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-ink2">
          <span>{d.id}</span><Pill>{pretty(d.cat)}</Pill>{d.rare && <Pill>rare</Pill>}
          {d.nChildren > 0 && <span>· {fmt(d.nChildren)} subtypes</span>}
        </div>
        <p className={`mt-2 max-w-prose text-sm leading-relaxed ${moreHead ? "" : "max-sm:line-clamp-4"}`} data-testid="disease-def">{d.def ?? <i className="text-ink2">MONDO has no definition for this disease.</i>}</p>
        {((d.def?.length ?? 0) > 200 || d.xrefs.length > 0) && <button type="button" className="link mt-1 text-xs sm:hidden" aria-expanded={moreHead}
          onClick={() => setMoreHead(!moreHead)}>{moreHead ? "Show less" : "Show the full description and identifiers"}</button>}
        {d.syn.length > 0 && <p className="mt-2 text-xs text-ink2"><span className="font-medium text-ink">Also known as: </span>
          {(allSyn ? d.syn : d.syn.slice(0, 8)).join(" · ")}
          {d.syn.length > 8 && <button type="button" className="link ml-1" onClick={() => setAllSyn(!allSyn)}>{allSyn ? "fewer" : `+${d.syn.length - 8} more`}</button>}</p>}
        {d.xrefs.length > 0 && <p className={`mt-1 text-[11px] text-ink2 ${moreHead ? "" : "max-sm:hidden"}`}>{d.xrefs.join(" · ")}</p>}
      </div>
      <div className="card p-3.5">
        <h2 className="mb-2 text-sm font-semibold">Evidence fingerprint</h2>
        <Fingerprint fp={d.fp} onPick={(l) => setParams({ tab: { genes: "genes", phenotypes: "phenotypes", drugs: "treatments" }[l] ?? "evidence" }, false)} />
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ overview
function Overview({ d, v }: { d: Disease; v: Vocab }) {
  const c = d.counts, m = d.module;
  const layers = useMemo(() => diseaseLayers(d), [d]);
  const tabLink = (tab: string, text: ReactNode) => <a className="link" href={href("disease", d.id, { tab })}>{text}</a>;
  const sentences: ReactNode[] = [];
  const genes = [c.causal && `${fmt(c.causal)} curated causal gene${c.causal > 1 ? "s" : ""}`,
    c.gwasConf && `${fmt(c.gwasConf)} GWAS gene${c.gwasConf > 1 ? "s" : ""} with L2G ≥ ${v.l2gMin}`].filter(Boolean);
  sentences.push(genes.length ? <>{d.name} has {tabLink("genes", genes.join(" and "))}
    {c.assoc ? <>, plus {fmt(c.assoc)} genes with weaker associations (statistical, text-mined or predicted)</> : null}.</>
    : <>{d.name} has no curated or confident GWAS genes in this graph{c.assoc ? <> ({fmt(c.assoc)} weaker associations)</> : null}.</>);
  if (m?.tested && m.z !== undefined) {
    const sig = (m.fdr ?? 1) < 0.05;
    sentences.push(<>Its {fmt(m.nGenes)} interactome genes {sig ? "form" : "do not form"} a significant {tabLink("genes", "interactome module")}{" "}
      (<Metric k="moduleZ" value={m.z}>z = {m.z.toFixed(1)}</Metric>{m.zPct !== undefined && <>, higher than {pct(1 - m.zPct)} of tested diseases</>};{" "}
      <Metric k="lcc" value={m.lcc}>largest connected component {m.lcc} genes</Metric> vs {m.lccRandom} expected).
      {sig && (m.lcc ?? 0) < 10 && <> The connected part is small, so treat the module as fragile.</>}</>);
  } else if (m && !m.tested) sentences.push(<>Module not tested: {m.reason}.</>);
  const drugs = [c.approved && `${fmt(c.approved)} approved drug${c.approved > 1 ? "s" : ""}`, c.trials && `${fmt(c.trials)} in clinical trials`,
    c.contraindicated && `${fmt(c.contraindicated)} contraindicated`].filter(Boolean);
  if (drugs.length || d.hyps.length) sentences.push(<>Treatments: {tabLink("treatments", drugs.join(", ") || "none recorded")}
    {d.hyps.length ? <>; {tabLink("treatments", `${d.hyps.length} repurposing hypothes${d.hyps.length > 1 ? "es" : "is"}`)} (network proximity, not evidence of benefit)</> : null}.</>);
  if (c.phenotypes) {
    const sys = new Set(d.phenotypes.flatMap((r) => (r[7] as number[]) ?? []));
    sentences.push(<>{tabLink("phenotypes", `${fmt(c.phenotypes)} HPO phenotypes`)} across {sys.size} organ systems.</>);
  } else sentences.push(<>No HPO phenotype annotations for this disease{d.children.length ? "; its subtypes may have some" : ""}.</>);
  if (d.related.sab.length) sentences.push(<>Closest disease modules: {d.related.sab.slice(0, 3).map(([id, n, s], i) => (
    <span key={id}>{i > 0 && ", "}<a className="link" href={entityHref(id)}>{n}</a> (<Metric k="sab" value={s}>s_AB {s.toFixed(2)}</Metric>)</span>))}.</>);
  if (d.tissue) {
    const top = [...d.tissue.z.map((z, i) => ({ z, t: v.tissues[i] }))].sort((a, b) => b.z - a.z).slice(0, 2);
    sentences.push(<>Its genes are most expressed in {tabLink("cells", top.map((x) => x.t).join(" and "))} (GTEx).</>);
  }
  return (
    <div className="space-y-4">
    <DiseaseGlance d={d} v={v} />
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <section aria-labelledby="summary-h" className="card p-4">
        <h2 id="summary-h" className="text-base font-semibold">What the graph says</h2>
        <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm leading-relaxed">{sentences.map((s, i) => <li key={i}>{s}</li>)}<V2Facts id={d.id} name={d.name} /></ul>
        <p className="mt-3 text-xs text-ink2">Generated from graph facts only. Statistical, text-mined and predicted links are associations, not causes.</p>
      </section>
      <aside className="space-y-3">
        <div className="grid grid-cols-2 gap-2">
          <Stat label="Approved drugs" value={fmt(c.approved ?? 0)} />
          <Stat label="Hypotheses" value={fmt(d.hyps.length)} />
          <Stat label="Curated causal genes" value={fmt(c.causal ?? 0)} />
          <Stat label={<>GWAS genes <Metric k="l2g" /></>} value={fmt(c.gwasConf ?? 0)} sub={c.gwas ? `${fmt(c.gwas)} at any L2G` : undefined} />
        </div>
        {d.gwasFrac !== null && <p className="text-xs text-ink2"><Metric k="gwasFrac" value={d.gwasFrac}>{pct(d.gwasFrac)} of module genes come from GWAS.</Metric></p>}
        <a className="link block text-sm" href={href("compare", null, { ids: d.id })}>Compare with another disease →</a>
        {d.children.length > 0 && (
          <details className="rounded-lg border border-line p-3 text-sm">
            <summary className="cursor-pointer font-medium">Subtypes ({fmt(d.nChildren)})</summary>
            <ul className="mt-2 max-h-60 space-y-0.5 overflow-y-auto text-xs">{d.children.map(([k, n]) => <li key={k}><a className="link" href={entityHref(k)}>{n}</a></li>)}</ul>
          </details>
        )}
      </aside>
    </div>
    <Suspense fallback={<LayerPanelFallback n={layers.length} />}>
      <LayerPanel name={d.name} layers={layers}
        note={d.hyps.length ? "Repurposing hypotheses are predictions, not graph links, so they are not drawn here; they are on the Treatments tab." : undefined} />
    </Suspense>
    </div>
  );
}

// ------------------------------------------------------------------ genes & module
function useEvidenceFilter() {
  const [on, setOn] = useState<Set<Evidence>>(new Set(EVIDENCE));
  const chips = (
    <span className="flex flex-wrap gap-1" role="group" aria-label="Evidence filter">
      {EVIDENCE.map((e) => <Chip key={e} on={on.has(e)} label={`${EVIDENCE_STYLE[e].label} evidence`}
        onClick={() => { const n = new Set(on); if (n.has(e)) n.delete(e); else n.add(e); setOn(n); }}>
        <EvidenceBadge ev={e} /></Chip>)}
    </span>
  );
  return { on, chips };
}

function Genes({ d }: { d: Disease }) {
  const { on, chips } = useEvidenceFilter();
  const rows = useMemo(() => d.genes.filter((r) => on.has(r[3])), [d, on]);
  const m = d.module;
  const inModule = useMemo(() => new Set(m?.tested ? m.genes.filter((g) => g[4] !== "D").map((g) => g[0]) : []), [m]);
  const cols = useMemo(() => {
    const base = rowColumns({ nameHeader: "Gene", scoreKey: scoreKeyOf });
    base.splice(1, 0, { id: "mod", header: "Module", accessorFn: (r: Row) => (inModule.has(r[0]) ? 1 : 0),
      cell: (c) => (inModule.has(c.row.original[0]) ? <span title="in the interactome module">●</span> : "") });
    return base;
  }, [inModule]);
  const total = Object.values(d.geneTotals).reduce((a, b) => a + (b ?? 0), 0);
  const geneSources = useMemo(() => [...new Set(d.genes.flatMap((r) => r[5]))].sort(), [d]);
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <Panel title="Genes" subtitle={<>Causal genes first, then GWAS loci, then associations. Showing the {fmt(d.genes.length)} strongest of
        {" "}{fmt(total)} gene edges; the Evidence tab and the KGX export list more.</>}>
        {total > 0 && <EvidenceLadder className="border-b border-line px-4 py-2.5" counts={d.geneTotals} unit="gene edges" label={`All gene edges of ${d.name} by evidence type`}
          sources={geneSources} sourcesNote={`Sources named on the ${fmt(d.genes.length)} strongest gene edges listed below; weaker edges may cite others.`} />}
        <DataTable data={rows} columns={cols} caption={`Genes linked to ${d.name}`} toolbar={chips} csv={rowCsv(`${d.id}_genes`)}
          placeholder="Filter genes" empty="No genes match the filters." />
      </Panel>
      <div className="min-w-0 space-y-3">
        {m?.tested ? (
          <>
            {m.z !== undefined && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label={<>LCC z <Metric k="moduleZ" value={m.z} /></>} value={m.z.toFixed(1)} sub={m.zPct !== undefined ? `above ${pct(1 - m.zPct)} of diseases` : undefined} />
                <Stat label={<>FDR <Metric k="fdr" value={m.fdr} /></>} value={(m.fdr ?? 1) < 0.001 ? "<0.001" : (m.fdr ?? 1).toFixed(3)} />
                <Stat label={<>LCC <Metric k="lcc" value={m.lcc} /></>} value={`${m.lcc} / ${m.nGenes}`} sub={`random ≈ ${m.lccRandom}`} />
                <Stat label="Genes in module" value={fmt(m.nGenes)} />
              </div>
            )}
            <Suspense fallback={<Loading what="network view" />}><ModuleGraph m={m} name={d.id.replace(":", "_")} /></Suspense>
            <ModuleNetworks id={d.id} />
            <p className="text-xs text-ink2">{m.diamondRun ? <>Orange nodes are <Metric k="diamond">DIAMOnD candidates</Metric>: genes predicted to join the module, not known disease genes.</>
              : "DIAMOnD module expansion was run for 10 showcase diseases only; none shown here."}</p>
          </>
        ) : <Empty>{m ? `No module view: ${m.reason}.` : "This disease has no genes in the protein interactome, so there is no module."}</Empty>}
        <GenesV2 id={d.id} />
        <EnrichmentMap id={d.id} name={d.name} />
      </div>
    </div>
  );
}

function GenesV2({ id }: { id: string }) {
  const { data } = useV2(id);
  const v = data?.v ?? null;
  return (
    <>
      <EndoPanel v={v} />
      {v?.gwasLoci ? <p className="text-sm"><a className="link" href={href("builder", null, { d: id })}>Build a module from this disease's {fmt(v.gwasLoci)} GWAS loci at your own thresholds →</a></p> : null}
    </>
  );
}

// ------------------------------------------------------------------ phenotypes
function Phenotypes({ d, v }: { d: Disease; v: Vocab }) {
  const has = d.phenotypes.filter((r) => r[2] === "HAS_PHENOTYPE");
  const not = d.phenotypes.filter((r) => r[2] === "NOT_HAS_PHENOTYPE");
  const groups = useMemo(() => {
    const g = new Map<number, Row[]>();
    for (const r of has) for (const s of ((r[7] as number[]) ?? []).length ? (r[7] as number[]) : [-1]) g.set(s, [...(g.get(s) ?? []), r]);
    return [...g.entries()].sort((a, b) => b[1].length - a[1].length);
  }, [has]);
  if (!has.length) return <Empty action={d.children.length ? <span className="text-xs">Subtypes: {d.children.slice(0, 8).map(([k, n], i) => <span key={k}>{i > 0 && " · "}<a className="link" href={entityHref(k, { tab: "phenotypes" })}>{n}</a></span>)}</span> : undefined}>
    HPO has no phenotype annotations for {d.name} in this build.{d.children.length ? " Annotations are usually made on specific subtypes:" : ""}</Empty>;
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink2">{fmt(d.counts.phenotypes ?? has.length)} phenotypes, grouped by organ system (a phenotype can sit in more than one).
        {d.phenotypes.length >= 400 && " Showing the first 400."}</p>
      <div className="columns-1 gap-3 md:columns-2 xl:columns-3">
        {groups.map(([s, rows]) => (
          <details key={s} open={rows.length <= 25} className="mb-3 break-inside-avoid rounded-lg border border-line">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium">{s < 0 ? "Other" : v.hpoSystems[s].replace(/^Abnormality of (the )?/, "")}
              <span className="ml-1 font-normal text-ink2">({rows.length})</span></summary>
            <ul className="border-t border-line text-xs">
              {rows.map((r) => (
                <li key={r[0]} className="flex items-baseline justify-between gap-2 px-3 py-1 odd:bg-panel">
                  <a className="link min-w-0" href={entityHref(r[0])}>{r[1]}</a>
                  <span className="flex shrink-0 items-center gap-2 text-ink2">{r[6] && <span>{r[6]}</span>}<EvidenceBadge ev={r[3]} /></span>
                </li>
              ))}
            </ul>
          </details>
        ))}
      </div>
      {not.length > 0 && <Panel title="Excluded features" subtitle="Phenotypes annotated as typically absent (helps distinguish similar diseases)">
        <ul className="flex flex-wrap gap-2 p-3 text-xs">{not.map((r) => <li key={r[0]}><a className="link" href={entityHref(r[0])}>{r[1]}</a></li>)}</ul></Panel>}
    </div>
  );
}

// ------------------------------------------------------------------ treatments
/** One row per drug: strongest evidence type, union of sources, distinct details. */
function byDrug(rows: Row[]): Row[] {
  const rank: Record<string, number> = { curated: 0, statistical: 1, text_mined: 2, predicted: 3 };
  const m = new Map<string, Row>();
  for (const r of rows) {
    const cur = m.get(r[0]);
    if (!cur) { m.set(r[0], [...r] as Row); continue; }
    if (rank[r[3]] < rank[cur[3]]) { cur[3] = r[3]; cur[4] = r[4]; }
    cur[5] = [...new Set([...cur[5], ...r[5]])];
    cur[6] = [...new Set([cur[6], r[6]].filter(Boolean))].join(" · ") || null;
  }
  return [...m.values()];
}

function DrugList({ title, rows: raw, total, note }: { title: string; rows: Row[]; total?: number; note?: string }) {
  const rows = useMemo(() => byDrug(raw), [raw]);
  if (!rows.length) return null;
  return (
    <Panel title={<>{title} <span className="font-normal text-ink2">({fmt(Math.max(total ?? 0, rows.length))} drugs)</span></>} subtitle={note}>
      <DataTable data={rows} columns={rowColumns({ nameHeader: "Drug", relation: false })} caption={title} pageSize={10}
        csv={rowCsv(title.toLowerCase().replace(/\s+/g, "_"))} placeholder="Filter drugs" />
    </Panel>
  );
}

function Treatments({ d, why }: { d: Disease; why: string | null }) {
  const c = d.counts;
  const cur = d.hyps.find((h) => h.drug === why);
  const none = !d.drugs.approved.length && !d.drugs.trials.length && !d.hyps.length && !d.drugs.contraindicated.length;
  return (
    <div className="space-y-4">
      {none && <Empty>No approved drugs, trials, contraindications or repurposing hypotheses for {d.name} in this graph.</Empty>}
      <div className="grid gap-4 xl:grid-cols-2">
        <DrugList title="Approved" rows={d.drugs.approved} total={c.approved} note="ChEMBL / Open Targets indications and drug labels (MeDIC)" />
        <DrugList title="In clinical trials" rows={d.drugs.trials} total={c.trials} note="Highest clinical stage reached for this disease" />
        <DrugList title="Contraindicated" rows={d.drugs.contraindicated} total={c.contraindicated} note="From drug labels (MeDIC); never hidden behind an indication" />
        <DrugList title="Off-label use" rows={d.drugs.offLabel} total={c.offLabel} note="CURE ID case reports (FDA/NCATS)" />
      </div>
      <TreatV2 id={d.id} />
      {d.hyps.length > 0 && (
        <section aria-labelledby="hyp-h" className="space-y-3">
          <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-950">
            <b id="hyp-h">Repurposing hypotheses, not recommendations.</b> Each drug's targets sit unusually close to this disease's genes in the
            protein network (<Metric k="proxZ">proximity z ≤ −2</Metric>). Proximity says nothing about efficacy, safety or direction of effect.
          </div>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
            <HypList hyps={d.hyps} sel={why} />
            {cur ? <Suspense fallback={<Loading what="path explainer" />}><PathExplainer from={cur.drug} fromKind="drug" disease={d.id} /></Suspense>
              : <Empty>Choose “why?” on a hypothesis to see the protein-network routes from the drug's targets to this disease's genes.</Empty>}
          </div>
        </section>
      )}
    </div>
  );
}

function TreatV2({ id }: { id: string }) {
  const { data } = useV2(id);
  const v = data?.v ?? null;
  if (!v) return null;
  return <div className="space-y-4"><HypFullPanel v={v} /><FoodsPanel v={v} /></div>;
}

function HypList({ hyps, sel }: { hyps: Hyp[]; sel: string | null }) {
  return (
    <Panel title="Hypotheses" csv={() => import("../lib/csv").then(({ downloadCsv }) => downloadCsv(["drug", "name", "z", "d_c", "targets", "in_trials", "approved_in_related", "trials_in_related"],
      hyps.map((h) => [h.drug, h.name, h.z, h.dc, h.nTargets, h.inTrials, h.approvedInLineage, h.trialsInLineage ?? ""]), "hypotheses"))}>
      <ul className="divide-y divide-line text-sm">
        {hyps.map((h) => (
          <li key={h.drug} className={`flex items-center justify-between gap-3 px-4 py-2 ${sel === h.drug ? "bg-accent/5" : ""}`}>
            <span className="min-w-0">
              <a className="link font-medium" href={entityHref(h.drug)}>{h.name}</a>
              <span className="ml-2 text-xs text-ink2"><Metric k="proxZ" value={h.z}>z {h.z.toFixed(2)}</Metric> · {h.nTargets} target{h.nTargets > 1 ? "s" : ""}</span>
              <span className="ml-2">{((st) => <span title={TRIAL_NOTE[st]}><Pill tone={st === "trials" ? "good" : st === "no_record" ? "warn" : undefined}>{TRIAL_LABEL[st]}</Pill></span>)(trialStatus(h.inTrials, h.approvedInLineage, h.trialsInLineage))}</span>
              {h.nTargets === 1 && <span className="ml-1 text-[11px] text-ink2">· single target: fragile</span>}
            </span>
            <button type="button" aria-pressed={sel === h.drug} onClick={() => setParams({ why: sel === h.drug ? null : h.drug })}
              className="shrink-0 rounded border border-line px-2 py-1 text-xs hover:border-accent hover:text-accent">why?</button>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

// ------------------------------------------------------------------ related
function NeighbourList({ title, rows, metric, note }: { title: string; rows: [string, string, number][]; metric?: string; note: ReactNode }) {
  return (
    <Panel title={title} subtitle={note}>
      {rows.length ? (
        <ul className="divide-y divide-line text-sm">
          {rows.map(([id, n, w]) => (
            <li key={id} className="flex items-center justify-between gap-2 px-4 py-1.5">
              <a className="link" href={entityHref(id)}>{n}</a>
              <span className="tabular text-xs text-ink2">{metric ? <Metric k={metric} value={w}>{w.toFixed(2)}</Metric> : fmt(w, w % 1 ? 2 : 0)}</span>
            </li>
          ))}
        </ul>
      ) : <p className="p-4 text-sm text-ink2">None.</p>}
    </Panel>
  );
}

function Related({ d }: { d: Disease }) {
  const r = d.related;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-3">
        <NeighbourList title="Molecular neighbours" rows={r.sab} metric="sab"
          note={d.module?.tested ? "Most overlapping interactome modules (lowest s_AB)" : "Only module-tested diseases have s_AB"} />
        <NeighbourList title="Shared genes" rows={r.sharedGenes} note="Most shared curated causal genes (Goh 2007 diseasome)" />
        <NeighbourList title="Shared symptoms" rows={r.sharedSymptoms} note="Most similar HPO profiles (IDF-weighted cosine, Zhou 2014)" />
      </div>
      <Panel title="Surprising pairs" subtitle="Linked in two or more layers, yet no shared MONDO ancestor below the top two levels">
        {r.surprising.length ? (
          <ul className="divide-y divide-line text-sm">
            {r.surprising.map(([id, n, k, layers, sg]) => (
              <li key={id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-1.5">
                <a className="link" href={entityHref(id)}>{n}</a>
                <span className="text-xs text-ink2">{k} layers: {layers.join(", ")}{sg ? ` · ${sg} shared genes` : ""} ·{" "}
                  <a className="link" href={href("compare", null, { ids: `${d.id},${id}` })}>compare</a></span>
              </li>
            ))}
          </ul>
        ) : <p className="p-4 text-sm text-ink2">None for this disease.</p>}
      </Panel>
      <p className="text-sm"><a className="link" href={href("disease", d.id, { tab: "comorbidity" })}>Clinical comorbidity (Austrian hospital data) →</a></p>
    </div>
  );
}

// ------------------------------------------------------------------ cells & tissues
function Cells({ d, v }: { d: Disease; v: Vocab }) {
  const { data } = useV2(d.id);
  return (
    <div className="space-y-4">
    <GeneticsActs id={d.id} />
    <FactorPanel id={d.id} />
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
      {d.tissue ? (
        <Panel title="Tissue lens" name={`tissue_${d.id.replace(":", "_")}`} svg
          subtitle={<>Mean <Metric k="tissueZ">expression z</Metric> of {d.tissue.n} disease genes per GTEx v10 tissue</>}>
          <div className="p-3"><TissueBars z={d.tissue.z} tissues={v.tissues} /></div>
        </Panel>
      ) : <Empty>Fewer than 3 of this disease's genes have GTEx expression, so there is no tissue profile.</Empty>}
      <div className="space-y-3">
        {data ? <CellTypes v={data.v} /> : <Loading what="cell types" />}
        {d.tissue?.top.map(([t, genes]) => (
          <Panel key={t} title={v.tissues[t]} subtitle="Disease genes most expressed here (gene z)">
            <ul className="tabular grid grid-cols-2 gap-x-4 px-4 py-2 text-xs">{genes.map(([g, z]) => <li key={g} className="flex justify-between"><span>{g}</span><span className="text-ink2">{z.toFixed(2)}</span></li>)}</ul>
          </Panel>
        ))}
      </div>
    </div>
    </div>
  );
}

// ------------------------------------------------------------------ evidence
function EvidenceTab({ d }: { d: Disease }) {
  const { data, error, retry } = useAsync(() => diseaseEv(d.id), [d.id]);
  const [pred, setPred] = useState("");
  if (error) return <ErrorBox error={error} retry={retry} what="the evidence table" />;
  if (!data) return <Loading what="evidence" />;
  const preds = [...new Set(data.rows.map((r) => r[2]))].sort();
  const rows = (pred ? data.rows.filter((r) => r[2] === pred) : data.rows) as unknown as Row[];
  return (
    <Panel title="Every edge touching this disease" subtitle={<>{fmt(data.rows.length)} of {fmt(data.total)} edges (strongest evidence first;
      the full list is in the KGX export). Source versions are listed under Methods.</>}>
      <DataTable data={rows} caption={`Evidence for ${d.name}`} pageSize={50}
        columns={rowColumns({ nameHeader: "Linked entity", scoreKey: scoreKeyOf }).slice(0, 5)}
        toolbar={<select aria-label="Relation" value={pred} onChange={(e) => setPred(e.target.value)} className="rounded border border-line px-2 py-1 text-sm">
          <option value="">all relations</option>{preds.map((p) => <option key={p} value={p}>{predLabel(p)}</option>)}</select>}
        csv={{ name: `${d.id}_evidence`, header: ["id", "name", "predicate", "evidence", "score", "sources"], row: (r) => r.slice(0, 6) }} />
    </Panel>
  );
}
