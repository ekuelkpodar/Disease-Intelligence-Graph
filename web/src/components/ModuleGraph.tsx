// Disease module in the protein interactome (Sigma, WebGL). Progressive disclosure: opens with the best-
// connected genes and an "expand" control; labels appear as you zoom (semantic zoom). The gene table next to
// it is the keyboard/screen-reader equivalent.
import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ModuleTested } from "../lib/data";
import { go, entityHref } from "../lib/router";
import SigmaView, { type SigmaHandle } from "./SigmaView";
import { Panel } from "./ui";

export const BASIS = {
  c: { color: "#0f4a96", label: "curated causal gene" },
  g: { color: "#6aabf1", label: "GWAS gene (L2G ≥ 0.5)" },
  i: { color: "#a3a3a3", label: "gene of a subclass" },
  D: { color: "#d9480f", label: "DIAMOnD candidate (not a disease gene)" },
} as const;

export function ModuleGraph({ m, name, first = 40 }: { m: ModuleTested; name: string; first?: number }) {
  const [all, setAll] = useState(false);
  const sig = useRef<SigmaHandle>(null);
  // mount the WebGL view after the page has painted, so the table and stats are interactive first
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    const w = window as Window & { requestIdleCallback?: (f: () => void, o?: { timeout: number }) => number };
    const t = setTimeout(() => (w.requestIdleCallback ?? ((f: () => void) => f()))(() => setMounted(true), { timeout: 800 }), 50);
    return () => clearTimeout(t);
  }, []);
  const built = useMemo(() => {
    const genes = m.genes.map(([id, sym, deg, inLcc, basis]) => ({ id, sym, deg, inLcc: !!inLcc, basis: basis as keyof typeof BASIS }));
    const order = genes.map((g, i) => ({ g, i })).sort((a, b) => (+b.g.inLcc - +a.g.inLcc) || b.g.deg - a.g.deg);
    const keep = new Set((all ? order : order.slice(0, first)).map((o) => o.i));
    const g = new Graph({ type: "undirected" });
    genes.forEach((x, i) => {
      if (!keep.has(i)) return;
      g.addNode(x.id, { label: x.sym, color: BASIS[x.basis].color, size: 3 + Math.sqrt(x.deg) * 1.3,
        x: m.xy ? m.xy[2 * i] : Math.cos(i * 2.39996) * Math.sqrt(i + 1), y: m.xy ? m.xy[2 * i + 1] : Math.sin(i * 2.39996) * Math.sqrt(i + 1) });
    });
    for (let e = 0; e < m.edges.length; e += 2) {
      const a = genes[m.edges[e]].id, b = genes[m.edges[e + 1]].id;
      if (g.hasNode(a) && g.hasNode(b) && !g.hasEdge(a, b)) g.addEdge(a, b, { size: 0.7 });
    }
    if (!m.xy && g.order > 1) forceAtlas2.assign(g, { iterations: 200, settings: { ...forceAtlas2.inferSettings(g), gravity: 1.2, scalingRatio: 6 } });
    const present = new Set(genes.filter((_, i) => keep.has(i)).map((x) => x.basis));
    return { g, total: genes.length, shown: keep.size, present };
  }, [m, all, first]);
  return (
    <Panel title="Interactome module" name={`module_${name}`} onExport={() => sig.current?.exportPng(`module_${name}`)}
      subtitle={<>{built.shown} of {m.nGenes} module genes{built.total > m.nGenes ? ` + ${built.total - m.nGenes} DIAMOnD candidates` : ""} shown{built.shown < built.total ? " (best connected first)" : ""} ·
        STRING 12.5 physical (score ≥ 0.70) · force-directed layout · scroll to zoom, labels appear as you zoom in</>}
      actions={built.total > first ? <button type="button" onClick={() => setAll(!all)}
        className="rounded border border-line px-2 py-1 text-xs text-ink2 hover:border-accent hover:text-accent">
        {all ? `Show top ${first}` : `Expand to all ${built.total}`}</button> : undefined}>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 px-4 pt-3 text-xs">
        {(Object.keys(BASIS) as (keyof typeof BASIS)[]).filter((k) => built.present.has(k)).map((k) => (
          <li key={k} className="inline-flex items-center gap-1.5"><span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: BASIS[k].color }} />{BASIS[k].label}</li>
        ))}
      </ul>
      {mounted ? <SigmaView ref={sig} graph={built.g} height={460} labelThreshold={6} onSelect={(n) => n && go(entityHref(n))} />
        : <div style={{ height: 460 }} aria-hidden className="animate-pulse bg-panel/60" />}
    </Panel>
  );
}
