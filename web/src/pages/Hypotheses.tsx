// Every prediction in one place: repurposing (drug proximity), gene-disease link prediction, DIAMOnD module
// candidates. Each has a confidence, a validation status and a "why?" explainer. None enters the curated graph.
import type { ColumnDef } from "@tanstack/react-table";
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { DataTable } from "../components/DataTable";
import { DirectionBadge } from "../components/Direction";
import { DossierButton, HypothesisDossier } from "../components/HypothesisDossier";
import { parseDossierKey } from "../lib/dossier";
import { DIRECTION_CAVEAT, directionExport, directionLabel } from "../lib/direction";
import { Metric } from "../components/Metric";
import { PageTabs } from "../components/rows";
import { ErrorBox, Loading, Pill, Stat, useAsync } from "../components/ui";
import { ensembleIndex, hypotheses, hypothesesFull, noveltyIndex, v2Summary, v3Ensemble, v3Novelty, type Direction, type Ensemble, type EnsembleMeta, type EnsemblePath, type EnsembleRow, type HypFull, type NoveltyRow } from "../lib/data";
import { entityHref, setParams, useRoute } from "../lib/router";
import { fmt, pct, predLabel } from "../lib/style";
import { groupByDrug } from "../lib/hypGroups";
import { TRIAL_LABEL, TRIAL_NOTE, trialStatus, type TrialStatus } from "../lib/trialStatus";

const PathExplainer = lazy(() => import("../components/PathExplainer").then((m) => ({ default: m.PathExplainer })));
type R = unknown[];

const TONE: Record<TrialStatus, "good" | "warn" | undefined> = { trials: "good", approved_related: undefined, related_trials: undefined, no_record: "warn" };
function StatusPill({ s }: { s: TrialStatus }) {
  return <span className="relative whitespace-nowrap" title={TRIAL_NOTE[s]} data-testid="trial-status"><Pill tone={TONE[s]}>{TRIAL_LABEL[s]}</Pill><span className="sr-only"> ({TRIAL_NOTE[s]})</span></span>;
}

function WhyButton({ on, onClick }: { on: boolean; onClick: () => void }) {
  return <button type="button" aria-pressed={on} onClick={onClick} className="rounded border border-line px-2 py-0.5 text-xs hover:border-accent hover:text-accent">why?</button>;
}

export default function Hypotheses() {
  const { params } = useRoute();
  const { data: H, error, retry } = useAsync(hypotheses, []);
  useEffect(() => { document.title = "Hypotheses · Disease Intelligence Graph"; }, []);
  const why = params.get("why");
  const [whyFrom, whyTo] = why ? why.split("|") : [null, null];
  const q = params.get("q") ?? "";
  const sel = (from: string, to: string) => setParams({ why: why === `${from}|${to}` ? null : `${from}|${to}` });

  const repCols = useMemo<ColumnDef<R, unknown>[]>(() => [
    { id: "drug", header: "Drug", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0] as string)}>{c.row.original[1] as string}</a> },
    { id: "dis", header: "Disease", accessorFn: (r) => r[3], cell: (c) => <a className="link" href={entityHref(c.row.original[2] as string)}>{c.row.original[3] as string}</a> },
    { id: "z", header: "Proximity z", accessorFn: (r) => r[4], cell: (c) => <Metric k="proxZ" value={c.row.original[4] as number}>{(c.row.original[4] as number).toFixed(2)}</Metric> },
    { id: "t", header: "Targets", accessorFn: (r) => r[6], cell: (c) => <>{c.row.original[6] as number}{c.row.original[6] === 1 && <span className="text-ink2"> (fragile)</span>}</> },
    { id: "status", header: "Trial record", accessorFn: (r) => TRIAL_LABEL[trialStatus(!!r[7], r[8] as boolean, r[12] as boolean | undefined)],
      cell: (c) => <StatusPill s={trialStatus(!!c.row.original[7], c.row.original[8] as boolean, c.row.original[12] as boolean | undefined)} /> },
    { id: "dir", header: H?.repurposing.signedValidated === false ? "Direction (v3, exploratory)" : "Direction (v3)", accessorFn: (r) => directionLabel(r[9] as string | undefined),
      cell: (c) => <DirectionBadge d={c.row.original[9] as Direction | undefined} score={c.row.original[10] as number | null} /> },
    { id: "nnet", header: "Networks", accessorFn: (r) => r[11] ?? null,
      cell: (c) => c.row.original[11] == null ? <span className="text-ink2">–</span> : <span title="Interactomes (of 4) on which the drug is proximal, z ≤ −2">{c.row.original[11] as number}/4</span> },
    { id: "why", header: "", enableSorting: false, cell: (c) => <WhyButton on={why === `${c.row.original[0]}|${c.row.original[2]}`} onClick={() => sel(c.row.original[0] as string, c.row.original[2] as string)} /> },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [why, H]);
  const linkCols = useMemo<ColumnDef<R, unknown>[]>(() => [
    { id: "g", header: "Gene", accessorFn: (r) => r[3], cell: (c) => <a className="link" href={entityHref(c.row.original[2] as string)}>{c.row.original[3] as string}</a> },
    { id: "d", header: "Disease", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0] as string)}>{c.row.original[1] as string}</a> },
    { id: "s", header: "Score", accessorFn: (r) => r[4], cell: (c) => <Metric k="linkScore" value={c.row.original[4] as number}>{(c.row.original[4] as number).toFixed(3)}</Metric> },
    { id: "rank", header: "Rank in disease", accessorFn: (r) => r[5] },
    { id: "status", header: "Validation status", accessorFn: () => "not validated", cell: () => <Pill tone="warn">not validated</Pill> },
    { id: "why", header: "", enableSorting: false, cell: (c) => <WhyButton on={why === `${c.row.original[2]}|${c.row.original[0]}`} onClick={() => sel(c.row.original[2] as string, c.row.original[0] as string)} /> },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [why]);
  const diaCols = useMemo<ColumnDef<R, unknown>[]>(() => [
    { id: "g", header: "Gene", accessorFn: (r) => r[3], cell: (c) => <a className="link" href={entityHref(c.row.original[2] as string)}>{c.row.original[3] as string}</a> },
    { id: "d", header: "Disease module", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0] as string, { tab: "genes" })}>{c.row.original[1] as string}</a> },
    { id: "rank", header: "DIAMOnD rank", accessorFn: (r) => r[4] },
    { id: "p", header: "Connectivity p", accessorFn: (r) => r[5], cell: (c) => (c.row.original[5] as number).toExponential(1) },
    { id: "status", header: "Validation status", accessorFn: () => "method validated by leave-out", cell: () => <Pill>method validated, gene not</Pill> },
    { id: "why", header: "", enableSorting: false, cell: (c) => <WhyButton on={why === `${c.row.original[2]}|${c.row.original[0]}`} onClick={() => sel(c.row.original[2] as string, c.row.original[0] as string)} /> },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [why]);

  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what="the hypotheses" /></div>;
  if (!H) return <Loading what="hypotheses" />;
  const lpEval = H.linkPred.eval;
  const dirOf = new Map(H.repurposing.rows.map((r) => [`${r[0]}|${r[2]}`, [r[9] as Direction | undefined, r[10] as number | null, (r[11] as number | null | undefined) ?? null, r[12] === true] as const]));
  const whyDir = why ? dirOf.get(why)?.[0] : undefined;
  // ?dossier=<drug>|<disease> opens the dossier of one hypothesis; names come from the table rows when it is listed there
  const dossier = parseDossierKey(params.get("dossier"));
  const dossierRow = dossier ? H.repurposing.rows.find((r) => r[0] === dossier[0] && r[2] === dossier[1]) : undefined;
  const side = whyFrom && whyTo ? (
    <Suspense fallback={<Loading what="path explainer" />}>
      <PathExplainer from={whyFrom} fromKind={whyFrom.startsWith("CHEMBL") ? "drug" : "gene"} disease={whyTo}
        direction={whyDir} signed={why ? H.repurposing.signed?.[why] : undefined} validated={H.repurposing.signedValidated} />
    </Suspense>
  ) : null;
  // the table takes the full width until a row is opened; the explainer then sits beside it on a wide screen
  const layout = (table: React.ReactNode) => (
    <div className={side ? "grid gap-4 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]" : ""}>
      <div className="min-w-0">
        {!side && <p className="mb-2 text-sm text-ink2" data-testid="why-hint">Choose <span className="rounded border border-line px-1.5 py-0.5 text-xs">why?</span> on
          any row to see the protein-network routes behind it.</p>}
        <div className="card overflow-hidden">{table}</div>
      </div>
      {side && <div className="min-w-0 xl:sticky xl:top-[calc(var(--header-h)+3.5rem)] xl:self-start">{side}</div>}
    </div>
  );
  return (
    <div className="page" data-ready="1">
      <h1 className="text-2xl font-semibold tracking-tight">Hypotheses</h1>
      <div className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-950">
        <b>Every row here is a computational hypothesis, not a finding or a recommendation.</b> Predictions are kept out of the curated graph.
        Network proximity alone says nothing about efficacy or safety; the v3 direction label is a computed signal from
        signed signalling paths and genetic risk direction, not a clinical judgement. Not medical advice.
      </div>
      <div className="mt-4">
        <PageTabs value={params.get("tab") ?? "cards"} tabs={[
          { key: "cards", label: "Repurposing cards", content: () => <Cards q={q} dirOf={dirOf} dirExploratory={H.repurposing.signedValidated === false} /> },
          { key: "repurposing", label: `Drug repurposing (${fmt(H.repurposing.rows.length)})`, content: () => (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                <Stat label="Drug–disease pairs scored" value={fmt(H.repurposing.pairs)} />
                <Stat label={<>Ranks known indications <Metric k="auroc" value={H.repurposing.auroc} /></>} value={`AUROC ${H.repurposing.auroc.toFixed(2)}`} />
                <Stat label="Hypotheses (z ≤ −2, unapproved)" value={fmt(H.repurposing.rows.length)} />
                <Stat label="With a trial record for the disease" value={fmt(H.repurposing.rows.filter((r) => r[7]).length)} />
              </div>
              {layout(<DataTable data={H.repurposing.rows} columns={repCols} caption="Repurposing hypotheses" initialFilter={q}
                placeholder="Filter by drug or disease" initialSort={[{ id: "z", desc: false }]}
                csv={{ name: "repurposing_hypotheses", header: H.repurposing.cols, row: (r) => r }} />)}
            </div>) },
          { key: "links", label: `Gene–disease links (${fmt(H.linkPred.rows.length)})`, content: () => (
            <div className="space-y-3">
              <TimeSplitNote />
              <p className="text-sm text-ink2">Held-out evaluation (random split): <Metric k="auroc" value={lpEval?.popularity?.embedding_cosine?.auroc}>AUROC
                {" "}{lpEval?.uniform?.embedding_logreg?.auroc.toFixed(3)} against random genes, {lpEval?.popularity?.embedding_cosine?.auroc.toFixed(3)} against
                popularity-matched genes</Metric> (the harder, more honest test, because well-studied genes are linked to everything).</p>
              {layout(<DataTable data={H.linkPred.rows} columns={linkCols} caption="Link predictions" initialFilter={q} placeholder="Filter by gene or disease"
                csv={{ name: "link_predictions", header: H.linkPred.cols, row: (r) => r }} />)}
            </div>) },
          { key: "diamond", label: `DIAMOnD candidates (${fmt(H.diamond.rows.length)})`, content: () => (
            <div className="space-y-3">
              <p className="text-sm text-ink2"><Metric k="diamond">DIAMOnD</Metric> expanded 10 showcase disease modules. The method recovers hidden disease genes
                above chance in leave-10%-out tests, but each candidate gene is still unvalidated.</p>
              {layout(<DataTable data={H.diamond.rows} columns={diaCols} caption="DIAMOnD candidates" initialFilter={q} placeholder="Filter by gene or disease"
                csv={{ name: "diamond_candidates", header: H.diamond.cols, row: (r) => r }} />)}
            </div>) },
        ]} />
      </div>
      {dossier && <HypothesisDossier open drug={dossier[0]} disease={dossier[1]} drugName={dossierRow?.[1] as string | undefined}
        diseaseName={dossierRow?.[3] as string | undefined} onClose={() => setParams({ dossier: null })} />}
    </div>
  );
}

const SAFETY = ["drug warnings", "target liabilities", "label adverse events", "adverse-event modules nearby"];
const NETWORKS = 4;

/** direction label, signed consistency, networks (of 4) on which the drug is proximal, trial record on a related disease */
type DirOf = Map<string, readonly [Direction | undefined, number | null, number | null, boolean]>;
type Sort = "p" | "robust" | "z" | "novel";
type FullRow = HypFull["rows"][number];

const keyOf = (r: FullRow) => `${r[0]}|${r[2]}`;
/** Small probabilities keep two significant digits instead of rounding to 0%. */
const fmtP = (p: number) => (p >= 0.1 ? pct(p) : p >= 0.01 ? pct(p, 1) : `${Number((100 * p).toPrecision(2))}%`);
const setLabel = (e: EnsembleRow) => (e.in80 == null && e.in90 == null ? null : e.in80 ? "in the 80% set" : e.in90 ? "in the 90% set" : "outside the 90% set");
const linkable = (id: string) => /^(MONDO:|ENSG|CHEMBL|HP:|REACT:)/.test(id);
const topPath = (e?: EnsembleRow): EnsemblePath | undefined => e?.paths.reduce<EnsemblePath | undefined>((a, b) => (!a || (b.score ?? -Infinity) > (a.score ?? -Infinity) ? b : a), undefined);
/** "^-1" marks an edge stored in the other direction: the arrow points back. */
const relText = (rel: string | undefined) => (!rel ? "→" : rel.endsWith("^-1") ? `←[${predLabel(rel.slice(0, -3))}]—` : `—[${predLabel(rel)}]→`);
const pathText = (p: EnsemblePath) => p.nodes.map(([, n], i) => (i ? `${relText(p.relations[i - 1])} ${n}` : n)).join(" ");
const TDL = ["Tdark", "Tbio", "Tchem", "Tclin"];
const above = (p: number) => `above ${Math.round(100 * p)}%`;
/** One-line reading of the novelty description; every number comes from the file. */
function noveltyText(nv: NoveltyRow): string {
  const t = nv.medPct == null ? "targets: no paper count (not mapped)"
    : `targets studied ${above(nv.medPct)} of genes (median of ${nv.nT})${nv.least && nv.leastPct != null && nv.nT > 1 ? `; least studied ${nv.least[1]}, ${above(nv.leastPct)}` : ""}`;
  const u = nv.nUnder > 0 ? `; ${nv.nUnder} understudied target${nv.nUnder === 1 ? "" : "s"}` : "";
  const l = nv.tdl ? `; development level ${nv.tdl.map((k, i) => (k ? `${k} ${TDL[i]}` : null)).filter(Boolean).join(", ") || "unknown"}` : "";
  const d = nv.disPct == null ? "disease: no paper count (not mapped)" : `disease studied ${above(nv.disPct)} of diseases`;
  return `${t}${u}${l}; ${d}`;
}
const TRIALS_NOTE = "Failed or stopped trials are not shown: ClinicalTrials.gov data is used locally only (licence), so nothing here says whether a trial failed.";

/** How far the calibrated score can be trusted, from the benchmark row of the stacker (meta.validated). */
function ensembleStatus(m: EnsembleMeta): string {
  const d = m.deltaVsPopularity;
  const ci = d ? ` (Δ AUROC ${d[0] > 0 ? "+" : ""}${d[0].toFixed(3)}, 95% CI ${d[1].toFixed(3)} to ${d[2].toFixed(3)})` : "";
  return m.validated === true ? `Validated: the ensemble beat popularity on the zero-shot benchmark split${ci}.`
    : m.validated === false ? `Exploratory: the ensemble did not beat popularity on the zero-shot benchmark split${ci}.`
      : "Exploratory: the ensemble has not been benchmarked against popularity.";
}

function EnsembleNote({ ens }: { ens: Ensemble }) {
  const m = ens.meta, ok = m.validated === true;
  const cov = Object.entries(m.coverage ?? {}).sort((a, b) => b[1][0] - a[1][0]);
  return (
    <div data-testid="ensemble-note" className={`rounded-md px-3 py-2 text-sm ring-1 ${ok ? "bg-panel ring-line" : "bg-amber-50 text-amber-950 ring-amber-200"}`}>
      <b>Calibrated score (v3 ensemble{ok ? "" : ", exploratory"}).</b> {ensembleStatus(m)}{" "}
      It stacks {ens.nComponents ?? "several"} component scorers with popularity and literature as covariates; the weights are cross-fitted
      over disease groups, not strictly prospective. <a className="link" href="#/methods#v3-benchmark">Benchmark →</a>
      {(m.ece != null || cov.length > 0) && <span className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs">
        {m.ece != null && <Metric k="ece" value={m.ece}>calibration error (ECE) {m.ece.toFixed(3)}</Metric>}
        {m.baseRate != null && <span>base rate {fmtP(m.baseRate)}</span>}
        {cov.map(([a, [target, got, share]]) => <Metric key={a} k="conformal" value={target}>{pct(target)} set: covered {pct(got, 1)} of held-out indications, median set = {pct(share, 1)} of drugs</Metric>)}
      </span>}
    </div>
  );
}

function Cards({ q, dirOf, dirExploratory }: { q: string; dirOf: DirOf; dirExploratory: boolean }) {
  // the ensemble file is optional (Phase 5e may not have been run): without it the cards are the v2 cards
  const { data, error, retry } = useAsync(() => Promise.all([hypothesesFull(), v2Summary(), v3Ensemble().catch(() => null), v3Novelty().catch(() => null)]), []);
  const [text, setText] = useState(q);
  const [few, setFew] = useState(false);
  const [trials, setTrials] = useState(false);
  const [clean, setClean] = useState(false);
  const [dir, setDir] = useState<"" | Direction>("");
  const [sortBy, setSortBy] = useState<Sort | null>(null);
  const [perDrug, setPerDrug] = useState(true);   // one card per drug: a drug and its near-identical disease terms fold into one
  const [n, setN] = useState(24);
  const [more, setMore] = useState(false);    // phone only: the filter options are folded until asked for
  // compact cards by default; the choice is remembered in this browser
  const [detailed, setDet] = useState(() => localStorage.getItem("dig-hyp-detail") === "1");
  const setDetailed = (v: boolean) => { localStorage.setItem("dig-hyp-detail", v ? "1" : "0"); setDet(v); };
  const ens = data?.[2] ?? null;
  const E = useMemo(() => (ens ? ensembleIndex(ens) : null), [ens]);
  const nov = data?.[3] ?? null;
  const NV = useMemo(() => (nov ? noveltyIndex(nov) : null), [nov]);
  // default order: the calibrated score when the ensemble file is there; otherwise how many of the four protein
  // networks agree (ties keep the file order, most proximal first). Raw proximity alone depends heavily on the network.
  const sort: Sort = sortBy ?? (ens ? "p" : "robust");
  const rows = useMemo(() => {
    if (!data) return [];
    const t = text.toLowerCase();
    const against = (k: string) => dirOf.get(k)?.[0] === "likely_harmful" || E?.get(k)?.contra === true;
    const out = data[0].rows.filter((r) => (!t || r[1].toLowerCase().includes(t) || r[3].toLowerCase().includes(t)) && (!few || r[7] <= 5) && (!trials || r[8])
      && (!dir || (dirOf.get(keyOf(r))?.[0] ?? "direction_unknown") === dir) && (!clean || !against(keyOf(r))));
    const p = (r: FullRow) => E?.get(keyOf(r))?.p ?? -1;
    const robust = (r: FullRow) => (dirOf.get(keyOf(r))?.[2] ?? 0) + (E?.get(keyOf(r))?.nAgree ?? 0);
    // Array.sort is stable: ties keep the file order (z with off-targets, most proximal first)
    if (sort === "p") out.sort((a, b) => p(b) - p(a));
    else if (sort === "robust") out.sort((a, b) => robust(b) - robust(a) || p(b) - p(a));
    else if (sort === "novel") { const lp = (r: FullRow) => NV?.get(keyOf(r))?.leastPct ?? 2; out.sort((a, b) => lp(a) - lp(b)); }
    else out.sort((a, b) => a[5] - b[5]);
    return out;
  }, [data, text, few, trials, dir, clean, sort, dirOf, E, NV]);
  const groups = useMemo(() => (perDrug ? groupByDrug(rows, (r) => r[0]) : rows.map((r) => ({ lead: r, others: [] as FullRow[] }))), [rows, perDrug]);
  if (error) return <ErrorBox error={error} retry={retry} what="the repurposing cards" />;
  if (!data) return <Loading what="repurposing cards" />;
  const t = data[1].targets as Record<string, number> | undefined;
  const sel = "field px-2 py-1";
  const active = [few, trials, clean, dir !== ""].filter(Boolean).length;   // shown on the folded button, so a hidden filter is never silent
  return (
    <div className="space-y-3">
      {t && <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Stat label="Hypotheses with off-targets" value={fmt(t.hypotheses_full)} sub={`${fmt(t.hypotheses_moa)} with mechanism targets only`} />
        <Stat label="In both" value={fmt(t.hypotheses_in_both)} sub={`${fmt(t.moa_hypotheses_lost_with_off_targets)} drop out with off-targets`} />
        <Stat label={<>AUROC, + off-targets <Metric k="auroc" value={t.auroc_full} /></>} value={t.auroc_full.toFixed(3)} sub={`mechanism only ${t.auroc_moa.toFixed(3)}`} />
        <Stat label="Median targets per drug" value={`${t.median_targets_moa} → ${t.median_targets_full}`} sub="mechanism → + measured off-targets" />
      </div>}
      {ens && <EnsembleNote ens={ens} />}
      {nov?.meta.allAboveMedian != null && !!nov.meta.withTargetPapers && <p data-testid="novelty-note" className="rounded-md bg-panel px-3 py-2 text-sm ring-1 ring-line">
        <b>How novel are these?</b> In {fmt(nov.meta.allAboveMedian)} of {fmt(nov.meta.withTargetPapers)} hypotheses ({pct(nov.meta.allAboveMedian / nov.meta.withTargetPapers)}) every
        mechanism target is more studied than the median gene. Drug targets are well studied almost by definition, so a high share is
        expected. Each card shows where its targets and disease sit; it is a description, not a score. <a className="link" href="#/methods#v3-benchmark">Why popularity matters →</a>
      </p>}
      <div className="card flex flex-wrap items-center gap-x-4 gap-y-2.5 px-3.5 py-3 text-sm" data-testid="card-filters">
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter by drug or disease" aria-label="Filter cards"
          className="field w-full px-2.5 py-1.5 sm:w-64" />
        {/* below 640 px the options fold behind one button so the first card is nearer the top; from 640 px up
            the wrapper is display: contents and the panel is laid out exactly as before */}
        {/* .btn sets its own display outside the utility layer, so the wrapper is what hides it from 640 px up */}
        <div className="w-full sm:hidden">
          <button type="button" data-testid="filters-toggle" aria-expanded={more} aria-controls="card-filter-options" onClick={() => setMore(!more)}
            className="btn min-h-[44px] w-full justify-between px-3 py-2">
            <span>Filters and sort{active > 0 && <> ({active} active)</>}</span>
            <span aria-hidden>{more ? "▴" : "▾"}</span>
          </button>
        </div>
        <div id="card-filter-options" role="group" aria-label="Filters and sort"
          className={`${more ? "flex" : "hidden"} w-full flex-wrap items-center gap-x-4 gap-y-2.5 sm:contents`}>
        <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={few} onChange={(e) => setFew(e.target.checked)} />≤ 5 targets (easier to interpret)</label>
        <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={trials} onChange={(e) => setTrials(e.target.checked)} />has a trial record</label>
        <label className="inline-flex items-center gap-1.5" title="A drug is often proximal to a disease and to its broader and narrower terms with almost the same score. Grouped, each drug gets one card and the other diseases are listed on it.">
          <input type="checkbox" checked={perDrug} onChange={(e) => setPerDrug(e.target.checked)} />one card per drug</label>
        <label className="inline-flex items-center gap-1.5"><input type="checkbox" className="shrink-0" checked={clean} onChange={(e) => setClean(e.target.checked)} />
          <span>hide hypotheses with counter-evidence <span className="text-ink2">({ens ? "risk-raising signed paths or a contraindication" : "risk-raising signed paths"})</span></span></label>
        <label className="inline-flex items-center gap-1.5" title={DIRECTION_CAVEAT}>Signed-path direction
          <select value={dir} onChange={(e) => setDir(e.target.value as "" | Direction)} className={sel}>
            <option value="">any</option><option value="likely_therapeutic">risk-lowering (model)</option>
            <option value="likely_harmful">risk-raising (model)</option><option value="direction_unknown">unresolved</option>
          </select></label>
        <label className="inline-flex items-center gap-1.5">Sort by
          <select value={sort} onChange={(e) => setSortBy(e.target.value as Sort)} className={sel}>
            {ens && <option value="p">calibrated score</option>}
            <option value="robust">robustness</option><option value="z">proximity z</option>
            {nov && <option value="novel">least-studied target first</option>}
          </select></label>
        <label className="inline-flex items-center gap-1.5" title="Show every score, the supporting path and the safety record on each card">
          <input type="checkbox" checked={detailed} onChange={(e) => setDetailed(e.target.checked)} />show details on every card</label>
        </div>
      </div>
      <p className="text-sm text-ink2" aria-live="polite" data-testid="card-count">{perDrug
        ? <><b className="font-semibold text-ink">{fmt(groups.length)}</b> {groups.length === 1 ? "drug" : "drugs"}, {fmt(rows.length)} {rows.length === 1 ? "hypothesis" : "hypotheses"}</>
        : <><b className="font-semibold text-ink">{fmt(rows.length)}</b> hypotheses</>}{groups.length > n && <>, showing the first {fmt(n)}</>}</p>
      <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {groups.slice(0, n).map(({ lead: r, others }) => <Card key={r[0] + r[2]} detailed={detailed} r={r} dir={dirOf.get(keyOf(r))} ens={ens} e={E?.get(keyOf(r))} nv={NV?.get(keyOf(r))} dirExploratory={dirExploratory}
          others={others} onShowAll={() => { setText(r[1]); setPerDrug(false); }} />)}
      </ul>
      {groups.length > n && <div className="text-center"><button type="button" className="btn px-4 py-2 text-sm" onClick={() => setN(n + 24)}>Show 24 more</button></div>}
    </div>
  );
}

interface CardProps { others?: FullRow[]; onShowAll?: () => void; detailed: boolean; r: FullRow; dir?: DirOf extends Map<string, infer V> ? V : never; ens: Ensemble | null; e?: EnsembleRow; nv?: NoveltyRow; dirExploratory: boolean }

const safetyText = (sf: FullRow[9]) => (sf.some(Boolean)
  ? sf.map((k, i) => (k ? `${fmt(k)} ${SAFETY[i]}` : null)).filter(Boolean).join(" · ") : "none recorded (absence of records is not evidence of safety)");

/** Citation-style summary of one card. Only fields shown on the card, every number from the data files. */
function cardMarkdown({ r, dir, ens, e, nv, dirExploratory }: CardProps): string {
  const [drug, dn, dis, disn, zm, zf, nm, nf, inTrials, sf] = r;
  const d = dir?.[0] ?? "direction_unknown", path = topPath(e);
  const L = [`### ${dn} → ${disn}`, "", "Computational hypothesis, not medical advice.", "",
    `- Drug: ${dn} (${drug})`, `- Disease: ${disn} (${dis})`,
    `- Proximity z with off-targets: ${zf.toFixed(2)}; mechanism targets only: ${zm.toFixed(2)}${zm > -2 ? " (not proximal)" : ""}`,
    `- Targets: ${nm} mechanism, ${nf} with off-targets`,
    `- Direction of effect${dirExploratory ? " (exploratory)" : ""}: ${directionExport(d)}${dir?.[1] != null && d !== "direction_unknown" ? `, signed consistency ${dir[1] > 0 ? "+" : ""}${dir[1].toFixed(2)}` : ""}. ${DIRECTION_CAVEAT}`,
    `- Trial record: ${TRIAL_LABEL[trialStatus(inTrials, false, dir?.[3])]}. ${TRIAL_NOTE[trialStatus(inTrials, false, dir?.[3])]}`];
  if (ens && e) {
    const set = setLabel(e);
    if (e.p != null) L.push(`- Calibrated ensemble score${ens.meta.validated === true ? "" : " (exploratory)"}: ${fmtP(e.p)}${e.rank != null ? `, rank ${fmt(e.rank)} among drugs for this disease` : ""}${set ? `, ${set}` : ""}`);
    L.push(`- ${ensembleStatus(ens.meta)}`);
  } else if (ens) L.push("- Calibrated ensemble score: not scored by the ensemble");
  const rob = [dir?.[2] != null ? `proximal on ${dir[2]} of ${NETWORKS} networks` : null,
    e?.nAgree != null ? `${e.nAgree}${ens?.nComponents != null ? ` of ${ens.nComponents}` : ""} ensemble components rank the drug in the top 10%${e.agree.length ? ` (${e.agree.join(", ")})` : ""}` : null].filter(Boolean);
  if (rob.length) L.push(`- Robustness: ${rob.join("; ")}`);
  const against = [d === "likely_harmful" ? "signed paths point in the risk-raising direction (model output; did not predict held-out outcomes)" : null,
    e?.contra ? `contraindicated for the disease or its lineage (text-mined, MeDIC)${e.contraNames.length ? `: ${e.contraNames.map(([id, n]) => `${n} (${id})`).join(", ")}` : ""}` : null,
    e?.safetyEvents ? `${fmt(e.safetyEvents)} target safety liabilities${e.safetyExamples.length ? ` (e.g. ${e.safetyExamples.join(", ")})` : ""}` : null].filter(Boolean);
  L.push(`- Counter-evidence: ${against.length ? against.join("; ") : e ? "none of the checked kinds recorded (not evidence of safety or benefit)" : "only the signed-path direction was checked; it is not risk-raising (not evidence of safety or benefit)"}`);
  if (nv) L.push(`- How novel (paper counts; a description, not a score): ${noveltyText(nv)}`);
  L.push(`- Trial failures: ${TRIALS_NOTE}`);
  L.push(`- Safety record: ${safetyText(sf)}`);
  if (path) L.push(`- Top supporting path (path model${path.score != null ? `, score ${path.score.toFixed(2)}` : ""}; a model explanation, not a mechanism): ${pathText(path)}`);
  L.push("", `Source: Disease Intelligence Graph (research tool, not for clinical decision-making), ${location.origin}${location.pathname}#/hypotheses?q=${encodeURIComponent(dn)}. Retrieved ${new Date().toISOString().slice(0, 10)}.`);
  return L.join("\n");
}

async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  const ta = Object.assign(document.createElement("textarea"), { value: text });
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  if (!ok) throw new Error("copy failed");
}

function CopyMarkdown({ make }: { make: () => string }) {
  const [state, setState] = useState<"" | "Copied" | "Copy failed">("");
  const click = () => copyText(make()).then(() => setState("Copied"), () => setState("Copy failed")).then(() => setTimeout(() => setState(""), 2500));
  return (
    <span className="inline-flex items-center gap-2">
      <button type="button" onClick={click} className="tap btn px-2 py-1 text-xs">Copy as markdown</button>
      <span role="status" className="text-xs text-ink2">{state}</span>
    </span>
  );
}

function PathChain({ p }: { p: EnsemblePath }) {
  return (
    <ol className="mt-0.5 flex flex-wrap items-baseline gap-x-1 gap-y-0.5" aria-label={`Path: ${pathText(p)}`}>
      {p.nodes.map(([id, name], i) => (
        <li key={i} className="inline-flex items-baseline gap-1">
          {i > 0 && <span className="whitespace-nowrap text-ink2">{relText(p.relations[i - 1])}</span>}
          {linkable(id) ? <a className="link" href={entityHref(id)}>{name}</a> : <span>{name}</span>}
        </li>))}
    </ol>
  );
}

/** Chip with its full reading as a tooltip and as screen-reader text. */
const Tag = ({ title, children }: { title: string; children: React.ReactNode }) => <span title={title}><Pill>{children}</Pill><span className="sr-only"> ({title})</span></span>;

function Card(props: CardProps) {
  const { r, dir, ens, e, nv } = props;
  const [drug, dn, dis, disn, zm, zf, nm, nf, inTrials, sf] = r;
  const exploratory = ens?.meta.validated !== true;
  const set = e ? setLabel(e) : null, path = topPath(e), nNet = dir?.[2];
  const harmful = dir?.[0] === "likely_harmful";
  // each card can be opened on its own; the page switch opens or closes them all
  const [open, setOpen] = useState(props.detailed);
  useEffect(() => setOpen(props.detailed), [props.detailed]);
  const act = "tap btn px-2 py-1";            // every action on a card looks the same, link or button
  return (
    <li className="card flex flex-col p-4 text-sm" data-testid="hyp-card">
      <div className="text-[11px] uppercase tracking-wide text-ink2">Hypothesis, not a recommendation</div>
      <h3 className="quiet-links mt-1 text-[15px] font-semibold leading-snug"><a className="link" href={entityHref(drug)}>{dn}</a> <span aria-hidden className="text-ink2">→</span><span className="sr-only"> for </span> <a className="link" href={entityHref(dis)}>{disn}</a></h3>
      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs" data-testid="card-summary">
        <StatusPill s={trialStatus(inTrials, false, dir?.[3])} />
        <DirectionBadge d={dir?.[0]} score={dir?.[1]} />
        {ens && e?.p != null && <span className="tabular rounded-full bg-panel px-2 py-0.5"><b className="font-semibold">{fmtP(e.p)}</b> <span className="text-ink2">calibrated{exploratory && ", exploratory"}</span></span>}
        <span className="tabular rounded-full bg-panel px-2 py-0.5"><span className="text-ink2">z</span> {zf.toFixed(2)}</span>
      </div>
      {!!props.others?.length && <p className="mt-2 text-xs text-ink2" data-testid="card-others">
        Same drug, {props.others.length} more {props.others.length === 1 ? "disease" : "diseases"}: {props.others.slice(0, 3).map((o) => o[3]).join("; ")}{props.others.length > 3 && "; …"}{" "}
        <button type="button" className="tap link" onClick={props.onShowAll}>Show each as a card</button>
      </p>}
      {ens && <div className="mt-3 rounded-lg bg-panel px-3 py-2 text-xs" data-testid="counter-evidence">
        <div className="font-medium">Counter-evidence</div>
        <ul className="mt-0.5 list-disc space-y-0.5 pl-4">
          {harmful && <li data-testid="direction-counter">Signed paths point in the risk-raising direction: in the network model the drug pushes genetic risk genes the risk-increasing way. A model output that did not predict held-out outcomes.</li>}
          {e?.contra && <li>Contraindicated for the disease or its MONDO lineage (text-mined, MeDIC){e.contraNames.length > 0 && <>:{" "}
            {e.contraNames.map(([id, name], i) => <span key={id}>{i > 0 && ", "}{linkable(id) ? <a className="link" href={entityHref(id)}>{name}</a> : name}</span>)}</>}.</li>}
          {!!e?.safetyEvents && <li>{fmt(e.safetyEvents)} target safety {e.safetyEvents === 1 ? "liability" : "liabilities"} (Open Targets){e.safetyExamples.length > 0 && <>, e.g. {e.safetyExamples.join(", ")}</>}.</li>}
          {!harmful && !e?.contra && !e?.safetyEvents && <li className="text-ink2">{e ? "None of the checked kinds recorded (not evidence of safety or benefit)." : "Not checked for this pair beyond direction."}</li>}
          <li className="text-ink2">{TRIALS_NOTE}</li>
        </ul>
      </div>}
      <details className="mt-2 text-xs" open={open} onToggle={(ev) => setOpen((ev.target as HTMLDetailsElement).open)} data-testid="card-details">
        <summary className="cursor-pointer select-none py-1 font-medium text-ink2 hover:text-ink">Scores, robustness and safety record</summary>
      <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
        {ens && <><dt className="text-ink2"><Metric k="calP" value={e?.p ?? undefined}>Calibrated score{exploratory && " (exploratory)"}</Metric></dt>
          <dd className="tabular">{e?.p != null ? <><b className="font-semibold">{fmtP(e.p)}</b>{e.rank != null && <span className="text-ink2"> · rank {fmt(e.rank)} for this disease</span>}</>
            : <span className="text-ink2">not scored by the ensemble</span>}</dd></>}
        {set && <><dt className="text-ink2"><Metric k="conformal">Conformal set</Metric></dt><dd>{set}</dd></>}
        <dt className="text-ink2"><Metric k="proxZFull">z with off-targets</Metric></dt><dd className="tabular">{zf.toFixed(2)}</dd>
        <dt className="text-ink2"><Metric k="proxZ">z, mechanism only</Metric></dt><dd className="tabular">{zm.toFixed(2)}{zm > -2 && <span className="text-ink2"> (not proximal)</span>}</dd>
        <dt className="text-ink2">Targets</dt><dd className="tabular">{nm} mechanism, {nf} with off-targets{nf === 1 && <span className="text-ink2"> (fragile)</span>}</dd>
        {(nNet != null || e?.nAgree != null) && <><dt className="text-ink2"><Metric k="robustness">Robustness</Metric></dt>
          <dd className="flex flex-wrap gap-1">
            {nNet != null && <Tag title={`Proximal (z ≤ −2) on ${nNet} of ${NETWORKS} interactomes`}>{nNet}/{NETWORKS} networks</Tag>}
            {e?.nAgree != null && <Tag title={`${e.nAgree}${ens?.nComponents != null ? ` of ${ens.nComponents}` : ""} ensemble components rank the drug in the disease's top 10%${e.agree.length ? `: ${e.agree.join(", ")}` : ""}`}>
              {e.nAgree}{ens?.nComponents != null && `/${ens.nComponents}`} components agree</Tag>}
          </dd></>}
        {nv && <><dt className="text-ink2"><Metric k="novelty" value={nv.medPct ?? undefined}>How novel?</Metric></dt>
          <dd data-testid="novelty">{noveltyText(nv)}{nv.least && nv.nT > 1 && <> <a className="link" href={entityHref(nv.least[0])} aria-label={`Open ${nv.least[1]}`}>→</a></>}</dd></>}
      </dl>
      {path && <div className="mt-2 text-xs" data-testid="top-path">
        <div className="font-medium">Top supporting path <span className="font-normal text-ink2">(path model{path.score != null && <>, score {path.score.toFixed(2)}</>}; a model explanation, not a mechanism)</span></div>
        <PathChain p={path} />
      </div>}
      <p className="mt-2 text-xs"><span className="text-ink2">Safety: </span>{safetyText(sf)}</p>
      </details>
      <div className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-line pt-3 text-xs" data-testid="card-actions">
        <a className={act} href={entityHref(dis, { tab: "treatments", why: drug })}>Why? Network paths →</a>
        {dir?.[0] && dir[0] !== "direction_unknown" && <a className={act} href={`#/hypotheses?tab=repurposing&q=${encodeURIComponent(dn)}&why=${encodeURIComponent(`${drug}|${dis}`)}`}>Direction evidence →</a>}
        <a className={act} href={entityHref(drug, { tab: "safety" })}>Safety record →</a>
        <DossierButton drug={drug} disease={dis} label={`${dn} → ${disn}`} />
        <CopyMarkdown make={() => cardMarkdown(props)} />
      </div>
    </li>
  );
}

function TimeSplitNote() {
  const { data } = useAsync(v2Summary, []);
  const ts = data?.timesplit as { results: Record<string, { median_auroc: number }>; train_release: string; test_release: string; diseases: number } | undefined;
  if (!ts) return null;
  const r = ts.results;
  return (
    <p className="rounded-md bg-panel px-3 py-2 text-sm">Harder test (time split): trained on Open Targets {ts.train_release} and scored on genetic associations new by {ts.test_release}
      {" "}({ts.diseases} diseases), gene popularity alone reaches median AUROC {r.popularity.median_auroc.toFixed(2)}, network embeddings {r.multimodal.median_auroc.toFixed(2)}.
      Read these predictions with that in mind. <a className="link" href={"#/methods#v2-timesplit"}>Details</a></p>
  );
}
