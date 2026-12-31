import { Apple, BarChart3, FileSearch, FlaskConical, GitCompareArrows, HeartPulse, Map as MapIcon, Network, Route, type LucideIcon } from "lucide-react";
import { useEffect } from "react";
import { ActionCard, TINTS } from "../components/ui";
import { href, type Page } from "../lib/router";
import { EXAMPLES } from "../lib/walkthrough";

const ICONS: Partial<Record<Page, LucideIcon>> = { builder: FlaskConical, sandbox: Network, foods: Apple, attention: BarChart3, lifecourse: HeartPulse,
  compare: GitCompareArrows, map: MapIcon };
const TOOLS: { page: Page; title: string; what: string; how: string }[] = [
  { page: "builder", title: "GWAS module builder", what: "Build a disease module from GWAS loci at your own thresholds and test whether it clusters in the protein network.",
    how: "Open Targets credible sets · locus-to-gene vs nearest gene · runs in your browser" },
  { page: "sandbox", title: "Network sandbox", what: "Paste your own gene list and see whether it forms a module, which disease modules it sits near, and how close it is to inflammation, thrombosis, fibrosis and oxidative stress.",
    how: "Nothing you paste leaves your browser" },
  { page: "foods", title: "Foodome", what: "Food polyphenols, their measured protein targets, and the disease modules those targets sit near, with the EGCG validation.",
    how: "ChEMBL targets · network proximity · CTD check (aggregate only)" },
  { page: "attention", title: "Research attention", what: "Papers per disease against the genetic evidence for it: which diseases get far more or far fewer papers than their genetics would predict.",
    how: "PubTator3 · MeSH/OMIM mapping" },
  { page: "lifecourse", title: "Life-course comorbidity", what: "Which diagnoses stay comorbid as a population ages: comorbidity communities across eight ten-year age layers, and where each ICD-10 code sits at each age.",
    how: "Austrian hospital data (CC BY 4.0) · population pattern, not patient trajectories" },
  { page: "compare", title: "Compare diseases", what: "Two to four diseases side by side: shared genes, module overlap, symptoms and drugs.", how: "" },
  { page: "map", title: "Disease map", what: "Every disease as a network or an embedding, coloured by category or community.", how: "" },
];

export default function Tools() {
  useEffect(() => { document.title = "Tools · Disease Intelligence Graph"; }, []);
  return (
    <div className="page" data-ready="1">
      <h1 className="text-2xl font-semibold tracking-tight">Tools</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink2">Analyses that take your input or span many diseases. Research tools, not for clinical decision-making.</p>
      <ul className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {TOOLS.map((t, i) => (
          <li key={t.page}><ActionCard to={href(t.page)} icon={ICONS[t.page] ?? FlaskConical} tint={TINTS[i % TINTS.length]} title={t.title} text={t.what} foot={t.how || undefined} /></li>
        ))}
        <li><ActionCard to={href("disease", EXAMPLES[0].id, { tab: "walkthrough" })} icon={Route} tint={TINTS[(TOOLS.length + 1) % TINTS.length]}
          title="Worked example: from genes to drugs" text={`Five steps for one disease, each with its limits: ${EXAMPLES.map((e) => e.name).join(" and ")}. One forms a module in the protein network and one does not.`}
          foot="Every disease page has the same Walk-through tab" /></li>
        <li><ActionCard to="#/evidence" icon={FileSearch} tint={TINTS[TOOLS.length % TINTS.length]} title="Evidence records"
          text="For one claim at a time: the records behind it, how many independent studies they really are, where sources disagree and what was retracted."
          foot="Claim-level provenance · repeated citations counted once" /></li>
      </ul>
    </div>
  );
}
