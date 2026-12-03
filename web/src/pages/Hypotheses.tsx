// Every prediction in one place: repurposing (drug proximity), gene-disease link prediction, DIAMOnD module
// candidates. Each has a confidence, a validation status and a "why?" explainer. None enters the curated graph.
import type { ColumnDef } from "@tanstack/react-table";
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { DataTable } from "../components/DataTable";
import { DirectionBadge } from "../components/Direction";
import { Metric } from "../components/Metric";
import { PageTabs } from "../components/rows";
import { Empty, ErrorBox, Loading, Pill, Stat, useAsync } from "../components/ui";
import { hypotheses, hypothesesFull, v2Summary, type Direction, type HypFull } from "../lib/data";
import { entityHref, setParams, useRoute } from "../lib/router";
import { fmt } from "../lib/style";

const PathExplainer = lazy(() => import("../components/PathExplainer").then((m) => ({ default: m.PathExplainer })));
type R = unknown[];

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
    { id: "status", header: "Validation status", accessorFn: (r) => (r[7] ? "in trials" : r[8] ? "approved for related disease" : "untested"),
      cell: (c) => c.row.original[7] ? <Pill tone="good">in clinical trials</Pill> : c.row.original[8] ? <Pill>approved for a related disease</Pill> : <Pill tone="warn">untested</Pill> },
    { id: "dir", header: H?.repurposing.signedValidated === false ? "Direction (v3, exploratory)" : "Direction (v3)", accessorFn: (r) => (r[9] as string | undefined)?.replace("_", " ") ?? "direction unknown",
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
  const dirOf = new Map(H.repurposing.rows.map((r) => [`${r[0]}|${r[2]}`, [r[9] as Direction | undefined, r[10] as number | null] as const]));
  const whyDir = why ? dirOf.get(why)?.[0] : undefined;
  const side = whyFrom && whyTo ? (
    <Suspense fallback={<Loading what="path explainer" />}>
      <PathExplainer from={whyFrom} fromKind={whyFrom.startsWith("CHEMBL") ? "drug" : "gene"} disease={whyTo}
        direction={whyDir} signed={why ? H.repurposing.signed?.[why] : undefined} validated={H.repurposing.signedValidated} />
    </Suspense>
  ) : <Empty>Choose “why?” on any row to see the protein-network routes behind it.</Empty>;
  const layout = (table: React.ReactNode) => (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
      <div className="min-w-0 rounded-lg border border-line">{table}</div><div className="min-w-0">{side}</div>
    </div>
  );
  return (
    <div className="mx-auto max-w-7xl px-4 pb-24 pt-4 sm:px-5" data-ready="1">
      <h1 className="text-2xl font-semibold tracking-tight">Hypotheses</h1>
      <div className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-950">
        <b>Every row here is a computational hypothesis, not a finding or a recommendation.</b> Predictions are kept out of the curated graph.
        Network proximity alone says nothing about efficacy or safety; the v3 direction label is a computed signal from
        signed signalling paths and genetic risk direction, not a clinical judgement. Not medical advice.
      </div>
      <div className="mt-4">
        <PageTabs value={params.get("tab") ?? "cards"} tabs={[
          { key: "cards", label: "Repurposing cards", content: () => <Cards q={q} dirOf={dirOf} /> },
          { key: "repurposing", label: `Drug repurposing (${fmt(H.repurposing.rows.length)})`, content: () => (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                <Stat label="Drug–disease pairs scored" value={fmt(H.repurposing.pairs)} />
                <Stat label={<>Ranks known indications <Metric k="auroc" value={H.repurposing.auroc} /></>} value={`AUROC ${H.repurposing.auroc.toFixed(2)}`} />
                <Stat label="Hypotheses (z ≤ −2, unapproved)" value={fmt(H.repurposing.rows.length)} />
                <Stat label="Already in clinical trials" value={fmt(H.repurposing.rows.filter((r) => r[7]).length)} />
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
    </div>
  );
}

const SAFETY = ["drug warnings", "target liabilities", "label adverse events", "adverse-event modules nearby"];

type DirOf = Map<string, readonly [Direction | undefined, number | null]>;

function Cards({ q, dirOf }: { q: string; dirOf: DirOf }) {
  const { data, error, retry } = useAsync(() => Promise.all([hypothesesFull(), v2Summary()]), []);
  const [text, setText] = useState(q);
  const [few, setFew] = useState(false);
  const [trials, setTrials] = useState(false);
  const [dir, setDir] = useState<"" | Direction>("");
  const [n, setN] = useState(24);
  const rows = useMemo(() => {
    if (!data) return [];
    const t = text.toLowerCase();
    return data[0].rows.filter((r) => (!t || r[1].toLowerCase().includes(t) || r[3].toLowerCase().includes(t)) && (!few || r[7] <= 5) && (!trials || r[8])
      && (!dir || (dirOf.get(`${r[0]}|${r[2]}`)?.[0] ?? "direction_unknown") === dir));
  }, [data, text, few, trials, dir, dirOf]);
  if (error) return <ErrorBox error={error} retry={retry} what="the repurposing cards" />;
  if (!data) return <Loading what="repurposing cards" />;
  const t = data[1].targets as Record<string, number> | undefined;
  return (
    <div className="space-y-3">
      {t && <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Stat label="Hypotheses with off-targets" value={fmt(t.hypotheses_full)} sub={`${fmt(t.hypotheses_moa)} with mechanism targets only`} />
        <Stat label="In both" value={fmt(t.hypotheses_in_both)} sub={`${fmt(t.moa_hypotheses_lost_with_off_targets)} drop out with off-targets`} />
        <Stat label={<>AUROC, + off-targets <Metric k="auroc" value={t.auroc_full} /></>} value={t.auroc_full.toFixed(3)} sub={`mechanism only ${t.auroc_moa.toFixed(3)}`} />
        <Stat label="Median targets per drug" value={`${t.median_targets_moa} → ${t.median_targets_full}`} sub="mechanism → + measured off-targets" />
      </div>}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter by drug or disease" aria-label="Filter cards"
          className="rounded-md border border-line px-2 py-1" />
        <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={few} onChange={(e) => setFew(e.target.checked)} />≤ 5 targets (easier to interpret)</label>
        <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={trials} onChange={(e) => setTrials(e.target.checked)} />already in trials</label>
        <label className="inline-flex items-center gap-1.5">Direction
          <select value={dir} onChange={(e) => setDir(e.target.value as "" | Direction)} className="rounded-md border border-line px-1 py-0.5">
            <option value="">any</option><option value="likely_therapeutic">likely therapeutic</option>
            <option value="likely_harmful">likely harmful</option><option value="direction_unknown">unknown</option>
          </select></label>
        <span className="text-ink2">{fmt(rows.length)} hypotheses</span>
      </div>
      <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {rows.slice(0, n).map((r) => <Card key={r[0] + r[2]} r={r} dir={dirOf.get(`${r[0]}|${r[2]}`)} />)}
      </ul>
      {rows.length > n && <button type="button" className="rounded border border-line px-3 py-1 text-sm hover:border-accent" onClick={() => setN(n + 24)}>Show more</button>}
    </div>
  );
}

function Card({ r, dir }: { r: HypFull["rows"][number]; dir?: readonly [Direction | undefined, number | null] }) {
  const [drug, dn, dis, disn, zm, zf, nm, nf, inTrials, sf] = r;
  return (
    <li className="flex flex-col rounded-xl border border-line p-4 text-sm">
      <div className="text-[11px] uppercase tracking-wide text-ink2">Hypothesis, not a recommendation</div>
      <h3 className="mt-1 font-semibold"><a className="link" href={entityHref(drug)}>{dn}</a> → <a className="link" href={entityHref(dis)}>{disn}</a></h3>
      <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
        <dt className="text-ink2"><Metric k="proxZFull">z with off-targets</Metric></dt><dd className="tabular">{zf.toFixed(2)}</dd>
        <dt className="text-ink2"><Metric k="proxZ">z, mechanism only</Metric></dt><dd className="tabular">{zm.toFixed(2)}{zm > -2 && <span className="text-ink2"> (not proximal)</span>}</dd>
        <dt className="text-ink2">Targets</dt><dd className="tabular">{nm} mechanism, {nf} with off-targets{nf === 1 && <span className="text-ink2"> (fragile)</span>}</dd>
        <dt className="text-ink2">Direction</dt><dd><DirectionBadge d={dir?.[0]} score={dir?.[1]} /></dd>
        <dt className="text-ink2">Status</dt><dd>{inTrials ? <Pill tone="good">in clinical trials</Pill> : <Pill tone="warn">untested</Pill>}</dd>
      </dl>
      <p className="mt-2 text-xs"><span className="text-ink2">Safety: </span>{sf.some(Boolean)
        ? sf.map((k, i) => (k ? `${fmt(k)} ${SAFETY[i]}` : null)).filter(Boolean).join(" · ") : "none recorded (absence of records is not evidence of safety)"}</p>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        <a className="link" href={entityHref(dis, { tab: "treatments", why: drug })}>Why? Network paths →</a>
        {dir?.[0] && dir[0] !== "direction_unknown" && <a className="link" href={`#/hypotheses?tab=repurposing&q=${encodeURIComponent(dn)}&why=${encodeURIComponent(`${drug}|${dis}`)}`}>Direction evidence →</a>}
        <a className="link" href={entityHref(drug, { tab: "safety" })}>Safety record →</a>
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
