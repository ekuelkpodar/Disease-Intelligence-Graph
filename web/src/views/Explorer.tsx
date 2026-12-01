import { useMemo } from "react";
import EgoGraph from "../components/EgoGraph";
import { DiseaseSearch, ErrorBox, Legend, Loading, Panel, useAsync } from "../components/ui";
import type { Item, ItemGroup } from "../lib/data";
import { ALL_EVIDENCE, DEFAULT_DISEASE, egoGroups, loadDisease } from "../lib/disease";
import { go, href, setParams, useRoute } from "../lib/router";
import { EVIDENCE_DASH, EVIDENCE_LABEL, GROUP_STYLE, INK2, pretty } from "../lib/style";

const SECTIONS: { key: ItemGroup; label: string }[] = [
  { key: "genes", label: "Genes" }, { key: "phenotypes", label: "Symptoms / phenotypes" },
  { key: "approved", label: "Approved drugs" }, { key: "trials", label: "Drugs in clinical trials" },
  { key: "contraindicated", label: "Contraindicated drugs" }, { key: "offLabel", label: "Off-label use" },
  { key: "pathogens", label: "Infectious agents" }, { key: "anatomy", label: "Organs / anatomy" },
  { key: "signals", label: "Diagnostic signals" }, { key: "metabolites", label: "Metabolites, lipids, ions" },
  { key: "cpg", label: "CpG sites (EWAS)" },
];

export default function Explorer() {
  const { params } = useRoute();
  const id = params.get("d") || DEFAULT_DISEASE;
  const evParam = params.get("ev");
  const evidence = useMemo(() => new Set(evParam ? evParam.split(",") : ALL_EVIDENCE), [evParam]);
  const { data, error } = useAsync(() => loadDisease(id), [id]);

  const toggle = (e: string) => {
    const next = new Set(evidence);
    if (next.has(e)) next.delete(e); else next.add(e);
    setParams({ ev: next.size === ALL_EVIDENCE.length ? null : [...next].join(",") || "none" });
  };

  return (
    <div className="space-y-4 p-5" data-ready={data ? "1" : undefined}>
      <div className="flex flex-wrap items-center gap-3">
        <DiseaseSearch onPick={(d) => go("explorer", { d, ev: evParam })} />
        <div className="flex flex-wrap gap-2" role="group" aria-label="Evidence filter">
          {ALL_EVIDENCE.map((e) => (
            <label key={e} className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-line px-2 py-1 text-xs">
              <input type="checkbox" checked={evidence.has(e)} onChange={() => toggle(e)} />
              <svg width="22" height="6" aria-hidden><line x1="1" x2="21" y1="3" y2="3" stroke={INK2} strokeWidth="2"
                strokeDasharray={EVIDENCE_DASH[e] || undefined} /></svg>
              {pretty(e)}
            </label>
          ))}
        </div>
      </div>
      {error && <ErrorBox error={error} />}
      {!data && !error && <Loading what="disease" />}
      {data && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(340px,1fr)]">
          <Panel title={data.name} name={`ego_${id.replace(":", "_")}`}
            subtitle={<>{id} · {pretty(data.category)}{data.rare ? " · rare" : ""} · edges styled by evidence type</>}>
            <div className="space-y-2 px-4 pt-3">
              <Legend items={Object.values(GROUP_STYLE).map((g) => ({ color: g.color, label: g.label }))} />
              <Legend items={ALL_EVIDENCE.map((e) => ({ color: INK2, label: EVIDENCE_LABEL[e], dash: EVIDENCE_DASH[e],
                shape: "line" as const }))} />
            </div>
            <EgoGraph centerName={data.name} groups={egoGroups(data.detail)} evidence={evidence} />
            <p className="px-4 pb-3 text-xs text-ink2">
              Showing the strongest edges per group (curated first). Hover a node for source, evidence type and score.
              Statistical, text-mined and predicted links are associations, not causal claims.
            </p>
          </Panel>
          <aside className="space-y-3">
            <div className="rounded-lg border border-line p-4">
              <div className="text-xs text-ink2">
                {data.detail.lineage.map(([a, n], k) => (
                  <span key={a}>{k > 0 && " › "}<a className="hover:text-accent" href={href("explorer", { d: a })}>{n}</a></span>
                ))}
              </div>
              <p className="mt-2 text-sm leading-relaxed">{data.detail.def ?? <i className="text-ink2">No MONDO definition.</i>}</p>
              <div className="mt-2 flex flex-wrap gap-1">
                {data.detail.cats.map((c) => <span key={c} className="rounded bg-panel px-1.5 py-0.5 text-[11px]">{pretty(c)}</span>)}
              </div>
              <div className="mt-2 text-[11px] text-ink2">{data.detail.xrefs.join(" · ")}</div>
              <div className="mt-2 flex gap-3 text-xs">
                <a className="text-accent" href={href("hub", { d: id })}>Multi-omics hub →</a>
                <a className="text-accent" href={href("modules", { a: id })}>Interactome module →</a>
              </div>
            </div>
            {SECTIONS.map(({ key, label }) => {
              const items = (data.detail.items[key] ?? []).filter((x) => evidence.has(x.evidence));
              const total = data.detail.totals[key] ?? 0;
              if (!total) return null;
              return <Section key={key} label={label} items={items} total={total} />;
            })}
          </aside>
        </div>
      )}
    </div>
  );
}

function Section({ label, items, total }: { label: string; items: Item[]; total: number }) {
  return (
    <details className="rounded-lg border border-line" open={items.length > 0 && items.length <= 12}>
      <summary className="cursor-pointer px-4 py-2 text-sm font-medium">
        {label} <span className="font-normal text-ink2">({items.length} shown of {total.toLocaleString()})</span>
      </summary>
      <ul className="max-h-72 overflow-y-auto border-t border-line text-xs">
        {items.map((x, k) => (
          <li key={x.id + k} className="flex items-baseline justify-between gap-2 px-4 py-1 odd:bg-panel">
            <span className="min-w-0">
              <span className="font-medium">{x.name}</span>
              {x.detail && <span className="text-ink2"> · {x.detail}</span>}
            </span>
            <span className="shrink-0 text-right text-ink2" title={x.sources.join(", ")}>
              {x.evidence.replace("_", "-")}{x.score !== null ? ` · ${x.score}` : ""} · {x.sources.length > 1
                ? `${x.sources.length} sources` : x.sources[0]}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
