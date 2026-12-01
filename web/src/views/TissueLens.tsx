import { useMemo, useState } from "react";
import { DiseaseSearch, ErrorBox, Loading, Panel, useAsync } from "../components/ui";
import { diseaseIndex, interactomeNames, modules, tissue } from "../lib/data";
import { href, setParams, useRoute } from "../lib/router";
import { INK, INK2, divColor, pretty } from "../lib/style";

const LIM = 1.2; // colour limit for the mean z-score

export default function TissueLens() {
  const { params } = useRoute();
  const { data, error } = useAsync(() => Promise.all([tissue(), modules(), diseaseIndex(), interactomeNames()]), []);
  const [hover, setHover] = useState<{ r: number; c: number } | null>(null);
  const set = params.get("set") || "showcase";
  const custom = (params.get("ids") || "").split(",").filter(Boolean);
  const selD = params.get("d");
  const selT = params.get("t") !== null ? Number(params.get("t")) : null;

  const view = useMemo(() => {
    if (!data) return null;
    const [T, M, ix, I] = data;
    const nT = T.tissues.length;
    const row = new Map(T.genes.map((g, r) => [g, r]));
    const pos = new Map(M.diseases.map((di, k) => [ix.ids[di], k]));
    let ks: number[];
    if (set === "custom") ks = custom.map((id) => pos.get(id)).filter((k): k is number => k !== undefined);
    else if (set.startsWith("cat:")) {
      const cat = ix.categories.indexOf(set.slice(4));
      ks = M.diseases.map((di, k) => [di, k]).filter(([di]) => ix.cat[di] === cat)
        .sort((a, b) => M.z[b[1]] - M.z[a[1]]).slice(0, 30).map(([, k]) => k);
    } else ks = M.showcase.map((di) => pos.get(ix.ids[di])!).filter((k) => k !== undefined);
    const rows = ks.map((k) => {
      const genes = M.genes[k].filter((g) => row.has(g));
      const mean = new Array(nT).fill(0);
      for (const g of genes) { const r = row.get(g)!; for (let t = 0; t < nT; t++) mean[t] += T.z[r * nT + t] / T.scale; }
      return { k, id: ix.ids[M.diseases[k]], name: ix.names[M.diseases[k]], genes, mean: mean.map((v) => v / Math.max(genes.length, 1)) };
    });
    const cats = [...new Set(M.diseases.map((di) => ix.categories[ix.cat[di]]))].sort();
    const genesBehind = (id: string, t: number) => {
      const r = rows.find((x) => x.id === id);
      if (!r) return [];
      return r.genes.map((g) => ({ g: I.symbols[g], z: T.z[row.get(g)! * nT + t] / T.scale }))
        .sort((a, b) => b.z - a.z).slice(0, 15);
    };
    return { T, rows, cats, genesBehind, nT };
  }, [data, set, params]);

  const cell = 13, left = 230, top = 150;
  return (
    <div className="space-y-4 p-5" data-ready={view ? "1" : undefined}>
      {error && <ErrorBox error={error} />}
      {!view && !error && <Loading what="GTEx expression" />}
      {view && (
        <>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <label className="text-ink2">Diseases{" "}
              <select value={set} onChange={(e) => setParams({ set: e.target.value, d: null, t: null })}
                className="rounded border border-line px-2 py-1 text-ink">
                <option value="showcase">showcase diseases (20-500 genes)</option>
                {view.cats.map((c) => <option key={c} value={`cat:${c}`}>{pretty(c)}: top 30 modules</option>)}
                <option value="custom">custom ({custom.length})</option>
              </select>
            </label>
            <DiseaseSearch placeholder="Add a disease (20-500 interactome genes)" onPick={(id) =>
              setParams({ set: "custom", ids: [...new Set([...custom, id])].slice(-30).join(",") })} />
          </div>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_280px]">
            <Panel title="Tissue lens: where are each disease's genes expressed?" name={`tissue_${set.replace(":", "_")}`}
              subtitle={<>Mean GTEx v10 expression z-score of each disease's genes per tissue (z across 68 tissues,
                log2 TPM). Red = above the gene's own average, blue = below. Click a cell for the genes behind it.</>}>
              {view.rows.length === 0 ? <p className="p-6 text-sm text-ink2">No diseases selected (custom set accepts
                diseases with 20-500 interactome genes).</p> : (
                <div className="overflow-x-auto p-3">
                  <svg viewBox={`0 0 ${left + view.nT * cell + 10} ${top + view.rows.length * cell + 50}`}
                    className="block h-auto w-full" role="img"
                    aria-label="Disease by tissue expression heatmap">
                    {view.T.tissues.map((t, c) => (
                      <text key={t} transform={`translate(${left + c * cell + cell / 2 + 3},${top - 6}) rotate(-60)`}
                        fontSize={9.5} fill={hover?.c === c || selT === c ? INK : INK2}>{t}</text>
                    ))}
                    {view.rows.map((r, ri) => (
                      <g key={r.id}>
                        <text x={left - 8} y={top + ri * cell + cell - 3} fontSize={10.5} textAnchor="end"
                          fill={hover?.r === ri || selD === r.id ? INK : INK2}>
                          {r.name.length > 34 ? r.name.slice(0, 33) + "…" : r.name} ({r.genes.length})</text>
                        {r.mean.map((v, c) => (
                          <rect key={c} x={left + c * cell} y={top + ri * cell} width={cell - 1.5} height={cell - 1.5}
                            fill={divColor(v, LIM)} stroke={selD === r.id && selT === c ? INK : "none"} strokeWidth={1.5}
                            onMouseEnter={() => setHover({ r: ri, c })} onMouseLeave={() => setHover(null)}
                            onClick={() => setParams({ d: r.id, t: c })} className="cursor-pointer">
                            <title>{`${r.name} · ${view.T.tissues[c]}: mean z ${v.toFixed(2)}`}</title>
                          </rect>
                        ))}
                      </g>
                    ))}
                    <g transform={`translate(${left},${top + view.rows.length * cell + 18})`}>
                      {[-LIM, -LIM / 2, 0, LIM / 2, LIM].map((v, k) => (
                        <g key={k} transform={`translate(${k * 46},0)`}>
                          <rect width={44} height={10} fill={divColor(v, LIM)} />
                          <text y={22} x={22} fontSize={9.5} textAnchor="middle" fill={INK2}>{v > 0 ? "+" : ""}{v.toFixed(1)}</text>
                        </g>
                      ))}
                      <text x={5 * 46 + 8} y={9} fontSize={10} fill={INK2}>mean z: blue = below the genes' own average, grey = average, red = above</text>
                    </g>
                  </svg>
                </div>
              )}
            </Panel>
            <aside className="rounded-lg border border-line p-4 text-sm">
              {selD && selT !== null ? (() => {
                const r = view.rows.find((x) => x.id === selD);
                const genes = view.genesBehind(selD, selT);
                return r ? (
                  <>
                    <div className="font-semibold">{r.name}</div>
                    <div className="text-xs text-ink2">{view.T.tissues[selT]} · mean z {r.mean[selT].toFixed(2)}</div>
                    <div className="mt-2 text-xs text-ink2">Top genes by expression z in this tissue</div>
                    <ul className="tabular mt-1 space-y-0.5 text-xs">
                      {genes.map((g) => <li key={g.g} className="flex justify-between"><span>{g.g}</span><span>{g.z.toFixed(2)}</span></li>)}
                    </ul>
                    <a className="mt-2 inline-block text-xs text-accent" href={href("explorer", { d: r.id })}>Explorer →</a>
                  </>
                ) : <span className="text-ink2">Select a cell.</span>;
              })() : <span className="text-xs text-ink2">Click a heatmap cell to list the genes behind it.</span>}
            </aside>
          </div>
        </>
      )}
    </div>
  );
}
