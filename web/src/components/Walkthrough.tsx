// Worked example on the disease page (roadmap R9 item 1): genes, module, pathways, treatments, hypotheses, in that
// order, each with the numbers from the disease files and the caveat that goes with them. It adds no statistic.
// The caveats are part of the view: do not shorten a step to its numbers.
import type { ReactNode } from "react";
import { v3Disease, v3Enrichment, type Disease } from "../lib/data";
import { networkName } from "../lib/dossier";
import { entityHref, href } from "../lib/router";
import { fmt } from "../lib/style";
import { drugStep, EXAMPLES, fdrCell, fdrText, geneStep, hypStep, MODULE_FDR, moduleVerdict, networkStep, pathwayStep,
  type NetworkStep } from "../lib/walkthrough";
import { Pill, useAsync } from "./ui";

const tab = (d: Disease, t: string, text: string) => <a className="link" href={href("disease", d.id, { tab: t })}>{text} →</a>;
const names = (rows: { id: string; name: string }[]) => rows.map((r, i) => <span key={r.id}>{i > 0 && ", "}<a className="link" href={entityHref(r.id)}>{r.name}</a></span>);

function Step({ n, title, children, caveat, more }: { n: number; title: string; children: ReactNode; caveat: ReactNode; more?: ReactNode }) {
  return (
    <li className="card px-4 py-3" data-step={n}>
      <h3 className="text-[15px] font-semibold"><span className="mr-2 inline-flex h-6 w-6 items-center justify-center rounded-full bg-ink text-xs text-white" aria-hidden="true">{n}</span>
        <span className="sr-only">Step {n}: </span>{title}</h3>
      <div className="mt-1.5 text-sm">{children}</div>
      <p className="mt-2 text-sm text-ink2" data-caveat><span className="font-medium text-ink">Caveat. </span>{caveat}</p>
      {more && <p className="mt-1.5 text-sm">{more}</p>}
    </li>
  );
}

function Networks({ n }: { n: NetworkStep }) {
  const total = n.rows.length;
  return (
    <div className="mt-2" data-testid="walk-networks">
      <p><span className="font-medium">The same test on {total === 1 ? "the one network" : `each of the ${total} networks`} it could be run on:</span>{" "}
        more connected than chance on {n.significant} of {total}
        {n.significantLiterature !== null && <>, and on {n.significantLiterature} of {total} when the random gene sets are also matched on how
        much each gene has been studied</>}. This is a separate run from the figure above, so its numbers differ a little.</p>
      <div className="mt-1.5 overflow-x-auto rounded-lg border border-line" tabIndex={0} role="group" aria-label="Module test by protein network">
        <table className="w-full min-w-[520px] text-sm">
          <thead className="text-left text-xs text-ink2">
            <tr><th className="px-2 py-1.5 font-medium">Network</th><th className="px-2 py-1.5 text-right font-medium">Genes in it</th>
              <th className="px-2 py-1.5 text-right font-medium">Largest group</th><th className="px-2 py-1.5 text-right font-medium">z</th>
              <th className="px-2 py-1.5 text-right font-medium">FDR</th><th className="px-2 py-1.5 font-medium">Module?</th>
              <th className="px-2 py-1.5 font-medium">Matched on study too?</th></tr>
          </thead>
          <tbody>
            {n.rows.map((r) => (
              <tr key={r.network} className="border-t border-line" data-net={r.network} data-significant={r.significant ? "1" : "0"}>
                <th scope="row" className="px-2 py-1 text-left font-normal">{networkName(r.network)}</th>
                <td className="px-2 py-1 text-right tabular-nums">{fmt(r.genes)}</td>
                <td className="px-2 py-1 text-right tabular-nums">{fmt(r.lcc)}</td>
                <td className="px-2 py-1 text-right tabular-nums">{r.z.toFixed(1)}</td>
                <td className="px-2 py-1 text-right tabular-nums">{fdrCell(r.fdr)}</td>
                <td className="px-2 py-1">{r.significant ? "yes" : "no"}</td>
                <td className="px-2 py-1">{r.literature ? `${r.literature.significant ? "yes" : "no"} (z ${r.literature.z.toFixed(1)}, FDR ${fdrCell(r.literature.fdr)})` : "not run"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function Walkthrough({ d }: { d: Disease }) {
  // wrapped so that "still loading" (data null) and "no file" (file null) are told apart
  const { data: enr, error } = useAsync(() => v3Enrichment(d.id).then((file) => ({ file })), [d.id]);
  const { data: v3 } = useAsync(() => v3Disease(d.id), [d.id]);
  const g = geneStep(d), m = moduleVerdict(d), dr = drugStep(d), h = hypStep(d), nets = networkStep(v3);
  const p = enr ? pathwayStep(enr.file) : null;
  const pathways: "loading" | "error" | "absent" | "ready" = error ? "error" : !enr ? "loading" : p === null ? "absent" : "ready";
  const others = EXAMPLES.filter((e) => e.id !== d.id);
  return (
    <div className="mt-4 max-w-3xl" data-testid="walkthrough">
      <h2 className="text-lg font-semibold">From genes to drugs: {d.name}</h2>
      <p className="mt-1 text-sm text-ink2">Five steps through what this graph holds for one disease, with the limits of each step. Every number is
        read from the same files as the other tabs. This is a research tool and nothing here is advice about treatment.</p>
      <ol className="mt-3 space-y-3">
        <Step n={1} title="Which genes are linked to it, and how firmly?"
          caveat={<>The four kinds of evidence are not equally strong. A text-mined link means the gene and the disease are mentioned together, and
            well-studied genes are mentioned more. A GWAS gene is a model's best guess at the gene behind a locus, not a proven cause.</>}
          more={tab(d, "genes", "See every gene")}>
          <p>{fmt(g.curated)} curated, {fmt(g.statistical)} statistical, {fmt(g.textMined)} text-mined and {fmt(g.predicted)} predicted gene links
            recorded for this disease itself.</p>
          {g.top.length > 0 && <p className="mt-1">Strongest curated and statistical genes: {names(g.top.map((r) => ({ id: r[0], name: r[1] })))}.</p>}
        </Step>

        <Step n={2} title="Do those genes sit together in the protein network?"
          caveat={<>Well-studied proteins have more recorded interactions, so the genes of a well-studied disease connect more easily. In this project
            the answer also changed with the network used. A module is a pattern in a map of known interactions, not a mechanism. Steps 2 and 3
            use curated and GWAS genes only and include the genes of the disease's subtypes, so their gene counts differ from step 1.</>}
          more={tab(d, "genes", "See the module")}>
          {m.kind === "none" && <p data-module="none">None of its genes is in the protein interaction network, so there is nothing to test.</p>}
          {m.kind === "untested" && <p data-module="untested">Not tested ({fmt(m.genes)} genes in the network): {m.reason}.</p>}
          {(m.kind === "significant" || m.kind === "not_significant") && <p data-module={m.kind}>
            Of {fmt(m.genes)} genes in the network, the largest connected group has {fmt(m.lcc)}{m.random !== null && <>; random gene sets of the same
            size and connectivity give about {m.random}</>} (z = {m.z.toFixed(1)}, FDR {fdrText(m.fdr)}).{" "}
            {m.kind === "significant" ? <><Pill>module</Pill> The genes are more connected than chance at FDR below {MODULE_FDR}.</>
              : <><Pill tone="warn">no module</Pill> That is not more connected than chance at FDR below {MODULE_FDR}. The disease's genes do not form
                a module in this network, and the steps below should be read with that in mind.</>}</p>}
          {nets && <Networks n={nets} />}
        </Step>

        <Step n={3} title="Which pathways do the genes fall into?"
          caveat={<>Enrichment is not mechanism. Pathways and disease genes are both better annotated where more research has been done.</>}
          more={p && p.pathways > 0 ? tab(d, "genes", "See the pathway map") : undefined}>
          {pathways === "loading" && <p data-pathways="loading" className="text-ink2">Loading the pathway map…</p>}
          {pathways === "error" && <p data-pathways="error">The pathway map could not be loaded, so this step cannot be shown.</p>}
          {pathways === "absent" && <p data-pathways="absent">This build has no pathway map for this disease, so this step cannot be shown. That is
            a missing file, not a finding.</p>}
          {p && p.pathways === 0 && (p.genes !== null && p.genes < p.minOverlap
            ? <p data-pathways="too-few">Only {fmt(p.genes)} of its curated and GWAS genes {p.genes === 1 ? "has" : "have"} a pathway annotation, fewer than
              the {p.minOverlap} a pathway needs to be counted, so nothing could be found.</p>
            : <p data-pathways="0">Tested: no pathway holds more of its genes than chance{p.genes !== null && <> ({fmt(p.genes)} of its curated and GWAS
              genes have a pathway annotation)</>}.</p>)}
          {p && p.pathways > 0 && <p data-pathways={p.pathways}>{fmt(p.pathways)} Reactome {p.pathways === 1 ? "pathway holds" : "pathways hold"} more of its
            genes than chance{p.groups !== null && <>, in {fmt(p.groups)} {p.groups === 1 ? "group" : "groups"} of overlapping pathways</>}. Strongest: {p.top.join("; ")}.</p>}
        </Step>

        <Step n={4} title="What is used to treat it today?"
          caveat={<>Approval and trial records come from public drug databases and can lag behind practice. A trial being registered says nothing
            about whether it worked.</>}
          more={tab(d, "treatments", "See treatments")}>
          <p>{fmt(dr.approved)} approved drugs, {fmt(dr.trials)} in trials and {fmt(dr.contraindicated)} contraindicated.</p>
          {dr.top.length > 0 && <p className="mt-1">Among the approved: {names(dr.top.map((r) => ({ id: r[0], name: r[1] })))}.</p>}
        </Step>

        <Step n={5} title="Which other drugs does the network point at?"
          caveat={<>These are hypotheses, not recommendations. They rank drugs whose targets sit close to the disease's genes in the network. In this
            project's own benchmark, no network method ranked newly approved indications better than simply ranking drugs by how well studied they
            are, except when a disease and its relatives had every indication hidden. Closeness also says nothing about direction: a nearby drug
            could worsen the disease.</>}
          more={h.total > 0 ? tab(d, "treatments", "See the hypotheses with their counter-evidence") : undefined}>
          {h.total === 0 ? <p data-hyps="0">The graph holds no repurposing hypothesis for this disease.</p> : <>
            <p data-hyps={h.total}>{fmt(h.total)} {h.total === 1 ? "hypothesis" : "hypotheses"}.{" "}
              {h.inTrials + h.approvedForRelative === 0 ? "None is already in trials for it or approved for a related disease, so none is backed by a trial record here."
                : <>Of these, {fmt(h.inTrials)} {h.inTrials === 1 ? "is" : "are"} already in trials for it and {fmt(h.approvedForRelative)}{" "}
                  {h.approvedForRelative === 1 ? "is" : "are"} approved for a related disease; those are rediscoveries, which is reassuring but not new.</>}</p>
            <ul className="mt-1 list-disc pl-5">
              {h.top.map((x) => <li key={x.drug}><a className="link" href={entityHref(x.drug)}>{x.name}</a> <Pill tone="warn">hypothesis</Pill>{" "}
                proximity z = {x.z.toFixed(2)}, {fmt(x.nTargets)} {x.nTargets === 1 ? "target" : "targets"}
                {x.inTrials && ", already in trials"}{x.approvedInLineage && ", approved for a related disease"}</li>)}
            </ul></>}
        </Step>
      </ol>
      {others.length > 0 && <p className="mt-4 text-sm text-ink2">Compare with another worked example:{" "}
        {others.map((e, i) => <span key={e.id}>{i > 0 && ", "}<a className="link" href={href("disease", e.id, { tab: "walkthrough" })}>{e.name}</a></span>)}.</p>}
    </div>
  );
}
