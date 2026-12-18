import { ArrowRight, Dna, GitCompareArrows, Pill as PillIcon, Stethoscope, type LucideIcon } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { GraphAnatomy } from "../components/GraphAnatomy";
import { Metric } from "../components/Metric";
import { Examples, SearchBox } from "../components/Search";
import { EvidenceLadder } from "../components/EvidenceLadder";
import { ErrorBox, useAsync } from "../components/ui";
import { home, type Story } from "../lib/data";
import { entityHref, href } from "../lib/router";
import { fmt, pct } from "../lib/style";

// Question-first entry points (v3 Phase 8a). Each opens an existing page on a default example; no data is needed
// to render them, so they cause no layout shift.
const ENTRIES: { q: string; to: string; text: string; start: string; icon: LucideIcon; tint: string }[] = [
  { q: "Understand a disease", to: entityHref("MONDO:0004979"),
    text: "Its genes, symptoms, treatments, related diseases and the cells its genetics points to, each with its evidence type.", start: "Starts with asthma", icon: Stethoscope, tint: "bg-[#e8f1fd] text-[#0f4a96]" },
  { q: "Find drug hypotheses", to: href("hypotheses"),
    text: "Repurposing hypotheses with their score, robustness and counter-evidence. Hypotheses, not recommendations.", start: "Starts with all hypotheses", icon: PillIcon, tint: "bg-[#fdeee6] text-[#8a3a10]" },
  { q: "Compare two diseases", to: href("compare", null, { ids: "MONDO:0004979,MONDO:0004975" }),
    text: "Shared genes, symptoms and drugs, and whether the two gene modules overlap in the protein network.", start: "Starts with asthma and Alzheimer disease", icon: GitCompareArrows, tint: "bg-[#e2f6f1] text-[#00604d]" },
  { q: "What does this gene do in disease?", to: entityHref("ENSG00000130203"),
    text: "The diseases a gene is linked to, by evidence type, with its GWAS loci, interactors, pathways and drugs.", start: "Starts with APOE", icon: Dna, tint: "bg-[#eeeafc] text-[#4330a8]" },
];

export default function Home() {
  const { data: h, error, retry } = useAsync(home, []);
  useEffect(() => { document.title = "Disease Intelligence Graph"; }, []);
  return (
    <div data-ready={h ? "1" : undefined}>
      <section className="hero-bg relative border-b border-line">
        <div aria-hidden className="dot-grid pointer-events-none absolute inset-0" />
        <div className="relative mx-auto max-w-6xl px-4 py-12 text-center sm:px-5 sm:py-16">
          <p className="mx-auto mb-4 inline-flex items-center gap-2 rounded-full border border-line bg-white/80 px-3 py-1 text-xs text-ink2 shadow-[var(--shadow-card)] backdrop-blur">
            <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-[#00b894]" />Open research tool · every link keeps its source and evidence type</p>
          <h1 className="mx-auto max-w-3xl text-balance text-3xl font-semibold tracking-tight sm:text-5xl sm:leading-[1.08]">What is known about a disease, and what could treat it?</h1>
          <p className="mx-auto mt-4 max-w-2xl text-pretty text-base text-ink2 sm:text-lg">
            A knowledge graph of MONDO diseases linked to genes, symptoms, drugs and multi-omics
            evidence, with network-medicine analyses on top. Every link keeps its source and evidence type.</p>
          <div className="mx-auto mt-7 max-w-2xl text-left"><SearchBox size="lg" autoFocus /><Examples /></div>
        </div>
      </section>

      <div className="mx-auto max-w-6xl px-4 pb-16 pt-10 sm:px-5">
      <section aria-labelledby="ask-h" className="mb-12">
        <h2 id="ask-h" className="mb-4 text-xl font-semibold tracking-tight">What do you want to know?</h2>
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {ENTRIES.map((e) => (
            <li key={e.q} className="flex">
              <a href={e.to} data-entry className="card card-hover group flex flex-1 flex-col p-5">
                <span aria-hidden className={`mb-3 inline-flex h-10 w-10 items-center justify-center rounded-xl ${e.tint}`}><e.icon size={20} /></span>
                <span className="text-base font-semibold underline decoration-1 underline-offset-2 group-hover:decoration-2">{e.q}</span>
                <span className="mt-1.5 flex-1 text-sm leading-relaxed text-ink2">{e.text}</span>
                <span className="mt-4 inline-flex items-center gap-1 text-xs text-ink2">{e.start}
                  <ArrowRight size={13} aria-hidden className="transition-transform group-hover:translate-x-1" /></span>
              </a>
            </li>
          ))}
        </ul>
      </section>

      {(!h || h.stories.length > 0) && <section aria-labelledby="start-h">
        <h2 id="start-h" className="mb-4 text-xl font-semibold tracking-tight">Start here</h2>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {h ? h.stories.map((s) => <StoryCard key={s.key} s={s} />)
            : error ? <div className="md:col-span-2 xl:col-span-3"><ErrorBox error={error} retry={retry} what="the example stories" /></div>
            : [0, 1, 2].map((i) => <div key={i} className="skeleton h-[330px] rounded-xl" />)}
        </div>
      </section>}

      {!h && !error && <div className="mt-12 h-[420px]" aria-hidden />}
      {h && (
        <section aria-labelledby="what-h" className="card mt-12 min-h-[420px] p-5">
          <h2 id="what-h" className="text-xl font-semibold tracking-tight">What this graph is</h2>
          <dl className="mt-4 grid max-w-xl grid-cols-3 gap-4 text-sm">
            {([["nodes", h.nodes], ["edges", h.edges], ["sources", h.sources.length]] as const).map(([k, n]) => (
              <div key={k}>
                <dt className="text-xs uppercase tracking-wide text-ink2">{k}</dt>
                <dd><a href={href("methods")} className="tabular text-2xl font-semibold tracking-tight hover:underline">{fmt(n)}</a></dd>
              </div>
            ))}
          </dl>
          <div className="mt-5 grid gap-6 lg:grid-cols-2">
            <div><h3 className="mb-2 text-sm font-medium">What the nodes are</h3><GraphAnatomy nodesByType={h.nodesByType} /></div>
            <div><h3 className="mb-2 text-sm font-medium">How well the links are supported</h3>
              <EvidenceLadder counts={h.edgesByEvidence} unit="edges" label="All edges by evidence type" linkKey
                sourcesNote="The build does not record which source feeds which evidence type across the whole graph; each disease page lists the sources per link." /></div>
          </div>
          <p className="mt-5 text-xs text-ink2">Sources: {h.sources.join(" · ")}. Built {h.built}. A research tool, not for clinical decision-making.
            {" "}<a className="link" href={href("methods")}>Methods, licences and caveats →</a></p>
        </section>
      )}
      </div>
    </div>
  );
}

function Card({ eyebrow, title, children, links }: { eyebrow: string; title: string; children: ReactNode; links: [string, string][] }) {
  return (
    <article className="card flex flex-col p-5">
      <div className="text-xs uppercase tracking-wide text-ink2">{eyebrow}</div>
      <h3 className="mt-1 text-lg font-semibold">{title}</h3>
      <div className="mt-2 flex-1 space-y-2 text-sm leading-relaxed">{children}</div>
      <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm">{links.map(([l, to]) => <a key={to} className="link" href={to}>{l} →</a>)}</div>
    </article>
  );
}

interface L2GStory extends Story {
  loci: number; confident_loci: number; confident_disagree: number; confident_disagree_tss_only: number;
  example: { variant: string; neg_log10_p: number; l2g_gene: string; l2g_symbol: string; l2g_score: number; nearest_gene: string; nearest_symbol: string; nearest_tss_kb: number };
  fto: { variant: string; l2g_symbol: string; l2g_score: number; nearest_symbol: string; nearest_tss_kb: number;
    in_gene_body: boolean; nearest_tss_symbol: string }[];
  facts: { loci: number; loci_l2g_ne_nearest: number; fraction_l2g_ne_nearest: number };
}
interface ADStory extends Story {
  facts: { nGenes: number; lcc: number; lccRandom: number; z: number; fdr: number; zPct: number;
    genes: { id: string; symbol: string; edges: [string, string, number][] }[] };
}

interface PAHStory extends Story {
  facts: { nGenes: number; lcc: number; z: number; fdr: number; nedd9: { id: string; edges: [string, string, number][] };
    approved: number; hypotheses: number; withdrawn: number; causes: { id: string; name: string; year: number; z: number; rank: number }[];
    top: [string, string, number][]; endoClosest: [string, number] | null };
}

function StoryCard({ s }: { s: Story }) {
  if (s.key === "pah") {
    const f = (s as PAHStory).facts, c = f.causes[0];
    const ev = f.nedd9.edges.map(([, e]) => e.replace("_", "-"));
    return (
      <Card eyebrow="Repurposing · rare lung disease" title="Pulmonary arterial hypertension: why a hypothesis is not a lead" links={[
        ["Hypotheses & safety", entityHref(s.disease, { tab: "treatments" })], ["Module", entityHref(s.disease, { tab: "genes" })],
        ["NEDD9 evidence", entityHref(f.nedd9.id)]]}>
        <p>Its {f.nGenes} disease genes form a <Metric k="moduleZ" value={f.z}>significant</Metric> but tiny module: only {f.lcc} are connected.
          {" "}{f.approved} drugs are approved; network proximity with measured off-targets proposes {f.hypotheses} more.</p>
        {c && <p className="rounded-md bg-amber-50 px-3 py-2 text-amber-950 ring-1 ring-amber-200">Hypothesis #{c.rank} is{" "}
          <a className="link" href={entityHref(c.id, { tab: "safety" })}>{c.name.toLowerCase()}</a> (<Metric k="proxZFull" value={c.z}>z {c.z.toFixed(1)}</Metric>),
          withdrawn in {c.year} because it <i>causes</i> pulmonary arterial hypertension. Proximity finds drugs that act on the disease's biology,
          in either direction. {f.withdrawn} of the {f.hypotheses} hypothesised drugs carry a withdrawal.</p>}
        <p className="text-xs text-ink2">NEDD9, a gene studied in PAH, is linked here only by {ev.length ? ev.join(" and ") : "no"} evidence (literature co-mentions, score{" "}
          {f.nedd9.edges[0]?.[2].toFixed(2) ?? "n/a"}): no curated or GWAS link yet.</p>
      </Card>
    );
  }
  if (s.key === "l2g") {
    const o = s as L2GStory, e = o.example, f0 = o.fto[0];
    return (
      <Card eyebrow="Genetics · obesity" title="When the top-ranked gene is not the nearest gene" links={[
        ["Obesity genes", entityHref(o.disease, { tab: "genes" })], [`${e.l2g_symbol} loci`, entityHref(e.l2g_gene, { tab: "gwas" })],
        ["How this was measured", href("methods") + "#l2g-vs-nearest"]]}>
        <p>At {fmt(o.confident_disagree)} of {fmt(o.confident_loci)} confident obesity loci ({pct(o.confident_disagree / o.confident_loci)}), the gene Open Targets'
          {" "}<Metric k="l2g">locus-to-gene model</Metric> ranks first is not the nearest gene. Usually they agree.</p>
        <p className="rounded-md bg-panel px-3 py-2">Most confident case: {e.variant}. Nearest gene{" "}
          <a className="link" href={entityHref(e.nearest_gene)}>{e.nearest_symbol}</a>; L2G picks{" "}
          <a className="link" href={entityHref(e.l2g_gene)}>{e.l2g_symbol}</a> ({e.l2g_score.toFixed(2)}).</p>
        {f0 && <p className="text-xs text-ink2">“Nearest” depends on the definition. The FTO lead variant sits inside FTO, and L2G picks FTO too
          ({f0.l2g_score.toFixed(2)}). Measured by transcription start site only, the nearest gene would be {f0.nearest_tss_symbol}, and
          {" "}{fmt(o.confident_disagree_tss_only)} rather than {fmt(o.confident_disagree)} loci would look like disagreements. The FTO→IRX3/IRX5
          mechanism came from functional experiments that neither measure captures.</p>}
      </Card>
    );
  }
  if (s.key === "alzheimer") {
    const a = (s as ADStory).facts;
    return (
      <Card eyebrow="Network medicine · neurology" title="Alzheimer disease as a network module" links={[
        ["Module & genes", entityHref(s.disease, { tab: "genes" })], ["Tissue lens", entityHref(s.disease, { tab: "cells" })],
        ["Related diseases", entityHref(s.disease, { tab: "related" })]]}>
        <p>Its {fmt(a.nGenes)} curated and GWAS genes cluster in the protein interaction network: the largest connected group has {a.lcc} genes
          where about {a.lccRandom} would be expected by chance (<Metric k="moduleZ" value={a.z}>z = {a.z.toFixed(1)}</Metric>,
          higher than {pct(1 - a.zPct)} of tested diseases).</p>
        <ul className="space-y-1">
          {a.genes.map((g) => (
            <li key={g.id}><a className="link font-medium" href={entityHref(g.id)}>{g.symbol}</a>{" "}
              <span className="text-ink2">{g.edges.map(([p, ev, sc], i) => <span key={i}>{i > 0 && "; "}{p === "GWAS_LOCUS" ? `GWAS L2G ${sc.toFixed(2)}` : `${ev.replace("_", "-")} association ${sc.toFixed(2)}`}</span>)}</span></li>
          ))}
        </ul>
      </Card>
    );
  }
  return null;
}
