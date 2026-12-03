// Evidence fingerprint: one row per layer, bar length = log10(edges), split by evidence type in a fixed
// order (curated, statistical, text-mined, predicted) from dark to light. Totals are printed and every row has
// a full text label (all four counts), so the bars never carry information on their own.
import { EVIDENCE } from "../lib/data";
import { linkLayer, useLinkedLayer } from "../lib/selection";
import { EVIDENCE_STYLE, fmt } from "../lib/style";
import { ShapeIcon } from "./ui";

const SHADE = ["#0f4a96", "#338ced", "#9dc8f7", "#e3eefb"];
const LAYER_LABEL: Record<string, string> = {
  genes: "Genes", phenotypes: "Phenotypes", drugs: "Drugs", epigenome: "Epigenome (CpG)", molecules: "Ions / metabolites",
  signals: "Diagnostic signals", pathogens: "Pathogens", anatomy: "Anatomy",
};

export function Fingerprint({ fp, onPick }: { fp: Record<string, [number, number, number, number]>; onPick?: (layer: string) => void }) {
  const rows = Object.entries(fp);
  const linked = useLinkedLayer();
  const maxLog = Math.max(1, ...rows.map(([, v]) => Math.log10(1 + v.reduce((a, b) => a + b, 0))));
  return (
    <div>
      <div className="mb-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-ink2" aria-hidden>
        {EVIDENCE.map((e, i) => (
          <span key={e} className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-4 rounded-sm ring-1 ring-black/10" style={{ background: SHADE[i] }} />
            <ShapeIcon shape={EVIDENCE_STYLE[e].shape} size={8} />{EVIDENCE_STYLE[e].label}
          </span>
        ))}
        <span>· bar length is log scale</span>
      </div>
      <ul className="space-y-1" aria-label="Evidence fingerprint: edges per layer">
        {rows.map(([layer, v]) => {
          const tot = v.reduce((a, b) => a + b, 0);
          const w = tot ? (Math.log10(1 + tot) / maxLog) * 100 : 0;
          const Row = onPick && tot ? "button" : "div";
          return (
            <li key={layer} onPointerEnter={() => linkLayer(layer)} onPointerLeave={() => linkLayer(null)}
              className={`rounded transition-colors ${linked === layer ? "bg-accent/8" : ""}`}>
              <Row type={Row === "button" ? "button" : undefined} onClick={onPick && tot ? () => onPick(layer) : undefined}
                className="grid w-full grid-cols-[7.5rem_1fr_4.5rem] items-center gap-2 text-left text-xs hover:bg-panel/60">
                <span className={tot ? "text-ink" : "text-ink2"}>{LAYER_LABEL[layer] ?? layer}
                  <span className="sr-only">: {tot ? `${fmt(tot)} edges (${EVIDENCE.map((e, i) => `${EVIDENCE_STYLE[e].label} ${fmt(v[i])}`).join(", ")})` : "no evidence"}</span></span>
                <span aria-hidden className="flex h-3 overflow-hidden rounded-sm bg-panel" style={{ width: `${Math.max(w, 0.5)}%` }}>
                  {v.map((n, i) => n > 0 && <span key={i} style={{ flexGrow: n, background: SHADE[i] }}
                    title={`${EVIDENCE_STYLE[EVIDENCE[i]].label}: ${fmt(n)}`} />)}
                </span>
                <span aria-hidden className="tabular text-right text-ink2">{tot ? fmt(tot) : "none"}</span>
              </Row>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
