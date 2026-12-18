import { Empty } from "../../components/ui";
import { fmt } from "../../lib/style";
import { LayerEvidence, Scroll, StatusBadge, TD, TH, type ViewProps } from "./common";

const Section = ({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) => (
  <section className="card overflow-hidden">
    <header className="border-b border-line px-4 py-2.5"><h2 className="text-[15px] font-semibold">{title}</h2>{note && <p className="mt-0.5 text-xs text-ink2">{note}</p>}</header>
    {children}
  </section>
);

export default function Registry({ reg }: ViewProps) {
  return (
    <div data-ready="1" className="space-y-5">
      <p className="max-w-3xl text-sm">Everything the Biomedical Intelligence views read, with where it came from. Bundle built {reg.generated.slice(0, 10)} from {reg.source}; {fmt(reg.diseases)} diseases.</p>
      <Section title="Models" note="A model is used only at a pinned revision. Vectors from different models, dimensions or tasks are never compared with each other.">
        <Scroll label="Models" min="min-w-[820px]">
          <table className="w-full text-xs" data-testid="registry-models">
            <caption className="sr-only">Embedding models</caption>
            <thead className="bg-panel text-ink2"><tr>{["Model", "Revision", "Status", "Licence", "Outputs may be published", "Dimensions", "Max tokens", "Training cutoff"].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}</tr></thead>
            <tbody>
              {reg.models.map((m) => (
                <tr key={m.key} className="border-t border-line">
                  <th scope="row" className={`${TD} text-left font-medium`}>{m.modelId}</th>
                  <td className={`${TD} tabular`}>{m.revision.slice(0, 10)}</td>
                  <td className={TD}><StatusBadge status={m.status} /></td>
                  <td className={TD}>{m.license}{m.gated ? " (gated)" : ""}</td>
                  <td className={TD}>{m.outputsShippable === "yes" ? "yes" : m.outputsShippable === "pending" ? "not decided" : "no"}</td>
                  <td className={`${TD} tabular`}>{m.dim}{m.truncateDims.length ? ` (also ${m.truncateDims.join(", ")})` : ""}</td>
                  <td className={`${TD} tabular`}>{m.maxTokens === null ? "–" : fmt(m.maxTokens)}</td>
                  <td className={TD}>{m.cutoff ?? "not published"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </Section>
      <Section title="Embedding collections" note="One collection = one entity type, text template, model, dimension and task. “Circular for” lists the evaluations a template must not be used in, because its text states the answer.">
        {!reg.collections.length ? <div className="p-3"><Empty>No collection is listed in this build.</Empty></div> : (
          <Scroll label="Embedding collections" min="min-w-[860px]">
            <table className="w-full text-xs" data-testid="registry-collections">
              <caption className="sr-only">Embedding collections</caption>
              <thead className="bg-panel text-ink2"><tr>{["Collection", "Entity", "Template", "Model", "Rows", "Source", "Licence", "Circular for", "Built"].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}</tr></thead>
              <tbody>
                {reg.collections.map((c) => (
                  <tr key={c.name} className="border-t border-line">
                    <th scope="row" className={`${TD} break-all text-left font-medium`}>{c.name}</th>
                    <td className={TD}>{c.entityType}</td><td className={TD}>{c.template}</td><td className={TD}>{c.model} · {c.dim}</td>
                    <td className={`${TD} tabular`}>{fmt(c.rows)}</td><td className={TD}>{c.source} {c.sourceVersion}</td><td className={TD}>{c.license}</td>
                    <td className={TD}>{c.circularFor.length ? c.circularFor.join(", ") : "–"}</td><td className={`${TD} tabular`}>{c.generated.slice(0, 10)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        )}
      </Section>
      <Section title="Similarity layers" note="Each layer is a top-k neighbour graph over the diseases. “With data” is the number of diseases the layer can say anything about; the others are missing, not zero.">
        <Scroll label="Similarity layers" min="min-w-[820px]">
          <table className="w-full text-xs" data-testid="registry-layers">
            <caption className="sr-only">Similarity layers</caption>
            <thead className="bg-panel text-ink2"><tr>{["Layer", "What a high score means", "With data", "Coverage", "Pairs", "k", "Measure", "Source"].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}</tr></thead>
            <tbody>
              {reg.layers.map((l) => (
                <tr key={l.key} className="border-t border-line" data-layer={l.key}>
                  <th scope="row" className={`${TD} text-left font-medium`}>{l.label}<div className="font-normal text-ink2">{l.key}</div></th>
                  <td className={TD}><LayerEvidence ev={l.evidence} /></td>
                  <td className={`${TD} tabular`}>{fmt(l.withData)}</td>
                  <td className={`${TD} tabular`}>{reg.diseases ? `${(100 * l.withData / reg.diseases).toFixed(0)}%` : "–"}</td>
                  <td className={`${TD} tabular`}>{fmt(l.pairs)}</td><td className={`${TD} tabular`}>{l.k}</td>
                  <td className={TD}>{l.measure ?? "–"}{l.weight ? <div className="max-w-56 text-ink2">{l.weight}</div> : null}</td>
                  <td className={`${TD} max-w-64`}>{l.source ?? l.model ?? "–"}{l.template ? <div className="text-ink2">{l.template}</div> : null}{l.availability ? <div className="text-ink2">has data: {l.availability}</div> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </Section>
      <Section title="Pending" note="Layers that are not in this build, with the reason.">
        {!reg.pendingLayers.length ? <p className="p-3 text-sm text-ink2">Nothing is pending.</p> : (
          <ul className="divide-y divide-line text-sm" data-testid="registry-pending">
            {reg.pendingLayers.map((p) => <li key={p.key} className="flex flex-wrap items-baseline gap-2 px-3 py-2"><span className="font-medium">{p.key}</span><StatusBadge status={p.status} /><span className="text-xs text-ink2">{p.reason}</span></li>)}
          </ul>
        )}
      </Section>
      {reg.coverage && (
        <Section title="How many network layers cover a disease" note="Text-similarity layers are not counted here.">
          <ul className="flex flex-wrap gap-3 p-3 text-sm">
            {Object.entries(reg.coverage.diseases_by_number_of_network_layers_with_data).map(([n, v]) => <li key={n} className="tabular"><span className="font-semibold">{fmt(v)}</span> diseases in {n} {n === "1" ? "layer" : "layers"}</li>)}
          </ul>
        </Section>
      )}
    </div>
  );
}
