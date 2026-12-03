"""v3 Phase 6: age-layered comorbidity network, communities across age layers, and which disease-disease layers are
redundant (structural reducibility).

6a  Age-layered multilayer network (after Dervić et al., npj Digit Med 2024, as far as pairwise strata allow).
    One layer per 10-year age group (8 layers). State node = (ICD-10 code, age group). Intra-layer edge = a comorbidity
    pair that is significant in that age group (v2: Mantel-Haenszel OR > 1, BH q < 0.01 within the age group) and is in
    the overall disparity backbone; weight = ln OR in that age group, scaled so every layer has mean weight 1.
    Inter-layer edge = the same code in consecutive age groups, weight = OMEGA x Jaccard index of the code's partner
    sets in the two layers (a code whose comorbidity partners persist is coupled strongly; one whose partners change
    completely is not coupled). NOT reproducible from public data: patient-level trajectories. The release has
    cross-sectional pair counts per stratum, so "A then B in the same patient" is never observed; the inter-layer
    links here are population-level persistence, not transitions.
6b  Communities: Leiden (modularity) on the supra-graph of state nodes. A code can sit in different communities at
    different ages, so communities overlap at the level of codes. A community spanning >= MIN_SPAN consecutive age
    layers is reported as a "population trajectory". Stability: adjusted Rand index over seeds; sensitivity to OMEGA.
    Sex-specific networks need the raw contingency tables (data/raw/austrian_comorbidity); the committed pair table
    pools sexes, so the sex-specific run is skipped, and reported as skipped, when the raw data is absent.
6c  Genetic vs non-genetic share per community: among a community's comorbidity edges whose two codes both have
    disease genes, the share with no shared gene and no module overlap (s_AB >= 0) on the CONSENSUS interactome
    (Phase 1). Needs the assembled graph; skipped, and reported as skipped, without it.
6d  Structural reducibility (De Domenico, Nicosia, Arenas, Latora, Nat Commun 6:6864, 2015) of DIG's disease-disease
    layers (the diseasome projections). Density matrix of a layer rho = L / tr(L), L = D - A (unweighted: the layers'
    weights are counts in some layers and cosines in others); Von Neumann entropy h = -tr(rho log2 rho);
    Jensen-Shannon distance between layers; agglomerative merging of the closest pair (aggregate = sum of adjacency);
    quality q(C) = 1 - mean_h(layers of C) / h(aggregate of all). Layers merged before q peaks are redundant; layers
    still separate at the peak add information.

Inputs that are committed (so 6a, 6b pooled and 6d run on a fresh clone): reports/v2/comorbidity_pairs.parquet,
reports/netsci/projection_*.parquet. Dense eigendecompositions: n = diseases present in >= MIN_LAYERS layers
(about 10,000 -> 0.8 GB per matrix, about half a minute each on 4 cores, 36 of them; LAPACK driver "evd": the default
"evr" takes many minutes on these Laplacians, whose eigenvalues are heavily clustered). Run: python -m dig.v3.trajectories
"""
from __future__ import annotations

import itertools
import json
import time
from collections import defaultdict

import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.linalg import eigvalsh

from ..config import FIGURES, PROCESSED, REPORTS
from ..eval.common import SEED, V3, write_json

AGES = ["0-9", "10-19", "20-29", "30-39", "40-49", "50-59", "60-69", "70-79"]
OMEGA = 1.0
OMEGAS = (0.25, 0.5, 1.0, 2.0)
SEEDS = 5
MIN_SPAN = 3
MIN_CODES = 3                 # communities with fewer distinct codes are not reported individually
LAYERS = ["genes", "gwas", "symptoms", "drugs", "pathways", "diagnostics", "epigenome"]
MIN_LAYER_DISEASES = 50       # same rule as dig/netsci/diseasome.py: smaller layers are not compared
MIN_LAYERS = 2                # a disease enters the reducibility universe when present in >= this many layers
SENSITIVITY_MIN_LAYERS = (3, 4)
PAIRS = REPORTS / "v2" / "comorbidity_pairs.parquet"
OUT_COMM = V3 / "trajectory_communities.parquet"


# ================================================================ 6d structural reducibility
def density_eigenvalues(A: sp.spmatrix | np.ndarray) -> np.ndarray:
    """Eigenvalues of rho = L / tr(L) for an undirected graph (they are >= 0 and sum to 1)."""
    A = np.asarray(A.todense() if sp.issparse(A) else A, dtype=np.float64)
    k = A.sum(1)
    if k.sum() <= 0:
        raise ValueError("layer has no edges")
    L = np.diag(k) - A
    L /= k.sum()
    return np.clip(eigvalsh(L, overwrite_a=True, check_finite=False, driver="evd"), 0, None)


def _entropy(lam: np.ndarray) -> float:
    lam = lam[lam > 1e-15]
    return float(-(lam * np.log2(lam)).sum())


def vn_entropy(A) -> float:
    """Von Neumann entropy (bits) of a graph. Known answer: the complete graph K_n has h = log2(n - 1)."""
    return _entropy(density_eigenvalues(A))


def _rho(A) -> np.ndarray:
    A = np.asarray(A.todense() if sp.issparse(A) else A, dtype=np.float64)
    k = A.sum(1)
    return (np.diag(k) - A) / k.sum()


def js_distance(A, B, hA: float | None = None, hB: float | None = None) -> float:
    """Jensen-Shannon distance sqrt(h((rhoA + rhoB) / 2) - (hA + hB) / 2); 0 for identical layers, 1 for layers
    with disjoint support."""
    hA = vn_entropy(A) if hA is None else hA
    hB = vn_entropy(B) if hB is None else hB
    M = (_rho(A) + _rho(B)) / 2
    hM = _entropy(np.clip(eigvalsh(M, overwrite_a=True, check_finite=False, driver="evd"), 0, None))
    return float(np.sqrt(max(hM - (hA + hB) / 2, 0.0)))


def reducibility(layers: dict[str, sp.spmatrix | np.ndarray], log: bool = False) -> dict:
    """Agglomerative layer merging. Returns the Jensen-Shannon distance matrix, the merge steps, q per number of
    layers, and the best configuration (largest q; ties go to fewer layers)."""
    names = list(layers)
    cur = {(n,): sp.csr_matrix(layers[n], dtype=np.float64) for n in names}
    h = {k: vn_entropy(v) for k, v in cur.items()}
    total = None
    for v in cur.values():
        total = v if total is None else total + v
    h_all = vn_entropy(total)
    dist = {}
    keys = list(cur)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            dist[(a, b)] = js_distance(cur[a], cur[b], h[a], h[b])
            if log:
                print(f"  JSD {a[0]} | {b[0]}: {dist[(a, b)]:.4f}", flush=True)
    first = {f"{a[0]}|{b[0]}": d for (a, b), d in dist.items()}

    def q() -> float:
        return float(1 - np.mean([h[k] for k in cur]) / h_all) if h_all > 0 else 0.0
    steps = [{"n_layers": len(cur), "q": q(), "layers": [list(k) for k in cur], "merged": None, "distance": None}]
    while len(cur) > 1:
        (a, b), d = min(dist.items(), key=lambda kv: (kv[1], kv[0]))
        new = tuple(sorted(a + b, key=names.index))
        cur[new] = cur.pop(a) + cur.pop(b)
        h[new] = vn_entropy(cur[new])
        dist = {k: v for k, v in dist.items() if a not in k and b not in k}
        for o, mat in cur.items():
            if o != new:
                dist[(o, new)] = js_distance(mat, cur[new], h[o], h[new])
        steps.append({"n_layers": len(cur), "q": q(), "layers": [list(k) for k in cur], "merged": [list(a), list(b)], "distance": d})
        if log:
            print(f"  merged {'+'.join(a)} with {'+'.join(b)} at {d:.4f}; q = {steps[-1]['q']:.4f}", flush=True)
    best = max(steps, key=lambda s: (round(s["q"], 9), -s["n_layers"]))
    return {"layers": names, "entropy": {n: h[(n,)] for n in names}, "entropy_aggregate": h_all, "js_distance": first,
            "steps": steps, "best_n_layers": best["n_layers"], "best_q": best["q"], "best_layers": best["layers"],
            "redundant_groups": [g for g in best["layers"] if len(g) > 1]}


def projection_layers(min_layers: int = MIN_LAYERS) -> tuple[list[str], dict[str, sp.csr_matrix], dict]:
    """The diseasome projections as unweighted adjacency matrices on the diseases present in >= min_layers layers."""
    proj, small = {}, []
    for k in LAYERS:
        f = REPORTS / "netsci" / f"projection_{k}.parquet"
        if not f.exists():
            continue
        df = pl.read_parquet(f, columns=["a", "b"])
        if df.height == 0 or len(set(df["a"]) | set(df["b"])) < MIN_LAYER_DISEASES:
            small.append(k)
            continue
        proj[k] = df
    count: dict[str, int] = defaultdict(int)
    for df in proj.values():
        for d in set(df["a"]) | set(df["b"]):
            count[d] += 1
    universe = sorted(d for d, n in count.items() if n >= min_layers)
    idx = {d: i for i, d in enumerate(universe)}
    out, info = {}, {}
    for k, df in proj.items():
        e = [(idx[a], idx[b]) for a, b in df.iter_rows() if a in idx and b in idx and a != b]
        if not e:
            continue
        i, j = np.array(e).T
        A = sp.coo_matrix((np.ones(len(i)), (i, j)), shape=(len(universe),) * 2).tocsr()
        A = ((A + A.T) > 0).astype(np.float64)
        out[k] = A
        info[k] = {"edges": int(A.nnz // 2), "diseases_with_a_link": int((np.asarray(A.sum(1)).ravel() > 0).sum())}
    return universe, out, {"layers": info, "too_small": small, "diseases": len(universe), "min_layers": min_layers}


# ================================================================ 6a age-layered network
def age_layers(i: np.ndarray, j: np.ndarray, age_or: np.ndarray, age_sig: np.ndarray, keep: np.ndarray | None = None
               ) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Per age group: (code index i, code index j, weight) for pairs significant in that age group (and in `keep`).
    Weight = ln OR in the age group, scaled to mean 1 within the layer."""
    out = []
    for a in range(age_sig.shape[1]):
        m = age_sig[:, a] & np.isfinite(age_or[:, a]) & (age_or[:, a] > 1)
        if keep is not None:
            m &= keep
        w = np.log(age_or[m, a])
        out.append((i[m], j[m], w / w.mean() if len(w) else w))
    return out


def coupling(layers: list[tuple[np.ndarray, np.ndarray, np.ndarray]], n: int, omega: float = OMEGA
             ) -> list[tuple[int, int, float]]:
    """(code, lower age layer, weight) for each code present in two consecutive layers: omega x Jaccard of its
    partner sets. Codes whose partners are disjoint get no inter-layer link."""
    nb = []
    for i, j, _ in layers:
        s: dict[int, set[int]] = defaultdict(set)
        for a, b in zip(i.tolist(), j.tolist(), strict=True):
            s[a].add(b)
            s[b].add(a)
        nb.append(s)
    out = []
    for a in range(len(layers) - 1):
        for c in nb[a].keys() & nb[a + 1].keys():
            jac = len(nb[a][c] & nb[a + 1][c]) / len(nb[a][c] | nb[a + 1][c])
            if jac > 0:
                out.append((c, a, omega * jac))
    return out


def supra_graph(layers, n: int, omega: float = OMEGA):
    """State nodes (code, age) that have at least one intra-layer edge; returns (states, edges, weights)."""
    states: dict[tuple[int, int], int] = {}

    def sid(c: int, a: int) -> int:
        if (c, a) not in states:
            states[(c, a)] = len(states)
        return states[(c, a)]
    edges, weights = [], []
    for a, (i, j, w) in enumerate(layers):
        for x, y, v in zip(i.tolist(), j.tolist(), w.tolist(), strict=True):
            edges.append((sid(x, a), sid(y, a)))
            weights.append(v)
    for c, a, v in coupling(layers, n, omega):
        edges.append((states[(c, a)], states[(c, a + 1)]))
        weights.append(v)
    return list(states), edges, weights


def leiden(n_states: int, edges: list[tuple[int, int]], weights: list[float], seed: int = SEED) -> np.ndarray:
    import igraph as ig
    import leidenalg as la
    g = ig.Graph(n=n_states, edges=edges, directed=False)
    part = la.find_partition(g, la.ModularityVertexPartition, weights=weights, seed=seed, n_iterations=-1)
    return np.array(part.membership)


def summarise_communities(states: list[tuple[int, int]], member: np.ndarray, n_ages: int = len(AGES)) -> list[dict]:
    """One record per community: distinct codes, the age layers it spans, codes per age, and whether its age layers
    are consecutive."""
    by: dict[int, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for (c, a), m in zip(states, member.tolist(), strict=True):
        by[m][a].append(c)
    out = []
    for m, ages in by.items():
        span = sorted(ages)
        longest, run = 1, 1
        for x, y in itertools.pairwise(span):
            run = run + 1 if y == x + 1 else 1
            longest = max(longest, run)
        codes = sorted({c for v in ages.values() for c in v})
        first = {c: min(a for a, v in ages.items() if c in v) for c in codes}
        out.append({"community": int(m), "n_codes": len(codes), "n_states": int(sum(len(v) for v in ages.values())),
                    "ages": span, "longest_run": longest, "codes": codes,
                    "codes_by_age": {int(a): sorted(ages[a]) for a in span},
                    "entry_age": {int(c): int(a) for c, a in first.items()}})
    return sorted(out, key=lambda r: (-r["n_states"], r["community"]))


def overlap_share(states: list[tuple[int, int]], member: np.ndarray) -> float:
    """Share of codes (present in >= 2 age layers) that sit in more than one community across their age layers."""
    by: dict[int, set[int]] = defaultdict(set)
    n: dict[int, int] = defaultdict(int)
    for (c, _), m in zip(states, member.tolist(), strict=True):
        by[c].add(m)
        n[c] += 1
    multi = [c for c in by if n[c] >= 2]
    return float(np.mean([len(by[c]) > 1 for c in multi])) if multi else float("nan")


def multilayer(i, j, age_or, age_sig, keep, n: int, omega: float = OMEGA, seeds: int = SEEDS) -> dict:
    """Communities at one coupling strength, with seed stability."""
    from sklearn.metrics import adjusted_rand_score
    layers = age_layers(i, j, age_or, age_sig, keep)
    states, edges, weights = supra_graph(layers, n, omega)
    runs = [leiden(len(states), edges, weights, SEED + s) for s in range(seeds)]
    ari = [adjusted_rand_score(runs[0], r) for r in runs[1:]]
    comm = summarise_communities(states, runs[0])
    big = [c for c in comm if c["n_codes"] >= MIN_CODES]
    return {"omega": omega, "states": states, "member": runs[0], "communities": comm,
            "stats": {"omega": omega, "state_nodes": len(states), "codes": len({c for c, _ in states}),
                      "intra_edges_per_age": [len(x[0]) for x in layers],
                      "inter_layer_links": len(edges) - int(sum(len(x[0]) for x in layers)),
                      "communities": len(comm), "communities_reported": len(big),
                      "spanning_ge_2_ages": int(sum(len(c["ages"]) >= 2 for c in big)),
                      "trajectories": int(sum(c["longest_run"] >= MIN_SPAN for c in big)),
                      "codes_in_more_than_one_community": overlap_share(states, runs[0]),
                      "seed_ari_mean": float(np.mean(ari)) if ari else None, "seed_ari_min": float(np.min(ari)) if ari else None}}


# ================================================================ 6b sex-specific (needs the raw tables)
def mh_or_test(R, S, A, E, V, min_both: int, q_max: float):
    """Mantel-Haenszel OR and Cochran-Mantel-Haenszel test from stratum sums (same statistics as v2 comorbidity).
    Returns (OR, significant-and-positive mask) over the given pairs; BH over the testable pairs."""
    from scipy.stats import chi2

    from ..netsci.common import bh_fdr
    ok = (A >= min_both) & (S > 0) & (V > 0)
    orr = np.full(len(A), np.nan)
    orr[ok] = R[ok] / S[ok]
    p = chi2.sf((np.abs(A - E) - 0.5).clip(min=0) ** 2 / np.where(V > 0, V, 1), 1)
    q = np.ones(len(A))
    if ok.any():
        q[ok] = bh_fdr(p[ok])
    return orr, ok & (q < q_max) & (orr > 1)


def sex_pairs() -> dict[str, dict] | None:
    """Per sex: pair indices, per-age OR and significance, and the sex-specific overall backbone. None if the raw
    contingency tables are not on this machine."""
    from ..v2 import comorbidity as CM
    src = CM.SRC / "2.ContingencyTables"
    if not src.exists():
        return None
    import rdata
    cd = CM.codes()
    ast = cd["asterisk"].to_numpy()
    n = len(cd)
    iu, ju = np.triu_indices(n, 1)
    okp = ~ast[iu] & ~ast[ju]
    iu, ju = iu[okp], ju[okp]
    out = {}
    for sex in ("Female", "Male"):
        x = rdata.conversion.convert(rdata.parser.parse_file(src / f"ICD_ContingencyTables_{sex}_Final.rds"))
        acc = np.zeros((5, 8, len(iu)))
        for per in range(x.shape[2]):
            for age in range(8):
                T = x[:, :, per, age, :][iu, ju]
                a, bj, ci, d = T[:, 0], T[:, 1], T[:, 2], T[:, 3]
                N = a + bj + ci + d
                Ns = np.where(N > 1, N, 1.0)
                acc[0, age] += a * d / Ns
                acc[1, age] += ci * bj / Ns
                acc[2, age] += a
                acc[3, age] += (a + ci) * (a + bj) / Ns
                acc[4, age] += np.where(N > 1, (a + ci) * (bj + d) * (a + bj) * (ci + d) / (Ns ** 2 * np.maximum(Ns - 1, 1)), 0)
        del x
        tot = acc.sum(1)
        _, sig = mh_or_test(*tot, CM.MIN_BOTH, CM.Q_MAX)
        bb = np.zeros(len(iu), bool)
        bb[np.flatnonzero(sig)] = CM.disparity_keep(iu[sig], ju[sig], tot[2][sig], n, CM.ALPHA)
        age_or = np.full((len(iu), 8), np.nan)
        age_sig = np.zeros((len(iu), 8), bool)
        for g in range(8):
            age_or[:, g], age_sig[:, g] = mh_or_test(*acc[:, g], CM.MIN_BOTH, CM.Q_MAX)
        out[sex.lower()] = {"i": iu[bb], "j": ju[bb], "age_or": age_or[bb], "age_sig": age_sig[bb], "n": n,
                            "icd": cd["icd"].to_list()}
    return out


# ================================================================ 6c genetic share (needs the graph)
def genetic_share(edges: list[tuple[str, str]], link: dict[tuple[str, str], bool]) -> dict:
    """Among edges with a known genetic status (both codes have disease genes), the share with no genetic link."""
    known = [link[e] for e in edges if e in link]
    return {"edges": len(edges), "edges_with_genes": len(known),
            "non_genetic_share": float(1 - np.mean(known)) if known else None}


def genetic_links(pairs: list[tuple[str, str]]) -> dict[tuple[str, str], bool] | None:
    """(code i, code j) -> True if the two codes share a disease gene or their modules overlap (s_AB < 0) on the
    consensus interactome. None if the graph is not on this machine."""
    if not (PROCESSED / "nodes_disease.parquet").exists():
        return None
    from ..netsci import common as nc
    from ..netsci.separation import _bfs_rows, separation_matrix
    from ..v2.comorbidity import MAX_GENES_SEP
    mp = pl.read_parquet(REPORTS / "v2" / "icd10_mondo_map.parquet")
    with nc.use_network("consensus"):
        G = nc.disease_genes()
        code_genes: dict[str, set[int]] = defaultdict(set)
        for code, m, _ in mp.iter_rows():
            code_genes[code] |= set(G.get(m, ()))
        codes = sorted({c for p in pairs for c in p if 0 < len(code_genes[c]) <= MAX_GENES_SEP})
        if len(codes) < 2:
            return {}
        sets = [np.array(sorted(code_genes[c])) for c in codes]
        gd = _bfs_rows(np.array(sorted(set().union(*map(set, sets)))))
        _, sAB = separation_matrix(sets, gd, nc.bfs_to_sets(sets))
    pos = {c: k for k, c in enumerate(codes)}
    out = {}
    for a, b in pairs:
        if a in pos and b in pos:
            out[(a, b)] = bool(code_genes[a] & code_genes[b]) or bool(sAB[pos[a], pos[b]] < 0)
    return out


# ================================================================ run
def code_names(icd: list[str]) -> dict[str, str]:
    """ICD code -> label. From the v2 cache when present (ICD chapter text), else the MONDO name of an exact
    cross-reference from committed tables, else the code itself."""
    from ..v2 import common as v2c
    f = v2c.CACHE / "comorbidity_by_code.json"
    if f.exists():
        return {k: v["name"] for k, v in json.loads(f.read_text())["codes"].items()}
    names: dict[str, str] = {}
    mp, mx = REPORTS / "v2" / "icd10_mondo_map.parquet", REPORTS / "netsci" / "multiplex_participation.parquet"
    if mp.exists() and mx.exists():
        nm = dict(pl.read_parquet(mx, columns=["disease", "name"]).drop_nulls().iter_rows())
        for code, m, match in pl.read_parquet(mp).sort("match").iter_rows():
            if match == "exact" and m in nm:
                names.setdefault(code, nm[m])
    return {c: names.get(c, c) for c in icd}


def _trajectory_records(res: dict, icd: list[str], names: dict[str, str], top: int = 12) -> list[dict]:
    out = []
    for c in res["communities"]:
        if c["n_codes"] < MIN_CODES or c["longest_run"] < MIN_SPAN:
            continue
        out.append({"community": c["community"], "n_codes": c["n_codes"], "ages": [AGES[a] for a in c["ages"]],
                    "by_age": {AGES[a]: [[icd[x], names.get(icd[x], icd[x])] for x in v] for a, v in c["codes_by_age"].items()},
                    "entering": {AGES[a]: [icd[x] for x, e in c["entry_age"].items() if e == a] for a in c["ages"]}})
    return out[:top]


def run(reducibility_universes: bool = True) -> dict:
    t0 = time.time()
    p = pl.read_parquet(PAIRS)
    icd = sorted(set(p["i"]) | set(p["j"]))
    pos = {c: k for k, c in enumerate(icd)}
    i = np.array([pos[x] for x in p["i"]])
    j = np.array([pos[x] for x in p["j"]])
    age_or = np.array(p["age_or"].to_list(), dtype=float)
    age_sig = np.array(p["age_sig"].to_list(), dtype=bool)
    bb = p["backbone"].to_numpy()
    names = code_names(icd)
    main = multilayer(i, j, age_or, age_sig, bb, len(icd))
    sens = [multilayer(i, j, age_or, age_sig, bb, len(icd), omega=w)["stats"] for w in OMEGAS]
    allsig = multilayer(i, j, age_or, age_sig, None, len(icd))["stats"]
    pl.DataFrame([(icd[c], AGES[a], int(m)) for (c, a), m in zip(main["states"], main["member"].tolist(), strict=True)],
                 schema=["icd", "age", "community"], orient="row").write_parquet(OUT_COMM)
    traj = _trajectory_records(main, icd, names)

    # 6b sex-specific
    sx = sex_pairs()
    if sx is None:
        sex = {"run": False, "reason": "raw contingency tables (data/raw/austrian_comorbidity) are not on this machine"}
    else:
        sex = {"run": True}
        for k, v in sx.items():
            r = multilayer(v["i"], v["j"], v["age_or"], v["age_sig"], None, v["n"])
            sex[k] = {**r["stats"], "trajectories_top": _trajectory_records(r, v["icd"], names, top=6)}

    # 6c genetic share per trajectory community
    layers = age_layers(i, j, age_or, age_sig, bb)
    member = {s: int(m) for s, m in zip(main["states"], main["member"].tolist(), strict=True)}
    comm_edges: dict[int, set[tuple[str, str]]] = defaultdict(set)
    for a, (li, lj, _) in enumerate(layers):
        for x, y in zip(li.tolist(), lj.tolist(), strict=True):
            if member[(x, a)] == member[(y, a)]:
                comm_edges[member[(x, a)]].add((icd[x], icd[y]))
    link = genetic_links(sorted({e for s in comm_edges.values() for e in s}))
    if link is None:
        genetic = {"run": False, "reason": "the assembled graph (data/processed, consensus interactome) is not on this machine"}
    else:
        genetic = {"run": True, "network": "consensus",
                   "overall": genetic_share(sorted({e for s in comm_edges.values() for e in s}), link),
                   "by_trajectory": {str(t["community"]): genetic_share(sorted(comm_edges[t["community"]]), link) for t in traj}}

    # 6d reducibility
    universe, L, info = projection_layers()
    print(f"reducibility: {len(L)} layers on {len(universe):,} diseases", flush=True)
    red = {**reducibility(L, log=True), "layers_info": info["layers"], "too_small": info["too_small"],
           "diseases": info["diseases"], "min_layers": info["min_layers"]}
    red_sens = []
    if reducibility_universes:
        for m in SENSITIVITY_MIN_LAYERS:
            u, Lm, _ = projection_layers(m)
            if len(Lm) >= 2:
                r = reducibility(Lm)
                red_sens.append({"min_layers": m, "diseases": len(u), "layers": list(Lm), "best_n_layers": r["best_n_layers"],
                                 "best_q": r["best_q"], "best_layers": r["best_layers"],
                                 "first_merge": r["steps"][1]["merged"], "first_merge_distance": r["steps"][1]["distance"]})
    stats = {"source": "Dervic et al., Sci Data 2025 (figshare 27102553 v2, CC BY 4.0); DIG diseasome projections",
             "ages": AGES, "codes": len(icd), "pairs_significant": p.height, "pairs_backbone": int(bb.sum()),
             "omega": OMEGA, "min_span": MIN_SPAN, "min_codes": MIN_CODES, "seeds": SEEDS,
             "multilayer": main["stats"], "omega_sensitivity": sens, "all_significant_pairs": allsig,
             "trajectories": traj, "sex_specific": sex, "genetic": genetic,
             "reducibility": red, "reducibility_sensitivity": red_sens, "seconds": round(time.time() - t0, 1)}
    write_json("trajectories", stats)
    figure(stats, main)
    from .index import trajectories_md
    trajectories_md(stats)
    return stats


def figure(s: dict, main: dict) -> None:
    from ..netsci.plotstyle import CATEGORICAL, TEXT, finish, new_fig
    fig, (a1, a2) = new_fig(1, 2, (11.5, 4.2))
    big = [c for c in main["communities"] if c["n_codes"] >= MIN_CODES][:14]
    M = np.zeros((len(big), len(AGES)))
    for r, c in enumerate(big):
        for a, v in c["codes_by_age"].items():
            M[r, int(a)] = len(v)
    im = a1.imshow(M, aspect="auto", cmap="Blues")
    a1.set_xticks(range(len(AGES)), AGES, fontsize=7)
    a1.set_yticks(range(len(big)), [f"#{c['community']} ({c['n_codes']})" for c in big], fontsize=7)
    a1.grid(False)
    fig.colorbar(im, ax=a1, shrink=0.8, label="ICD codes in the community")
    a1.set_title("Comorbidity communities across age layers", loc="left", fontsize=10, color=TEXT)
    st = s["reducibility"]["steps"]
    a2.plot([x["n_layers"] for x in st], [x["q"] for x in st], marker="o", color=CATEGORICAL[0])
    a2.axvline(s["reducibility"]["best_n_layers"], color=CATEGORICAL[1], ls="--", lw=1)
    for x in st[1:]:
        a2.annotate("+".join(x["merged"][0]) + " ∪ " + "+".join(x["merged"][1]), (x["n_layers"], x["q"]), fontsize=6,
                    xytext=(4, 4), textcoords="offset points", color=TEXT)
    a2.invert_xaxis()
    a2.set_xlabel("number of layers after merging the closest pair")
    a2.set_ylabel("reducibility quality q")
    a2.set_title("Which disease-disease layers are redundant", loc="left", fontsize=10, color=TEXT)
    finish(fig, FIGURES / "v3_trajectories.png", "Source: reports/v3/trajectories.json. Austrian hospital data (CC BY 4.0), pooled sexes.")


if __name__ == "__main__":
    out = run()
    print(json.dumps({k: v for k, v in out.items() if k not in ("trajectories",)}, indent=1, default=str)[:4000])
