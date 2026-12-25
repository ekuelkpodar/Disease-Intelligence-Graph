import { lazy, Suspense, useEffect, useMemo } from "react";
import { LayerPanelFallback } from "../components/LayerFallback";
import { StructureView } from "../components/StructureView";
import { geneLayers } from "../lib/layers";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { PageTabs, rowColumns, rowCsv, scoreKeyOf } from "../components/rows";
import { TissueBars } from "../components/charts";
import { EntityClaims } from "../components/EntityClaims";
import { ErrorBox, Loading, Panel, Pill, Stat, useAsync } from "../components/ui";
import { entity, vocab, type Gene } from "../lib/data";
import { entityHref, href, useRoute } from "../lib/router";
import { fmt } from "../lib/style";
import { visit } from "../lib/trail";

const LayerPanel = lazy(() => import("../components/LayerPanel"));

export default function GenePage() {
  const { id, params } = useRoute();
  const { data, error, retry } = useAsync(() => Promise.all([entity("gene", id!), vocab()]), [id]);
  useEffect(() => { if (data) { visit({ id: data[0].id, name: data[0].symbol }); document.title = `${data[0].symbol} · Disease Intelligence Graph`; } }, [data]);
  const layers = useMemo(() => (data ? geneLayers(data[0]) : []), [data]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what={id ?? "this gene"} /></div>;
  if (!data) return <Loading what="gene" />;
  const [g, v] = data;
  const tot = Object.values(g.diseaseTotals).reduce((a, b) => a + (b ?? 0), 0);
  return (
    <div className="page" data-ready="1">
      <header className="mb-4">
        <div className="text-xs uppercase tracking-wide text-ink2">Gene</div>
        <h1 className="text-3xl font-semibold tracking-tight">{g.symbol} <span className="text-base font-normal text-ink2">{g.name}</span></h1>
        <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-ink2">
          <span>{g.id}</span>{g.hgnc && <span>· {g.hgnc}</span>}{g.biotype && <Pill>{g.biotype.replace(/_/g, " ")}</Pill>}
          {g.inInteractome ? <Pill>in interactome · {fmt(g.nInteractors)} partners</Pill> : <Pill tone="warn">not in the interactome</Pill>}
        </div>
      </header>
      <PageTabs value={params.get("tab") ?? "diseases"} tabs={[
        { key: "diseases", label: `Diseases (${fmt(tot)})`, content: () => (
          <Panel title="Diseases linked to this gene" subtitle={`${fmt(g.diseases.length)} strongest of ${fmt(tot)} edges · causal first`}>
            <DataTable data={g.diseases} columns={rowColumns({ nameHeader: "Disease", scoreKey: scoreKeyOf })} caption={`Diseases of ${g.symbol}`}
              csv={rowCsv(`${g.symbol}_diseases`)} placeholder="Filter diseases" />
          </Panel>) },
        { key: "drugs", label: `Drugs (${g.drugs.length})`, hidden: !g.drugs.length, content: () => (
          <Panel title="Drugs that target this gene" subtitle="Mechanism of action (Open Targets / ChEMBL)">
            <DataTable data={g.drugs} columns={rowColumns({ nameHeader: "Drug", relation: false })} caption="Drugs" csv={rowCsv(`${g.symbol}_drugs`)} />
          </Panel>) },
        { key: "interactions", label: `Interactions (${fmt(g.nInteractors)})`, hidden: !g.interactors.length, content: () => (
          <Panel title="Physical interaction partners" subtitle={`Top ${g.interactors.length} of ${fmt(g.nInteractors)} by STRING score (≥ 0.70)`}>
            <DataTable data={g.interactors} columns={rowColumns({ nameHeader: "Partner", relation: false, scoreKey: () => "string" })} caption="Interactions"
              csv={rowCsv(`${g.symbol}_interactions`)} />
          </Panel>) },
        { key: "pathways", label: `Pathways (${g.pathways.length})`, hidden: !g.pathways.length, content: () => (
          <Panel title="Reactome pathways"><DataTable data={g.pathways} columns={rowColumns({ nameHeader: "Pathway", relation: false })} caption="Pathways" csv={rowCsv(`${g.symbol}_pathways`)} /></Panel>) },
        { key: "expression", label: "Expression", hidden: !g.expr, content: () => (
          <Panel title="Expression across GTEx tissues" name={`expr_${g.symbol}`} svg
            subtitle={<>Expression z of log2(TPM+1) across tissues{g.tau !== null && <> · tissue specificity τ = {g.tau} (0 broad, 1 specific)</>}</>}>
            <div className="p-3"><TissueBars z={g.expr!} tissues={v.tissues} /></div>
          </Panel>) },
        { key: "modules", label: "Modules & predictions", content: () => <Modules g={g} /> },
        { key: "gwas", label: `GWAS loci (${g.gwas.length})`, hidden: !g.gwas.length, content: () => <Gwas g={g} /> },
        { key: "structure", label: "Structure", hidden: !g.uniprot, content: () => <StructureView symbol={g.symbol} uniprot={g.uniprot ?? null} /> },
        { key: "layers", label: "Layer view", content: () => (
          <Suspense fallback={<LayerPanelFallback n={layers.length} />}>
            <LayerPanel name={g.symbol} layers={layers} note="Module membership and predictions are on the Modules & predictions tab; they are not graph links." />
          </Suspense>) },
      ]} />
      <EntityClaims id={g.id} name={g.symbol} />
    </div>
  );
}

function Modules({ g }: { g: Gene }) {
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Panel title="Disease modules containing this gene" subtitle="Module-tested diseases whose curated or GWAS genes include it">
        {g.modules.length ? <ul className="max-h-[480px] divide-y divide-line overflow-y-auto text-sm">{g.modules.map(([d, n, z, fdr]) => (
          <li key={d} className="flex justify-between gap-2 px-4 py-1.5"><a className="link" href={entityHref(d, { tab: "genes" })}>{n}</a>
            {z !== null && <span className="text-xs text-ink2"><Metric k="moduleZ" value={z}>z {z.toFixed(1)}</Metric>{fdr !== null && fdr < 0.05 ? " · significant" : ""}</span>}</li>))}</ul>
          : <p className="p-4 text-sm text-ink2">None.</p>}
      </Panel>
      <Panel title={<>DIAMOnD candidate for <Metric k="diamond" /></>} subtitle="Predicted to join these modules (10 showcase diseases were expanded)">
        {g.diamond.length ? <ul className="divide-y divide-line text-sm">{g.diamond.map(([d, n, rank]) => (
          <li key={d} className="flex justify-between px-4 py-1.5"><a className="link" href={entityHref(d, { tab: "genes" })}>{n}</a><span className="text-xs text-ink2">rank {rank}</span></li>))}</ul>
          : <p className="p-4 text-sm text-ink2">None.</p>}
      </Panel>
      <Panel title={<>Predicted disease links <Metric k="linkScore" /></>} subtitle="Graph-embedding link prediction: hypotheses only">
        {g.linkPred.length ? <ul className="divide-y divide-line text-sm">{g.linkPred.map(([d, n, s]) => (
          <li key={d} className="flex justify-between gap-2 px-4 py-1.5"><a className="link" href={entityHref(d)}>{n}</a>
            <span className="flex items-center gap-2 text-xs text-ink2"><Metric k="linkScore" value={s}>{s.toFixed(2)}</Metric>
              <a className="link" href={href("hypotheses", null, { tab: "links", q: g.symbol })}>why?</a></span></li>))}</ul>
          : <p className="p-4 text-sm text-ink2">None.</p>}
      </Panel>
    </div>
  );
}

function Gwas({ g }: { g: Gene }) {
  const rows = g.gwas;
  const disagree = rows.filter((r) => r[4] !== r[7]).length;
  const cols = useMemo(() => [
    { id: "d", header: "Disease", accessorFn: (r: Gene["gwas"][number]) => r[1], cell: (c: { row: { original: Gene["gwas"][number] } }) => <a className="link" href={entityHref(c.row.original[0])}>{c.row.original[1]}</a> },
    { id: "v", header: "Lead variant", accessorFn: (r: Gene["gwas"][number]) => r[2] },
    { id: "p", header: "−log10 p", accessorFn: (r: Gene["gwas"][number]) => r[3] },
    { id: "l2g", header: "L2G gene", accessorFn: (r: Gene["gwas"][number]) => r[5],
      cell: (c: { row: { original: Gene["gwas"][number] } }) => <span><a className="link" href={entityHref(c.row.original[4])}>{c.row.original[5]}</a> <Metric k="l2g" value={c.row.original[6]}>{c.row.original[6].toFixed(2)}</Metric></span> },
    { id: "near", header: "Nearest gene (TSS)", accessorFn: (r: Gene["gwas"][number]) => r[8],
      cell: (c: { row: { original: Gene["gwas"][number] } }) => <span><a className="link" href={entityHref(c.row.original[7])}>{c.row.original[8]}</a> <span className="text-ink2">{c.row.original[9]} kb</span></span> },
    { id: "agree", header: "Agree?", accessorFn: (r: Gene["gwas"][number]) => (r[4] === r[7] ? "same gene" : "different") },
  ], []);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <Stat label="GWAS loci involving this gene" value={fmt(rows.length)} />
        <Stat label="L2G gene ≠ nearest gene" value={fmt(disagree)} />
      </div>
      <Panel title="Locus-to-gene vs nearest gene" subtitle="Loci where this gene is either the L2G top gene or the nearest protein-coding gene to the lead variant">
        <DataTable data={rows} columns={cols} caption="GWAS loci" csv={{ name: `${g.symbol}_gwas_loci`,
          header: ["disease", "disease_name", "variant", "neg_log10_p", "l2g_gene", "l2g_symbol", "l2g_score", "nearest_gene", "nearest_symbol", "nearest_tss_kb"], row: (r) => [...r] }} />
      </Panel>
      <p className="text-xs text-ink2">Neither column is ground truth: L2G is a trained prediction and “nearest gene” is a heuristic. See Methods for the genome-wide comparison.</p>
    </div>
  );
}
