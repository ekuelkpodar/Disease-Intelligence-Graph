import { useEffect } from "react";
import { DataTable } from "../components/DataTable";
import { Metric } from "../components/Metric";
import { ErrorBox, Loading, Panel, Stat, useAsync } from "../components/ui";
import { foodome } from "../lib/data";
import { entityHref, href } from "../lib/router";
import { fmt } from "../lib/style";

export default function Foodome() {
  useEffect(() => { document.title = "Foodome · Disease Intelligence Graph"; }, []);
  const { data, error, retry } = useAsync(foodome, []);
  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what="the foodome" /></div>;
  if (!data) return <Loading what="foodome" />;
  const s = data.summary as { polyphenols_in_foods: number; mapped_to_chembl: number; scored: number; diseases: number; median_auroc: number | null;
    validated_compounds: number; egcg: { auroc: number; positives: number; targets: number } | null; pchembl_min: number; min_targets: number };
  return (
    <div className="mx-auto max-w-6xl px-4 pb-16 pt-6 sm:px-5" data-ready="1">
      <h1 className="text-2xl font-semibold tracking-tight">Foodome: food polyphenols in the protein network</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink2">Polyphenols reported in foods (FooDB), their measured human protein targets (ChEMBL, pChEMBL ≥ {s.pchembl_min}),
        and the disease modules those targets sit near (<Metric k="proxZ">network proximity</Metric>). Following Do et al., Nat Food 2021.
        Predictions about molecules, not dietary advice.</p>
      <div className="mt-4 grid max-w-4xl grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Polyphenols in foods" value={fmt(s.polyphenols_in_foods)} sub={`${fmt(s.mapped_to_chembl)} in ChEMBL`} />
        <Stat label="Scored" value={fmt(s.scored)} sub={`≥ ${s.min_targets} interactome targets`} />
        <Stat label={<>EGCG check <Metric k="auroc" /></>} value={s.egcg ? s.egcg.auroc.toFixed(2) : "n/a"} sub={s.egcg ? `${s.egcg.positives} CTD diseases` : undefined} />
        <Stat label="Median AUROC" value={s.median_auroc != null ? s.median_auroc.toFixed(2) : "n/a"} sub={`${s.validated_compounds} polyphenols checked`} />
      </div>
      <p className="mt-2 max-w-3xl text-xs text-ink2">The check asks whether each polyphenol's targets sit closer to diseases it has curated therapeutic links to (CTD) than to
        other diseases. CTD data cannot be redistributed, so only these summary numbers are shown.
        {!data.foodsIncluded && " Food names come from FooDB, which is licensed for non-commercial use only, so this public build lists compounds without foods."}
        {" "}<a className="link" href={href("methods") + "#v2-foodome"}>Method and caveats</a></p>
      <Panel className="mt-4" title="Polyphenols" subtitle="Most proximal disease modules per compound (z ≤ −2 is closer than chance)">
        <DataTable data={data.compounds} caption="Polyphenols" pageSize={20} initialSort={[{ id: "t", desc: true }]}
          columns={[
            { id: "n", header: "Compound", accessorFn: (r) => r[1] ?? r[0], cell: (c) => <span title={c.row.original[0]}>{c.row.original[1] ?? c.row.original[0]}</span> },
            { id: "t", header: "Targets", accessorFn: (r) => r[2] },
            { id: "a", header: "CTD check AUROC", accessorFn: (r) => r[5]?.[1] ?? -1, cell: (c) => c.row.original[5] ? `${c.row.original[5][1].toFixed(2)} (${c.row.original[5][0]})` : "–" },
            { id: "d", header: "Closest disease modules", enableSorting: false, accessorFn: (r) => r[4].map((x) => x[1]).join(" "),
              cell: (c) => <span className="text-xs">{c.row.original[4].filter((x) => x[2] <= -2).slice(0, 4).map(([id, n, z], i) => (
                <span key={id}>{i > 0 && " · "}<a className="link" href={entityHref(id, { tab: "treatments" })}>{n}</a> ({z.toFixed(1)})</span>)) || "none proximal"}</span> },
            ...(data.foodsIncluded ? [{ id: "f", header: "Foods (FooDB, non-commercial)", accessorFn: (r: typeof data.compounds[number]) => (r[6] ?? []).join(", "),
              cell: (c: { row: { original: typeof data.compounds[number] } }) => <span className="text-xs">{(c.row.original[6] ?? []).slice(0, 5).join(", ")}</span> }] : []),
          ]}
          csv={{ name: "polyphenols", header: ["chembl", "name", "targets", "ctd_auroc"], row: (r) => [r[0], r[1], r[2], r[5]?.[1] ?? ""] }} />
      </Panel>
    </div>
  );
}
