// The Phase 1 module test of one disease on each protein network, as the v3 disease file holds it. Used by the
// walk-through and by the module panel on the Genes tab. It applies the report's FDR threshold and computes nothing.
import { v3Disease } from "../lib/data";
import { networkName } from "../lib/dossier";
import { fmt } from "../lib/style";
import { fdrCell, networkStep, type NetworkStep } from "../lib/walkthrough";
import { useAsync } from "./ui";

/** Loads the file itself; renders nothing when the disease has no per-network rows (or the file is absent). */
export function ModuleNetworks({ id }: { id: string }) {
  const { data } = useAsync(() => v3Disease(id), [id]);
  const n = networkStep(data);
  return n ? <ModuleByNetwork n={n} /> : null;
}

/** `beside`: a module figure from the main run is shown next to this table, so say that the two runs differ. */
export function ModuleByNetwork({ n, beside = true }: { n: NetworkStep; beside?: boolean }) {
  const total = n.rows.length;
  return (
    <div className="mt-2" data-testid="walk-networks">
      <p><span className="font-medium">The same test on {total === 1 ? "the one network" : `each of the ${total} networks`} it could be run on:</span>{" "}
        more connected than chance on {n.significant} of {total}
        {n.significantLiterature !== null && <>, and on {n.significantLiterature} of {total} when the random gene sets are also matched on how
        much each gene has been studied</>}.{beside && " This is a separate run from the figure above, so its numbers differ a little."}</p>
      <div className="mt-1.5 overflow-x-auto rounded-lg border border-line" tabIndex={0} role="group" aria-label="Module test by protein network">
        <table className="w-full min-w-[520px] text-sm">
          <thead className="text-left text-xs text-ink2">
            <tr><th className="px-2 py-1.5 font-medium">Network</th><th className="px-2 py-1.5 text-right font-medium">Genes in it</th>
              <th className="px-2 py-1.5 text-right font-medium">Largest group</th><th className="px-2 py-1.5 text-right font-medium">z</th>
              <th className="px-2 py-1.5 text-right font-medium">FDR</th><th className="px-2 py-1.5 font-medium">Module?</th>
              <th className="px-2 py-1.5 font-medium">Matched on study too?</th></tr>
          </thead>
          <tbody>
            {n.rows.map((r) => (
              <tr key={r.network} className="border-t border-line" data-net={r.network} data-significant={r.significant ? "1" : "0"}>
                <th scope="row" className="px-2 py-1 text-left font-normal">{networkName(r.network)}</th>
                <td className="px-2 py-1 text-right tabular-nums">{fmt(r.genes)}</td>
                <td className="px-2 py-1 text-right tabular-nums">{fmt(r.lcc)}</td>
                <td className="px-2 py-1 text-right tabular-nums">{r.z.toFixed(1)}</td>
                <td className="px-2 py-1 text-right tabular-nums">{fdrCell(r.fdr)}</td>
                <td className="px-2 py-1">{r.significant ? "yes" : "no"}</td>
                <td className="px-2 py-1">{r.literature ? `${r.literature.significant ? "yes" : "no"} (z ${r.literature.z.toFixed(1)}, FDR ${fdrCell(r.literature.fdr)})` : "not run"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
