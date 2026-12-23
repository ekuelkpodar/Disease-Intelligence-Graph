// Known-answer tests of src/lib/comparison.ts (no browser, no bundle). The cases in tests/fixtures/comparison_cases.json
// are the ones tests/test_comparison_v4.py runs against dig/multiplex/comparison.py, so the two implementations are
// held to the same answers. The layer cases below repeat the toy layers of that Python file.
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { bound, checkWeights, comparePairV2, fuseMeasured, fusedNeighboursV2, headline, measure, normalise, orderingDigest, statements,
  type LayerV2, type PairsFile } from "../src/lib/comparison";
import { comparePair } from "../src/lib/multiplex";

const CASES = JSON.parse(readFileSync(fileURLToPath(new URL("../../tests/fixtures/comparison_cases.json", import.meta.url)), "utf8"));
const FIX = (n: string) => JSON.parse(readFileSync(fileURLToPath(new URL(`./fixtures/${n}`, import.meta.url)), "utf8"));
const close = (a: number | null, b: number | null) => (a === null || b === null ? expect(a).toBe(b) : expect(a).toBeCloseTo(b, 9));

for (const c of CASES.fuse) {
  test(`shared fusion case: ${c.name}`, () => {
    const f = fuseMeasured(c.parts, c.weights, c.classes);
    close(f.score, c.score);
    expect(f.coverage ?? 0).toBeCloseTo(c.coverage, 9);
    expect(Object.entries(f.contributions).filter(([, v]) => v !== null).map(([k]) => k)).toEqual(c.included);
    expect(f.exclusions.map((e) => e.layer)).toEqual(c.excluded);
  });
}
for (const c of CASES.statements) {
  test(`shared statement case: ${c.name}`, () => {
    const s = statements(fuseMeasured(c.parts, {}, c.classes));
    expect(s.biological).toBe(c.biological);
    expect(s.disagreement !== null).toBe(c.disagreement);
    expect(s.research_only).toContain("Research use only");
  });
}

test("the required known answer: weights 2, 1, 1 with 0.8, a measured zero and a missing layer", () => {
  const f = fuseMeasured({ x: { measurement: "exact", score: 0.8 }, y: { measurement: "exact", score: 0 }, z: { measurement: "absent_input", score: null } }, { x: 2, y: 1, z: 1 });
  expect(f.score).toBeCloseTo(1.6 / 3, 12);
  expect(f.coverage).toBeCloseTo(0.75, 12);
  const none = fuseMeasured({ z: { measurement: "absent_input", score: null } }, {});
  expect(none.score).toBeNull();
  expect(none.coverage).toBe(0);
});

test("invalid weights are refused", () => {
  for (const w of [-1, NaN, Infinity, "2", null, true, undefined]) expect(() => checkWeights({ x: w })).toThrow(/finite number/);
  expect(() => fuseMeasured({ x: { measurement: "exact", score: 0.5 } }, { x: -0.5 })).toThrow();
});

// Six diseases d0..d5. A layer with top-1 lists, as in tests/test_comparison_v4.py::_edge_layers.
const N = 6, DIGEST = "d".repeat(64);
function layer(key: string, edges: [number, number, number][], extra: Partial<LayerV2> = {}): LayerV2 {
  const nbr = Array(N).fill(-1), raw = Array(N).fill(0), has = Array(N).fill("0");
  for (const [a, b, w] of edges) for (const [x, y] of [[a, b], [b, a]]) { has[x] = "1"; if (w > raw[x] || nbr[x] < 0) { nbr[x] = y; raw[x] = w; } }
  const kept = [...new Set(nbr.map((j, i) => (j < 0 ? null : raw[i])).filter((v) => v !== null))] as number[];
  const stored = new Map<string, number>();
  nbr.forEach((j, i) => { if (j >= 0) stored.set([Math.min(i, j), Math.max(i, j)].join(), raw[i]); });
  const vals = [...stored.values()].sort((a, b) => a - b);
  void kept;
  const norm = nbr.map((j, i) => (j < 0 ? 0 : vals.filter((v) => v <= raw[i]).length / vals.length));
  return { schema: "dig-layer/2", ids_digest: DIGEST, key, label: key, evidence: "curated", k: 1, has: has.join(""), nbr, raw, norm, absent_means: "unknown", ...extra };
}
function table(key: string, edges: [number, number, number][], outside: "zero" | "below_cutoff", cutoff: number): PairsFile {
  const indptr = [0], nbr: number[] = [], w: number[] = [];
  for (let i = 0; i < N; i++) { for (const e of edges.filter((x) => x[0] === i).sort((x, y) => x[1] - y[1])) { nbr.push(e[1]); w.push(e[2]); } indptr.push(nbr.length); }
  return { schema: "dig-pairs/1", ids_digest: DIGEST, key, kind: "table", outside_table: outside, cutoff, indptr, nbr, w };
}
const E: [number, number, number][] = [[0, 1, 3], [0, 2, 1], [2, 4, 2]];
const EC: [number, number, number][] = [[0, 1, 0.9], [0, 2, 0.4], [2, 4, 0.6]];

test("pair tables: a value beyond top-k, a measured zero, below the cut-off, unknown coverage, and nothing to recompute with", () => {
  const count = layer("genes", E, { outside_table: "zero", cutoff: 1 }), pc = table("genes", E, "zero", 1);
  const far = measure(count, pc, 0, 2, DIGEST);                        // in the table, in neither top-1 list
  expect(far).toMatchObject({ measurement: "exact", raw: 1, retained: false });
  expect(far.score).toBeCloseTo(normalise(count, 1), 12);
  expect(far.reason).toContain("full pair table");
  expect(measure(count, pc, 1, 4, DIGEST)).toMatchObject({ measurement: "exact", raw: 0, score: 0, retained: false });
  const cos = layer("pathways", EC, { outside_table: "below_cutoff", cutoff: 0.3 });
  expect(measure(cos, table("pathways", EC, "below_cutoff", 0.3), 1, 4, DIGEST)).toMatchObject({ measurement: "below_cutoff", raw: null, score: 0, bound: 0.3 });
  expect(measure(count, pc, 0, 3, DIGEST)).toMatchObject({ measurement: "unknown", coverage_b: "unknown", score: null });
  const cut = measure(cos, null, 1, 4, DIGEST);                         // the pair file was not loaded: the value is not known
  expect(cut).toMatchObject({ measurement: "not_computed", score: null, raw: null });
  expect(cut.bound).toBeCloseTo(0.6, 12);
  expect(bound(cos, 1, 4)).toBeCloseTo(0.6, 12);
  expect(comparePair([cos], 1, 4, { pathways: 1 }).fused.score).toBe(0);           // what dig-fusion/1 did with it
});

test("symmetry: measure(i, j) and measure(j, i) agree apart from which side is a and which is b", () => {
  const count = layer("genes", E, { outside_table: "zero", cutoff: 1 }), pc = table("genes", E, "zero", 1);
  for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
    if (i === j) continue;
    const x = measure(count, pc, i, j, DIGEST), y = measure(count, pc, j, i, DIGEST);
    expect({ ...x, coverage_a: y.coverage_a, coverage_b: y.coverage_b }).toEqual(y);
    expect([x.coverage_a, x.coverage_b]).toEqual([y.coverage_b, y.coverage_a]);
  }
});

test("ordering: a layer or pair file built on another disease list is refused; a legacy file loads and says so", () => {
  const count = layer("genes", E, { outside_table: "zero", cutoff: 1 }), pc = table("genes", E, "zero", 1);
  expect(measure(count, pc, 0, 1, "e".repeat(64))).toMatchObject({ measurement: "incompatible_version", score: null });
  const other = { ...pc, ids_digest: "e".repeat(64) };
  const m = measure(count, other, 1, 4, DIGEST);
  expect(m.measurement).toBe("not_computed");
  expect(m.reason).toContain("another disease list");
  expect(measure(count, null, -1, 2, DIGEST).measurement).toBe("unmapped");
  const legacy: LayerV2 = { key: "genes", label: "genes", evidence: "curated", k: 1, has: count.has, nbr: count.nbr, raw: count.raw, norm: count.norm };
  expect(measure(legacy, null, 0, 1, DIGEST)).toMatchObject({ measurement: "exact", retained: true });       // stored pairs still read
  expect(measure(legacy, null, 1, 4, DIGEST).measurement).toBe("not_computed");
  expect(measure(legacy, null, 0, 3, DIGEST).measurement).toBe("unknown");
  const inp = { ids: ["d0", "d1", "d2", "d3", "d4", "d5"], names: [], digest: DIGEST, pairsOf: () => null };
  const c = comparePairV2([legacy], inp, 0, 1, {});
  expect(c.layers[0].ordering_verified).toBe(false);
  expect(headline(c).limitation).toContain("no ordering digest");
});

test("the synthetic fixture: ontology pairs outside both top-1 lists are recomputed exactly from the shipped sets", () => {
  const onto = FIX("v4__layers__ontology.json") as LayerV2, sets = FIX("v4__pairs__ontology.json") as PairsFile, d = FIX("v4__diseases.json");
  expect(sets.kind).toBe("sets");
  expect(onto.ids_digest).toBe(d.ids_digest);
  let beyond = 0;
  for (let i = 0; i < d.ids.length; i++) for (let j = i + 1; j < d.ids.length; j++) {
    const m = measure(onto, sets, i, j, d.ids_digest);
    expect(m.measurement).toBe("exact");
    const same = d.cat[i] === d.cat[j];
    expect(m.raw).toBeCloseTo(same ? 0.5 : 0, 4);             // {self, group, root}: 2 shared of 4 in a group; 1 shared (< min 2) outside it
    if (!m.retained && same) beyond++;
    expect(measure(onto, null, i, j, d.ids_digest).measurement).toBe(m.retained ? "exact" : "not_computed");
  }
  expect(beyond).toBeGreaterThan(0);
});

test("percentiles recomputed in the browser equal the ones Python wrote into every fixture layer", () => {
  for (const k of ["semantic_fixture", "ontology", "genes", "phenotypes"]) {
    const la = FIX(`v4__layers__${k}.json`) as LayerV2;
    // Raw values ship rounded to 4 decimals, so two entries that differed in the 5th are tied here: the browser's
    // percentile can sit one stored pair (two entries when the pair is mutual) above Python's: large in this tiny fixture, a few millionths per tie in the real layers.
    const slots = la.nbr.filter((j) => j >= 0).length;
    la.nbr.forEach((j, n) => { if (j >= 0) expect(Math.abs(normalise(la, la.raw[n]) - la.norm[n]), `${k} slot ${n}`).toBeLessThanOrEqual(2 / slots + 1e-4); });
  }
});

test("the whole pair: export record, sensitivity against dig-fusion/1, neighbours, and the digest of the fixture ids", async () => {
  const d = FIX("v4__diseases.json");
  expect(await orderingDigest(d.ids)).toBe(d.ids_digest);
  const keys = ["semantic_fixture", "ontology", "genes", "phenotypes"];
  const layers = keys.map((k) => FIX(`v4__layers__${k}.json`) as LayerV2);
  const files: Record<string, PairsFile> = Object.fromEntries(["ontology", "genes", "phenotypes"].map((k) => [k, FIX(`v4__pairs__${k}.json`)]));
  const inp = { ids: d.ids, names: d.names, digest: d.ids_digest, pairsOf: (k: string) => files[k] ?? null };
  const c = comparePairV2(layers, inp, 0, 1, { genes: 2 });
  expect(c).toMatchObject({ schema: "dig-comparison-export/1", method: "dig-comparison/2", a: { id: d.ids[0] }, b: { id: d.ids[1] } });
  expect(c.weights_are).toContain("exploratory");
  const g = c.layers.find((r) => r.key === "genes")!;
  expect(g).toMatchObject({ measurement: "exact", class: "biological", weight: 2, included: true, top_k: 5, full_pair_table: true, ordering_verified: true });
  expect(c.layers.find((r) => r.key === "phenotypes")).toMatchObject({ measurement: "unknown", included: false, contribution: null });
  expect(c.result.exclusions.map((e) => e.layer)).toContain("phenotypes");
  expect(c.sensitivity.legacy_method).toBe("dig-fusion/1");
  expect(JSON.parse(JSON.stringify(c))).toEqual(c);                    // plain JSON
  expect(comparePairV2(layers, inp, 1, 0, { genes: 2 }).result.score).toBeCloseTo(c.result.score!, 12);
  const nb = fusedNeighboursV2(layers, inp, 0, {}, 50);
  expect(nb.length).toBeGreaterThan(0);
  for (const r of nb) { expect(r.score).not.toBeNull(); expect(r.coverage).toBeGreaterThan(0); }
});
