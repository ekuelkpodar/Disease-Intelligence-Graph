import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import { useMemo, useRef } from "react";
import SigmaView, { type SigmaHandle } from "../components/SigmaView";
import { ErrorBox, Legend, Loading, Panel, Stat, useAsync } from "../components/ui";
import { diseaseIndex, interactome, modules, sab } from "../lib/data";
import { href, setParams, useRoute } from "../lib/router";
import { CAT, OTHER, fmt } from "../lib/style";

const C_A = CAT[0], C_B = CAT[1], C_BOTH = CAT[2], C_DIAMOND = CAT[3];

export default function Modules() {
  const { params } = useRoute();
  const sig = useRef<SigmaHandle>(null);
  const { data, error } = useAsync(() => Promise.all([modules(), diseaseIndex(), interactome(), sab()]), []);

  const view = useMemo(() => {
    if (!data) return null;
    const [M, ix, I, S] = data;
    const pos = new Map(M.diseases.map((di, k) => [ix.ids[di], k]));
    const defaultA = ix.ids[M.showcase[0]];
    const aId = params.get("a") && pos.has(params.get("a")!) ? params.get("a")! : defaultA;
    const bId = params.get("b") && pos.has(params.get("b")!) ? params.get("b")! : null;
    const ka = pos.get(aId)!, kb = bId ? pos.get(bId)! : null;
    const A = new Set(M.genes[ka]);
    const B = new Set(kb !== null ? M.genes[kb] : []);
    const dia = M.diamond[String(M.diseases[ka])] ?? [];
    const showDiamond = !bId && dia.length > 0;
    const nodes = new Set<number>([...A, ...B, ...(showDiamond ? dia.slice(0, 100) : [])]);
    const g = new Graph({ type: "undirected" });
    const diaRank = new Map(dia.map((x, r) => [x, r + 1]));
    for (const n of nodes) {
      const inA = A.has(n), inB = B.has(n);
      const color = inA && inB ? C_BOTH : inA ? C_A : inB ? C_B : diaRank.has(n) ? C_DIAMOND : OTHER;
      g.addNode(String(n), { label: I.symbols[n], color, size: 3, x: Math.cos(n) * 10, y: Math.sin(n * 1.7) * 10 });
    }
    for (let e = 0; e < I.edges.length; e += 2) {
      const a = I.edges[e], b = I.edges[e + 1];
      if (nodes.has(a) && nodes.has(b) && !g.hasEdge(String(a), String(b))) g.addEdge(String(a), String(b), { size: 0.6 });
    }
    // genes with no interaction inside the set say nothing about the module's shape: hide and count them
    const isolated = g.filterNodes((n) => g.degree(n) === 0);
    isolated.forEach((n) => g.dropNode(n));
    g.forEachNode((n) => g.setNodeAttribute(n, "size", 2.5 + Math.sqrt(g.degree(n)) * 1.2));
    forceAtlas2.assign(g, { iterations: 250, settings: { ...forceAtlas2.inferSettings(g), gravity: 1.5, scalingRatio: 4 } });
    const n = M.diseases.length;
    const s = kb !== null ? S[ka * n + kb] / 1000 : null;
    const nameOf = (id: string) => ix.names[ix.ids.indexOf(id)];
    const options = M.diseases.map((di) => ({ id: ix.ids[di], name: ix.names[di] }))
      .sort((x, y) => x.name.localeCompare(y.name));
    return { g, aId, bId, ka, kb, s, M, nameOf, options, showDiamond, diaShown: Math.min(dia.length, 100),
      hidden: isolated.length };
  }, [data, params]);

  return (
    <div className="space-y-4 p-5" data-ready={view ? "1" : undefined}>
      {error && <ErrorBox error={error} />}
      {!view && !error && <Loading what="interactome" />}
      {view && (
        <>
          <div className="flex flex-wrap items-end gap-3 text-sm">
            <Picker label="Disease A" value={view.aId} options={view.options} onChange={(v) => setParams({ a: v })} />
            <Picker label="Compare with B (optional)" value={view.bId ?? ""} options={view.options} allowEmpty
              onChange={(v) => setParams({ b: v || null })} />
            <span className="text-xs text-ink2">{fmt(view.options.length)} diseases with 20-500 interactome genes</span>
          </div>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
            <Panel title={view.bId ? `${view.nameOf(view.aId)} vs ${view.nameOf(view.bId)}` : `Module: ${view.nameOf(view.aId)}`}
              name={`module_${view.aId.replace(":", "_")}${view.bId ? "_vs_" + view.bId.replace(":", "_") : ""}`}
              onExport={() => sig.current?.exportPng("interactome_module")}
              subtitle={<>STRING 12.5 physical interactome (score ≥ 700) · {fmt(view.g.order)} genes,
                {" "}{fmt(view.g.size)} interactions · {fmt(view.hidden)} genes without interactions inside the set hidden ·
                layout: ForceAtlas2</>}>
              <div className="px-4 pt-3">
                <Legend items={[
                  { color: C_A, label: view.bId ? "disease A only" : "disease genes" },
                  ...(view.bId ? [{ color: C_B, label: "disease B only" }, { color: C_BOTH, label: "shared genes" }] : []),
                  ...(view.showDiamond ? [{ color: C_DIAMOND, label: `DIAMOnD additions (top ${view.diaShown}, candidates)` }] : []),
                ]} />
              </div>
              <SigmaView ref={sig} graph={view.g} height={600} labelThreshold={7} />
            </Panel>
            <aside className="space-y-2">
              <Stat label="Genes (A)" value={fmt(view.M.genes[view.ka].length)} />
              <Stat label="Largest connected component" value={`${view.M.lcc[view.ka]} genes`} />
              <Stat label="LCC z-score (1,000 perms)" value={`${view.M.z[view.ka].toFixed(1)} · FDR ${view.M.fdr[view.ka] < 0.001 ? "<0.001" : view.M.fdr[view.ka].toFixed(3)}`} />
              <Stat label="d_AA (mean nearest-gene distance)" value={view.M.dAA[view.ka].toFixed(2)} />
              {view.s !== null && (
                <Stat label="Network separation s_AB" value={<>{view.s.toFixed(3)}{" "}
                  <span className="text-xs font-normal text-ink2">{view.s < 0 ? "modules overlap" : "modules separated"}</span></>} />
              )}
              <p className="text-xs text-ink2">s_AB &lt; 0 means the two disease modules overlap in the interactome
                (Menche et al., Science 2015). DIAMOnD additions are candidate genes, not disease genes.
                {" "}<a className="text-accent" href={href("explorer", { d: view.aId })}>Explorer →</a></p>
            </aside>
          </div>
        </>
      )}
    </div>
  );
}

function Picker({ label, value, options, onChange, allowEmpty = false }: {
  label: string; value: string; options: { id: string; name: string }[]; onChange: (v: string) => void;
  allowEmpty?: boolean;
}) {
  return (
    <label className="flex flex-col gap-1 text-xs text-ink2">{label}
      <select value={value} onChange={(e) => onChange(e.target.value)}
        className="max-w-sm rounded border border-line px-2 py-1.5 text-sm text-ink">
        {allowEmpty && <option value="">none</option>}
        {options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
    </label>
  );
}
