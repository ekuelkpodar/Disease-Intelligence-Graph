// Compare 2-4 diseases (or 2-4 drugs) side by side. Separation (s_AB) is the core idea, so it comes first,
// with a plain reading of every pair and the GWAS-share caveat from reports/netsci/separation.md.
import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import { lazy, Suspense, useEffect, useMemo, type ReactNode } from "react";
import { Metric } from "../components/Metric";
import { SearchBox } from "../components/Search";
import { UpSet } from "../components/charts";
import { Empty, ErrorBox, Loading, Panel, Pill, useAsync } from "../components/ui";
import { anyEntity, interactome, sab, vocab, type Disease, type Drug } from "../lib/data";
import { diseaseGeneBasis, geneSymbols } from "../lib/genes";
import { entityHref, href, pageOf, setParams, useRoute } from "../lib/router";
import { CAT, divColor, fmt, pct } from "../lib/style";

const WhyRelated = lazy(() => import("../components/WhyRelated"));

const SigmaView = lazy(() => import("../components/SigmaView"));
const MAX = 4;

export default function Compare() {
  const { params } = useRoute();
  const ids = (params.get("ids") ?? "").split(",").filter(Boolean).slice(0, MAX);
  const kind = ids.length ? pageOf(ids[0]) : "disease";
  useEffect(() => { document.title = "Compare · Disease Intelligence Graph"; }, []);
  const add = (id: string) => setParams({ ids: [...new Set([...ids, id])].slice(0, MAX).join(",") }, false);
  const remove = (id: string) => setParams({ ids: ids.filter((x) => x !== id).join(",") || null }, false);
  const { data, error, retry } = useAsync(() => Promise.all(ids.map((i) => anyEntity(i))), [ids.join(",")]);
  const mixed = ids.some((i) => pageOf(i) !== kind) || !["disease", "drug"].includes(kind);
  return (
    <div className="page space-y-4 " data-ready={!ids.length || data ? "1" : undefined}>
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Compare</h1>
        <p className="mt-1 max-w-3xl text-sm text-ink2">Pick 2–4 diseases (or 2–4 drugs). Diseases are compared by how their gene modules sit in the protein
          network <span className="whitespace-nowrap">(<Metric k="sab">network separation</Metric>)</span>, and by the genes, drugs, symptoms and tissues they share.</p>
      </header>
      <div className="flex flex-wrap items-center gap-2">
        {ids.map((id, i) => {
          const e = data?.[i] as { name?: string; symbol?: string } | undefined;
          return (
            <span key={id} className="inline-flex items-center gap-1.5 rounded-full border border-line py-1 pl-2.5 pr-1 text-sm">
              <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: CAT[i] }} />
              <a className="hover:underline" href={entityHref(id)}>{e?.name ?? e?.symbol ?? id}</a>
              <button type="button" aria-label={`Remove ${e?.name ?? id}`} onClick={() => remove(id)}
                className="tap rounded-full px-1.5 text-ink2 hover:bg-panel hover:text-ink">×</button>
            </span>
          );
        })}
        {ids.length < MAX && <div className="w-full max-w-sm">
          <SearchBox onPick={(h) => add(h.id)} kinds={ids.length ? [kind] : ["disease", "drug"]} label="Add to comparison"
            placeholder={ids.length ? `Add a ${kind}` : "Add a disease or drug"} /></div>}
      </div>
      {ids.length < 2 && <Empty action={<span className="text-sm">Examples:{" "}
        <a className="link" href={href("compare", null, { ids: "MONDO:0004979,MONDO:0005011" })}>asthma vs Crohn disease</a> ·{" "}
        <a className="link" href={href("compare", null, { ids: "MONDO:0004975,MONDO:0005180" })}>Alzheimer vs Parkinson</a> ·{" "}
        <a className="link" href={href("compare", null, { ids: "MONDO:0008383,MONDO:0005301,MONDO:0005011" })}>three autoimmune diseases</a></span>}>
        Add at least two {ids.length ? `${kind}s` : "diseases or drugs"} to compare.</Empty>}
      {mixed && ids.length > 1 && <Empty>Compare works on diseases or on drugs, not a mix. Remove one to continue.</Empty>}
      {error ? <ErrorBox error={error} retry={retry} what="one of the selected entities" /> : null}
      {ids.length === 2 && !mixed && kind === "disease" && (
        <Suspense fallback={<Loading what="the comparison" />}><WhyRelated a={ids[0]} b={ids[1]} defaultOpen={false} /></Suspense>
      )}
      {ids.length > 1 && !mixed && !data && !error && <Loading what="comparison" />}
      {ids.length > 1 && !mixed && data && (kind === "disease" ? <Diseases ds={data as Disease[]} /> : <Drugs ds={data as Drug[]} />)}
    </div>
  );
}

// ------------------------------------------------------------------ diseases
function Diseases({ ds }: { ds: Disease[] }) {
  const { data, error, retry } = useAsync(() => Promise.all([sab(), vocab()]), []);
  if (error) return <ErrorBox error={error} retry={retry} what="the separation matrix" />;
  if (!data) return <Loading what="separation matrix" />;
  const [S, v] = data;
  const sets = ds.map((d) => diseaseGeneBasis(d, v.l2gMin));
  const n = S.ids.length;
  const pair = (a: Disease, b: Disease) => {
    const i = S.pos.get(a.id), j = S.pos.get(b.id);
    return i === undefined || j === undefined ? null : S.S[i * n + j] / S.scale;
  };
  const pairs: [number, number][] = [];
  for (let i = 0; i < ds.length; i++) for (let j = i + 1; j < ds.length; j++) pairs.push([i, j]);
  const name = (i: number) => ds[i].name;
  return (
    <div className="space-y-4">
      <Panel title={<>Network separation <Metric k="sab" /></>} name="separation_matrix"
        subtitle="Negative = the two gene modules overlap in the protein network; positive = they sit apart (Menche et al., Science 2015)">
        <div className="grid gap-4 p-4 lg:grid-cols-[auto_1fr]">
          <table className="text-sm">
            <caption className="sr-only">Pairwise s_AB</caption>
            <thead><tr><th />{ds.map((d, j) => <th key={d.id} scope="col" className="px-2 pb-1 text-left text-xs font-medium"><Dot i={j} />{d.name}</th>)}</tr></thead>
            <tbody>{ds.map((a, i) => (
              <tr key={a.id}><th scope="row" className="pr-2 text-left text-xs font-medium"><Dot i={i} />{a.name}</th>
                {ds.map((b, j) => {
                  const s = i === j ? null : pair(a, b);
                  return <td key={b.id} className="px-2 py-1 text-center tabular" style={{ background: s === null ? undefined : divColor(s, 1) }}>
                    {i === j ? "—" : s === null ? <span className="text-ink2">n/a</span> : s.toFixed(2)}</td>;
                })}</tr>))}</tbody>
          </table>
          <ul className="space-y-1.5 text-sm">
            {pairs.map(([i, j]) => {
              const s = pair(ds[i], ds[j]);
              return <li key={`${i}${j}`}>{s === null
                ? <>{name(i)} / {name(j)}: <span className="text-ink2">not computed: s_AB needs both diseases to have {v.moduleRange[0]}–{v.moduleRange[1]} interactome genes.</span></>
                : <><b>{name(i)}</b> and <b>{name(j)}</b>: {s < 0 ? "modules overlap" : "modules are separated"} (<Metric k="sab" value={s}>s_AB = {s.toFixed(2)}</Metric>).</>}</li>;
            })}
            {ds.some((d) => (d.gwasFrac ?? 0) > 0.5) && (
              <li className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-950">
                {ds.filter((d) => (d.gwasFrac ?? 0) > 0.5).map((d) => `${d.name} (${pct(d.gwasFrac!)} GWAS genes)`).join(", ")}:
                GWAS-heavy gene sets contain pleiotropic genes, which make modules look closer than their biology may be
                (<Metric k="gwasFrac">see GWAS share</Metric>).</li>
            )}
          </ul>
        </div>
      </Panel>

      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title="Shared disease genes" name="upset_genes" svg
          subtitle="Curated causal + GWAS (L2G ≥ 0.5) genes, including those inherited from subtypes for module-tested diseases">
          <div className="p-3"><UpSet sets={ds.map((d, i) => ({ name: d.name, items: new Set(sets[i].keys()) }))} /></div>
          <SharedList title="Genes in two or more" ds={ds} items={sets.map((s, i) => [...s.keys()].map((g) => [g, geneSymbols(ds[i]).get(g) ?? g] as [string, string]))} />
        </Panel>
        <OverlapGraph ds={ds} sets={sets} />
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title="Shared approved drugs" subtitle="Treated-by edges (ChEMBL, Open Targets, drug labels)">
          <SharedList title="" ds={ds} items={ds.map((d) => d.drugs.approved.map((r) => [r[0], r[1]] as [string, string]))} empty="No approved drug is shared." />
        </Panel>
        <Panel title="Shared phenotypes" subtitle="HPO annotations (first 400 per disease)">
          <SharedList title="" ds={ds} items={ds.map((d) => d.phenotypes.filter((r) => r[2] === "HAS_PHENOTYPE").map((r) => [r[0], r[1]] as [string, string]))} empty="No phenotype is shared." />
        </Panel>
      </div>
      <TissueCompare ds={ds} tissues={v.tissues} />
    </div>
  );
}

const Dot = ({ i }: { i: number }) => <span className="mr-1 inline-block h-2 w-2 rounded-full align-middle" style={{ background: CAT[i] }} aria-hidden />;

function SharedList({ title, ds, items, empty = "Nothing shared." }: { title: string; ds: { name: string }[]; items: [string, string][][]; empty?: string }) {
  const shared = useMemo(() => {
    const m = new Map<string, { name: string; in: number[] }>();
    items.forEach((list, i) => list.forEach(([id, n]) => { const e = m.get(id) ?? { name: n, in: [] }; if (!e.in.includes(i)) e.in.push(i); m.set(id, e); }));
    return [...m.entries()].filter(([, e]) => e.in.length > 1).sort((a, b) => b[1].in.length - a[1].in.length || a[1].name.localeCompare(b[1].name));
  }, [items]);
  return (
    <div className="border-t border-line px-4 py-3">
      {title && <div className="mb-1 text-xs font-medium text-ink2">{title} ({shared.length})</div>}
      {shared.length ? <ul className="quiet-links flex max-h-64 flex-wrap gap-1.5 overflow-y-auto text-xs">
        {shared.map(([id, e]) => (
          <li key={id} className="inline-flex items-center gap-1 rounded border border-line px-1.5 py-0.5"
            title={`in ${e.in.map((i) => ds[i].name).join(", ")}`}>
            {e.in.map((i) => <Dot key={i} i={i} />)}<a className="link" href={entityHref(id)}>{e.name}</a></li>))}
      </ul> : <p className="text-sm text-ink2">{empty}</p>}
    </div>
  );
}

function OverlapGraph({ ds, sets }: { ds: Disease[]; sets: Map<string, unknown>[] }) {
  const { data: I, error: iError, retry: iRetry } = useAsync(interactome, []);
  const built = useMemo(() => {
    if (!I) return null;
    const member = new Map<string, number[]>();
    sets.forEach((s, i) => s.forEach((_, g) => { if (I.index.has(g)) member.set(g, [...(member.get(g) ?? []), i]); }));
    // progressive disclosure: shared genes first, then the best-connected of the rest, up to 160 nodes
    const ids = [...member.keys()];
    const idx = new Set(ids.map((g) => I.index.get(g)!));
    const deg = new Map<number, number>();
    for (let e = 0; e < I.edges.length; e += 2) {
      const a = I.edges[e], b = I.edges[e + 1];
      if (idx.has(a) && idx.has(b)) { deg.set(a, (deg.get(a) ?? 0) + 1); deg.set(b, (deg.get(b) ?? 0) + 1); }
    }
    const keep = ids.sort((a, b) => member.get(b)!.length - member.get(a)!.length || (deg.get(I.index.get(b)!) ?? 0) - (deg.get(I.index.get(a)!) ?? 0)).slice(0, 160);
    const ks = new Set(keep.map((g) => I.index.get(g)!));
    const g = new Graph({ type: "undirected" });
    keep.forEach((id, k) => { const m = member.get(id)!; const i = I.index.get(id)!;
      g.addNode(id, { label: I.symbols[i], color: m.length > 1 ? "#191919" : CAT[m[0]], size: 3 + Math.sqrt(deg.get(i) ?? 0) * 1.2,
        x: Math.cos(k * 2.4) * Math.sqrt(k + 1), y: Math.sin(k * 2.4) * Math.sqrt(k + 1) }); });
    for (let e = 0; e < I.edges.length; e += 2) {
      const a = I.edges[e], b = I.edges[e + 1];
      if (ks.has(a) && ks.has(b)) { const x = I.ids[a], y = I.ids[b]; if (!g.hasEdge(x, y)) g.addEdge(x, y, { size: 0.6 }); }
    }
    g.filterNodes((n) => g.degree(n) === 0 && member.get(n)!.length === 1).forEach((n) => g.dropNode(n));
    if (g.order > 1) forceAtlas2.assign(g, { iterations: 200, settings: { ...forceAtlas2.inferSettings(g), gravity: 1.2, scalingRatio: 6 } });
    return { g, total: ids.length };
  }, [I, sets]);
  if (iError) return <Panel title="Overlapping modules"><ErrorBox error={iError} retry={iRetry} what="the protein network" /></Panel>;
  if (!built) return <Panel title="Overlapping modules"><Loading what="interactome" /></Panel>;
  return (
    <Panel title="Overlapping modules" subtitle={<>{built.g.order} of {fmt(built.total)} genes (shared genes first; unconnected
      single-disease genes hidden) · black = shared by two or more</>}>
      <ul className="flex flex-wrap gap-3 px-4 pt-3 text-xs">{ds.map((d, i) => <li key={d.id}><Dot i={i} />{d.name} only</li>)}
        <li><span className="mr-1 inline-block h-2 w-2 rounded-full bg-ink align-middle" />shared</li></ul>
      <Suspense fallback={<Loading what="network view" />}><SigmaView graph={built.g} height={420} labelThreshold={6} /></Suspense>
    </Panel>
  );
}

function TissueCompare({ ds, tissues }: { ds: Disease[]; tissues: string[] }) {
  const have = ds.filter((d) => d.tissue);
  if (!have.length) return null;
  const order = tissues.map((t, i) => ({ t, i, s: Math.max(...have.map((d) => Math.abs(d.tissue!.z[i]))) })).sort((a, b) => b.s - a.s).slice(0, 24);
  const cell = 22, left = 200, top = 120;
  return (
    <Panel title={<>Tissue profiles <Metric k="tissueZ" /></>} name="tissue_compare" svg subtitle="Mean GTEx expression z of each disease's genes; the 24 tissues with the strongest signal">
      <div className="overflow-x-auto p-3">
        <svg viewBox={`0 0 ${left + order.length * cell + 10} ${top + have.length * cell + 10}`} className="block h-auto w-full min-w-[640px]" role="img" aria-label="Tissue heatmap">
          {order.map((o, c) => <text key={o.t} transform={`translate(${left + c * cell + cell / 2 + 3},${top - 6}) rotate(-60)`} fontSize={10} fill="#5c5c5c">{o.t}</text>)}
          {have.map((d, r) => (
            <g key={d.id}>
              <text x={left - 8} y={top + r * cell + cell - 7} fontSize={11} textAnchor="end">{d.name.length > 28 ? d.name.slice(0, 27) + "…" : d.name}</text>
              {order.map((o, c) => { const z = d.tissue!.z[o.i]; return (
                <rect key={o.t} x={left + c * cell} y={top + r * cell} width={cell - 2} height={cell - 2} fill={divColor(z, 1.2)}>
                  <title>{`${d.name} · ${o.t}: mean z ${z.toFixed(2)}`}</title></rect>); })}
            </g>
          ))}
        </svg>
      </div>
    </Panel>
  );
}

// ------------------------------------------------------------------ drugs
function Drugs({ ds }: { ds: Drug[] }) {
  const lists: [string, (d: Drug) => [string, string][], string][] = [
    ["Shared targets", (d) => d.targets.map((r) => [r[0], r[1]]), "Mechanism-of-action targets"],
    ["Shared approved indications", (d) => d.indications.approved.map((r) => [r[0], r[1]]), "Diseases both are approved for"],
    ["Shared proximal disease modules", (d) => d.proximity.filter((p) => p[2] <= -2).map((p) => [p[0], p[1]]), "Diseases both drugs sit close to (z ≤ −2)"],
  ];
  return (
    <div className="grid gap-4 xl:grid-cols-3">
      {lists.map(([t, f, note]) => <Panel key={t} title={t} subtitle={note}><SharedList title="" ds={ds} items={ds.map(f)} /></Panel>)}
      <Panel title="Side by side" className="xl:col-span-3">
        <div className="grid gap-3 p-4 md:grid-cols-2 xl:grid-cols-4">
          {ds.map((d, i) => (
            <div key={d.id} className="text-sm"><div className="font-medium"><Dot i={i} />{d.name}</div>
              <Row k="Type" v={d.type} /><Row k="Stage" v={d.stage?.toLowerCase().replace(/_/g, " ")} />
              <Row k="Targets" v={d.targets.map((t) => t[1]).join(", ") || "none"} />
              <Row k="Hypotheses" v={<>{d.hyps.length} {d.hyps.length > 0 && <Pill tone="warn">hypotheses only</Pill>}</>} />
            </div>))}
        </div>
      </Panel>
    </div>
  );
}
const Row = ({ k, v }: { k: string; v: ReactNode }) => <div className="mt-1 text-xs"><span className="text-ink2">{k}: </span>{v ?? "—"}</div>;
