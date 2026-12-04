// Reticulotype sandbox: paste a gene list, see whether it forms an interactome module, which disease modules and
// endophenotype modules it sits near. PRIVACY: the gene list lives only in component state. It is never put in the
// URL, never sent in a request, never logged or stored. All computation happens in a Web Worker on this device.
import { useEffect, useMemo, useState } from "react";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { Empty, ErrorBox, Loading, Panel, Pill, Stat, useAsync } from "../components/ui";
import { interactome, netlab } from "../lib/data";
import { sandbox, type SandboxResult } from "../lib/netlab";
import { entityHref, href } from "../lib/router";
import { setSandboxOverlay } from "../lib/sandboxStore";
import { fmt } from "../lib/style";

const EXAMPLES: [string, string][] = [
  ["Inflammasome", "NLRP3 PYCARD CASP1 IL1B IL18 NLRC4 AIM2 GSDMD NEK7 MEFV NLRP1 CARD8 TXNIP P2RX7"],
  ["Cholesterol uptake & synthesis", "LDLR PCSK9 APOB HMGCR SREBF2 MYLIP NPC1L1 LDLRAP1 INSIG1 SCAP SQLE ABCG5 ABCG8"],
  ["Random-looking set", "ZNF423 OR51F1 KRT85 TAS2R38 SPATA5 MYO7B CHRNA10 PRSS1 SLC22A12 LCE3D"],
];

export default function Sandbox() {
  useEffect(() => { document.title = "Network sandbox · Disease Intelligence Graph"; }, []);
  const { data, error, retry } = useAsync(() => Promise.all([interactome(), netlab()]), []);
  const [text, setText] = useState("");
  const [res, setRes] = useState<{ input: string; r: SandboxResult } | null>(null);
  const [busy, setBusy] = useState(false);
  const parsed = useMemo(() => {
    if (!data) return null;
    const [I] = data;
    const bySym = new Map(I.symbols.map((s, i) => [s.toUpperCase(), i]));
    const toks = [...new Set(text.split(/[\s,;]+/).map((t) => t.trim()).filter(Boolean))];
    const idx: number[] = [], unknown: string[] = [];
    for (const t of toks) {
      const i = bySym.get(t.toUpperCase()) ?? I.index.get(t);
      if (i === undefined) unknown.push(t); else idx.push(i);
    }
    return { toks, idx: [...new Set(idx)], unknown };
  }, [data, text]);
  const run = () => {
    if (!data || !parsed) return;
    const [, N] = data;
    setBusy(true);
    sandbox(parsed.idx, Object.fromEntries(Object.entries(N.endo).map(([k, v]) => [k, v.genes])), N.diseases.genes, 100)
      .then((r) => { setRes({ input: text, r }); setBusy(false); });
  };
  const stale = res && res.input !== text;
  const r = res?.r;
  const N = data?.[1];
  const I = data?.[0];
  const top = useMemo(() => (r && N ? [...r.diseases].sort((a, b) => a[2] - b[2]).slice(0, 25) : []), [r, N]);
  return (
    <div className="mx-auto max-w-6xl px-4 pb-16 pt-6 sm:px-5" data-ready={data ? "1" : undefined}>
      <h1 className="text-2xl font-semibold tracking-tight">Network sandbox</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink2">Paste genes (symbols or Ensembl ids). The sandbox tests whether they cluster in the protein network,
        which disease modules they sit near, and how close they are to four shared disease mechanisms (endophenotypes).</p>
      <p className="mt-2 inline-block rounded-md bg-green-50 px-3 py-1.5 text-xs text-green-900 ring-1 ring-green-200">
        Nothing you paste leaves your browser: it is not sent anywhere, not saved, and not put in the page address.</p>
      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)]">
        <Panel title="Your genes">
          <div className="space-y-2 p-4">
            <label htmlFor="genes" className="sr-only">Gene list</label>
            <textarea id="genes" rows={8} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} autoComplete="off"
              placeholder="e.g. NLRP3 PYCARD CASP1 IL1B" className="w-full rounded-md border border-line p-2 font-mono text-sm" />
            <div className="flex flex-wrap gap-2 text-xs">Examples:{EXAMPLES.map(([n, g]) => (
              <button key={n} type="button" className="link" onClick={() => setText(g)}>{n}</button>))}</div>
            {parsed && parsed.toks.length > 0 && <p className="text-xs text-ink2">{parsed.idx.length} of {parsed.toks.length} found in the interactome
              {parsed.unknown.length > 0 && <> · not found: {parsed.unknown.slice(0, 12).join(", ")}{parsed.unknown.length > 12 ? "…" : ""}</>}</p>}
            <button type="button" onClick={run} disabled={!parsed || parsed.idx.length < 2 || busy}
              className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">{busy ? "Analysing…" : "Analyse"}</button>
            <p className="text-[11px] text-ink2">100 degree-matched random sets per test, seeded so a run is reproducible. A research tool, not for clinical decision-making.</p>
          </div>
        </Panel>
        <div className="space-y-3">
          {error ? <ErrorBox error={error} retry={retry} what="the protein network" /> : !data ? <Loading what="interactome" /> : !r ? <Empty>Paste at least two genes and press Analyse.</Empty> : (
            <>
              {stale && <p className="text-xs text-amber-800">The list changed since this result; press Analyse again.</p>}
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label="Genes analysed" value={fmt(r.module?.n ?? 0)} />
                <Stat label={<>LCC <Metric k="lcc" /></>} value={r.module ? r.module.lcc : "–"} sub={r.module ? `random ≈ ${r.module.lccRandom.toFixed(1)}` : undefined} />
                <Stat label={<>Module z <Metric k="moduleZ" /></>} value={r.module?.z != null ? r.module.z.toFixed(1) : "–"} sub={r.module ? `p ≈ ${r.module.p.toFixed(2)}` : undefined} />
                <Stat label="Verdict" value={r.module?.z != null && r.module.z > 1.645 ? "module" : "no module"} sub="z > 1.645 (one-sided 5%)" />
              </div>
              <Panel title="Shared mechanisms (endophenotypes)" subtitle={<>Proximity of your genes to GO-defined modules (<Metric k="endoZ">z</Metric>; ≤ −2 is close)</>}>
                <ul className="divide-y divide-line text-sm">{r.endo.map(([k, , z]) => (
                  <li key={k} className="flex items-center justify-between px-4 py-1.5"><span>{N!.endo[k].label}</span>
                    <span className="tabular text-xs">{z.toFixed(2)} {z <= -2 && <Pill tone="good">close</Pill>}</span></li>))}</ul>
              </Panel>
              <Panel title="Nearest disease modules" subtitle={`The 25 closest of ${fmt(N!.diseases.ids.length)} diseases with 10–1,000 interactome genes`}>
                <DataTable data={top} caption="Nearest disease modules" pageSize={10} initialSort={[{ id: "z", desc: false }]}
                  columns={[
                    { id: "d", header: "Disease", accessorFn: (x) => N!.diseases.names[x[0]], cell: (c) => <a className="link" href={entityHref(N!.diseases.ids[c.row.original[0]])}>{N!.diseases.names[c.row.original[0]]}</a> },
                    { id: "z", header: "z", accessorFn: (x) => x[2], cell: (c) => c.row.original[2].toFixed(2) },
                    { id: "dc", header: "d_c", accessorFn: (x) => x[1], cell: (c) => c.row.original[1].toFixed(2) },
                    { id: "s", header: "Shared genes", accessorFn: (x) => x[3] },
                  ]} />
              </Panel>
              <button type="button" className="rounded-md border border-line px-3 py-1.5 text-sm hover:border-accent hover:text-accent"
                onClick={() => { setSandboxOverlay({ label: "Your genes", z: new Map(r.diseases.map(([i, , z]) => [N!.diseases.ids[i], z])) }); location.hash = href("map", null, { overlay: "sandbox" }); }}>
                Show this result on the map →</button>
              <p className="text-xs text-ink2">Proximity is computed from each disease's genes to your set; shared genes make a disease close by construction.
                {I && " Results stay on this page and are lost when you leave it."}</p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
