// "Why is this connected?" Drug (or gene) -> interactome path -> disease gene -> disease, left to right.
// Every hop states its evidence type (shape + line style + words), its source and its score.
import { useMemo } from "react";
import { entity, interactome, vocab, type Direction, type Drug, type SignedChain } from "../lib/data";
import { diseaseGeneBasis } from "../lib/genes";
import { topPaths } from "../lib/paths";
import { entityHref } from "../lib/router";
import { EVIDENCE_STYLE, INK, INK2 } from "../lib/style";
import { DirectionBadge } from "./Direction";
import { Metric } from "./Metric";
import { Empty, Loading, Panel, ShapeIcon, useAsync } from "./ui";

interface HopView { ev: keyof typeof EVIDENCE_STYLE | "inherited"; label: string; source: string; score?: number }

interface Props { from: string; fromKind: "drug" | "gene"; disease: string; k?: number; direction?: Direction | null; signed?: SignedChain[]; validated?: boolean | null }

export function PathExplainer(p: Props) {
  return (
    <div className="space-y-3">
      {p.direction && <SignedPaths direction={p.direction} chains={p.signed ?? []} validated={p.validated} />}
      <NetworkPaths {...p} />
    </div>
  );
}

const SIGN = (s: number) => (s > 0 ? "activates" : "inhibits");

// v3: the signed evidence chain behind the direction label (SIGNOR causal edges, drug action from ChEMBL).
function SignedPaths({ direction, chains, validated }: { direction: Direction; chains: SignedChain[]; validated?: boolean | null }) {
  return (
    <Panel title={<>Direction on signed paths <DirectionBadge d={direction} /></>}
      subtitle={<>Drug action (ChEMBL) propagated along signed, directed SIGNOR edges (≤ 3 steps) to genes whose
        genetic risk direction is known (GWAS × QTL colocalisation, LoF burden). A computational label, not a clinical judgement.
        Signed edges: <a className="link" href="https://signor.uniroma2.it/">SIGNOR</a>, <a className="link" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.
        {validated === false && <> <b>Exploratory:</b> in validation these labels did not predict new indications, contraindications or adverse events.</>}</>}>
      {chains.length ? (
        <ol className="space-y-2 px-4 py-3 text-xs">
          {chains.map((c) => {
            const end = c.path.reduce((a, x) => a * x[2], 1);
            return (
              <li key={c.gene}>
                <div className="flex flex-wrap items-center gap-1">
                  {c.path.map(([id, sym, s], i) => (
                    <span key={id + i} className="inline-flex items-center gap-1">
                      {i > 0 && <span className={s > 0 ? "text-emerald-800" : "text-rose-800"}>—{SIGN(s)}→</span>}
                      {i === 0 && <span className="text-ink2">drug {SIGN(s)}</span>}
                      <a className="link" href={entityHref(id)}>{sym}</a>
                    </span>
                  ))}
                </div>
                <div className="mt-0.5 text-ink2">
                  net effect: {c.symbol} activity {end > 0 ? "up" : "down"}; higher {c.symbol} activity {c.risk > 0 ? "raises" : "lowers"} disease risk
                  {" ⇒ "}{end * c.risk < 0 ? "protective" : "risk-increasing"}
                </div>
              </li>
            );
          })}
        </ol>
      ) : <p className="px-4 py-3 text-xs text-ink2">No signed path from the drug's targets reaches a gene with a known genetic risk direction.</p>}
    </Panel>
  );
}

function NetworkPaths({ from, fromKind, disease, k = 3 }: Props) {
  const { data, error } = useAsync(() => Promise.all([
    interactome(), entity("disease", disease), vocab(),
    fromKind === "drug" ? entity("drug", from) : Promise.resolve(null as Drug | null),
    fromKind === "gene" ? entity("gene", from) : Promise.resolve(null),
  ]), [from, disease]);

  const view = useMemo(() => {
    if (!data) return null;
    const [I, d, v, drug, gene] = data;
    const dg = diseaseGeneBasis(d, v.l2gMin);
    const targets = drug ? drug.targets.filter((t) => I.index.has(t[0])) : [];
    const sources = drug ? targets.map((t) => I.index.get(t[0])!) : gene && I.index.has(gene.id) ? [I.index.get(gene.id)!] : [];
    const ends = [...dg.keys()].filter((g) => I.index.has(g)).map((g) => I.index.get(g)!);
    const paths = topPaths(I, sources, ends, k);
    const moa = new Map(targets.map((t) => [t[0], t[6] as string | null]));
    const rows = paths.map((p) => {
      const ids = p.nodes.map((n) => I.ids[n]);
      const syms = p.nodes.map((n) => I.symbols[n]);
      const hops: HopView[] = [];
      if (drug) hops.push({ ev: "curated", label: moa.get(ids[0]) || "drug target", source: "Open Targets / ChEMBL mechanism" });
      p.hops.forEach((h) => hops.push({ ev: "statistical", label: "protein interaction", source: "STRING 12.5 physical", score: h.score }));
      const b = dg.get(ids[ids.length - 1])!;
      hops.push(b.basis === "c" ? { ev: "curated", label: "causal gene", source: "OMIM / Orphanet / ClinGen / GenCC" }
        : b.basis === "g" ? { ev: "statistical", label: "GWAS locus", source: "Open Targets L2G", score: b.l2g ?? undefined }
        : { ev: "inherited", label: "gene of a subclass", source: "MONDO hierarchy (curated or GWAS gene of a more specific disease)" });
      const nodes = [...(drug ? [{ id: drug.id, label: drug.name, kind: "drug" }] : []),
        ...ids.map((id, i) => ({ id, label: syms[i], kind: i === ids.length - 1 ? "disease gene" : i === 0 ? (drug ? "target" : "gene") : "interactor" })),
        { id: d.id, label: d.name, kind: "disease" }];
      return { nodes, hops, mean: p.meanScore };
    });
    return { rows, d, drug, gene, nSources: sources.length, nEnds: ends.length };
  }, [data, k]);

  if (error) return <Empty>Could not compute paths: {String(error)}</Empty>;
  if (!view) return <Loading what="the protein interactome" hint="about 1 MB, loaded once" />;
  const title = `${view.drug?.name ?? view.gene?.symbol ?? from} → ${view.d.name}`;
  if (!view.nSources) return <Empty>{view.drug ? "None of this drug's targets are in the protein interactome" : "This gene is not in the protein interactome"}, so no network path can be drawn.</Empty>;
  if (!view.rows.length) return <Empty>No path within 6 interaction steps to any of the {view.nEnds} disease genes.</Empty>;

  const COLW = 150, ROWH = 74, maxN = Math.max(...view.rows.map((r) => r.nodes.length));
  const W = maxN * COLW, H = view.rows.length * ROWH + 16;
  return (
    <Panel title={<>Why is {title} connected?</>} name={`why_${from}_${disease.replace(":", "_")}`} svg
      subtitle={<>Top {view.rows.length} shortest routes through the protein interaction network, ranked by mean STRING score.
        A path shows proximity, not mechanism or direction of effect.</>}>
      <div className="overflow-x-auto p-3">
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-labelledby="why-desc" className="max-w-none">
          <desc id="why-desc">Paths from {title}, described in the list below.</desc>
          {view.rows.map((r, ri) => {
            const y = 20 + ri * ROWH;
            const xs = r.nodes.map((_, i) => 70 + i * COLW);
            return (
              <g key={ri}>
                {r.hops.map((h, i) => {
                  const st = h.ev === "inherited" ? { dash: "2 2", shape: "ring" as const } : EVIDENCE_STYLE[h.ev];
                  const mid = (xs[i] + xs[i + 1]) / 2;
                  return (
                    <g key={i}>
                      <line x1={xs[i] + 8} x2={xs[i + 1] - 8} y1={y} y2={y} stroke={INK2} strokeWidth={2} strokeDasharray={st.dash || undefined} />
                      <text x={mid} y={y + 16} fontSize={10} fill={INK2} textAnchor="middle">
                        {h.label.length > 26 ? h.label.slice(0, 25) + "…" : h.label}{h.score !== undefined ? ` ${h.score.toFixed(2)}` : ""}
                      </text>
                    </g>
                  );
                })}
                {r.nodes.map((n, i) => (
                  <g key={i}>
                    <circle cx={xs[i]} cy={y} r={7} fill={n.kind === "drug" ? "#00b894" : n.kind === "disease" ? INK : n.kind === "disease gene" ? "#f47230" : "#257de0"} />
                    <text x={xs[i]} y={y - 12} fontSize={11.5} fontWeight={n.kind === "drug" || n.kind === "disease" ? 600 : 500} fill={INK} textAnchor="middle">
                      {n.label.length > 20 ? n.label.slice(0, 19) + "…" : n.label}
                    </text>
                    <text x={xs[i]} y={y + 30} fontSize={9.5} fill={INK2} textAnchor="middle">{n.kind}</text>
                  </g>
                ))}
              </g>
            );
          })}
        </svg>
      </div>
      <ol className="space-y-2 border-t border-line px-4 py-3 text-xs">
        {view.rows.map((r, ri) => (
          <li key={ri}>
            <span className="font-medium">Route {ri + 1}</span> <span className="text-ink2">(mean STRING score {r.mean.toFixed(2)})</span>
            <ol className="ml-4 mt-1 list-none space-y-0.5">
              {r.hops.map((h, i) => (
                <li key={i} className="flex flex-wrap items-center gap-1.5">
                  <a className="link" href={entityHref(r.nodes[i].id)}>{r.nodes[i].label}</a>
                  <span aria-hidden>→</span>
                  <a className="link" href={entityHref(r.nodes[i + 1].id)}>{r.nodes[i + 1].label}</a>
                  <span className="text-ink2">· {h.label}</span>
                  {h.ev === "inherited" ? <span className="text-ink2">· inherited</span>
                    : <span className="inline-flex items-center gap-1 text-ink2">· <ShapeIcon shape={EVIDENCE_STYLE[h.ev].shape} size={8} />{EVIDENCE_STYLE[h.ev].label}</span>}
                  <span className="text-ink2">· {h.source}</span>
                  {h.score !== undefined && (h.label === "GWAS locus"
                    ? <Metric k="l2g" value={h.score}><span className="text-ink2">· L2G {h.score.toFixed(2)}</span></Metric>
                    : <Metric k="string" value={h.score}><span className="text-ink2">· score {h.score.toFixed(2)}</span></Metric>)}
                </li>
              ))}
            </ol>
          </li>
        ))}
      </ol>
    </Panel>
  );
}
