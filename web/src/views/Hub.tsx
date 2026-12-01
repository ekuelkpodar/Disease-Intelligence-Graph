import { useMemo } from "react";
import EgoGraph from "../components/EgoGraph";
import { DiseaseSearch, ErrorBox, Loading, Panel, useAsync } from "../components/ui";
import type { Item } from "../lib/data";
import { ALL_EVIDENCE, DEFAULT_DISEASE, egoGroups, loadDisease, type DiseaseView } from "../lib/disease";
import { go, href, setParams, useRoute } from "../lib/router";
import { INK, INK2, fmt, pretty, seqColor } from "../lib/style";

const LAYER_INFO: Record<string, { what: string; source: string; link?: [string, string] }> = {
  genomics: { what: "Disease genes: curated causal links, GWAS loci and statistical associations",
    source: "OMIM, Orphanet, ClinGen, GenCC (via Monarch); Open Targets GWAS + associations" },
  transcriptomics: { what: "Disease genes with tissue-enhanced expression in GTEx v10",
    source: "GTEx v10 median TPM", link: ["tissue", "Open in tissue lens"] },
  proteomics: { what: "Disease genes with protein detected in tissues or blood",
    source: "Human Protein Atlas 26 (IHC, blood MS)" },
  metabolomics: { what: "Metabolites linked to the disease", source: "HMDB 5.0 (needs manual download)" },
  lipidomics: { what: "Lipids (ClassyFire 'Lipids and lipid-like molecules') linked to the disease",
    source: "HMDB 5.0 (needs manual download)" },
  ionomics: { what: "Ions: HPO ion-level phenotypes (hypokalemia...) and HMDB inorganic compounds",
    source: "HPO annotations -> ChEBI ions; HMDB" },
  epigenomics: { what: "CpG sites associated with the disease at p < 1e-7", source: "EWAS Catalog (MRC-IEU)" },
  interactomics: { what: "Disease genes present in the STRING physical interactome",
    source: "STRING 12.5 physical, score >= 700", link: ["modules", "Open interactome module"] },
  phenomics: { what: "Symptoms and phenotypes", source: "HPO annotations (phenotype.hpoa)" },
};

function layerItems(d: DiseaseView, layer: string): Item[] {
  const it = d.detail.items;
  const genes = it.genes ?? [];
  const core = genes.filter((g) => g.predicate === "CAUSED_BY_GENE" || g.predicate === "GWAS_LOCUS");
  switch (layer) {
    case "genomics": return genes;
    case "phenomics": return (it.phenotypes ?? []).slice(0, 40);
    case "epigenomics": return it.cpg ?? [];
    case "metabolomics": return (it.metabolites ?? []).filter((x) => x.predicate === "METABOLITE_ASSOCIATED");
    case "lipidomics": return (it.metabolites ?? []).filter((x) => x.predicate === "LIPID_ASSOCIATED");
    case "ionomics": return (it.metabolites ?? []).filter((x) => x.predicate === "ION_ASSOCIATED");
    default: return core;
  }
}
const LAYER_GROUP: Record<string, "genes" | "phenotypes" | "cpg" | "metabolites"> = {
  genomics: "genes", transcriptomics: "genes", proteomics: "genes", interactomics: "genes",
  phenomics: "phenotypes", epigenomics: "cpg", metabolomics: "metabolites", lipidomics: "metabolites",
  ionomics: "metabolites",
};

export default function Hub() {
  const { params } = useRoute();
  const id = params.get("d") || DEFAULT_DISEASE;
  const layer = params.get("layer");
  const { data, error } = useAsync(() => loadDisease(id), [id]);
  return (
    <div className="space-y-4 p-5" data-ready={data ? "1" : undefined}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <DiseaseSearch onPick={(d) => go("hub", { d })} />
        <span className="text-xs text-ink2">Click a layer to open its subgraph</span>
      </div>
      {error && <ErrorBox error={error} />}
      {!data && !error && <Loading what="disease" />}
      {data && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <Panel title={`Multi-omics evidence: ${data.name}`} name={`hub_${id.replace(":", "_")}`}
            subtitle={<>{id} · {pretty(data.category)} · circle area = number of evidence edges in that layer</>}>
            <Wheel d={data} active={layer} />
            <div className="grid grid-cols-2 gap-x-6 gap-y-1 px-4 pb-3 text-xs sm:grid-cols-4">
              {data.other.map((o) => (
                <div key={o.layer} className="flex justify-between"><span className="text-ink2">{o.layer}</span>
                  <span className="tabular font-medium">{fmt(o.count)}</span></div>
              ))}
            </div>
          </Panel>
          {layer ? <LayerPanel d={data} layer={layer} /> : (
            <div className="rounded-lg border border-dashed border-line p-6 text-sm text-ink2">
              Select a layer in the wheel to see the genes, phenotypes, metabolites or CpG sites behind it,
              with their sources and evidence types. <a className="text-accent" href={href("explorer", { d: id })}>
                Open the full disease explorer →</a>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Greedy word wrap for SVG text (no foreignObject, so PNG export stays reliable). */
function wrap(text: string, width: number, maxLines: number): string[] {
  const lines: string[] = [];
  let cur = "";
  for (const w of text.split(/\s+/)) {
    if ((cur + " " + w).trim().length > width && cur) { lines.push(cur); cur = w; } else cur = (cur + " " + w).trim();
  }
  if (cur) lines.push(cur);
  if (lines.length > maxLines) { lines.length = maxLines; lines[maxLines - 1] += "…"; }
  return lines;
}

function Wheel({ d, active }: { d: DiseaseView; active: string | null }) {
  const W = 620, H = 560, cx = W / 2, cy = H / 2, R = 200;
  const max = Math.max(1, ...d.hub.map((h) => h.count));
  const pts = useMemo(() => d.hub.map((h, k) => {
    const a = -Math.PI / 2 + (2 * Math.PI * k) / d.hub.length;
    const r = h.count ? 14 + 40 * Math.sqrt(h.count / max) : 10;
    return { ...h, a, x: cx + R * Math.cos(a), y: cy + R * Math.sin(a), r };
  }), [d, max, cx, cy]);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full" role="img" aria-label="Multi-omics wheel">
      {pts.map((p) => (
        <line key={`l${p.layer}`} x1={cx} y1={cy} x2={p.x} y2={p.y} stroke="#d4d4d4" strokeWidth={p.count ? 2 : 1}
          strokeDasharray={p.count ? undefined : "3 4"} />
      ))}
      <circle cx={cx} cy={cy} r={58} fill={INK} />
      {wrap(d.name, 16, 4).map((line, k, arr) => (
        <text key={k} x={cx} y={cy + (k - (arr.length - 1) / 2) * 13 + 4} textAnchor="middle" fontSize={11}
          fontWeight={600} fill="#ffffff">{line}</text>
      ))}
      {pts.map((p) => {
        const on = active === p.layer;
        const t = p.count ? 0.25 + 0.75 * Math.log1p(p.count) / Math.log1p(max) : 0;
        const below = Math.sin(p.a) > 0.2;
        return (
          <a key={p.layer} href={href("hub", { d: d.id, layer: p.layer })} aria-label={`${p.layer}: ${p.count}`}>
            <circle cx={p.x} cy={p.y} r={p.r} fill={p.count ? seqColor(t) : "#ffffff"}
              stroke={on ? INK : p.count ? "#ffffff" : "#c8c8c8"} strokeWidth={on ? 3 : 2}
              strokeDasharray={p.count ? undefined : "3 3"} className="cursor-pointer" />
            <text x={p.x} y={below ? p.y + p.r + 16 : p.y - p.r - 18} textAnchor="middle" fontSize={13}
              fontWeight={on ? 700 : 600} fill={INK}>{p.layer}</text>
            <text x={p.x} y={below ? p.y + p.r + 31 : p.y - p.r - 4} textAnchor="middle" fontSize={11.5} fill={INK2}
              className="tabular">{p.count ? fmt(p.count) : "no evidence"}</text>
          </a>
        );
      })}
    </svg>
  );
}

function LayerPanel({ d, layer }: { d: DiseaseView; layer: string }) {
  const info = LAYER_INFO[layer];
  const items = layerItems(d, layer);
  const group = LAYER_GROUP[layer];
  const groups = egoGroups(d.detail, [group]).map((g) => ({ ...g, items }));
  const count = d.hub.find((h) => h.layer === layer)?.count ?? 0;
  return (
    <Panel title={`${layer}: ${d.name}`} name={`hub_${layer}_${d.id.replace(":", "_")}`}
      subtitle={<>{info?.what}. Source: {info?.source}</>}>
      {items.length ? (
        <EgoGraph centerName={d.name} groups={groups} evidence={new Set(ALL_EVIDENCE)} height={520} />
      ) : (
        <p className="p-6 text-sm text-ink2">{count ? "Items for this layer are summarised as a count only." :
          "No evidence in this layer for this disease."}</p>
      )}
      <div className="flex justify-between px-4 pb-3 text-xs text-ink2">
        <span>{fmt(count)} edges in this layer{items.length ? ` · ${items.length} strongest shown` : ""}</span>
        <span className="space-x-3">
          {info?.link && <a className="text-accent" href={href(info.link[0] as "tissue" | "modules",
            info.link[0] === "modules" ? { a: d.id } : { d: d.id })}>{info.link[1]} →</a>}
          <button type="button" className="text-accent" onClick={() => setParams({ layer: null })}>close</button>
        </span>
      </div>
    </Panel>
  );
}
