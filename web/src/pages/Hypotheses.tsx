// Every prediction in one place: repurposing (drug proximity), gene-disease link prediction, DIAMOnD module
// candidates. Each has a confidence, a validation status and a "why?" explainer. None enters the curated graph.
import type { ColumnDef } from "@tanstack/react-table";
import { lazy, Suspense, useEffect, useMemo } from "react";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { PageTabs } from "../components/rows";
import { Empty, ErrorBox, Loading, Pill, Stat, useAsync } from "../components/ui";
import { hypotheses } from "../lib/data";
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
    { id: "why", header: "", enableSorting: false, cell: (c) => <WhyButton on={why === `${c.row.original[0]}|${c.row.original[2]}`} onClick={() => sel(c.row.original[0] as string, c.row.original[2] as string)} /> },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [why]);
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
  const side = whyFrom && whyTo ? (
    <Suspense fallback={<Loading what="path explainer" />}>
      <PathExplainer from={whyFrom} fromKind={whyFrom.startsWith("CHEMBL") ? "drug" : "gene"} disease={whyTo} />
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
        Network proximity says nothing about efficacy, safety or direction of effect. Not medical advice.
      </div>
      <div className="mt-4">
        <PageTabs value={params.get("tab") ?? "repurposing"} tabs={[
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
              <p className="text-sm text-ink2">Held-out evaluation: <Metric k="auroc" value={lpEval?.popularity?.embedding_cosine?.auroc}>AUROC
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
