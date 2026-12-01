// Thin React wrapper around a Sigma v3 renderer (WebGL). The parent builds the graphology graph;
// this component owns the renderer lifecycle, hover/selection highlighting and PNG export.
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import type Graph from "graphology";
import Sigma from "sigma";
import { exportSigma } from "../lib/exportSigma";

export interface SigmaHandle { exportPng: (name: string) => Promise<void>; focus: (node: string) => void }

interface Props {
  graph: Graph; height?: number; selected?: string | null; onSelect?: (node: string | null) => void;
  labelThreshold?: number;
}

const SigmaView = forwardRef<SigmaHandle, Props>(function SigmaView(
  { graph, height = 640, selected = null, onSelect, labelThreshold = 9 }, ref) {
  const box = useRef<HTMLDivElement>(null);
  const sigma = useRef<Sigma | null>(null);
  const hover = useRef<string | null>(null);
  const sel = useRef<string | null>(selected);
  sel.current = selected;

  useEffect(() => {
    if (!box.current) return;
    const s = new Sigma(graph, box.current, {
      labelRenderedSizeThreshold: labelThreshold, labelSize: 11, labelColor: { color: "#191919" },
      defaultEdgeColor: "#d9d9d9", zIndex: true, minCameraRatio: 0.05, maxCameraRatio: 4,
      nodeReducer: (n, a) => {
        const focus = hover.current ?? sel.current;
        if (!focus) return a;
        if (n === focus || graph.areNeighbors(n, focus)) return { ...a, zIndex: 1, highlighted: n === focus };
        return { ...a, color: "#ececec", label: "", zIndex: 0 };
      },
      edgeReducer: (e, a) => {
        const focus = hover.current ?? sel.current;
        if (!focus) return a;
        const [x, y] = graph.extremities(e);
        return x === focus || y === focus ? { ...a, color: "#8a8a8a", size: Math.max(a.size ?? 1, 1.2) }
          : { ...a, hidden: true };
      },
    });
    s.on("enterNode", ({ node }) => { hover.current = node; s.refresh({ skipIndexation: true }); });
    s.on("leaveNode", () => { hover.current = null; s.refresh({ skipIndexation: true }); });
    s.on("clickNode", ({ node }) => onSelect?.(node));
    s.on("clickStage", () => onSelect?.(null));
    sigma.current = s;
    return () => { s.kill(); sigma.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [graph]);

  useEffect(() => { sigma.current?.refresh({ skipIndexation: true }); }, [selected]);

  useImperativeHandle(ref, () => ({
    exportPng: async (name: string) => { if (sigma.current) await exportSigma(sigma.current, name); },
    focus: (node: string) => {
      const s = sigma.current;
      if (!s || !graph.hasNode(node)) return;
      const pos = s.getNodeDisplayData(node);
      if (pos) s.getCamera().animate({ x: pos.x, y: pos.y, ratio: 0.25 }, { duration: 500 });
    },
  }), [graph]);

  return <div ref={box} style={{ height }} className="w-full" />;
});

export default SigmaView;
