// v3 Phase 3: "Where does the genetics act?" Genetics-weighted cell types (scDRS-style on Tabula Sapiens), ENCODE
// biosamples whose enhancers hold the disease's GWAS fine-mapping mass, and the top enhancer-linked genes.
import { v3Disease } from "../lib/data";
import { entityHref } from "../lib/router";
import { ACCENT } from "../lib/style";
import { Empty, Loading, Panel, useAsync } from "./ui";

export function GeneticsActs({ id }: { id: string }) {
  const { data: wrapped, error } = useAsync(() => v3Disease(id).then((v) => ({ v })), [id]);   // null = still loading
  if (error) return null;
  if (!wrapped) return <Loading what="genetic context" />;
  const data = wrapped.v;
  if (!data || (!data.cells && !data.biosamples && !data.genes))
    return <Empty>No GWAS or curated-gene signal to place in cells or enhancers for this disease.</Empty>;
  const zmax = Math.max(1, ...(data.cells ?? []).map((c) => c[1]));
  return (
    <Panel title="Where does the genetics act?"
      subtitle={<>Cell types where the disease's genes (curated causal + GWAS, weighted by L2G) are unusually expressed,
        and the enhancers its GWAS variants fall in. Context for the genetics, not proof of a causal cell type.</>}>
      <div className="grid gap-4 p-4 text-sm md:grid-cols-3">
        <section aria-label="Cell types">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink2">Cell types (Tabula Sapiens)</h3>
          {data.cells ? (
            <ul className="mt-1 space-y-1">
              {data.cells.map(([c, z, q]) => (
                <li key={c} className="grid grid-cols-[minmax(0,1fr)_4rem] items-center gap-2" title={`z ${z}, FDR ${q}`}>
                  <span className="truncate">{c}</span>
                  <span className="h-2 rounded-sm" style={{ width: `${Math.max(4, (z / zmax) * 100)}%`, background: q < 0.05 ? ACCENT : "#c4c4c4" }} aria-hidden />
                </li>
              ))}
            </ul>
          ) : <p className="mt-1 text-xs text-ink2">Fewer than 10 weighted genes.</p>}
          {data.cellGenes && <p className="mt-1 text-[11px] text-ink2">{data.cellGenes} weighted genes; blue = FDR &lt; 0.05 (most diseases have one: read the order).</p>}
        </section>
        <section aria-label="Enhancer biosamples">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink2">Enhancers holding the GWAS signal</h3>
          {data.biosamples ? (
            <ul className="mt-1 space-y-1">
              {data.biosamples.map(([b, z, e]) => (
                <li key={b} className="flex justify-between gap-2"><span className="truncate" title={b}>{b}</span>
                  <span className="tabular shrink-0 text-xs text-ink2">{e.toFixed(1)}× · z {z.toFixed(1)}</span></li>
              ))}
            </ul>
          ) : <p className="mt-1 text-xs text-ink2">Fewer than 10 GWAS loci.</p>}
          {data.loci && <p className="mt-1 text-[11px] text-ink2">{data.loci} GWAS loci; ENCODE-rE2G biosamples (cells and tissues).</p>}
        </section>
        <section aria-label="Enhancer-linked genes">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink2">Top enhancer-linked genes</h3>
          {data.genes ? (
            <ul className="mt-1 space-y-1">
              {data.genes.map(([g, s, sup, b]) => (
                <li key={g} className="flex justify-between gap-2">
                  <span className="truncate"><a className="link" href={entityHref(g)}>{s}</a> <span className="text-xs text-ink2" title={b}>· {b}</span></span>
                  <span className="tabular shrink-0 text-xs text-ink2">{sup.toFixed(2)}</span>
                </li>
              ))}
            </ul>
          ) : <p className="mt-1 text-xs text-ink2">No GWAS variant in an rE2G enhancer.</p>}
          <p className="mt-1 text-[11px] text-ink2">Support = fine-mapping probability × rE2G score. On held-out genes it did not beat L2G.</p>
        </section>
      </div>
      <p className="px-4 pb-3 text-[11px] text-ink2">Sources: Tabula Sapiens via CZ CELLxGENE Census (CC BY 4.0); ENCODE-rE2G and GWAS credible sets via Open Targets 26.09 (CC0).
</p>
    </Panel>
  );
}
