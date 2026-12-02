// GWAS module builder: choose a disease and thresholds, build the gene set from its GWAS loci, and test whether it
// forms an interactome module. The test runs in a Web Worker on this device.
import { useEffect, useMemo, useState } from "react";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { SearchBox } from "../components/Search";
import { Empty, ErrorBox, Loading, Panel, Stat, useAsync } from "../components/ui";
import { entity, gwasLoci, interactome, v2Summary } from "../lib/data";
import { moduleTest, type ModuleResult } from "../lib/netlab";
import { entityHref, setParams, useRoute } from "../lib/router";
import { fmt } from "../lib/style";

const DEFAULT = "MONDO:0005148"; // type 2 diabetes mellitus

export default function Builder() {
  const { params } = useRoute();
  const id = params.get("d") ?? DEFAULT;
  const p = Number(params.get("p") ?? 12), l2g = Number(params.get("l2g") ?? 0.7), rule = params.get("rule") === "nearest" ? "nearest" : "l2g";
  useEffect(() => { document.title = "GWAS module builder · Disease Intelligence Graph"; }, []);
  const { data, error, retry } = useAsync(() => Promise.all([gwasLoci(id), entity("disease", id), interactome()]), [id]);
  const ref = useAsync(() => v2Summary(), []);
  const [res, setRes] = useState<{ key: string; r: ModuleResult } | null>(null);
  const [busy, setBusy] = useState(false);
  const sel = useMemo(() => {
    if (!data?.[0]) return null;
    const [loci, , I] = data;
    const rows = loci!.rows.filter((r) => r[1] >= p && r[4] >= l2g);
    const genes = new Map<string, string>();
    for (const r of rows) { const g = rule === "l2g" ? r[2] : r[5]; const s = rule === "l2g" ? r[3] : r[6]; if (g) genes.set(g, s ?? g); }
    const idx = [...genes.keys()].map((g) => I.index.get(g)).filter((x): x is number => x !== undefined);
    return { rows, genes, idx, total: loci!.rows.length };
  }, [data, p, l2g, rule]);
  const key = `${id}|${p}|${l2g}|${rule}`;
  const run = () => { if (!sel) return; setBusy(true); moduleTest(sel.idx, 200).then((r) => { setRes({ key, r }); setBusy(false); }); };
  const cur = res?.key === key ? res.r : null;
  const t2d = ((ref.data?.gwas_builder as Record<string, unknown> | undefined)?.t2d_best_in_range) as
    { neg_log10_p: number; l2g_min: number; l2g: { n: number; lcc: number; z: number } } | undefined;
  return (
    <div className="mx-auto max-w-6xl px-4 pb-16 pt-6 sm:px-5" data-ready={data ? "1" : undefined}>
      <h1 className="text-2xl font-semibold tracking-tight">GWAS module builder</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink2">Build a gene set from a disease's GWAS loci (Open Targets 26.09 credible sets) and test whether it
        clusters in the protein interaction network. Stricter thresholds keep fewer, stronger loci. The test runs on this device.</p>
      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Panel title="Settings">
          <div className="space-y-4 p-4 text-sm">
            <div><SearchBox kinds={["disease"]} label="Disease" placeholder="Search a disease with GWAS loci" onPick={(h) => setParams({ d: h.id }, false)} />
              <p className="mt-1 text-xs text-ink2">Now: {data?.[1] ? <a className="link" href={entityHref(id)}>{data[1].name}</a> : id}</p></div>
            <label className="block">Lead variant −log10 p ≥ <b className="tabular">{p}</b>
              <input type="range" min={8} max={50} step={1} value={p} className="block w-full" aria-label="p-value threshold"
                onChange={(e) => setParams({ p: e.target.value })} /></label>
            <label className="block">Locus-to-gene score ≥ <b className="tabular">{l2g.toFixed(2)}</b> <Metric k="l2g" />
              <input type="range" min={0.05} max={0.95} step={0.05} value={l2g} className="block w-full" aria-label="L2G threshold"
                onChange={(e) => setParams({ l2g: e.target.value })} /></label>
            <fieldset className="flex gap-4"><legend className="mb-1">Gene per locus</legend>
              {(["l2g", "nearest"] as const).map((k) => (
                <label key={k} className="inline-flex items-center gap-1.5"><input type="radio" name="rule" checked={rule === k}
                  onChange={() => setParams({ rule: k })} />{k === "l2g" ? "top L2G gene" : "nearest gene"}</label>))}
            </fieldset>
            <button type="button" onClick={run} disabled={!sel || busy || sel.idx.length < 5}
              className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">{busy ? "Testing…" : "Test module (200 permutations)"}</button>
            {sel && sel.idx.length < 5 && <p className="text-xs text-ink2">Need at least 5 genes in the interactome.</p>}
          </div>
        </Panel>
        <div className="space-y-3">
          {error ? <ErrorBox error={error} retry={retry} /> : !data ? <Loading what="GWAS loci" /> : !data[0] ? (
            <Empty>{data[1]?.name ?? id} has no GWAS credible sets in Open Targets 26.09. Try a common disease, e.g. type 2 diabetes or coronary artery disease.</Empty>
          ) : sel && (
            <>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label="Loci kept" value={fmt(sel.rows.length)} sub={`of ${fmt(sel.total)}`} />
                <Stat label="Genes" value={fmt(sel.genes.size)} sub={`${fmt(sel.idx.length)} in interactome`} />
                <Stat label={<>LCC <Metric k="lcc" /></>} value={cur ? cur.lcc : "–"} sub={cur ? `random ≈ ${cur.lccRandom.toFixed(1)}` : "run the test"} />
                <Stat label={<>z <Metric k="moduleZ" /></>} value={cur?.z != null ? cur.z.toFixed(1) : "–"} sub={cur ? `p ≈ ${cur.p.toFixed(3)} · ${cur.nPerm} permutations` : undefined} />
              </div>
              {id === DEFAULT && t2d && <p className="rounded-md bg-panel px-3 py-2 text-xs">Reference (reports/v2/gwas_builder.json, 1,000 permutations): at −log10 p ≥ {t2d.neg_log10_p} and
                L2G ≥ {t2d.l2g_min}, {t2d.l2g.n} genes, LCC {t2d.l2g.lcc}, z = {t2d.l2g.z.toFixed(1)}. That cell was picked after looking at a grid, so treat it as exploratory.</p>}
              <Panel title="Loci" subtitle="Lead variant, locus-to-gene top gene and nearest gene (gene body counts as nearest)">
                <DataTable data={sel.rows} caption="GWAS loci" pageSize={15} initialSort={[{ id: "p", desc: true }]}
                  columns={[
                    { id: "v", header: "Lead variant", accessorFn: (r) => r[0] },
                    { id: "p", header: "−log10 p", accessorFn: (r) => r[1] },
                    { id: "g", header: "L2G gene", accessorFn: (r) => r[3] ?? "", cell: (c) => c.row.original[2] ? <a className="link" href={entityHref(c.row.original[2])}>{c.row.original[3]}</a> : "" },
                    { id: "s", header: "L2G", accessorFn: (r) => r[4] },
                    { id: "n", header: "Nearest", accessorFn: (r) => r[6] ?? "", cell: (c) => <span className={c.row.original[6] !== c.row.original[3] ? "font-medium text-amber-800" : ""}>{c.row.original[6]}</span> },
                  ]}
                  csv={{ name: `${id}_gwas_loci`, header: ["variant", "neg_log10_p", "l2g_gene", "l2g_symbol", "l2g", "nearest_gene", "nearest_symbol", "in_body"], row: (r) => [...r] }} />
              </Panel>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
