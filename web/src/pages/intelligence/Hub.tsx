import { Stat } from "../../components/ui";
import { href } from "../../lib/router";
import { fmt } from "../../lib/style";
import { API_BASE } from "../../lib/v4";
import { Note, Scroll, StatusBadge, TD, TH, VIEWS, type ViewProps } from "./common";

export default function Hub({ reg }: ViewProps) {
  const built = reg.models.filter((m) => m.status === "built").length;
  return (
    <div data-ready="1" className="space-y-5">
      <p className="max-w-3xl text-sm leading-relaxed">
        This section adds embedding spaces to the graph: text descriptions of diseases turned into vectors by a language model, so that
        diseases can be searched and compared by how alike their descriptions read. It keeps that <em>semantic similarity</em> beside
        the graph's own layers (shared genes, phenotypes, drugs, pathways, ontology) and never merges the two without saying so.
      </p>
      <Note tone="warn">
        <strong>Semantic similarity is not evidence of a biological relationship.</strong> Two diseases whose descriptions read alike may
        share nothing else. A high similarity is a reason to look at the evidence layers, never a finding on its own, and nothing on
        these pages is for clinical decision-making.
      </Note>
      <p className="text-sm" data-testid="mode-line">
        <strong>{API_BASE ? "Backend mode" : "Static mode"}:</strong>{" "}
        {API_BASE ? "precomputed files, plus query embedding on this deployment's own backend when you submit a search. No model runs in your browser."
          : "precomputed files, no model runs in your browser. Free-text queries are matched by name; similarity comes from neighbour lists computed at build time."}
      </p>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Diseases" value={fmt(reg.diseases)} sub={reg.source} />
        <Stat label="Models built" value={`${built} of ${reg.models.length}`} sub="see the table below" />
        <Stat label="Similarity layers" value={reg.layers.length} sub={`${reg.pendingLayers.length} pending`} />
        <Stat label="Built" value={reg.generated.slice(0, 10)} sub="date of this bundle" />
      </div>
      <ul className="grid gap-4 md:grid-cols-2">
        {VIEWS.filter((v) => v.id).map((v) => (
          <li key={v.id}>
            <a href={href("intelligence", v.id)} className="block h-full rounded-xl border border-line p-4 hover:border-accent">
              <h2 className="text-base font-semibold">{v.label}</h2>
              <p className="mt-1 text-sm leading-relaxed">{v.what}</p>
            </a>
          </li>
        ))}
      </ul>
      <section className="card overflow-hidden">
        <h2 className="border-b border-line px-4 py-2.5 text-[15px] font-semibold">Embedding models</h2>
        <Scroll label="Embedding models" min="min-w-[720px]">
          <table className="w-full text-xs" data-testid="model-status">
            <caption className="sr-only">Embedding models and whether each has been built</caption>
            <thead className="bg-panel text-ink2"><tr><th scope="col" className={TH}>Model</th><th scope="col" className={TH}>Status</th>
              <th scope="col" className={TH}>Licence</th><th scope="col" className={TH}>Inputs</th><th scope="col" className={TH}>Note</th></tr></thead>
            <tbody>
              {reg.models.map((m) => (
                <tr key={m.key} className="border-t border-line" data-model={m.key}>
                  <th scope="row" className={`${TD} text-left font-medium`}>{m.modelId}<div className="font-normal text-ink2">{m.dim} dimensions</div></th>
                  <td className={TD}><StatusBadge status={m.status} />
                    {m.status !== "built" && <div className="mt-1 max-w-56 text-ink2">{m.gated ? "Gated model: its terms must be accepted by the account holder before the weights can be used. No number exists for it yet." : "No embedding collection has been built."}</div>}</td>
                  <td className={TD}>{m.license}{m.outputsShippable !== "yes" && <div className="text-ink2">publishing its outputs: {m.outputsShippable === "pending" ? "not decided" : "not allowed"}</div>}</td>
                  <td className={TD}>{m.modalities.map((x) => x.replace(/_/g, " ")).join(", ")}</td>
                  <td className={`${TD} max-w-72 text-ink2`}>{m.notes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </section>
      <p className="text-xs text-ink2">Fused scores use {reg.fusion}. Missing data is never counted as zero similarity. <a className="link" href={href("intelligence", "registry")}>Sources and licences</a> · <a className="link" href={href("intelligence", "evaluation")}>How well this works</a></p>
    </div>
  );
}
