// Protein structures for a gene, looked up at view time from two public providers by UniProt accession:
//   AlphaFold DB  predicted structures  (CC BY 4.0)
//   RCSB PDB      experimental structures (CC0 1.0)
// Nothing here is in the static bundle. These are the only requests the app makes to a third party, and they are
// made only after the reader asks for them (components/StructureView.tsx). Predicted and experimental structures
// are kept apart in the types, as evidence types are everywhere else.
export const PROVIDERS = {
  alphafold: { name: "AlphaFold DB", host: "alphafold.ebi.ac.uk", licence: "CC BY 4.0", page: (acc: string) => `https://alphafold.ebi.ac.uk/entry/${acc}` },
  pdb: { name: "RCSB PDB", host: "rcsb.org", licence: "CC0 1.0", page: (id: string) => `https://www.rcsb.org/structure/${id}` },
} as const;

export interface Predicted {
  kind: "predicted"; id: string; url: string; version: number | null; created: string | null;
  /** mean pLDDT (0-100) and the share of residues in each confidence band, as AlphaFold DB reports them */
  plddt: number | null; bands: { veryHigh: number; confident: number; low: number; veryLow: number } | null;
  residues: [number, number] | null;
}
export interface Experimental {
  kind: "experimental"; id: string; url: string; title: string | null; method: string | null; resolution: number | null; released: string | null;
}
export type Structure = Predicted | Experimental;
export interface Lookup<T> { items: T[]; total: number; error: string | null }

const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const str = (x: unknown): string | null => (typeof x === "string" && x ? x : null);

async function getJson(url: string): Promise<{ status: number; body: unknown }> {
  const r = await fetch(url, { headers: { Accept: "application/json" } });
  if (r.status === 404 || r.status === 204) return { status: r.status, body: null };
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return { status: r.status, body: await r.json() };
}

/** AlphaFold DB predictions for one UniProt accession (normally one model; long proteins are not all covered). */
export async function predicted(acc: string): Promise<Lookup<Predicted>> {
  try {
    const { body } = await getJson(`https://alphafold.ebi.ac.uk/api/prediction/${encodeURIComponent(acc)}`);
    const rows = Array.isArray(body) ? (body as Record<string, unknown>[]) : [];
    const items = rows.filter((r) => str(r.cifUrl)).map((r): Predicted => {
      const b = [r.fractionPlddtVeryHigh, r.fractionPlddtConfident, r.fractionPlddtLow, r.fractionPlddtVeryLow].map(num);
      return {
        kind: "predicted", id: str(r.modelEntityId) ?? str(r.entryId) ?? `AF-${acc}`, url: r.cifUrl as string, version: num(r.latestVersion),
        created: str(r.modelCreatedDate)?.slice(0, 10) ?? null, plddt: num(r.globalMetricValue),
        bands: b.every((x) => x !== null) ? { veryHigh: b[0]!, confident: b[1]!, low: b[2]!, veryLow: b[3]! } : null,
        residues: num(r.sequenceStart) !== null && num(r.sequenceEnd) !== null ? [r.sequenceStart as number, r.sequenceEnd as number] : null,
      };
    });
    return { items, total: items.length, error: null };
  } catch (e) { return { items: [], total: 0, error: String(e instanceof Error ? e.message : e) }; }
}

export const PDB_SHOWN = 6;
/** PDB entries that contain this UniProt accession, best resolution first; details for the first PDB_SHOWN. */
export async function experimental(acc: string): Promise<Lookup<Experimental>> {
  const ref = "rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers";
  const term = (attribute: string, value: string) => ({ type: "terminal", service: "text", parameters: { attribute, operator: "exact_match", value } });
  const q = { query: { type: "group", logical_operator: "and", nodes: [term(`${ref}.database_accession`, acc), term(`${ref}.database_name`, "UniProt")] },
    return_type: "entry", request_options: { paginate: { start: 0, rows: PDB_SHOWN }, sort: [{ sort_by: "rcsb_entry_info.resolution_combined", direction: "asc" }] } };
  try {
    const { body } = await getJson(`https://search.rcsb.org/rcsbsearch/v2/query?json=${encodeURIComponent(JSON.stringify(q))}`);
    const res = (body ?? {}) as { total_count?: number; result_set?: { identifier: string }[] };
    const ids = (res.result_set ?? []).map((r) => r.identifier).filter((x) => /^[0-9A-Za-z]{4,12}$/.test(x));
    const items = await Promise.all(ids.map(async (id): Promise<Experimental> => {
      const base: Experimental = { kind: "experimental", id, url: `https://files.rcsb.org/download/${id}.cif`, title: null, method: null, resolution: null, released: null };
      try {
        const e = ((await getJson(`https://data.rcsb.org/rest/v1/core/entry/${id}`)).body ?? {}) as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
        return { ...base, title: str(e.struct?.title), method: str(e.exptl?.[0]?.method), resolution: num(e.rcsb_entry_info?.resolution_combined?.[0]),
          released: str(e.rcsb_accession_info?.initial_release_date)?.slice(0, 10) ?? null };
      } catch { return base; }   // the entry still loads; its details are simply not shown
    }));
    return { items, total: num(res.total_count) ?? items.length, error: null };
  } catch (e) { return { items: [], total: 0, error: String(e instanceof Error ? e.message : e) }; }
}
