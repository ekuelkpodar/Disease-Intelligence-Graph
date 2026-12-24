import { ActionCard, Stat, TINTS, useAsync } from "../../components/ui";
import { href } from "../../lib/router";
import { ANSWER_VIEW } from "./Answer";
import { fmt } from "../../lib/style";
import { API_BASE, v4Diseases } from "../../lib/v4";
import { GuidedStart } from "./Guide";
import { SENSITIVITY_VIEW } from "./Sensitivity";
import { DiseasePicker, Examples, Note, Scroll, StatusBadge, TD, TH, VIEWS, exampleRows, type ViewProps } from "./common";

export default function Hub({ reg }: ViewProps) {
  const built = reg.models.filter((m) => m.status === "built").length;
  const { data: d } = useAsync(v4Diseases, []);
  const open = (row: number) => { if (d) window.location.hash = href("intelligence", "similarity", { a: d.ids[row] }); };
  return (
    <div data-ready="1" className="space-y-6">
      <p className="max-w-3xl text-[15px] leading-relaxed">
        Find diseases that resemble one another, and see <em>why</em>: by how their descriptions read (text similarity from a language
        model) and by what they share in the graph (genes, phenotypes, drugs, pathways, ontology). The two kinds of similarity are kept
        side by side and never merged without saying so.
      </p>
      {d && (
        <section aria-labelledby="start-v4" className="card hero-bg p-5" data-testid="hub-start">
          <h2 id="start-v4" className="text-base font-semibold">Start with a disease</h2>
          <p className="mt-0.5 text-sm text-ink2">Pick one to see what is most similar to it, layer by layer.</p>
          <div className="mt-3 max-w-xl">
            <DiseasePicker d={d} label="Disease" value={-1} onPick={(r) => r !== null && open(r)} />
            <Examples items={exampleRows(d, () => true).map((r) => ({ text: d.names[r], onPick: () => open(r) }))} />
          </div>
        </section>
      )}
      <GuidedStart d={d} />
      <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {VIEWS.filter((v) => v.id).map((v, i) => (
          <li key={v.id}><ActionCard to={href("intelligence", v.id)} icon={v.icon} tint={TINTS[i % TINTS.length]} title={v.label} text={v.what} /></li>
        ))}
        <li><ActionCard to={href("intelligence", SENSITIVITY_VIEW.id)} icon={SENSITIVITY_VIEW.icon} tint={TINTS[(VIEWS.length - 1) % TINTS.length]} title={SENSITIVITY_VIEW.label} text={SENSITIVITY_VIEW.what} /></li>
        <li><ActionCard to={href("intelligence", ANSWER_VIEW.id)} icon={ANSWER_VIEW.icon} tint={TINTS[VIEWS.length % TINTS.length]} title={ANSWER_VIEW.label} text={ANSWER_VIEW.what} /></li>
      </ul>
      <Note tone="warn">
        <strong>Semantic similarity is not evidence of a biological relationship.</strong> Two diseases whose descriptions read alike may
        share nothing else. A high similarity is a reason to look at the evidence layers, never a finding on its own, and nothing on
        these pages is for clinical decision-making.
      </Note>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Diseases" value={fmt(reg.diseases)} sub={reg.source} />
        <Stat label="Models built" value={`${built} of ${reg.models.length}`} sub="see the table below" />
        <Stat label="Similarity layers" value={reg.layers.length} sub={`${reg.pendingLayers.length} pending`} />
        <Stat label="Built" value={reg.generated.slice(0, 10)} sub="date of this bundle" />
      </div>
      <p className="text-sm text-ink2" data-testid="mode-line">
        <strong className="text-ink">{API_BASE ? "Backend mode" : "Static mode"}:</strong>{" "}
        {API_BASE ? "precomputed files, plus query embedding on this deployment's own backend when you submit a search. No model runs in your browser."
          : "precomputed files, no model runs in your browser. Free-text queries are matched by name; similarity comes from neighbour lists computed at build time."}
      </p>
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
