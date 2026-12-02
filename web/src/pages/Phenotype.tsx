import { useEffect } from "react";
import { DataTable } from "../components/DataTable";
import { rowColumns, rowCsv } from "../components/rows";
import { Empty, ErrorBox, Loading, Panel, Pill, useAsync } from "../components/ui";
import { entity, vocab } from "../lib/data";
import { entityHref, useRoute } from "../lib/router";
import { fmt } from "../lib/style";
import { visit } from "../lib/trail";

export default function PhenotypePage() {
  const { id } = useRoute();
  const { data, error, retry } = useAsync(() => Promise.all([entity("phenotype", id!), vocab()]), [id]);
  useEffect(() => { if (data) { visit({ id: data[0].id, name: data[0].name }); document.title = `${data[0].name} · Disease Intelligence Graph`; } }, [data]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what={id ?? "this phenotype"} /></div>;
  if (!data) return <Loading what="phenotype" />;
  const [p, v] = data;
  return (
    <div className="mx-auto max-w-7xl space-y-4 px-4 pb-24 pt-4 sm:px-5" data-ready="1">
      <header>
        <nav aria-label="HPO parents" className="text-xs text-ink2">
          {p.parents.map(([a, n], i) => <span key={a}>{i > 0 && " · "}<a className="hover:text-accent hover:underline" href={entityHref(a)}>{n}</a></span>)}
        </nav>
        <div className="mt-1 text-xs uppercase tracking-wide text-ink2">Phenotype</div>
        <h1 className="text-2xl font-semibold tracking-tight">{p.name}</h1>
        <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-ink2"><span>{p.id}</span>
          {p.systems.map((s) => <Pill key={s}>{v.hpoSystems[s].replace(/^Abnormality of (the )?/, "")}</Pill>)}</div>
        {p.def && <p className="mt-2 max-w-prose text-sm leading-relaxed">{p.def}</p>}
        {p.loinc.length > 0 && <p className="mt-1 text-xs text-ink2">Measured by LOINC: {p.loinc.slice(0, 6).join(", ")}</p>}
      </header>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        {p.diseases.length ? (
          <Panel title={`Diseases with this phenotype (${fmt(p.nDiseases)})`} subtitle={p.diseases.length < p.nDiseases ? `Showing ${p.diseases.length}` : undefined}>
            <DataTable data={p.diseases} columns={rowColumns({ nameHeader: "Disease" })} caption="Diseases" csv={rowCsv(`${p.id}_diseases`)} placeholder="Filter diseases" />
          </Panel>
        ) : <Empty>No disease is annotated with this exact term; try a more specific child term.</Empty>}
        <Panel title={`More specific terms (${fmt(p.nChildren)})`}>
          {p.children.length ? <ul className="max-h-[480px] space-y-0.5 overflow-y-auto px-4 py-2 text-sm">{p.children.map(([k, n]) => <li key={k}><a className="link" href={entityHref(k)}>{n}</a></li>)}</ul>
            : <p className="p-4 text-sm text-ink2">This is a leaf term.</p>}
        </Panel>
      </div>
    </div>
  );
}
