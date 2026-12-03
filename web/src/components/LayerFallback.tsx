// Placeholder for the lazily loaded layer panel (kept out of that chunk so it renders at once).
/** Same outer height as the loaded panel, so nothing below it moves when the chunk arrives. */
export function LayerPanelFallback({ n }: { n: number }) {
  return <div role="status" aria-label="Loading the layer view" className="skeleton rounded-xl" style={{ height: n * Math.max(68, Math.ceil(460 / n)) + 60 }} />;
}
