// v3 Phase 4d: where this disease sits on the MOFA+ axes shared across omics layers.
import { v3Disease, v3Factors } from "../lib/data";
import { ACCENT } from "../lib/style";
import { Panel, useAsync } from "./ui";

const LAYER: Record<string, string> = {
  genes: "genes", phenotypes: "phenotypes", proteins: "proteins (pQTL)", metabolites: "metabolites (GWAS)",
  tissues: "tissues", cell_types: "cell types", cpgs: "CpGs",
};

export function FactorPanel({ id }: { id: string }) {
  const { data } = useAsync(() => Promise.all([v3Disease(id), v3Factors().catch(() => null)]), [id]);
  if (!data) return null;
  const [d, F] = data;
  if (!d?.factors?.length || !F) return null;
  const byId = new Map(F.factors.map((f) => [f.factor, f]));
  return (
    <Panel title="Shared multi-omics axes"
      subtitle={<>Factors from MOFA+ over {F.diseases} diseases with ≥ 3 independent layers. Score = how far this disease sits
        from the average on the axis (standard deviations); only |score| ≥ 1 is shown.</>}>
      <ul className="divide-y divide-line text-sm">
        {d.factors.map(([k, z]) => {
          const f = byId.get(k);
          if (!f) return null;
          return (
            <li key={k} className="px-4 py-2">
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-medium">Factor {k} <span className="text-xs font-normal text-ink2">· {f.r2}% of variance · η² by category {f.eta2}</span></span>
                <span className="tabular text-xs" style={{ color: z > 0 ? ACCENT : undefined }}>{z > 0 ? "+" : ""}{z.toFixed(1)} SD</span>
              </div>
              <ul className="mt-1 space-y-0.5 text-xs text-ink2">
                {Object.entries(f.features).map(([v, xs]) => <li key={v}><span className="text-ink">{LAYER[v] ?? v}:</span> {xs.join(", ")}</li>)}
                <li><span className="text-ink">{z > 0 ? "Also high" : "Also low"}:</span> {(z > 0 ? f.high : f.low).filter((x) => x).join(", ")}</li>
              </ul>
            </li>
          );
        })}
      </ul>
      <p className="px-4 pb-3 text-[11px] text-ink2">An axis is a pattern shared across layers, not a mechanism. Most of these diseases are common GWAS diseases; signs are arbitrary.</p>
    </Panel>
  );
}
