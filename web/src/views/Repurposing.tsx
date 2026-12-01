import { useMemo, useState } from "react";
import { ErrorBox, Loading, Panel, Stat, useAsync } from "../components/ui";
import { diseaseIndex, proximity } from "../lib/data";
import { href, setParams, useRoute } from "../lib/router";
import { CAT, INK, INK2, fmt } from "../lib/style";

export default function Repurposing() {
  const { params } = useRoute();
  const { data, error } = useAsync(() => Promise.all([proximity(), diseaseIndex()]), []);
  const [q, setQ] = useState(params.get("q") ?? "");
  const maxT = Number(params.get("maxTargets") ?? 0);
  const sel = Number(params.get("i") ?? 0);

  const rows = useMemo(() => {
    if (!data) return [];
    const [P, ix] = data;
    const s = q.trim().toLowerCase();
    return P.rows.map((r, i) => ({ ...r, i, diseaseName: ix.names[r.disease], diseaseId: ix.ids[r.disease] }))
      .filter((r) => (!maxT || r.nTargets <= maxT)
        && (!s || r.drugName.toLowerCase().includes(s) || r.diseaseName.toLowerCase().includes(s)));
  }, [data, q, maxT]);
  const cur = rows.find((r) => r.i === sel) ?? rows[0];

  return (
    <div className="space-y-4 p-5" data-ready={data ? "1" : undefined}>
      <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900">
        <b>Hypothesis, not a recommendation.</b> These are drug-disease pairs whose drug targets sit unusually close to the
        disease's genes in the protein interaction network (Guney et al., Nat Commun 2016). Proximity says nothing about
        efficacy, safety or direction of effect. Not medical advice.
      </div>
      {error && <ErrorBox error={error} />}
      {!data && !error && <Loading what="hypotheses" />}
      {data && (
        <>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            <Stat label="Pairs scored" value={fmt(data[0].pairs)} />
            <Stat label="AUROC on approved indications" value={data[0].auroc.toFixed(2)} />
            <Stat label="Proximal unapproved pairs (z ≤ −2)" value={fmt(data[0].hypotheses)} />
            <Stat label="Shown here (most proximal)" value={fmt(data[0].shown)} />
          </div>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
            <section className="rounded-lg border border-line">
              <div className="flex flex-wrap gap-2 border-b border-line p-3 text-sm">
                <input value={q} onChange={(e) => { setQ(e.target.value); setParams({ q: e.target.value || null }); }}
                  placeholder="Filter by drug or disease" aria-label="Filter hypotheses"
                  className="min-w-56 flex-1 rounded border border-line px-2 py-1" />
                <label className="text-ink2">Max targets{" "}
                  <select value={maxT} onChange={(e) => setParams({ maxTargets: e.target.value === "0" ? null : e.target.value })}
                    className="rounded border border-line px-1 py-1 text-ink">
                    <option value={0}>any</option><option value={5}>≤ 5</option><option value={10}>≤ 10</option>
                  </select>
                </label>
              </div>
              <div className="max-h-[560px] overflow-y-auto">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-panel text-ink2">
                    <tr><th className="px-3 py-1.5">Drug</th><th className="px-3 py-1.5">Disease</th>
                      <th className="px-3 py-1.5 text-right">z</th><th className="px-3 py-1.5 text-right">targets</th>
                      <th className="px-3 py-1.5">in trials</th></tr>
                  </thead>
                  <tbody className="tabular">
                    {rows.map((r) => (
                      <tr key={r.i} onClick={() => setParams({ i: r.i })} aria-selected={cur?.i === r.i}
                        className={`cursor-pointer border-t border-line ${cur?.i === r.i ? "bg-blue-50" : "hover:bg-panel"}`}>
                        <td className="px-3 py-1">{r.drugName}</td><td className="px-3 py-1">{r.diseaseName}</td>
                        <td className="px-3 py-1 text-right">{r.z.toFixed(2)}</td>
                        <td className="px-3 py-1 text-right">{r.nTargets}</td><td className="px-3 py-1">{r.inTrials ? "yes" : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!rows.length && <p className="p-4 text-sm text-ink2">No pairs match.</p>}
              </div>
            </section>
            {cur && (
              <Panel title={`${cur.drugName} → ${cur.diseaseName}`} name={`path_${cur.drug}_${cur.diseaseId.replace(":", "_")}`}
                subtitle={<>Shortest interactome path from a drug target to a disease gene · proximity z = {cur.z.toFixed(2)},
                  closest distance d_c = {cur.dc} · hypothesis, not a recommendation</>}>
                <PathDiagram drug={cur.drugName} disease={cur.diseaseName} path={cur.path} />
                <div className="flex gap-4 px-4 pb-3 text-xs">
                  <a className="text-accent" href={href("explorer", { d: cur.diseaseId })}>Disease in explorer →</a>
                  <a className="text-accent" href={href("modules", { a: cur.diseaseId })}>Disease module →</a>
                </div>
              </Panel>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function PathDiagram({ drug, disease, path }: { drug: string; disease: string; path: string[] }) {
  const steps = [{ label: drug, kind: "drug" }, ...path.map((g, k) => ({
    label: g, kind: path.length === 1 ? "target = disease gene" : k === 0 ? "target" : k === path.length - 1
      ? "disease gene" : "intermediate" })),
  { label: disease, kind: "disease" }];
  const W = 640, rowH = 62, H = steps.length * rowH + 20;
  const color: Record<string, string> = { drug: CAT[2], target: CAT[0], "target = disease gene": CAT[0],
    intermediate: "#9a9a9a",
    "disease gene": CAT[1], disease: INK };
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full" role="img" aria-label="Drug to disease path">
      {steps.map((s, k) => {
        const y = 30 + k * rowH;
        return (
          <g key={k}>
            {k > 0 && <line x1={W / 2} x2={W / 2} y1={y - rowH + 12} y2={y - 12} stroke="#bdbdbd" strokeWidth={2}
              strokeDasharray={k === 1 || k === steps.length - 1 ? "5 4" : undefined} />}
            <circle cx={W / 2} cy={y} r={9} fill={color[s.kind]} />
            <text x={W / 2 + 18} y={y + 4} fontSize={13} fill={INK} fontWeight={s.kind === "drug" || s.kind === "disease" ? 600 : 400}>{s.label}</text>
            <text x={W / 2 - 18} y={y + 4} fontSize={11} fill={INK2} textAnchor="end">{s.kind}</text>
          </g>
        );
      })}
    </svg>
  );
}
