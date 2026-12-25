// Claim-level evidence records: for each claim in v3/evidence.json.gz, how many records stand behind it, how many
// independent studies those are, where sources disagree and what was retracted. Route #/evidence[?claim=<id>].
// The open claim lives in the URL, so Back closes the drawer and a shared link opens it.
import { useEffect } from "react";
import { EvidenceDrawer, SyntheticBanner } from "../components/EvidenceDrawer";
import { Empty, ErrorBox, Loading, Pill, useAsync } from "../components/ui";
import { NotFound } from "../lib/data";
import { conflictLabel, EVIDENCE_FILE, evidenceFile, plural, type ClaimSummary } from "../lib/dossier";
import { useRoute } from "../lib/router";

const BASE = "#/evidence";
// ":" is legal in a query string; keep claim ids readable in shared links
const openClaim = (id: string) => { location.hash = `${BASE}?claim=${encodeURIComponent(id).replace(/%3A/gi, ":")}`; };
const closeClaim = () => { location.hash = BASE; };

function ClaimCard({ c }: { c: ClaimSummary }) {
  const kinds = Object.entries(c.conflict_counts ?? {}).filter(([, n]) => (n ?? 0) > 0);
  return (
    <li className="card flex flex-col gap-2 p-4 text-sm" data-testid="claim-card" data-claim={c.claim.id}>
      <h2 className="text-[15px] font-semibold">{c.title}</h2>
      <p className="text-xs text-ink2">{c.claim.subject} · {c.claim.predicate} · {c.claim.object}</p>
      <p data-testid="claim-text">{c.text}</p>
      {(kinds.length > 0 || c.retracted.length > 0 || c.local_only_withheld > 0) && <div className="flex flex-wrap gap-1.5" data-testid="claim-badges">
        {kinds.map(([k, n]) => <Pill key={k} tone="warn">{n} × {conflictLabel(k)}</Pill>)}
        {c.retracted.length > 0 && <Pill tone="warn">{plural(c.retracted.length, "record")} retracted or withdrawn</Pill>}
        {c.local_only_withheld > 0 && <Pill>{plural(c.local_only_withheld, "record")} withheld</Pill>}
      </div>}
      <div className="mt-auto pt-1">
        <button type="button" onClick={() => openClaim(c.claim.id)} aria-haspopup="dialog" aria-label={`Open evidence: ${c.title}`}
          className="rounded-md border border-line px-2.5 py-1 text-xs hover:border-accent hover:text-accent">Open evidence</button>
      </div>
    </li>
  );
}

export default function Evidence() {
  const { params } = useRoute();
  const { data, error, retry } = useAsync(evidenceFile, []);
  useEffect(() => { document.title = "Evidence records · Disease Intelligence Graph"; }, []);
  const id = params.get("claim");
  const missing = error instanceof NotFound;
  const claims = data?.claims ?? [];
  const open = id ? claims.find((c) => c.claim.id === id) ?? null : null;
  return (
    <div className="page" data-ready={data || missing ? "1" : undefined}>
      <h1 className="text-2xl font-semibold tracking-tight">Evidence records</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink2">For one claim at a time: the records behind it, how many independent studies those records really are, where
        sources disagree, and what was retracted. Ten databases repeating one paper are one study. Research tool, not for clinical decision-making.</p>
      <div className="mt-4 space-y-4">
        {missing ? (
          <div role="status" data-testid="no-evidence"><Empty action={<a className="link" href="#/methods">Methods, sources and licences →</a>}>
            <b className="font-semibold text-ink">This build has no claim-level evidence records.</b> They are written from the assembled graph
            (the file {EVIDENCE_FILE}), and this build of the site was made without that file. The evidence shown on the disease, gene and drug
            pages is not affected.</Empty></div>
        ) : error ? <ErrorBox error={error} retry={retry} what="the evidence records" />
          : !data ? <Loading what="evidence records" />
          : (
            <>
              {data.synthetic && <SyntheticBanner />}
              {id && !open && <div role="status" data-testid="no-claim"><Empty action={<a className="link" href={BASE}>Show all claims →</a>}>
                No claim with the id {id} is in this build.</Empty></div>}
              {claims.length ? <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{claims.map((c) => <ClaimCard key={c.claim.id} c={c} />)}</ul>
                : <Empty>The evidence file of this build lists no claim.</Empty>}
              <EvidenceDrawer claim={open} open={!!open} onClose={closeClaim} synthetic={data.synthetic === true} />
            </>
          )}
      </div>
    </div>
  );
}
