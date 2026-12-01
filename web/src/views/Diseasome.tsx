import Graph from "graphology";
import { useEffect, useMemo, useRef } from "react";
import SigmaView, { type SigmaHandle } from "../components/SigmaView";
import { DiseaseSearch, ErrorBox, Legend, Loading, Panel, Stat, useAsync } from "../components/ui";
import { diseaseIndex, diseasome, meta } from "../lib/data";
import { href, setParams, useRoute } from "../lib/router";
import { CAT, OTHER, fmt, pretty } from "../lib/style";

const LAYERS = [
  { key: "genes", label: "Shared genes (Goh 2007)" },
  { key: "symptoms", label: "Shared symptoms (Zhou 2014)" },
  { key: "drugs", label: "Shared approved drugs" },
  { key: "multiplex", label: "Multiplex (linked in >= 2 layers)" },
];
const SLOTS = 7; // CAT[0..6]; the rest folds to "other"

export default function Diseasome() {
  const { params } = useRoute();
  const layer = params.get("layer") || "genes";
  const colorBy = params.get("color") === "category" ? "category" : "community";
  const focusId = params.get("focus");
  const sig = useRef<SigmaHandle>(null);
  const { data, error } = useAsync(() => Promise.all([diseasome(layer), diseaseIndex(), meta()]), [layer]);

  const built = useMemo(() => {
    if (!data) return null;
    const [L, ix] = data;
    const key = (k: number) => (colorBy === "community" ? L.community[k] : ix.cat[L.nodes[k]]);
    const counts = new Map<number, number>();
    L.nodes.forEach((_, k) => counts.set(key(k), (counts.get(key(k)) ?? 0) + 1));
    const top = [...counts.entries()].filter(([g]) => g >= 0).sort((a, b) => b[1] - a[1]).slice(0, SLOTS);
    const color = new Map(top.map(([g], i) => [g, CAT[i]]));
    const g = new Graph({ type: "undirected", multi: false });
    const deg = new Array(L.nodes.length).fill(0);
    for (let e = 0; e < L.edges.length; e += 2) { deg[L.edges[e]]++; deg[L.edges[e + 1]]++; }
    L.nodes.forEach((di, k) => g.addNode(ix.ids[di], {
      x: L.x[k], y: L.y[k], size: 1.5 + Math.sqrt(deg[k]) * 0.9, label: ix.names[di],
      color: color.get(key(k)) ?? OTHER,
    }));
    for (let e = 0; e < L.edges.length; e += 2) {
      const a = ix.ids[L.nodes[L.edges[e]]], b = ix.ids[L.nodes[L.edges[e + 1]]];
      if (!g.hasEdge(a, b)) g.addEdge(a, b, { size: 0.4 });
    }
    const legend = top.map(([grp, n], i) => ({
      color: CAT[i],
      label: colorBy === "community" ? `community ${i + 1} (${fmt(n)})` : `${pretty(ix.categories[grp])} (${fmt(n)})`,
    }));
    const restN = L.nodes.length - top.reduce((a, [, n]) => a + n, 0);
    if (restN > 0) legend.push({ color: OTHER, label: `other (${fmt(restN)})` });
    return { g, legend, L };
  }, [data, colorBy]);

  useEffect(() => {
    if (built && focusId) setTimeout(() => sig.current?.focus(focusId), 300);
  }, [built, focusId]);

  const stats = data?.[2].netsci.diseasome as { layers?: Record<string, Record<string, number>> } | undefined;
  const ls = layer === "multiplex" ? undefined : stats?.layers?.[layer];
  return (
    <div className="space-y-4 p-5" data-ready={built ? "1" : undefined}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex rounded-md border border-line p-0.5" role="tablist" aria-label="Projection">
          {LAYERS.map((l) => (
            <button key={l.key} type="button" role="tab" aria-selected={layer === l.key}
              onClick={() => setParams({ layer: l.key, focus: null })}
              className={`rounded px-3 py-1.5 text-sm ${layer === l.key ? "bg-accent text-white" : "text-ink2 hover:text-ink"}`}>
              {l.label}
            </button>
          ))}
        </div>
        <label className="text-sm text-ink2">Colour by{" "}
          <select value={colorBy} onChange={(e) => setParams({ color: e.target.value })}
            className="rounded border border-line px-2 py-1 text-sm text-ink">
            <option value="community">Leiden community</option>
            <option value="category">MONDO top-level category</option>
          </select>
        </label>
        <DiseaseSearch placeholder="Find a disease in this map" onPick={(d) => setParams({ focus: d })} />
      </div>
      {error && <ErrorBox error={error} />}
      {!built && !error && <Loading what="network" />}
      {built && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
          <Panel title={`Diseasome: ${LAYERS.find((l) => l.key === layer)?.label}`} name={`diseasome_${layer}_${colorBy}`}
            onExport={() => sig.current?.exportPng(`diseasome_${layer}_${colorBy}`)}
            subtitle={<>{fmt(built.L.nodes.length)} diseases · {fmt(built.L.edges.length / 2)} links shown
              (strongest {built.L.edgeCap} per disease, of {fmt(built.L.edgesBeforeCap)}) · layout: DrL</>}>
            <div className="px-4 pt-3"><Legend items={built.legend} /></div>
            <SigmaView ref={sig} graph={built.g} selected={focusId} labelThreshold={14}
              onSelect={(n) => setParams({ focus: n })} />
          </Panel>
          <aside className="space-y-3">
            {focusId && built.g.hasNode(focusId) ? (
              <div className="rounded-lg border border-line p-4 text-sm">
                <div className="font-semibold">{built.g.getNodeAttribute(focusId, "label")}</div>
                <div className="text-xs text-ink2">{focusId} · {built.g.degree(focusId)} links shown</div>
                <ul className="mt-2 max-h-80 space-y-0.5 overflow-y-auto text-xs">
                  {built.g.neighbors(focusId).slice(0, 40).map((n) => (
                    <li key={n}><a className="hover:text-accent" href={href("diseasome", { layer, color: colorBy, focus: n })}>
                      {built.g.getNodeAttribute(n, "label")}</a></li>
                  ))}
                </ul>
                <a className="mt-2 inline-block text-xs text-accent" href={href("explorer", { d: focusId })}>Open in explorer →</a>
              </div>
            ) : focusId ? (
              <div className="rounded-lg border border-line p-4 text-xs text-ink2">{focusId} has no links in this projection.</div>
            ) : (
              <div className="rounded-lg border border-dashed border-line p-4 text-xs text-ink2">
                Click a disease to see its neighbours. Scroll to zoom, drag to pan.</div>
            )}
            {ls && (
              <div className="grid grid-cols-2 gap-2">
                <Stat label="Modularity" value={(ls.modularity as number).toFixed(2)} />
                <Stat label="Communities ≥10" value={ls.communities_ge_10} />
                <Stat label="ARI vs MONDO" value={(ls.ari_vs_mondo_category as number).toFixed(2)} />
                <Stat label="NMI vs MONDO" value={(ls.nmi_vs_mondo_category as number).toFixed(2)} />
              </div>
            )}
            <p className="text-xs text-ink2">Colours: the {SLOTS} largest groups get a colour; the rest are grey.
              Links are associations (shared genes, symptoms or drugs), not shared mechanisms.</p>
          </aside>
        </div>
      )}
    </div>
  );
}
