// The dossier of one drug-disease hypothesis: method, assumptions, evidence for and against, networks, the fixed
// trials note, limitations, which set it belongs to and the change history. Everything is read from
// v3/hypotheses_dossier.json.gz (dig/web_dossier.py); nothing is computed or weighed here, and no trial record is
// ever shown. Opened by the "Dossier" button on a hypothesis card or by ?dossier=<drug>|<disease>.
import { useEffect, useState } from "react";
import { noveltyIndex, v3Novelty } from "../lib/data";
import { DOSSIER_FILE, dossierFile, dossierIndex, dossierKey, netStatus, networkName, networkSentence, setName, statusWords,
  type DossierFile, type DossierRow, type ForValue } from "../lib/dossier";
import { setParams } from "../lib/router";
import { CopyId, Drawer, Section, SyntheticBanner } from "./EvidenceDrawer";
import { Loading, Pill } from "./ui";

/** Small control for a hypothesis card. The open dossier is kept in the URL, like "why". */
export function DossierButton({ drug, disease, label }: { drug: string; disease: string; label: string }) {
  return (
    <button type="button" aria-haspopup="dialog" aria-label={`Dossier: ${label}`} data-testid="dossier-button"
      onClick={() => setParams({ dossier: dossierKey(drug, disease) })}
      className="tap rounded border border-line px-2 py-0.5 text-xs hover:border-accent hover:text-accent">Dossier</button>
  );
}

const FOR_LABEL: Record<string, string> = {
  network_proximity_z: "Network proximity z", n_targets: "Targets used", approved_in_lineage: "Approved for a related disease",
  in_trials: "Has a clinical-indication record", calibrated_score: "Calibrated score", methods_agreeing: "Methods agreeing", supporting_paths: "Supporting paths",
};
const AGAINST_LABEL: Record<string, string> = {
  contraindication: "Contraindication", harmful_direction: "Harmful direction (signed paths)", target_safety: "Target safety liabilities", failed_trials: "Failed trials",
};
const AGAINST_ORDER = ["contraindication", "harmful_direction", "target_safety", "failed_trials"];
const words = (k: string) => k.replace(/_/g, " ");
function forValue(k: string, v: ForValue | undefined): string {
  if (v === null || v === undefined || v === "unknown" || v === "") return "unknown";
  if (k === "supporting_paths") return v === true ? "available" : "not available in this build";
  if (typeof v === "boolean") return v ? "yes" : "no";
  return typeof v === "string" ? words(v) : String(v);
}
const DT = "text-ink2", NOTE = "block text-xs text-ink2";

type State = { file: DossierFile | null; novelty: boolean | null } | "loading" | "failed";

function Body({ f, row, novelty }: { f: DossierFile; row: DossierRow; novelty: boolean | null }) {
  const againstKeys = [...AGAINST_ORDER.filter((k) => k in row.against), ...Object.keys(row.against).filter((k) => !AGAINST_ORDER.includes(k))];
  const assumptions = f.assumption_sets[row.assumptions] ?? [];
  const limits = row.limits.map((i) => f.limitations[i]).filter(Boolean);
  const rec = f.reconciliation;
  return (
    <>
      <Section title="Method" testid="dossier-method"><p>{f.methods[row.method] ?? "unknown"}</p></Section>
      <Section title="Assumptions" testid="dossier-assumptions">
        {assumptions.length ? <ul className="list-disc space-y-0.5 pl-4">{assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul> : <p>unknown</p>}
      </Section>
      <Section title="Evidence for" testid="dossier-for">
        <dl className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-x-3 gap-y-1.5">
          {Object.keys(row.for).map((k) => (
            <div key={k} className="contents" data-kind={k}>
              <dt className={DT}>{FOR_LABEL[k] ?? words(k)}</dt>
              <dd><span className="font-medium">{forValue(k, row.for[k])}</span>{f.notes.for[k] && <span className={NOTE}>{f.notes.for[k]}</span>}</dd>
            </div>))}
        </dl>
      </Section>
      <Section title="Evidence against" testid="dossier-against">
        <dl className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-x-3 gap-y-1.5">
          {againstKeys.map((k) => {
            const [code, detail] = row.against[k], status = statusWords(f, code);
            return (
              <div key={k} className="contents" data-kind={k}>
                <dt className={DT}>{AGAINST_LABEL[k] ?? words(k)}</dt>
                <dd><span data-testid="against-status"><Pill tone={status === "found" ? "warn" : "neutral"}>{status}</Pill></span>
                  {detail && <span className="ml-1.5">{words(detail)}</span>}{f.notes.against[k] && <span className={NOTE}>{f.notes.against[k]}</span>}</dd>
              </div>);
          })}
        </dl>
        <p data-testid="dossier-counter">In all: {row.counter.replace(/unassessed/g, "not assessed")}.</p>
        <p>“Not assessed” is not an absence of counter-evidence: that kind was not looked for, or could not be looked for.</p>
      </Section>
      <Section title="Prior attention" testid="dossier-attention">
        <p>{novelty ? "How well studied the drug's targets and the disease already are is on this hypothesis's card, in the “How novel?” row under “Scores, robustness and safety record”. The numbers are not repeated here."
          : "Prior attention is not available in this build."}</p>
        <p>Few papers is not proof of novelty.</p>
      </Section>
      <Section title="Networks" testid="dossier-networks">
        <p className="font-medium" data-testid="network-sentence">{networkSentence(f, row)}</p>
        <table className="w-full border-collapse text-xs">
          <caption className="sr-only">Result on each protein network</caption>
          <thead><tr className="border-b border-line text-ink2"><th scope="col" className="py-1 pr-2 text-left font-medium">Network</th><th scope="col" className="py-1 text-left font-medium">Status</th></tr></thead>
          <tbody>
            {row.nets.map(([code, z], i) => {
              const s = netStatus(f, code);
              return (
                <tr key={i} className="border-b border-line/60 last:border-0" data-net={f.networks[i]} data-status={s}>
                  <th scope="row" className="py-1 pr-2 text-left font-normal">{networkName(f.networks[i] ?? `network ${i + 1}`)}</th>
                  <td className="py-1">{s === "assessed" ? `assessed, z = ${z === null || z === undefined ? "unknown" : z}` : s === "unavailable" ? "could not test this hypothesis" : "not run"}</td>
                </tr>);
            })}
          </tbody>
        </table>
        <p className="text-xs text-ink2">A network that could not test the hypothesis lacks the drug's targets or the disease's genes. That is neither support nor evidence
          against. The number of supporting networks is read from the file; this view applies no threshold of its own.</p>
      </Section>
      <Section title="Trials" testid="dossier-trials"><p>{f.trials.caveat}</p><p>{f.trials.note}</p></Section>
      <Section title="Limitations" testid="dossier-limitations">
        {limits.length ? <ul className="list-disc space-y-0.5 pl-4">{limits.map((l, i) => <li key={i}>{l}</li>)}</ul> : <p>unknown</p>}
      </Section>
      <Section title="Sets" testid="dossier-sets">
        <p>This hypothesis is read from the {setName(row.set)} set.</p>
        {rec ? <>
          <p>The {setName(rec.sets[0])} set holds {rec.sizes[0]} {rec.sizes[0] === 1 ? "hypothesis" : "hypotheses"} and the {setName(rec.sets[1])} set holds {rec.sizes[1]}.{" "}
            {rec.in_both} {rec.in_both === 1 ? "is" : "are"} in both, {rec.only_first} only in the {setName(rec.sets[0])} set and {rec.only_second} only in the {setName(rec.sets[1])} set.</p>
          <p>{rec.note}</p>
        </> : <p>How the sets of this build overlap is unknown.</p>}
      </Section>
      <Section title="Change history" testid="dossier-history">
        {Array.isArray(f.change_history) && f.change_history.length ? (
          <ul className="list-disc space-y-0.5 pl-4">{f.change_history.map((h, i) => <li key={i}>{h.date ?? "unknown"}: {h.change ?? "unknown"} (version {h.version ?? "unknown"})</li>)}</ul>
        ) : <p>No change history is recorded for this build.</p>}
      </Section>
    </>
  );
}

export function HypothesisDossier({ drug, disease, drugName, diseaseName, open, onClose }: {
  drug: string; disease: string; drugName?: string; diseaseName?: string; open: boolean; onClose: () => void;
}) {
  const [state, setState] = useState<State>("loading");
  const key = dossierKey(drug, disease);
  useEffect(() => {
    if (!open) return;
    let live = true;
    setState("loading");
    // the novelty file is only asked whether it has a row for this hypothesis; its numbers stay on the card
    Promise.all([dossierFile(), v3Novelty().catch(() => null)])
      .then(([file, nov]) => { if (live) setState({ file, novelty: nov ? noveltyIndex(nov).has(key) : null }); })
      .catch(() => { if (live) setState("failed"); });
    return () => { live = false; };
  }, [open, key]);
  const file = typeof state === "object" ? state.file : null;
  const row = file ? dossierIndex(file).get(key) ?? null : null;
  return (
    <Drawer open={open} onClose={onClose} testid="dossier" kicker={<span data-testid="dossier-label">{file?.label ?? "Hypothesis, not a recommendation"}</span>}
      title={<>{drugName ?? drug} → {diseaseName ?? disease}</>}>
      {file?.synthetic && <SyntheticBanner />}
      <p className="text-xs text-ink2">{drug} · {disease}{row && <> · claim <code>{row.claim}</code> <CopyId id={row.claim} what="claim id" /></>}</p>
      {state === "loading" ? <Loading what="the dossier" />
        : state === "failed" ? <p role="status" data-testid="dossier-status">The dossier could not be loaded. The hypothesis card is not affected; close this panel and try again.</p>
        : !file ? <p role="status" data-testid="dossier-status">This build has no dossier file ({DOSSIER_FILE}), so no dossier can be shown. The hypothesis card is not affected.</p>
        : !row ? <p role="status" data-testid="dossier-status">No dossier for this hypothesis in this build.</p>
        : <Body f={file} row={row} novelty={state.novelty} />}
      <p className="text-xs text-ink2">A computational hypothesis from a research tool. Not medical advice and not for clinical decision-making.</p>
    </Drawer>
  );
}
