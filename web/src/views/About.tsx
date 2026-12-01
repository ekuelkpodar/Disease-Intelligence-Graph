import { ErrorBox, Loading, Stat, useAsync } from "../components/ui";
import { meta } from "../lib/data";
import { fmt, pretty } from "../lib/style";

export default function About() {
  const { data: m, error } = useAsync(meta, []);
  if (error) return <ErrorBox error={error} />;
  if (!m) return <Loading what="metadata" />;
  const n = m.netsci as Record<string, Record<string, number>>;
  return (
    <article className="mx-auto max-w-5xl space-y-6 p-6 text-sm leading-relaxed" data-ready="1">
      <div className="rounded-md border border-amber-300 bg-amber-50 p-4 text-amber-950">
        <b>Research tool, not for clinical decision-making.</b> Nothing here is medical advice. Edges come from public
        databases and computational methods; many are statistical associations or predictions, not established causes,
        and repurposing pairs are hypotheses.
      </div>
      <section>
        <h1 className="text-xl font-semibold">About the Disease Intelligence Graph</h1>
        <p className="mt-2">A disease-centred knowledge graph built on the MONDO Disease Ontology and linked to genes, symptoms,
          drugs, pathogens, organs, diagnostic signals and multi-omics layers, with network-medicine analyses on top.
          Every node and edge carries its source, source version and evidence type (curated, statistical, text-mined or
          predicted). Built {m.built}.</p>
        <div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4">
          <Stat label="Nodes" value={fmt(m.graph.nodes)} />
          <Stat label="Edges" value={fmt(m.graph.edges)} />
          <Stat label="Diseases (MONDO)" value={fmt(m.graph.nodes_by_type.disease)} />
          <Stat label="Genes" value={fmt(m.graph.nodes_by_type.gene)} />
        </div>
        <div className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-4">
          {Object.entries(m.graph.edges_by_evidence_type).map(([k, v]) => <Stat key={k} label={`${pretty(k)} edges`} value={fmt(v)} />)}
        </div>
      </section>

      <section>
        <h2 className="text-base font-semibold">Methods (network science)</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>Disease modules: largest connected component z-score vs 1,000 degree-matched random gene sets (Menche et al.,
            Science 2015). {fmt(n.disease_modules["significant_fdr_0.05"])} of {fmt(n.disease_modules.diseases_tested)} diseases
            form significant modules.</li>
          <li>Network separation s_AB between disease modules (Menche 2015), compared with symptom, drug and co-expression
            similarity, stratified by evidence type.</li>
          <li>DIAMOnD module expansion with leave-10%-out validation (Ghiassian et al., PLoS Comput Biol 2015).</li>
          <li>Drug-disease network proximity (Guney et al., Nat Commun 2016): AUROC {Number(n.drug_proximity.auroc_neg_z).toFixed(2)}
            {" "}on approved indications.</li>
          <li>Diseasome projections (Goh et al., PNAS 2007; Zhou et al., Nat Commun 2014) with Leiden communities (Traag 2019);
            multiplex participation (Battiston 2014); centrality and attack tolerance; node2vec (p=q=1) embeddings and link
            prediction.</li>
        </ul>
        <p className="mt-2 text-xs text-ink2">Full write-ups with caveats: <code>reports/netsci/*.md</code> in the repository.</p>
      </section>

      <section>
        <h2 className="text-base font-semibold">Sources, versions and licences</h2>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-panel text-ink2"><tr><th className="px-2 py-1.5">Source</th><th className="px-2 py-1.5">Layer</th>
              <th className="px-2 py-1.5">Version</th><th className="px-2 py-1.5">Licence / terms</th><th className="px-2 py-1.5">Status</th></tr></thead>
            <tbody>
              {Object.entries(m.sources).map(([k, s]) => (
                <tr key={k} className="border-t border-line align-top">
                  <td className="px-2 py-1.5 font-medium">{s.name}</td><td className="px-2 py-1.5">{s.layer}</td>
                  <td className="px-2 py-1.5">{s.version}</td><td className="px-2 py-1.5">{s.license}</td>
                  <td className="px-2 py-1.5">{s.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-ink2">Code is MIT-licensed. Data keep each source's own terms. HMDB and DisGeNET are not
          redistributed. MeDIC data contain material from EMA and PMDA, whose terms require attribution; the data have been
          edited (parsed, normalised and mapped to ontology identifiers).</p>
      </section>

      <section>
        <h2 className="text-base font-semibold">Identifier mapping rates</h2>
        <p className="mt-1 text-xs text-ink2">Share of each source's distinct disease identifiers that map one-to-one onto MONDO.</p>
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          {Object.entries(m.ingest_mapping).map(([src, per]) => (
            <div key={src} className="rounded border border-line p-2 text-xs">
              <div className="font-medium">{src}</div>
              {Object.entries(per).filter(([, v]) => v.distinct_ids >= 10).slice(0, 6).map(([p, v]) => (
                <div key={p} className="tabular flex justify-between"><span>{p}</span>
                  <span>{fmt(v.mapped)} / {fmt(v.distinct_ids)} ({(100 * v.rate).toFixed(1)}%)</span></div>
              ))}
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 className="text-base font-semibold">Caveats</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">{m.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
      </section>
    </article>
  );
}
