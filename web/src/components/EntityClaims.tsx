// Claim-level evidence records for the entity on a disease, gene or drug page: a short list of the claims that name it,
// each opening the evidence drawer in place. The open claim is in the URL (?claim=), so Back closes the drawer and a
// shared link opens it. It renders nothing when the build has no evidence file (the usual case so far) or no claim
// names this entity, and it asks for the file at most once per visit to the site when it is missing.
import { useEffect, useState } from "react";
import { NotFound } from "../lib/data";
import { countSentence, evidenceFile, plural, type EvidenceFile } from "../lib/dossier";
import { setParams, useRoute } from "../lib/router";
import { EvidenceDrawer, SyntheticBanner } from "./EvidenceDrawer";
import { Pill } from "./ui";

let absent = false;                       // this build has no evidence file: do not ask again on the next page
export const resetEntityClaims = () => { absent = false; };

export function EntityClaims({ id, name }: { id: string; name: string }) {
  const { params } = useRoute();
  const [file, setFile] = useState<EvidenceFile | null>(null);
  useEffect(() => {
    if (absent) return;
    let live = true;
    evidenceFile().then((f) => { if (live) setFile(f); })
      .catch((e: unknown) => { if (e instanceof NotFound) absent = true; });     // any other failure: the panel stays away; #/evidence reports it
    return () => { live = false; };
  }, []);
  const claims = (file?.claims ?? []).filter((c) => c.claim.subject === id || c.claim.object === id);
  if (!file || !claims.length) return null;
  const open = claims.find((c) => c.claim.id === params.get("claim")) ?? null;
  return (
    <section className="card mt-4 p-4" aria-labelledby="entity-claims-h" data-testid="entity-claims">
      <h2 id="entity-claims-h" className="text-sm font-semibold">Evidence records for {name}</h2>
      <p className="mt-1 max-w-3xl text-xs text-ink2">{plural(claims.length, "claim")} in this build {claims.length === 1 ? "names" : "name"} {name}. Each
        record shows how many independent studies stand behind the claim, where sources disagree and what was retracted.{" "}
        <a className="link" href="#/evidence">All evidence records →</a></p>
      {file.synthetic && <div className="mt-2"><SyntheticBanner /></div>}
      <ul className="mt-3 divide-y divide-line text-sm">
        {claims.map((c) => {
          const other = c.claim.subject === id ? c.claim.object : c.claim.subject;
          const flags = Object.values(c.conflict_counts ?? {}).reduce((a: number, n) => a + (n ?? 0), 0);
          return (
            <li key={c.claim.id} className="flex flex-wrap items-center justify-between gap-2 py-2" data-claim={c.claim.id}>
              <div className="min-w-0">
                <div className="font-medium">{c.title || `${c.claim.predicate.replace(/_/g, " ").toLowerCase()} · ${other}`}</div>
                <div className="text-xs text-ink2">{c.claim.predicate} · {other} · {countSentence(c)}</div>
                {(flags > 0 || c.retracted.length > 0) && <div className="mt-1 flex flex-wrap gap-1.5">
                  {flags > 0 && <Pill tone="warn">{plural(flags, "disagreement")}</Pill>}
                  {c.retracted.length > 0 && <Pill tone="warn">{plural(c.retracted.length, "record")} retracted or withdrawn</Pill>}
                </div>}
              </div>
              <button type="button" aria-haspopup="dialog" aria-label={`Open evidence: ${c.title || other}`}
                onClick={() => setParams({ claim: c.claim.id }, false)}
                className="tap shrink-0 rounded-md border border-line px-2.5 py-1 text-xs hover:border-accent hover:text-accent">Open evidence</button>
            </li>
          );
        })}
      </ul>
      <EvidenceDrawer claim={open} open={!!open} onClose={() => setParams({ claim: null }, false)} synthetic={file.synthetic === true} />
    </section>
  );
}
