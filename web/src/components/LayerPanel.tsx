// The layer stack inside a panel, with the open layer kept in the URL (?layer=genes) so a view can be shared.
// Loaded lazily by the entity pages: D3 is fetched only when a stack is on screen.
import { useCallback } from "react";
import type { StackLayer } from "../lib/layers";
import { setParams, useRoute } from "../lib/router";
import { LayerStack } from "./LayerStack";
import { Panel } from "./ui";

export default function LayerPanel({ name, layers, note }: { name: string; layers: StackLayer[]; note?: string }) {
  const { params } = useRoute();
  const onSel = useCallback((k: string | null) => setParams({ layer: k }), []);
  const withEvidence = layers.filter((l) => l.total > 0).length;
  return (
    <Panel title="Explore the layers" name={`layers_${name.replace(/\W+/g, "_")}`} svg subtitle={<>{withEvidence} of {layers.length} layers have evidence for {name}. Select a layer to open it.</>}>
      <LayerStack name={name} layers={layers} sel={params.get("layer")} onSel={onSel} note={note} />
    </Panel>
  );
}
