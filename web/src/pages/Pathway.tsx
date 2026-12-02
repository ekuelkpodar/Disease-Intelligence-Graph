import { useEffect } from "react";
import { DataTable } from "../components/DataTable";
import { ErrorBox, Loading, Panel, useAsync } from "../components/ui";
import { entity } from "../lib/data";
import { entityHref, useRoute } from "../lib/router";
import { fmt } from "../lib/style";
import { visit } from "../lib/trail";

export default function PathwayPage() {
  const { id } = useRoute();
  const { data: p, error, retry } = useAsync(() => entity("pathway", id!), [id]);
  useEffect(() => { if (p) { visit({ id: p.id, name: p.name }); document.title = `${p.name} · Disease Intelligence Graph`; } }, [p]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what={id ?? "this pathway"} /></div>;
  if (!p) return <Loading what="pathway" />;
  return (
    <div className="mx-auto max-w-7xl space-y-4 px-4 pb-24 pt-4 sm:px-5" data-ready="1">
      <header>
        <nav aria-label="Parent pathways" className="text-xs text-ink2">
          {p.parents.map(([a, n], i) => <span key={a}>{i > 0 && " · "}<a className="hover:text-accent hover:underline" href={entityHref(a)}>{n}</a></span>)}
        </nav>
        <div className="mt-1 text-xs uppercase tracking-wide text-ink2">Reactome pathway</div>
        <h1 className="text-2xl font-semibold tracking-tight">{p.name}</h1>
        <div className="text-xs text-ink2">{p.id} · {fmt(p.nGenes)} genes (including sub-pathways)</div>
      </header>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Panel title="Diseases with the most genes in this pathway" subtitle="Curated causal + GWAS (L2G ≥ 0.5) genes; a count, not an enrichment test">
          <DataTable data={p.diseases} caption="Diseases" columns={[
            { id: "d", header: "Disease", accessorFn: (r) => r[1], cell: (c) => <a className="link" href={entityHref(c.row.original[0])}>{c.row.original[1]}</a> },
            { id: "n", header: "Genes in pathway", accessorFn: (r) => r[2] },
            { id: "t", header: "Disease genes", accessorFn: (r) => r[3] },
          ]} csv={{ name: `${p.id}_diseases`, header: ["disease", "name", "genes_in_pathway", "disease_genes"], row: (r) => [...r] }} />
        </Panel>
        <div className="space-y-4">
          {p.children.length > 0 && <Panel title={`Sub-pathways (${p.children.length})`}>
            <ul className="max-h-60 space-y-0.5 overflow-y-auto px-4 py-2 text-sm">{p.children.map(([k, n]) => <li key={k}><a className="link" href={entityHref(k)}>{n}</a></li>)}</ul></Panel>}
          <Panel title={`Genes (${fmt(p.nGenes)})`} subtitle={p.genes.length < p.nGenes ? `First ${p.genes.length} alphabetically` : undefined}>
            <p className="max-h-80 overflow-y-auto px-4 py-2 text-xs leading-relaxed">{p.genes.map(([g, s], i) => <span key={g}>{i > 0 && ", "}<a className="link" href={entityHref(g)}>{s}</a></span>)}</p>
          </Panel>
        </div>
      </div>
    </div>
  );
}
