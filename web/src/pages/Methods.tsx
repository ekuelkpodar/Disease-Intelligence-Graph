import { useEffect } from "react";
import { Histogram } from "../components/Metric";
import { ErrorBox, Loading, ShapeIcon, Stat, useAsync } from "../components/ui";
import { dist, EVIDENCE, meta } from "../lib/data";
import { GLOSSARY } from "../lib/glossary";
import { EVIDENCE_STYLE, fmt, pct, pretty } from "../lib/style";

const EVIDENCE_TEXT: Record<string, string> = {
  curated: "Reviewed by experts or regulators: OMIM, Orphanet, ClinGen and GenCC gene–disease links, HPO annotations, approved indications, drug labels.",
  statistical: "A measured association with a score: GWAS loci (L2G), EWAS CpG sites, expression, STRING interaction scores.",
  text_mined: "Co-mentions extracted from the literature (Europe PMC) or from drug-label text (MeDIC).",
  predicted: "Model output, such as mouse-model phenotype similarity (IMPC). Never mixed with the other three.",
};

export default function Methods() {
  const { data, error, retry } = useAsync(() => Promise.all([meta(), dist()]), []);
  useEffect(() => {
    document.title = "Methods · Disease Intelligence Graph";
    if (data && location.hash.includes("#", 1)) document.getElementById(location.hash.split("#").pop()!)?.scrollIntoView();
  }, [data]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what="methods" /></div>;
  if (!data) return <Loading what="methods" />;
  const [m, D] = data;
  const n = m.netsci as Record<string, Record<string, unknown>>;
  const l2g = n.locus_to_gene as Record<string, number> | undefined;
  const emb = (n.embeddings?.results ?? {}) as Record<string, Record<string, { auroc: number; auprc: number }>>;
  return (
    <article className="mx-auto max-w-5xl space-y-8 px-4 pb-24 pt-6 text-sm leading-relaxed sm:px-5" data-ready="1">
      <div className="rounded-md border border-amber-300 bg-amber-50 p-4 text-amber-950">
        <b>Research tool, not for clinical decision-making.</b> Nothing here is medical advice. Edges come from public databases and
        computational methods. Many are statistical associations or predictions, not established causes, and repurposing pairs are hypotheses.
      </div>
      <section>
        <h1 className="text-2xl font-semibold tracking-tight">Methods, sources and glossary</h1>
        <p className="mt-2">A disease-centred knowledge graph built on the MONDO Disease Ontology, linked to genes, symptoms, drugs, pathogens,
          organs, diagnostic signals and multi-omics layers, with network-medicine analyses on top. Every edge carries its source, source
          version and evidence type. Built {m.built}.</p>
        <div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4">
          <Stat label="Nodes" value={fmt(m.graph.nodes)} /><Stat label="Edges" value={fmt(m.graph.edges)} />
          <Stat label="Diseases (MONDO)" value={fmt(m.graph.nodes_by_type.disease)} /><Stat label="Genes" value={fmt(m.graph.nodes_by_type.gene)} />
        </div>
      </section>

      <section id="evidence">
        <h2 className="text-lg font-semibold">Evidence types</h2>
        <p className="mt-1 text-ink2">The four types are never merged: the same disease–gene pair can carry a curated and a text-mined edge, and both are kept.</p>
        <ul className="mt-2 space-y-2">{EVIDENCE.map((e) => (
          <li key={e} className="flex gap-3"><span className="mt-1 flex items-center gap-1.5"><ShapeIcon shape={EVIDENCE_STYLE[e].shape} size={11} />
            <svg width="26" height="6" aria-hidden><line x1="1" x2="25" y1="3" y2="3" stroke="#1f1f1f" strokeWidth="2" strokeDasharray={EVIDENCE_STYLE[e].dash || undefined} /></svg></span>
            <span><b>{EVIDENCE_STYLE[e].label}</b> ({fmt(m.graph.edges_by_evidence_type[e] ?? 0)} edges). {EVIDENCE_TEXT[e]}</span></li>))}</ul>
      </section>

      <section>
        <h2 className="text-lg font-semibold">Glossary of metrics</h2>
        <p className="mt-1 text-ink2">Every “i” button in the app opens one of these. Histograms show the value across the whole graph.</p>
        <dl className="mt-3 grid gap-4 md:grid-cols-2">
          {Object.entries(GLOSSARY).map(([k, t]) => (
            <div key={k} id={k} className="scroll-mt-20 rounded-lg border border-line p-3">
              <dt className="font-semibold">{t.term}</dt>
              <dd className="mt-1 space-y-1.5">
                <p>{t.plain()}</p>
                <p className="text-xs"><span className="text-ink2">Formula: </span><code>{t.formula}</code></p>
                {t.dist && D[t.dist] && <Histogram h={D[t.dist]} label={`distribution of ${t.term}`} />}
                <p className="text-xs text-ink2">{t.ref}</p>
              </dd>
            </div>
          ))}
        </dl>
      </section>

      <section>
        <h2 className="text-lg font-semibold">Network-science analyses</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>Disease modules (Menche et al., Science 2015): {fmt(n.disease_modules["significant_fdr_0.05"] as number)} of{" "}
            {fmt(n.disease_modules.diseases_tested as number)} tested diseases form significant modules.</li>
          <li>Network separation s_AB, compared with symptom, drug and co-expression similarity, stratified by evidence type.</li>
          <li>DIAMOnD module expansion with leave-10%-out validation (Ghiassian et al., PLoS Comput Biol 2015).</li>
          <li>Drug–disease proximity (Guney et al., Nat Commun 2016): AUROC {(n.drug_proximity.auroc_neg_z as number).toFixed(2)} on approved indications.
            Drug targets are mechanism-of-action targets only (median one per drug), which makes single-target hypotheses fragile.</li>
          <li>Diseasome projections (Goh 2007; Zhou 2014) with Leiden communities; multiplex participation; node2vec embeddings.</li>
        </ul>
        {emb.uniform && emb.popularity && (
          <div className="mt-3 rounded-lg border border-line p-3" id="popularity-bias">
            <h3 className="font-semibold">Popularity bias in link prediction</h3>
            <p className="mt-1">Well-studied genes are linked to many diseases, so a model can look good by always predicting famous genes. Against random
              genes the embedding scores AUROC {emb.uniform.embedding_logreg?.auroc.toFixed(3)}; against popularity-matched genes, the honest test,
              {" "}{emb.popularity.embedding_cosine?.auroc.toFixed(3)} (Adamic–Adar baseline {emb.popularity.adamic_adar?.auroc.toFixed(3)}).</p>
          </div>
        )}
        {l2g && (
          <div className="mt-3 rounded-lg border border-line p-3" id="l2g-vs-nearest">
            <h3 className="font-semibold">Locus-to-gene vs nearest gene</h3>
            <p className="mt-1">Across {fmt(l2g.loci)} GWAS loci mapped to MONDO diseases, the gene Open Targets' L2G model ranks first is not the nearest
              protein-coding gene at {pct(l2g.fraction_l2g_ne_nearest)} of loci; among confident loci (L2G ≥ 0.5) at {pct(l2g.fraction_confident_l2g_ne_nearest)}.
              L2G uses distance as one of its features, and both columns are predictions, not ground truth.</p>
          </div>
        )}
      </section>

      <section>
        <h2 className="text-lg font-semibold">Sources, versions and licences</h2>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <caption className="sr-only">Data sources</caption>
            <thead className="bg-panel text-ink2"><tr>{["Source", "Layer", "Version", "Licence / terms", "Status"].map((h) => <th key={h} scope="col" className="px-2 py-1.5">{h}</th>)}</tr></thead>
            <tbody>{Object.entries(m.sources).map(([k, s]) => (
              <tr key={k} className="border-t border-line align-top"><td className="px-2 py-1.5 font-medium">{s.name}</td><td className="px-2 py-1.5">{s.layer}</td>
                <td className="px-2 py-1.5">{s.version}</td><td className="px-2 py-1.5">{s.license}</td><td className="px-2 py-1.5">{s.status}</td></tr>))}</tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-ink2">Code is MIT-licensed. Data keep each source's own terms. HMDB and DisGeNET are not redistributed.</p>
      </section>

      <section>
        <h2 className="text-lg font-semibold">Identifier mapping rates</h2>
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          {Object.entries(m.ingest_mapping).map(([src, per]) => (
            <div key={src} className="rounded border border-line p-2 text-xs"><div className="font-medium">{pretty(src)}</div>
              {Object.entries(per).filter(([, v]) => v.distinct_ids >= 10).slice(0, 6).map(([p, v]) => (
                <div key={p} className="tabular flex justify-between"><span>{p}</span><span>{fmt(v.mapped)} / {fmt(v.distinct_ids)} ({pct(v.rate, 1)})</span></div>))}
            </div>))}
        </div>
      </section>

      <section>
        <h2 className="text-lg font-semibold">Caveats</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">{m.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
      </section>
    </article>
  );
}
