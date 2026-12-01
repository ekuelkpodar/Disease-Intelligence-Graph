import { diseaseDetail, diseaseIndex, indexOf, type DiseaseDetail, type Item, type ItemGroup } from "./data";
import type { EgoGroup } from "../components/EgoGraph";
import { GROUP_STYLE } from "./style";

export const DEFAULT_DISEASE = "MONDO:0004979"; // asthma: rich in every layer, including EWAS
export const ALL_EVIDENCE = ["curated", "statistical", "text_mined", "predicted"] as const;

export interface DiseaseView {
  id: string; name: string; category: string; rare: boolean; idx: number; detail: DiseaseDetail;
  hub: { layer: string; count: number }[]; other: { layer: string; count: number }[];
}

export async function loadDisease(id: string): Promise<DiseaseView | null> {
  const [ix, i, detail] = await Promise.all([diseaseIndex(), indexOf(id), diseaseDetail(id)]);
  if (i < 0 || !detail) return null;
  return {
    id, idx: i, name: ix.names[i], category: ix.categories[ix.cat[i]], rare: !!ix.rare[i], detail,
    hub: ix.hubLayers.map((layer, k) => ({ layer, count: ix.hub[i][k] })),
    other: ix.otherLayers.map((layer, k) => ({ layer, count: ix.other[i][k] })),
  };
}

const DRUG_GROUPS: ItemGroup[] = ["approved", "trials", "contraindicated", "offLabel"];

/** Item groups -> the eight visual relation groups of the ego network. */
export function egoGroups(d: DiseaseDetail, only?: (keyof typeof GROUP_STYLE)[]): EgoGroup[] {
  const it = d.items;
  // one node per drug: approved wins over trials/off-label; contraindications are kept separately
  // because "contraindicated" must never be hidden behind an indication of the same drug
  const seen = new Set<string>();
  const drugs: Item[] = [];
  for (const g of DRUG_GROUPS) {
    for (const x of it[g] ?? []) {
      const key = g === "contraindicated" ? `c:${x.id}` : x.id;
      if (seen.has(key)) continue;
      seen.add(key);
      drugs.push({ ...x, detail: [g === "approved" ? "approved" : g === "trials" ? "in trials" :
        g === "offLabel" ? "off-label" : "contraindicated", x.detail].filter(Boolean).join(" · ") });
    }
  }
  // one node per gene in the network view (strongest edge wins; the side list keeps every edge)
  const firstSeen = new Set<string>();
  const uniqGenes = (it.genes ?? []).filter((g) => !firstSeen.has(g.id) && firstSeen.add(g.id));
  const all: EgoGroup[] = [
    { group: "genes", items: uniqGenes.slice(0, 24) },
    { group: "phenotypes", items: (it.phenotypes ?? []).slice(0, 20) },
    { group: "drugs", items: drugs.slice(0, 20) },
    { group: "signals", items: (it.signals ?? []).slice(0, 12) },
    { group: "metabolites", items: (it.metabolites ?? []).slice(0, 12) },
    { group: "pathogens", items: it.pathogens ?? [] },
    { group: "anatomy", items: it.anatomy ?? [] },
    { group: "cpg", items: it.cpg ?? [] },
  ];
  return only ? all.filter((g) => only.includes(g.group)) : all;
}
