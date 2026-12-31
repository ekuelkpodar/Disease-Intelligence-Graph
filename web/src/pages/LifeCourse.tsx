// Life-course comorbidity (v3 Phase 6): age layers as columns, comorbidity communities as rows. A mark's area is the
// number of ICD-10 codes of that community in that age layer. Selecting a community draws the codes that move between
// it and other communities from one age layer to the next; selecting a code draws its path across the layers.
// Everything is read from v3/lifecourse.json.gz; no number is computed here that the report does not also state,
// except counts of codes per cell, which are sums over the shipped membership table.
import { scaleSqrt } from "d3-scale";
import { linkHorizontal } from "d3-shape";
import { useEffect, useMemo, useState } from "react";
import { Empty, ErrorBox, Loading, Panel, Pill, Stat, useAsync } from "../components/ui";
import { downloadCsv } from "../lib/csv";
import { v3Lifecourse, type Lifecourse, type LifecourseReplication } from "../lib/data";
import { findCode, flows, membersByAge, OTHER, rowOf, rows as buildRows, type Row } from "../lib/lifecourse";
import { entityHref, href, setParams, useRoute } from "../lib/router";
import { usePins } from "../lib/selection";
import { ACCENT, fmt, INK, INK2, pct } from "../lib/style";

const W = 980, LABEL = 250, TOP = 34, ROW = 26, RMAX = 11, PAD = 18;
const link = linkHorizontal<{ source: [number, number]; target: [number, number] }, [number, number]>();

function rowName(d: Lifecourse, r: Row): string {
  if (r.id === OTHER) return `Smaller communities (fewer than ${d.min_codes} codes each)`;
  const first = d.codes.filter((c) => rowOf(d, c[3][r.first]) === r.id).slice(0, 2).map((c) => (c[1] === c[0] ? c[0] : `${c[1]} (${c[0]})`));
  return `Community ${r.id}: ${first.join(", ")}${r.perAge[r.first] > 2 ? ", …" : ""}`;
}
const short = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

function CodeChip({ d, k, on, pinned }: { d: Lifecourse; k: number; on: boolean; pinned: boolean }) {
  const [icd, name] = d.codes[k];
  return (
    <button type="button" aria-pressed={on} onClick={() => setParams({ code: on ? null : icd })} data-code={icd}
      title={pinned ? "Pinned disease" : undefined}
      className={`rounded-full border px-2 py-0.5 text-xs ${on ? "border-ink bg-ink text-white" : "border-line hover:border-accent"} ${pinned ? "ring-2 ring-amber-400" : ""}`}>
      <span className="tabular font-medium">{icd}</span>{name !== icd && <span className={on ? "" : "text-ink2"}> {short(name, 34)}</span>}
    </button>
  );
}

export default function LifeCourse() {
  useEffect(() => { document.title = "Life-course comorbidity · Disease Intelligence Graph"; }, []);
  const { data, error, retry } = useAsync(v3Lifecourse, []);
  const { params } = useRoute();
  const pins = usePins();
  const [q, setQ] = useState("");
  const rws = useMemo(() => (data ? buildRows(data) : []), [data]);
  const selC = params.get("c") !== null && rws.some((r) => String(r.id) === params.get("c")) ? Number(params.get("c")) : null;
  const selK = data && params.get("code") ? data.codes.findIndex((c) => c[0] === params.get("code")) : -1;
  const fl = useMemo(() => (data && selC !== null ? flows(data, selC) : []), [data, selC]);
  const members = useMemo(() => (data && selC !== null ? membersByAge(data, selC) : []), [data, selC]);

  if (error) return <div className="p-5"><ErrorBox error={error} retry={retry} what="the life-course view" /></div>;
  if (data === null && !error) {
    // useAsync reports "still loading" and "file absent" both as null; the loader resolves null only for a 404
    return <LoadOrAbsent />;
  }
  const d = data!;
  const s = d.stats;
  const nA = d.ages.length, colW = (W - LABEL - PAD) / nA;
  const H = TOP + rws.length * ROW + 10;
  const x = (i: number) => LABEL + colW * (i + 0.5), y = (id: number) => TOP + ROW * (rws.findIndex((r) => r.id === id) + 0.5);
  const r = scaleSqrt().domain([0, Math.max(...rws.flatMap((w) => w.perAge))]).range([0, RMAX]);
  const fw = scaleSqrt().domain([0, Math.max(1, ...fl.map((f) => f.n))]).range([0.8, 7]);
  const code = selK >= 0 ? d.codes[selK] : null;
  const pinned = new Set(pins.map((p) => p.id));
  const sel = selC !== null ? rws.find((w) => w.id === selC)! : null;
  const flowText = (f: { from: number; to: number; n: number; age: number }) => {
    const other = f.from === selC ? f.to : f.from;
    const nm = other === OTHER ? "a smaller community" : `community ${other}`;
    return `${d.ages[f.age]} → ${d.ages[f.age + 1]}: ${f.n} ${f.n === 1 ? "code" : "codes"} ${f.from === selC ? "to" : "from"} ${nm}`;
  };
  const csv = () => downloadCsv(["icd10", "label", "mondo_exact", ...d.ages],
    d.codes.map((c) => [c[0], c[1], c[2] ?? "", ...c[3].map((v) => (v < 0 ? "" : String(v)))]), "lifecourse_communities");

  return (
    <div className="page" data-ready="1">
      <h1 className="text-2xl font-semibold tracking-tight">Life-course comorbidity</h1>
      <p className="mt-1 max-w-3xl text-sm text-ink2">Which diagnoses stay comorbid as a population ages. Each column is a ten-year age group; each row is a
        community of ICD-10 codes that are diagnosed together more often than chance in hospital stays.
        {" "}<a className="link" href={href("methods")}>Methods and sources</a></p>
      <div role="note" className="mt-3 max-w-3xl rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">
        <strong>These are not patient trajectories.</strong> The source has pair counts per age group, not the order of diagnoses in a
        person. A community that spans age groups means the same codes stay comorbid as the population ages. Austria only,
        hospital stays only, 1997 to 2014. Individual memberships are not stable: agreement between {s.seeds} random seeds is
        {" "}{s.seed_ari === null ? "not reported" : `ARI ${s.seed_ari.toFixed(2)}`}{s.seed_ari_min !== null && ` (minimum ${s.seed_ari_min.toFixed(2)})`}.
      </div>
      <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="ICD-10 codes" value={fmt(s.codes)} sub={`${fmt(s.state_nodes)} code × age states`} />
        <Stat label="Communities" value={fmt(s.communities)} sub={`${fmt(s.reported)} with ≥ ${d.min_codes} codes`} />
        <Stat label={`Span ≥ ${d.min_span} consecutive ages`} value={fmt(s.trajectories)} sub="reported as population trajectories" />
        <Stat label="Codes that change community" value={s.changing === null ? "–" : pct(s.changing)} sub="of codes in two or more age layers" />
      </div>

      <div className="mt-4 flex flex-wrap items-end gap-3">
        <form onSubmit={(e) => { e.preventDefault(); const k = findCode(d, q); if (k >= 0) { setParams({ code: d.codes[k][0] }); setQ(""); } }} className="flex flex-wrap items-end gap-2">
          <label className="min-w-0 max-w-full text-sm">Find an ICD-10 code
            <input list="lc-codes" value={q} onChange={(e) => setQ(e.target.value)} placeholder="G20 or a name"
              className="mt-1 block w-64 max-w-full rounded-md border border-line px-2 py-1.5 text-sm" />
          </label>
          <datalist id="lc-codes">{d.codes.map((c) => <option key={c[0]} value={c[0]}>{c[1] === c[0] ? "" : c[1]}</option>)}</datalist>
          <button type="submit" className="rounded-md border border-line px-3 py-1.5 text-sm hover:border-accent">Show</button>
        </form>
        {(selC !== null || code) && <button type="button" className="rounded-md border border-line px-3 py-1.5 text-sm hover:border-accent"
          onClick={() => setParams({ c: null, code: null })}>Clear selection</button>}
        {q && findCode(d, q) < 0 && <span role="status" className="text-sm text-ink2">No code matches.</span>}
      </div>

      <Panel className="mt-3" title="Communities by age group" name="lifecourse" svg csv={csv}
        subtitle={`Circle area = number of codes of the community in that age group. Select a row to see codes moving between communities. Source: ${d.source}`}>
        <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="Communities by age group; scrolls sideways on a narrow screen">
          <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full min-w-[980px]" role="img"
            aria-label={`${rws.length} rows of comorbidity communities across ${nA} age groups from ${d.ages[0]} to ${d.ages[nA - 1]}`}>
            {d.ages.map((a, i) => (
              <g key={a}>
                <text x={x(i)} y={14} fontSize={11} fill={INK} textAnchor="middle" fontWeight={600}>{a}</text>
                <text x={x(i)} y={27} fontSize={9.5} fill={INK2} textAnchor="middle">{fmt(s.pairs_per_age[i])} pairs</text>
                <line x1={x(i)} x2={x(i)} y1={TOP} y2={H - 6} stroke="#eeeeee" />
              </g>
            ))}
            {rws.map((w) => {
              const on = selC === w.id, dim = selC !== null && !on;
              return (
                <g key={w.id} data-row={w.id}>
                  {on && <rect x={0} y={y(w.id) - ROW / 2} width={W} height={ROW} fill="#eef4fc" />}
                  <text x={8} y={y(w.id) + 3.5} fontSize={10.5} fill={INK} fontWeight={on ? 700 : 400}>
                    {on ? "▸ " : ""}{short(rowName(d, w), 44)}</text>
                  {w.perAge.map((n, i) => n > 0 && (
                    <circle key={i} cx={x(i)} cy={y(w.id)} r={Math.max(1.6, r(n))} fill={on ? ACCENT : w.id === OTHER ? "#b9b9b9" : "#7d8794"}
                      fillOpacity={dim ? 0.4 : 0.85}><title>{`${rowName(d, w)} · ${d.ages[i]}: ${n} ${n === 1 ? "code" : "codes"}`}</title></circle>
                  ))}
                </g>
              );
            })}
            {fl.map((f) => (
              <path key={`${f.age}-${f.from}-${f.to}`} d={link({ source: [x(f.age), y(f.from)], target: [x(f.age + 1), y(f.to)] }) ?? ""}
                fill="none" stroke={ACCENT} strokeOpacity={0.45} strokeWidth={fw(f.n)} strokeDasharray={f.from === selC ? undefined : "4 3"} data-flow="1">
                <title>{flowText(f)}</title></path>
            ))}
            {code && (
              <g data-codepath={code[0]}>
                <polyline fill="none" stroke={INK} strokeWidth={1.6} points={code[3].map((c, i) => {
                  const rw = rowOf(d, c); return rw === null ? null : `${x(i)},${y(rw)}`;
                }).filter(Boolean).join(" ")} />
                {code[3].map((c, i) => { const rw = rowOf(d, c); return rw === null ? null : (
                  <path key={i} transform={`translate(${x(i)},${y(rw)})`} d="M0 -5.5 L5.5 0 L0 5.5 L-5.5 0Z" fill={INK} stroke="#fff" strokeWidth={1} />); })}
              </g>
            )}
          </svg>
        </div>
        <ul className="sr-only">
          {rws.map((w) => <li key={w.id}>{rowName(d, w)}: {w.perAge.map((n, i) => `${d.ages[i]} ${n}`).join(", ")}</li>)}
        </ul>
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-xs text-ink2">
          <span>Solid line: codes leaving the selected community at the next age group.</span>
          <span>Dashed line: codes arriving.</span>
          <span>◆ and black line: the selected code.</span>
        </div>
      </Panel>

      <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Select a community">
        {rws.map((w) => (
          <button key={w.id} type="button" aria-pressed={selC === w.id} onClick={() => setParams({ c: selC === w.id ? null : w.id })}
            title={rowName(d, w)} data-community={w.id}
            className={`rounded-full border px-2.5 py-1 text-xs ${selC === w.id ? "border-ink bg-ink text-white" : "border-line hover:border-accent"}`}>
            {w.id === OTHER ? "Smaller communities" : `Community ${w.id}`} <span className={selC === w.id ? "" : "text-ink2"}>· {fmt(w.codes)}</span>
          </button>
        ))}
      </div>

      {code && (
        <section className="card mt-4 px-4 py-3" aria-label="Selected code" data-testid="code-detail">
          <h2 className="text-[15px] font-semibold">{code[0]}{code[1] !== code[0] && ` · ${code[1]}`}</h2>
          <p className="mt-1 text-sm">
            {code[3].map((c, i) => (c < 0 ? null : `${d.ages[i]}: ${rowOf(d, c) === OTHER ? "a smaller community" : `community ${c}`}`)).filter(Boolean).join(" · ")}
          </p>
          <p className="mt-1 text-xs text-ink2">An age group is missing when the code has no significant comorbidity pair in it.
            {code[2] && <> Closest MONDO disease by exact cross-reference: <a className="link" href={entityHref(code[2])}>{code[2]}</a>
              {pinned.has(code[2]) && <> <Pill tone="warn">pinned</Pill></>}. ICD-10 three-character codes are coarser than MONDO diseases.</>}</p>
        </section>
      )}

      {sel && (
        <section className="card mt-4 px-4 py-3" aria-label="Selected community" data-testid="community-detail">
          <h2 className="text-[15px] font-semibold">{rowName(d, sel)}</h2>
          <p className="mt-1 text-sm text-ink2">{fmt(sel.codes)} codes in total.
            {sel.id !== OTHER && <> Present in {sel.run} consecutive age {sel.run === 1 ? "group" : "groups"} at most{sel.trajectory
              ? `, so it counts as a population trajectory (≥ ${d.min_span}).` : `, below the ${d.min_span} needed to count as a population trajectory.`}</>}</p>
          {d.replication && sel.id !== OTHER && <CommunityReplication r={d.replication} id={sel.id} />}
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {members.map((m) => (
              <div key={m.age} className="rounded-lg border border-line p-3" data-age={d.ages[m.age]}>
                <h3 className="text-sm font-semibold">{d.ages[m.age]} <span className="font-normal text-ink2">· {m.staying.length + m.entering.length} codes,
                  {" "}{m.entering.length} entering</span></h3>
                {m.entering.length > 0 && <div className="mt-2 flex flex-wrap gap-1">
                  {m.entering.slice(0, 24).map((k) => <CodeChip key={k} d={d} k={k} on={k === selK} pinned={!!d.codes[k][2] && pinned.has(d.codes[k][2]!)} />)}
                  {m.entering.length > 24 && <span className="text-xs text-ink2">and {m.entering.length - 24} more (in the CSV)</span>}
                </div>}
              </div>
            ))}
          </div>
          {fl.length > 0 && <>
            <h3 className="mt-4 text-sm font-semibold">Codes moving between communities</h3>
            <ul className="mt-1 grid gap-x-6 text-sm sm:grid-cols-2">{fl.slice(0, 16).map((f) => <li key={`${f.age}-${f.from}-${f.to}`}>{flowText(f)}</li>)}</ul>
            {fl.length > 16 && <p className="mt-1 text-xs text-ink2">{fl.length - 16} smaller moves not listed.</p>}
          </>}
        </section>
      )}

      {d.replication && <SecondCountry r={d.replication} />}

      <section className="mt-5 max-w-3xl text-sm">
        <h2 className="text-[15px] font-semibold">How this was made</h2>
        <p className="mt-1 text-ink2">One network layer per age group. Two codes are linked in a layer when the pair is significantly more frequent than
          chance in that age group and in the overall backbone. The same code in consecutive age groups is coupled with weight
          ω = {d.omega} × the overlap of its partners. Communities come from Leiden on the whole stack. The number of communities
          depends on ω; the sensitivity table is in the report.</p>
        {Object.keys(d.not_run).length > 0 && <>
          <h3 className="mt-3 text-sm font-semibold">Not run</h3>
          <ul className="mt-1 list-disc pl-5 text-ink2">
            {d.not_run.sex_specific && <li>Sex-specific networks: {d.not_run.sex_specific}.</li>}
            {d.not_run.genetic && <li>Genetic share of each community: {d.not_run.genetic}.</li>}
          </ul>
        </>}
      </section>
    </div>
  );
}

const share = (x: number | null) => (x == null ? "not available" : pct(x));

/** One community against the second country. The wording never says more than the test: a community that is not
 *  reproduced is "not above the reference", and one with too few listed pairs is untested, not failed. */
function CommunityReplication({ r, id }: { r: LifecourseReplication; id: number }) {
  const row = r.by_community[String(id)];
  if (!row) return null;
  const [listed, reproduced, status, strict] = row;
  return (
    <p className="mt-2 text-sm" data-testid="community-replication" data-status={status}>
      <span className="font-medium">In {r.country}: </span>
      {status === "not_testable"
        ? <>not tested. Only {fmt(listed)} of its code pairs are listed in the {r.country} table; {r.communities.min_listed} are needed.</>
        : <>{fmt(reproduced)} of {fmt(listed)} listed code pairs are also raised there.{" "}
          {status === "reproduced"
            ? <><Pill>reproduced</Pill> {strict ? "It also passes the stricter test." : "It does not pass the stricter test among pairs that are significant in Austria."}</>
            : <><Pill tone="warn">not above the reference</Pill> Its pairs are not reproduced more often than pairs of codes that never share a community.</>}</>}
    </p>
  );
}

function SecondCountry({ r }: { r: LifecourseReplication }) {
  const p = r.pairs, c = r.communities;
  return (
    <section className="mt-5 max-w-3xl text-sm" aria-labelledby="second-country-h" data-testid="second-country">
      <h2 id="second-country-h" className="text-[15px] font-semibold">Seen in a second country?</h2>
      <p className="mt-1 text-ink2">The pairs behind this view were checked against one published table from {r.country} ({r.source}).
        Of {fmt(p.austrian)} significant pairs here, {fmt(p.listed)} are listed in that table and {fmt(p.reproduced)} of those
        ({share(p.share)}) are also raised there. Of {c.testable} communities with enough listed pairs to test (out of {c.all}),
        {" "}{c.reproduced} are reproduced, and {c.reproduced_strict} pass a stricter test. Select a community to see its own result.</p>
      <h3 className="mt-3 text-sm font-semibold">Read this with care</h3>
      <ul className="mt-1 list-disc pl-5 text-ink2">
        <li>{share(p.not_listed_share)} of the pairs are not listed in the {r.country} table at all, so they are untested, not confirmed.</li>
        <li>The comparison rate is high: {share(p.comparison_share)} of listed {r.country} pairs over the same codes that are not pairs here
          are raised too{p.odds_ratio != null && <> (odds ratio {p.odds_ratio})</>}.</li>
        <li>The age groups themselves are not tested: the {r.country} table has no age strata.</li>
        <li>The two statistics differ: a pooled odds ratio here, a directed relative risk there.</li>
        <li>It is one country.</li>
      </ul>
      {r.not_done.length > 0 && <p className="mt-2 text-ink2">Not done: {r.not_done.join("; ")}.</p>}
    </section>
  );
}

/** useAsync cannot tell "loading" from "resolved to null", so the absent case is resolved here. */
function LoadOrAbsent() {
  const [absent, setAbsent] = useState(false);
  useEffect(() => { let live = true; v3Lifecourse().then((v) => { if (live && v === null) setAbsent(true); }).catch(() => undefined); return () => { live = false; }; }, []);
  if (!absent) return <Loading what="life-course view" />;
  return (
    <div className="mx-auto max-w-3xl px-4 py-8" data-ready="1">
      <h1 className="text-2xl font-semibold tracking-tight">Life-course comorbidity</h1>
      <div className="mt-4"><Empty>This data bundle has no life-course file. It is written by <code>make web</code> from
        {" "}<code>reports/v3/trajectory_communities.parquet</code>.</Empty></div>
    </div>
  );
}
