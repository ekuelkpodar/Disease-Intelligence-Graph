// v3 Phase 8d: the five-second summary at the top of the disease Overview. Five fixed cells (genes, cell types,
// tissues, comorbidities by age, hypotheses), each with at most a few items and a link to the tab that has the rest.
// A cell with nothing to show says so. The selection rules are in lib/glance.ts.
import { TRIAL_LABEL, trialStatus } from "../lib/trialStatus";
import type { ReactNode } from "react";
import { type Disease, v2Disease, v3Disease, type Vocab } from "../lib/data";
import { topCells, topComorbidities, topGenes, topHyps, topTissues } from "../lib/glance";
import { entityHref, href } from "../lib/router";
import { usePins } from "../lib/selection";
import { AGES } from "./V2Disease";
import { EvidenceBadge, useAsync } from "./ui";

function Cell({ title, more, children }: { title: string; more?: ReactNode; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-lg border border-line bg-white p-3" data-glance={title}>
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink2">{title}</h3>
      <div className="mt-1.5 space-y-1 text-sm leading-snug">{children}</div>
      {more && <div className="mt-1.5 text-xs">{more}</div>}
    </div>
  );
}
const None = ({ children }: { children: ReactNode }) => <p className="text-ink2">{children}</p>;

export function DiseaseGlance({ d, v }: { d: Disease; v: Vocab }) {
  // wrapped so that "still loading" (null) differs from "this disease has no such file" ({ v2: null })
  const { data: extra } = useAsync(() => Promise.all([v2Disease(d.id), v3Disease(d.id)]).then(([v2, v3]) => ({ v2, v3 })), [d.id]);
  const pins = new Set(usePins().map((p) => p.id));
  const ring = (id: string) => (pins.has(id) ? " rounded ring-2 ring-amber-400 ring-offset-1" : "");
  const tab = (t: string, text: string) => <a className="link" href={href("disease", d.id, { tab: t })}>{text} →</a>;
  const genes = topGenes(d), tissues = topTissues(d, v.tissues), hyps = topHyps(d);
  const cells = extra ? topCells(extra.v2, extra.v3) : null;
  const code = extra?.v2?.comorb?.[0];
  const comorb = topComorbidities(code);
  const waiting = <p className="text-ink2" role="status">Loading…</p>;
  return (
    <section aria-labelledby="glance-h" className="card p-4" data-testid="glance">
      <h2 id="glance-h" className="text-base font-semibold">At a glance</h2>
      <div className="quiet-links mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <Cell title="Top genes" more={tab("genes", "All genes")}>
          {genes.length ? genes.map((g) => (
            <p key={g[0]} className="flex items-center justify-between gap-2">
              <a className={"link truncate font-medium" + ring(g[0])} href={entityHref(g[0])}>{g[1]}</a><EvidenceBadge ev={g[3]} /></p>
          )) : <None>No gene with curated or statistical evidence.</None>}
        </Cell>
        <Cell title="Cell types" more={tab("cells", "Cells & tissues")}>
          {!extra ? waiting : cells ? <>
            {cells.cells.map((c) => <p key={c.name}>{c.name} <span className="tabular text-xs text-ink2">
              {cells.source === "genetics" ? `z ${c.value.toFixed(1)}` : `${c.value.toFixed(1)}× enriched`}</span></p>)}
            <p className="text-xs text-ink2">{cells.source === "genetics" ? "Genetics-weighted expression (Tabula Sapiens)" : "Gene-set enrichment (HPA single-cell)"}; context, not a causal cell type.</p>
          </> : <None>No cell type stands out at q &lt; 0.05.</None>}
        </Cell>
        <Cell title="Tissues" more={tab("cells", "Cells & tissues")}>
          {tissues.length ? <>
            {tissues.map((t) => <p key={t.name}>{t.name} <span className="tabular text-xs text-ink2">z {t.z.toFixed(1)}</span></p>)}
            <p className="text-xs text-ink2">Where its genes are most expressed (GTEx).</p>
          </> : <None>No tissue profile: too few genes with expression data.</None>}
        </Cell>
        <Cell title="Comorbidities by age" more={tab("comorbidity", "All comorbidities")}>
          {!extra ? waiting : comorb.length ? <>
            {comorb.map((c) => (
              <p key={c.icd}>{c.mondo ? <a className={"link" + ring(c.mondo)} href={entityHref(c.mondo)}>{c.name}</a> : c.name}{" "}
                <span className="tabular text-xs text-ink2">OR {c.or.toFixed(1)}{c.peak !== null && `, strongest at ${AGES[c.peak]}`}</span></p>
            ))}
            <p className="text-xs text-ink2">Hospital diagnoses, Austria, ICD-10 {code!.icd}{code!.match === "exact" ? "" : " (broader category)"}; association, not cause.</p>
          </> : <None>No ICD-10 code in the hospital data maps to this disease.</None>}
        </Cell>
        <Cell title="Drug hypotheses" more={tab("treatments", "Treatments")}>
          {hyps.length ? <>
            {hyps.map((h) => (
              <p key={h.drug}><a className={"link font-medium" + ring(h.drug)} href={entityHref(h.drug)}>{h.name}</a>{" "}
                <span className="tabular text-xs text-ink2">z {h.z.toFixed(1)} · {TRIAL_LABEL[trialStatus(h.inTrials, h.approvedInLineage, h.trialsInLineage)]}</span></p>
            ))}
            <p className="text-xs text-ink2">Hypotheses from network proximity, not evidence of benefit.</p>
          </> : <None>No repurposing hypothesis for this disease.</None>}
        </Cell>
      </div>
    </section>
  );
}
