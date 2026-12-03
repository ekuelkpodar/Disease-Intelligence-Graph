// 3D protein structures on the gene page. Predicted (AlphaFold DB) and experimental (RCSB PDB) structures are
// listed apart and labelled in text, like evidence types. Nothing is requested until the reader asks: these are
// the app's only third-party requests, so the panel says who is contacted before it happens.
import { Box, ExternalLink } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { experimental, PDB_SHOWN, predicted, PROVIDERS, type Experimental, type Predicted, type Structure } from "../lib/structures";
import { fmt, pct } from "../lib/style";
import { Empty, Loading, Panel, Pill, ShapeIcon, useAsync } from "./ui";

const MolViewer = lazy(() => import("./MolViewer"));
const KEY = "dig-structures-ok";

const Kind = ({ s }: { s: Structure }) => (
  <span className="inline-flex items-center gap-1 whitespace-nowrap text-xs"><ShapeIcon shape={s.kind === "predicted" ? "ring" : "circle"} size={9} />{s.kind}</span>
);

function Bands({ p }: { p: Predicted }) {
  if (!p.bands) return null;
  const rows: [string, number][] = [["very high (> 90)", p.bands.veryHigh], ["confident (70 to 90)", p.bands.confident], ["low (50 to 70)", p.bands.low], ["very low (< 50)", p.bands.veryLow]];
  return (
    <div className="mt-2">
      <div className="text-xs text-ink2">Share of residues by model confidence (pLDDT), as reported by AlphaFold DB</div>
      <div role="img" aria-label={`Model confidence: ${rows.map(([l, v]) => `${pct(v)} ${l}`).join(", ")}.`} className="mt-1 flex h-2.5 overflow-hidden rounded-sm border border-[#1f1f1f]">
        {rows.map(([l, v], i) => v > 0 && <span key={l} title={`${l}: ${pct(v)}`} style={{ flexGrow: v, background: "#1f1f1f", opacity: [1, 0.62, 0.34, 0.12][i] }} />)}
      </div>
      <ul className="mt-1 grid grid-cols-2 gap-x-3 text-xs text-ink2">{rows.map(([l, v]) => <li key={l} className="tabular">{pct(v)} {l}</li>)}</ul>
    </div>
  );
}

export function StructureView({ symbol, uniprot }: { symbol: string; uniprot: string | null }) {
  const [ok, setOk] = useState(() => localStorage.getItem(KEY) === "1");
  const [remember, setRemember] = useState(false);
  if (!uniprot) return <Empty>This build has no single reviewed UniProt accession for {symbol}, so no structure is looked up. (A gene with several reviewed
    accessions, or one that shares an accession, is left out on purpose: the wrong protein would be worse than none.)</Empty>;
  if (!ok) return (
    <Panel title="Protein structure" subtitle={`UniProt ${uniprot}`}>
      <div className="flex flex-col items-start gap-3 p-5 text-sm" data-testid="structure-consent">
        <span aria-hidden className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-[#eeeafc] text-[#4330a8]"><Box size={20} /></span>
        <p className="max-w-prose leading-relaxed">Structures are not part of this site's data. To show them, your browser will contact{" "}
          <b className="font-medium">{PROVIDERS.alphafold.host}</b> (predicted structures) and <b className="font-medium">{PROVIDERS.pdb.host}</b> (experimental structures)
          and send them the accession {uniprot}. Nothing else in this app contacts a third party.</p>
        <label className="flex items-center gap-2 text-xs text-ink2"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Load structures without asking on this browser</label>
        <button type="button" onClick={() => { if (remember) localStorage.setItem(KEY, "1"); setOk(true); }}
          className="rounded-full bg-ink px-4 py-2 text-sm font-medium text-white hover:bg-ink/85">Look up structures for {symbol}</button>
      </div>
    </Panel>
  );
  return <Loaded symbol={symbol} uniprot={uniprot} forget={() => { localStorage.removeItem(KEY); setOk(false); }} />;
}

function Loaded({ symbol, uniprot, forget }: { symbol: string; uniprot: string; forget: () => void }) {
  const { data } = useAsync(() => Promise.all([predicted(uniprot), experimental(uniprot)]), [uniprot]);
  const [pick, setPick] = useState<string | null>(null);
  if (!data) return <Loading what="structure list" hint={`from ${PROVIDERS.alphafold.name} and ${PROVIDERS.pdb.name}`} />;
  const [af, pdb] = data;
  const all: Structure[] = [...af.items, ...pdb.items];
  const cur = all.find((s) => s.id === pick) ?? all[0] ?? null;
  const row = (s: Structure, detail: string) => (
    <li key={s.id}>
      <label className={`flex cursor-pointer items-start gap-2 rounded-lg border px-2.5 py-2 text-sm ${cur?.id === s.id ? "border-accent bg-accent/8" : "border-line hover:bg-panel"}`}>
        <input type="radio" name="structure" className="mt-1" checked={cur?.id === s.id} onChange={() => setPick(s.id)} />
        <span className="min-w-0"><span className="flex flex-wrap items-center gap-x-2"><span className="font-medium">{s.id}</span><Kind s={s} /></span>
          <span className="block text-xs text-ink2">{detail}</span></span>
      </label>
    </li>
  );
  const afDetail = (p: Predicted) => [p.plddt !== null && `mean pLDDT ${p.plddt.toFixed(1)}`, p.residues && `residues ${p.residues[0]} to ${fmt(p.residues[1])}`,
    p.version !== null && `model v${p.version}`].filter(Boolean).join(" · ") || "no details reported";
  const pdbDetail = (e: Experimental) => [e.method?.toLowerCase(), e.resolution !== null && `${e.resolution.toFixed(2)} Å`, e.released && `released ${e.released}`,
    e.title && (e.title.length > 70 ? e.title.slice(0, 69) + "…" : e.title)].filter(Boolean).join(" · ") || "details not available";
  return (
    <Panel title="Protein structure" subtitle={<>UniProt {uniprot} · fetched now from {PROVIDERS.alphafold.name} and {PROVIDERS.pdb.name}, not part of this site's data</>}
      actions={<button type="button" onClick={forget} className="shrink-0 rounded-md border border-line px-2 py-1 text-xs text-ink2 hover:border-accent hover:text-accent">Stop loading structures</button>}>
      <div className="grid gap-4 p-4 lg:grid-cols-[minmax(0,1fr)_22rem]" data-testid="structure-view">
        <div className="min-w-0">
          {cur ? (
            <>
              <Suspense fallback={<div className="skeleton h-[460px] rounded-lg" />}>
                <MolViewer url={cur.url} label={`${cur.kind === "predicted" ? "Predicted" : "Experimental"} structure ${cur.id} of ${symbol}`} /></Suspense>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium">{cur.id}</span>
                <Pill tone={cur.kind === "predicted" ? "warn" : "good"}>{cur.kind === "predicted" ? "predicted model, not an observation" : "experimental structure"}</Pill>
                <a className="link inline-flex items-center gap-1 text-xs" target="_blank" rel="noreferrer"
                  href={cur.kind === "predicted" ? PROVIDERS.alphafold.page(uniprot) : PROVIDERS.pdb.page(cur.id)}>
                  Open at {cur.kind === "predicted" ? PROVIDERS.alphafold.name : PROVIDERS.pdb.name} <ExternalLink size={12} aria-hidden /></a>
              </div>
              {cur.kind === "predicted" && <Bands p={cur} />}
            </>
          ) : <Empty>Neither provider returned a structure for {uniprot}.</Empty>}
        </div>
        <div className="space-y-4">
          <section aria-labelledby="st-pred">
            <h3 id="st-pred" className="mb-1.5 flex items-center gap-2 text-sm font-semibold"><ShapeIcon shape="ring" size={10} />Predicted · {PROVIDERS.alphafold.name}</h3>
            {af.error ? <p role="alert" className="text-xs text-red-900">{PROVIDERS.alphafold.name} could not be reached ({af.error}).</p>
              : af.items.length ? <ul className="space-y-1.5">{af.items.map((p) => row(p, afDetail(p)))}</ul>
              : <p className="text-xs text-ink2">No prediction for {uniprot}.</p>}
          </section>
          <section aria-labelledby="st-exp">
            <h3 id="st-exp" className="mb-1.5 flex items-center gap-2 text-sm font-semibold"><ShapeIcon shape="circle" size={10} />Experimental · {PROVIDERS.pdb.name}</h3>
            {pdb.error ? <p role="alert" className="text-xs text-red-900">{PROVIDERS.pdb.name} could not be reached ({pdb.error}).</p>
              : pdb.items.length ? <>
                <ul className="space-y-1.5">{pdb.items.map((e) => row(e, pdbDetail(e)))}</ul>
                <p className="mt-1.5 text-xs text-ink2">{pdb.total > pdb.items.length ? `The ${pdb.items.length} best-resolved of ${fmt(pdb.total)} entries that contain ${uniprot}. ` : ""}
                  <a className="link" target="_blank" rel="noreferrer" href={`https://www.rcsb.org/search?q=${encodeURIComponent(`${"rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers.database_accession"}:${uniprot}`)}`}>All entries at RCSB PDB</a></p>
              </> : <p className="text-xs text-ink2">No experimental structure contains {uniprot}.</p>}
          </section>
          <div className="space-y-1.5 border-t border-line pt-3 text-xs leading-relaxed text-ink2">
            <p>A predicted structure is a model. Regions with low confidence are often flexible or disordered, and the model says nothing about disease or drug effects.</p>
            <p>An experimental entry may hold only part of the protein, a mutant, or a complex with other molecules. Up to {PDB_SHOWN} entries are listed.</p>
            <p>{PROVIDERS.alphafold.name}: {PROVIDERS.alphafold.licence} (Jumper et al. 2021; Varadi et al. 2024). {PROVIDERS.pdb.name}: {PROVIDERS.pdb.licence}; credit the authors of each entry. Viewer: Mol* (MIT).</p>
          </div>
        </div>
      </div>
    </Panel>
  );
}
