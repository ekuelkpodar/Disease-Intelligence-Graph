import { useEffect } from "react";
import { Histogram, Metric } from "../components/Metric";
import { ErrorBox, Loading, Pill, ShapeIcon, Stat, useAsync } from "../components/ui";
import { dist, EVIDENCE, meta, v2Summary, v3Benchmark, type BenchRow, type BenchSplit } from "../lib/data";
import { GLOSSARY } from "../lib/glossary";
import { EVIDENCE_STYLE, fmt, pct, pretty } from "../lib/style";

const EVIDENCE_TEXT: Record<string, string> = {
  curated: "Reviewed by experts or regulators: OMIM, Orphanet, ClinGen and GenCC gene–disease links, HPO annotations, approved indications, drug labels.",
  statistical: "A measured association with a score: GWAS loci (L2G), EWAS CpG sites, expression, STRING interaction scores.",
  text_mined: "Co-mentions extracted from the literature (Europe PMC) or from drug-label text (MeDIC).",
  predicted: "Model output, such as mouse-model phenotype similarity (IMPC). Never mixed with the other three.",
};

// sections of this page, in order; the links are in-page anchors, not routes
const TOC: [string, string][] = [["evidence", "Evidence types"], ["glossary", "Glossary"], ["analyses", "Analyses"], ["sources", "Sources and licences"],
  ["mapping", "Identifier mapping"], ["caveats", "Caveats"], ["v2-analyses", "v2 analyses"], ["v3-benchmark", "Benchmark"]];

export default function Methods() {
  const { data, error, retry } = useAsync(() => Promise.all([meta(), dist(), v2Summary().catch(() => ({})), v3Benchmark().catch(() => null)]), []);
  useEffect(() => {
    document.title = "Methods · Disease Intelligence Graph";
    if (data && location.hash.includes("#", 1)) document.getElementById(location.hash.split("#").pop()!)?.scrollIntoView();
  }, [data]);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what="methods" /></div>;
  if (!data) return <Loading what="methods" />;
  const [m, D, S, B] = data;
  const bench = !!B && B.splits.length > 0;
  const n = m.netsci as Record<string, Record<string, unknown>>;
  const l2g = n.locus_to_gene as Record<string, number> | undefined;
  const emb = (n.embeddings?.results ?? {}) as Record<string, Record<string, { auroc: number; auprc: number }>>;
  return (
    <article className="mx-auto max-w-5xl space-y-8 px-4 pb-24 pt-6 text-sm leading-relaxed sm:px-5" data-ready="1">
      <div className="rounded-md border border-amber-300 bg-amber-50 p-4 text-amber-950">
        <b>Research tool, not for clinical decision-making.</b> Nothing here is medical advice. Edges come from public databases and
        computational methods. Many are statistical associations or predictions, not established causes, and repurposing pairs are hypotheses.
      </div>
      <nav aria-label="On this page" className="flex flex-wrap items-center gap-1.5 text-xs" data-testid="methods-toc">
        <span className="mr-1 text-ink2">On this page</span>
        {TOC.filter(([id]) => id !== "v3-benchmark" || bench).map(([id, label]) => (
          <a key={id} href={`#/methods#${id}`} className="btn rounded-full px-2.5 py-1"
            onClick={() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" })}>{label}</a>
        ))}
      </nav>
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

      <section id="evidence" className="scroll-mt-20">
        <h2 className="text-lg font-semibold">Evidence types</h2>
        <p className="mt-1 text-ink2">The four types are never merged: the same disease–gene pair can carry a curated and a text-mined edge, and both are kept.</p>
        <ul className="mt-2 space-y-2">{EVIDENCE.map((e) => (
          <li key={e} className="flex gap-3"><span className="mt-1 flex items-center gap-1.5"><ShapeIcon shape={EVIDENCE_STYLE[e].shape} size={11} />
            <svg width="26" height="6" aria-hidden><line x1="1" x2="25" y1="3" y2="3" stroke="#1f1f1f" strokeWidth="2" strokeDasharray={EVIDENCE_STYLE[e].dash || undefined} /></svg></span>
            <span><b>{EVIDENCE_STYLE[e].label}</b> ({fmt(m.graph.edges_by_evidence_type[e] ?? 0)} edges). {EVIDENCE_TEXT[e]}</span></li>))}</ul>
      </section>

      <section id="glossary" className="scroll-mt-20">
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

      <section id="analyses" className="scroll-mt-20">
        <h2 className="text-lg font-semibold">Network-science analyses</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>Disease modules (Menche et al., Science 2015): {fmt(n.disease_modules["significant_fdr_0.05"] as number)} of{" "}
            {fmt(n.disease_modules.diseases_tested as number)} tested diseases form significant modules.</li>
          <li>Network separation s_AB, compared with symptom, drug and co-expression similarity, stratified by evidence type.</li>
          <li>DIAMOnD module expansion with leave-10%-out validation (Ghiassian et al., PLoS Comput Biol 2015).</li>
          <li>Drug–disease proximity (Guney et al., Nat Commun 2016): AUROC {(n.drug_proximity.auroc_neg_z as number).toFixed(2)} on approved indications.
            v1 used mechanism-of-action targets only (median one per drug); the v2 re-run with measured off-targets is described below.</li>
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

      <V2Section S={S as Record<string, Record<string, unknown>>} />

      {B && B.splits.length > 0 && <Benchmark splits={B.splits} />}

      <section id="sources" className="scroll-mt-20">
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
        <p className="mt-2 text-xs text-ink2">Code is MIT-licensed. Data keep each source's own terms. HMDB and DisGeNET are not redistributed. FooDB (CC BY-NC 4.0)
          and CTD (no redistribution) are used on the build machine only: the public bundle carries compound-level results and summary statistics, never their rows.</p>
      </section>

      <section id="mapping" className="scroll-mt-20">
        <h2 className="text-lg font-semibold">Identifier mapping rates</h2>
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          {Object.entries(m.ingest_mapping).map(([src, per]) => (
            <div key={src} className="rounded border border-line p-2 text-xs"><div className="font-medium">{pretty(src)}</div>
              {Object.entries(per).filter(([, v]) => v.distinct_ids >= 10).slice(0, 6).map(([p, v]) => (
                <div key={p} className="tabular flex justify-between"><span>{p}</span><span>{fmt(v.mapped)} / {fmt(v.distinct_ids)} ({pct(v.rate, 1)})</span></div>))}
            </div>))}
        </div>
      </section>

      <section id="caveats" className="scroll-mt-20">
        <h2 className="text-lg font-semibold">Caveats</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">{m.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
      </section>
    </article>
  );
}

type J = Record<string, unknown>;
const num = (x: unknown, d = 2) => (typeof x === "number" ? x.toFixed(d) : "n/a");
const int = (x: unknown) => (typeof x === "number" ? fmt(x) : "n/a");

function Box({ id, title, children, report }: { id: string; title: string; children: React.ReactNode; report: string }) {
  return (
    <div id={id} className="scroll-mt-20 rounded-lg border border-line p-3">
      <h3 className="font-semibold">{title}</h3>
      <div className="mt-1 space-y-1.5">{children}</div>
      <p className="mt-1.5 text-xs text-ink2">Full report: <code>reports/v2/{report}.md</code></p>
    </div>
  );
}

/** Phase 2 (v2) analyses. Every number is read from reports/v2/*.json via v2/summary.json. */
function V2Section({ S }: { S: Record<string, J> }) {
  const mp = S.map;
  const c = S.comorbidity, e = S.endophenotypes, t = S.targets, sf = S.safety, g = S.gwas_builder, ct = S.celltype, a = S.attention, f = S.foodome, ts = S.timesplit;
  if (!c && !e && !t) return null;
  const tsr = ts?.results as Record<string, { median_auroc: number; mean_hits100: number }> | undefined;
  const best = g?.t2d_best_in_range as { neg_log10_p: number; l2g_min: number; l2g: { n: number; lcc: number; z: number } } | undefined;
  const egcg = f?.egcg as { auroc: number; positives: number } | null | undefined;
  return (
    <section id="v2-analyses" className="scroll-mt-20">
      <h2 className="text-lg font-semibold">v2 analyses: comorbidity, mechanisms, off-targets, safety, cells, attention, food</h2>
      <p className="mt-1 text-ink2">Each box states the result, including the ones that came out weaker than the literature.</p>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        {c && <Box id="v2-comorbidity" title="Population comorbidity (Austria)" report="comorbidity">
          <p>{int(c.pairs_tested)} ICD-10 pairs tested (≥ {int(c.min_cooccurring_patients)} co-occurring patients); {int(c.significant_positive)} positively associated
            at FDR &lt; {String(c.q_max)} after Mantel-Haenszel adjustment over {int(c.strata)} age × sex × period strata; the disparity-filter backbone keeps {int(c.backbone_edges)}.
            {" "}{int(c.asterisk_codes_excluded)} ICD-10 asterisk and agent codes are excluded because coding rules force them to appear together with another diagnosis.</p>
          <p><b>Non-genetic share:</b> of {int(c.genetic_pairs_backbone)} backbone pairs where both codes have genes, {pct(c.non_genetic_share_backbone as number)} share no gene
            and have non-overlapping modules. Austria only, hospital stays only, 2003–2014; ICD-10 codes are coarse relative to MONDO.</p>
        </Box>}
        {e && <Box id="v2-endophenotypes" title="Endophenotype modules" report="endophenotypes">
          <p>{int(e.diseases_proximal_to_any)} of {int(e.diseases)} diseases sit closer than chance to at least one of four GO-defined modules (inflammation, thrombosis,
            fibrosis, oxidative stress); {int(e.diseases_proximal_to_all)} to all four.{" "}
            {(() => { const r = Object.values((e.results ?? {}) as Record<string, { fraction_proximal: number; fraction_proximal_no_overlap: number | null }>);
              const shared = r.length > 0 && r.every((x) => (x.fraction_proximal_no_overlap ?? 0) < x.fraction_proximal / 2);
              return shared ? "Most of the proximity comes from shared genes, so this is weaker support for a \"common core\" than Ghiassian et al. (2016) reported." : ""; })()}</p>
        </Box>}
        {t && <Box id="v2-targets" title="Off-targets and the proximity re-run" report="targets">
          <p>Adding measured off-targets (≤ 1 µM, DrugCentral + ChEMBL) raises the median targets per drug from {String(t.median_targets_moa)} to {String(t.median_targets_full)}
            {" "}({int(t.drugs_with_off_targets)} of {int(t.drugs)} drugs gain targets). AUROC on approved indications: {num(t.auroc_moa, 3)} → {num(t.auroc_full, 3)}{Math.abs((t.auroc_full as number) - (t.auroc_moa as number)) < 0.02 ? ", a small change" : ""}.
            Hypotheses: {int(t.hypotheses_moa)} → {int(t.hypotheses_full)}; {int(t.moa_hypotheses_lost_with_off_targets)} mechanism-only hypotheses drop out.</p>
        </Box>}
        {sf && <Box id="v2-safety" title="Safety lens" report="safety">
          <p>Proximity of a drug's targets to an adverse-event disease module predicts that event on its label only weakly: median AUROC {num(sf.median_auroc_onsides_full)} over
            {" "}{int(sf.panel_size)} adverse events ({int(sf.panel_above_0_6)} above 0.6). Drug pages therefore show the per-drug safety record by evidence type and treat the
            module flag as a prompt to check.</p>
        </Box>}
        {g && <Box id="v2-gwas" title="GWAS module builder" report="gwas_builder">
          <p>Diseases with more than 500 GWAS genes were not tested in v1. Rebuilding from stricter loci, type 2 diabetes forms a module
            {best ? <> at −log10 p ≥ {best.neg_log10_p}, L2G ≥ {best.l2g_min}: {best.l2g.n} genes, LCC {best.l2g.lcc}, z = {best.l2g.z.toFixed(1)}</> : null}. The threshold was chosen from a grid
            after looking, so treat it as exploratory.</p>
        </Box>}
        {ct && <Box id="v2-celltype" title="Cell-type lens" report="celltype">
          <p>{int(ct.diseases_with_enriched_cell_type)} of {int(ct.diseases)} diseases have an enriched cell type (HPA single-cell, FDR &lt; 0.05). Sanity check: the textbook
            cell type ranks in the top 3 for {int(ct.sanity_top3)} of {int(ct.sanity_n)} testable diseases.</p>
        </Box>}
        {a && <Box id="v2-attention" title="Research attention" report="attention">
          <p>The top 1% of diseases account for {pct(a.share_papers_top1pct_diseases as number)} of disease–paper mentions (Gini {num(a.gini_papers)}). Papers rise with genetic
            evidence only loosely (Spearman ρ {num(a.spearman_papers_genes)} over {int(a.fit_diseases)} diseases).</p>
        </Box>}
        {f && <Box id="v2-foodome" title="Foodome and the EGCG test" report="foodome">
          <p>{int(f.scored)} food polyphenols with ≥ {String(f.min_targets)} measured targets were scored against {int(f.diseases)} disease modules.
            {egcg ? <> EGCG ranks its {egcg.positives} curated therapeutic diseases (CTD) with AUROC {egcg.auroc.toFixed(2)}.</> : " EGCG could not be scored."}
            {" "}Median AUROC over {int(f.validated_compounds)} checked polyphenols: {num(f.median_auroc)}.</p>
        </Box>}
        {mp && <MapBox mp={mp} />}
        {tsr && <Box id="v2-timesplit" title="Time-split holdout" report="timesplit">
          <p>Trained on Open Targets {String(ts.train_release)}, scored on {int(ts.new_pairs_evaluated)} genetic associations new in {String(ts.test_release)}: gene popularity reaches
            median AUROC {tsr.popularity.median_auroc.toFixed(3)}; the best network scorer (multimodal embeddings) {tsr.multimodal.median_auroc.toFixed(3)}; random walk with restart
            {" "}{tsr.RWR.median_auroc.toFixed(3)}. {Math.max(tsr.multimodal.median_auroc, tsr.RWR.median_auroc) < tsr.popularity.median_auroc
              ? "Network methods do not beat popularity on this test, which the random splits used in v1 could not show." : "Network methods beat popularity on this test."}</p>
        </Box>}
      </div>
    </section>
  );
}

function MapBox({ mp }: { mp: J }) {
  const ev = mp.evaluation as Record<string, { knn10_share_gene: number; knn10_same_category: number; auroc_shared_gene_pairs: number }>;
  const sw = mp.sweep_genes_layer as { alpha: number; edges: number; diseases: number; fdr_significant: number; precision_shared_drug: number | null }[];
  const us = mp.understudied as { available: boolean; understudied_genes: number; papers_cutoff_q25: number; modules_with_understudied: number; significant_modules: number } | undefined;
  return (
    <div id="v2-map" className="scroll-mt-20 rounded-lg border border-line p-3 md:col-span-2">
      <h3 className="font-semibold">The Map: fused embedding and the backbone threshold</h3>
      <p className="mt-1">The similarity map fuses three views of each disease: its graph neighbourhood (node2vec), its MONDO text (TF-IDF, a lexical embedding)
        and its symptom profile (HPO). How each view's 10 nearest neighbours behave:</p>
      <table className="mt-2 w-full text-left text-xs"><thead className="bg-panel text-ink2"><tr>
        {["Embedding", "neighbours share a curated gene", "neighbours share a MONDO category", "AUROC, gene-sharing pairs"].map((h) => <th key={h} scope="col" className="px-2 py-1">{h}</th>)}</tr></thead>
        <tbody>{Object.entries(ev).map(([k, v]) => <tr key={k} className="border-t border-line"><td className="px-2 py-1 font-medium">{k}</td>
          <td className="tabular px-2 py-1">{v.knn10_share_gene.toFixed(3)}</td><td className="tabular px-2 py-1">{v.knn10_same_category.toFixed(3)}</td>
          <td className="tabular px-2 py-1">{v.auroc_shared_gene_pairs.toFixed(3)}</td></tr>)}</tbody></table>
      <p className="mt-2 text-xs text-ink2">The graph view was trained on a graph that contains the disease–gene edges, so its gene scores are optimistic; text reads disease names,
        so its category score is partly a leak. The fused map is for navigation, not evidence.</p>
      <p className="mt-3">Backbone slider (shared-gene network): how many links survive each disparity threshold, and how often a kept link joins two diseases that
        share an approved drug:</p>
      <table className="mt-2 w-full text-left text-xs"><thead className="bg-panel text-ink2"><tr>
        {["α ≤", "links", "diseases", "FDR < 0.05", "share an approved drug"].map((h) => <th key={h} scope="col" className="px-2 py-1">{h}</th>)}</tr></thead>
        <tbody>{sw.map((r) => <tr key={r.alpha} className="border-t border-line tabular"><td className="px-2 py-1">{r.alpha}</td><td className="px-2 py-1">{fmt(r.edges)}</td>
          <td className="px-2 py-1">{fmt(r.diseases)}</td><td className="px-2 py-1">{fmt(r.fdr_significant)}</td>
          <td className="px-2 py-1">{r.precision_shared_drug == null ? "n/a" : pct(r.precision_shared_drug, 1)}</td></tr>)}</tbody></table>
      <p className="mt-2 text-xs text-ink2">There is no single true network.{" "}
        {(sw[0]?.precision_shared_drug ?? 0) > (sw[sw.length - 1]?.precision_shared_drug ?? 0)
          ? "Stricter thresholds keep fewer links that are more often shared-drug pairs; looser ones cover more diseases."
          : "On this task stricter thresholds do not make links more predictive; they only make the network sparser."}</p>
      {us?.available && <p className="mt-2">Understudied genes: {fmt(us.understudied_genes)} protein-coding genes have ≤ {fmt(us.papers_cutoff_q25)} papers (bottom quartile, PubTator3);
        {" "}{fmt(us.modules_with_understudied)} of {fmt(us.significant_modules)} significant disease modules contain at least one (the Map's understudied overlay).</p>}
      <p className="mt-1.5 text-xs text-ink2">Full report: <code>reports/v2/map.md</code></p>
    </div>
  );
}

// ------------------------------------------------------------------ v3 Phase 8f: benchmark leaderboards
const signed = (x: number) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(3)}`;
const TASK: Record<string, string> = { gene: "rank genes for a disease", drug: "rank drugs for a disease" };

/** A leaky scorer never gets the "beats" pill: its features have seen the held-out labels. */
function VerdictPill({ r }: { r: BenchRow }) {
  if (r.verdict === "baseline") return <Pill>baseline</Pill>;
  if (r.leaky) return <Pill tone="warn">leaky: not a valid comparison</Pill>;
  if (r.verdict === "beats") return <Pill tone="good">✓ beats popularity</Pill>;
  if (r.verdict === "worse") return <Pill>✗ worse than popularity</Pill>;
  return <Pill>≈ no clear difference</Pill>;
}

function BenchTable({ s }: { s: BenchSplit }) {
  const valid = s.rows.filter((r) => r.verdict !== "baseline" && !r.leaky);
  const wins = valid.filter((r) => r.verdict === "beats");
  const full = wins.filter((r) => r.coverage >= 0.999);
  const th = "px-2 py-1.5";
  // roadmap R1: shown only when the benchmark file carries them (a file from before 2026-12-31 does not)
  const hasNew = s.rows.some((r) => r.new), hasFew = s.rows.some((r) => r.few);
  const newJudged = valid.filter((r) => r.new && r.new[4] !== "too_few"), fewJudged = valid.filter((r) => r.few && r.few[4] !== "too_few");
  const newWins = newJudged.filter((r) => r.new![4] === "above"), fewWins = fewJudged.filter((r) => r.few![4] === "ahead");
  const cand = s.task === "gene" ? "genes" : "drugs";
  return (
    <section aria-labelledby={`bench-${s.key}`} className="rounded-lg border border-line" data-split={s.key}>
      <div className="px-3 pt-3">
        <h3 id={`bench-${s.key}`} className="font-semibold">{s.title}</h3>
        <p className="mt-0.5 text-xs text-ink2">Task: {TASK[s.task] ?? s.task}. {fmt(s.diseases)} diseases, {fmt(s.candidates)} candidates, {fmt(s.positives)} held-out positives.</p>
        <p className="mt-1" data-testid="bench-summary">{wins.length === 0
          ? <><b>No non-leaky scorer beats popularity on this split</b> ({fmt(valid.length)} compared).</>
          : <><b>{fmt(wins.length)} of {fmt(valid.length)} non-leaky scorers beat popularity on this split</b>
            {full.length < wins.length && <> ({fmt(full.length)} of them scoring every candidate)</>}.</>}</p>
        {(hasNew || hasFew) && <p className="mt-1 text-sm" data-testid="bench-beyond">
          {hasNew && <>Among {cand} with no known link at training time, where popularity cannot tell candidates apart and scores exactly 0.5,{" "}
            <b>{newJudged.length === 0 ? "no non-leaky scorer had enough diseases to judge"
              : newWins.length === 0 ? `none of the ${fmt(newJudged.length)} non-leaky scorers that could be judged is above chance`
              : `${fmt(newWins.length)} of the ${fmt(newJudged.length)} non-leaky scorers that could be judged ${newWins.length === 1 ? "is" : "are"} above chance`}</b>.{" "}</>}
          {hasFew && <>Among little-studied {cand} (few known links at training time),{" "}
            <b>{fewJudged.length === 0 ? "no non-leaky scorer had enough diseases to judge"
              : fewWins.length === 0 ? `none of the ${fmt(fewJudged.length)} non-leaky scorers that could be judged is ahead of popularity`
              : `${fmt(fewWins.length)} of the ${fmt(fewJudged.length)} non-leaky scorers that could be judged ${fewWins.length === 1 ? "is" : "are"} ahead of popularity`}</b>
            {s.minAhead != null && <> (a scorer needs at least {s.minAhead} diseases to be judged)</>}.{" "}</>}
          These rows cover fewer diseases than the main columns and are not comparable with them.</p>}
        {s.connectivity && <p className="mt-1 text-xs text-ink2" data-testid="bench-connectivity">Of {fmt(s.connectivity.sets)} evaluated disease gene sets,
          {" "}{fmt(s.connectivity.mostly)} ({pct(s.connectivity.mostly / s.connectivity.sets)}) have at least half of their genes in one connected piece of
          the protein network and {fmt(s.connectivity.fully)} ({pct(s.connectivity.fully / s.connectivity.sets)}) are fully connected. Sets with fewer than two genes in the network are not counted.</p>}
      </div>
      <div className="mt-2 overflow-x-auto" tabIndex={0} role="group" aria-label={`${s.title}: leaderboard, scroll sideways on small screens`}>
        <table className={`w-full text-left text-xs ${hasNew || hasFew ? "min-w-[1180px]" : "min-w-[860px]"}`}>
          <caption className="sr-only">{s.title}: every scorer against the popularity baseline</caption>
          <thead className="bg-panel text-ink2"><tr>
            <th scope="col" className={th}>Scorer</th><th scope="col" className={th}>What it is</th>
            <th scope="col" className={th}>Median AUROC (95% CI)</th><th scope="col" className={th}>Δ vs popularity (95% CI)</th>
            <th scope="col" className={th}>Diseases won</th><th scope="col" className={th}>Verdict</th>
            {hasNew && <th scope="col" className={th}>New {cand} only: AUROC (95% CI)</th>}
            {hasFew && <th scope="col" className={th}>Little-studied {cand}: Δ vs popularity (95% CI)</th>}</tr></thead>
          <tbody>{s.rows.map((r) => (
            <tr key={r.scorer} className="border-t border-line align-top" data-scorer={r.scorer}>
              <th scope="row" className={`${th} font-medium`}><span className="whitespace-nowrap">{r.scorer}</span>
                <span className="block font-normal text-ink2">{r.kind}</span>
                {r.leaky && <span className="mt-0.5 block"><Pill tone="warn">⚠ leaky</Pill></span>}</th>
              <td className={`${th} max-w-[280px]`}>{r.about ?? <span className="text-ink2">no description</span>}
                {r.coverage < 0.999 && <span className="mt-0.5 block text-ink2">Partial coverage: ranks {pct(r.coverage)} of candidates; compared with popularity on those only.</span>}</td>
              <td className={`${th} tabular whitespace-nowrap`}>{r.median.toFixed(3)} <span className="text-ink2">({r.ci[0].toFixed(3)} to {r.ci[1].toFixed(3)})</span></td>
              <td className={`${th} tabular whitespace-nowrap`}>{r.delta == null ? <span className="text-ink2">–</span>
                : <>{signed(r.delta)}{r.dci && <span className="text-ink2"> ({signed(r.dci[0])} to {signed(r.dci[1])})</span>}</>}</td>
              <td className={`${th} tabular`}>{r.share == null ? <span className="text-ink2">–</span> : pct(r.share)}</td>
              <td className={th}><VerdictPill r={r} /></td>
              {hasNew && <td className={`${th} tabular whitespace-nowrap`} data-col="new">{!r.new ? <span className="text-ink2">not evaluable</span>
                : <>{r.new[1].toFixed(3)} <span className="text-ink2">({r.new[2].toFixed(3)} to {r.new[3].toFixed(3)}; {fmt(r.new[0])} diseases)</span>
                  {r.verdict !== "baseline" && <span className="block">{r.leaky ? "leaky: not a valid comparison" : r.new[4] === "above" ? "above chance" : r.new[4] === "too_few" ? "too few diseases to say" : "not above chance"}</span>}</>}</td>}
              {hasFew && <td className={`${th} tabular whitespace-nowrap`} data-col="few">{!r.few ? <span className="text-ink2">{r.verdict === "baseline" ? "–" : "not evaluable"}</span>
                : <>{signed(r.few[1])} <span className="text-ink2">({signed(r.few[2])} to {signed(r.few[3])}; {fmt(r.few[0])} diseases)</span>
                  <span className="block">{r.leaky ? "leaky: not a valid comparison" : r.few[4] === "ahead" ? "ahead" : r.few[4] === "too_few" ? "too few diseases to say" : "not ahead"}</span></>}</td>}
            </tr>))}</tbody>
        </table>
      </div>
    </section>
  );
}

function Benchmark({ splits }: { splits: BenchSplit[] }) {
  return (
    <section id="v3-benchmark" className="scroll-mt-20">
      <h2 className="text-lg font-semibold">Benchmark: does it beat popularity?</h2>
      <p className="mt-1">How to read this. Each table is one held-out test: some known gene or drug links are hidden, every scorer ranks all candidates for
        each disease, and the ranking is scored against the hidden links with <Metric k="auroc">AUROC</Metric> (0.5 = chance). The row to beat is
        {" "}<b>popularity</b>: ranking candidates only by how many diseases they were already linked to. <Metric k="deltaPop">Δ vs popularity</Metric> is
        the mean per-disease AUROC difference; a scorer “beats popularity” only when its whole 95% interval is above zero, and “diseases won” is the share
        of diseases where it ranks better. A scorer marked <b>leaky</b> was built from data that already contains the held-out links, so its numbers are
        shown for transparency and never count as a win. Scorers with partial coverage rank only the candidates their network contains. The
        {" "}<Metric k="zeroShot">zero-shot split</Metric> hides every indication of a disease and its relatives; the time splits hide links discovered after the training release.</p>
      <div className="mt-3 space-y-4">{splits.map((s) => <BenchTable key={s.key} s={s} />)}</div>
      <p className="mt-2 text-xs text-ink2">Every number is read from <code>reports/v3/benchmark.json</code>. Full report: <code>reports/v3/benchmark.md</code></p>
    </section>
  );
}
