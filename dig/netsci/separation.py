"""Network separation s_AB between disease pairs, and what it predicts.

Menche J, et al. Uncovering disease-disease relationships through the incomplete interactome.
Science 347:1257601 (2015).

  d_AA  mean over a in A of the distance from a to the nearest *other* gene of A
  d_AB  (sum_a d(a, B) + sum_b d(b, A)) / (|A| + |B|), d(x, S) = distance to nearest member of S
  s_AB  = d_AB - (d_AA + d_BB) / 2      s_AB < 0: the two disease modules overlap

Compared with, per disease pair (ancestor/descendant pairs excluded):
  * symptom similarity   cosine of IDF-weighted HPO profiles (Zhou et al., Nat Commun 2014 used
                         MeSH symptoms; here HPO). Annotations are propagated up HPO (true-path) and
                         from MONDO descendants, the same way disease genes are.
  * shared drugs         Jaccard of approved-drug sets (TREATED_BY, curated), propagated likewise
  * tissue co-expression Pearson r between the diseases' mean GTEx profiles (z-scored log2 TPM
                         over 68 tissues, averaged over each disease's genes)
Tested claim (Menche 2015): overlapping pairs (s_AB < 0) are more phenotypically similar.
"""
from __future__ import annotations

import time
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import itertools

import numpy as np
import polars as pl
import scipy.sparse as sp
from scipy.stats import mannwhitneyu, spearmanr

from ..config import DATA, FIGURES
from . import common as c
from .plotstyle import BLUE, GRAY, TEXT, TEXT2, finish, new_fig

CACHE = DATA / "netsci_cache"
CACHE.mkdir(parents=True, exist_ok=True)


# ------------------------------------------------------------------ core s_AB (also used by tests)
def separation_matrix(sets: list[np.ndarray], gene_dist: dict[int, np.ndarray], DS: np.ndarray) -> tuple:
    """sets: node-index arrays; gene_dist[g]: distance row from gene g to all nodes;
    DS[i]: distance from every node to nearest member of sets[i]. Returns (d_AA, s_AB matrix)."""
    k = len(sets)
    dAA = np.empty(k)
    for i, s in enumerate(sets):
        if len(s) < 2:
            dAA[i] = np.nan
            continue
        sub = np.stack([gene_dist[g][s] for g in s]).astype(float)
        np.fill_diagonal(sub, np.inf)
        dAA[i] = sub.min(axis=1).mean()
    sizes = np.array([len(s) for s in sets], dtype=float)
    # S[i, j] = sum over a in sets[i] of distance from a to set j
    S = np.stack([DS[:, s].astype(float).sum(axis=1) for s in sets])  # k x k
    dAB = (S + S.T) / (sizes[:, None] + sizes[None, :])
    sAB = dAB - (dAA[:, None] + dAA[None, :]) / 2
    return dAA, sAB


def _bfs_rows(genes: np.ndarray, chunk: int = 800) -> dict[int, np.ndarray]:
    out = {}
    for i in range(0, len(genes), chunk):
        part = genes[i:i + chunk]
        D = c.bfs_to_sets([np.array([g]) for g in part])
        for g, row in zip(part, D):
            out[int(g)] = row
    return out


# ------------------------------------------------------------------ similarity layers
def _propagate_sets(direct: dict[str, set], diseases: list[str]) -> dict[str, set]:
    anc = c.ancestors()
    want = set(diseases)
    out: dict[str, set] = defaultdict(set)
    for d, items in direct.items():
        if d in want:
            out[d] |= items
        for a in anc.get(d, ()):
            if a in want:
                out[a] |= items
    return out


def _idf_cosine(profiles: dict[str, set], diseases: list[str]) -> np.ndarray:
    vocab = {t: i for i, t in enumerate(sorted({t for s in profiles.values() for t in s}))}
    rows, cols = [], []
    for i, d in enumerate(diseases):
        for t in profiles.get(d, ()):
            rows.append(i)
            cols.append(vocab[t])
    X = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(diseases), len(vocab)))
    df = np.asarray((X > 0).sum(0)).ravel()
    idf = np.log(len(diseases) / np.maximum(df, 1))
    X = X.multiply(idf).tocsr()
    norm = np.sqrt(np.asarray(X.multiply(X).sum(1)).ravel())
    norm[norm == 0] = np.inf
    X = sp.diags(1 / norm) @ X
    return (X @ X.T).toarray()


def symptom_similarity(diseases: list[str]) -> np.ndarray:
    e = c.edges().filter(pl.col("predicate") == "HAS_PHENOTYPE").select("subject", "object")
    hp_isa = c.edges().filter(pl.col("predicate") == "PHENOTYPE_IS_A").select("subject", "object")
    par = defaultdict(list)
    for a, b in hp_isa.iter_rows():
        par[a].append(b)
    memo: dict[str, set] = {}

    def up(t):
        if t not in memo:
            s = {t}
            for p in par.get(t, ()):
                s |= up(p)
            memo[t] = s
        return memo[t]
    direct: dict[str, set] = defaultdict(set)
    for d, t in e.iter_rows():
        direct[d] |= up(t)
    root = {"HP:0000001", "HP:0000118"}  # 'All', 'Phenotypic abnormality' carry no information
    direct = {d: s - root for d, s in direct.items()}
    return _idf_cosine(_propagate_sets(direct, diseases), diseases)


def drug_jaccard(diseases: list[str]) -> np.ndarray:
    e = c.edges().filter((pl.col("predicate") == "TREATED_BY") & (pl.col("evidence_type") == "curated"))
    direct: dict[str, set] = defaultdict(set)
    for d, x in e.select("subject", "object").iter_rows():
        direct[d].add(x)
    prof = _propagate_sets(direct, diseases)
    k = len(diseases)
    J = np.full((k, k), np.nan)
    sets = [prof.get(d, set()) for d in diseases]
    has = np.array([len(s) > 0 for s in sets])
    for i in range(k):
        if not has[i]:
            continue
        for j in range(i + 1, k):
            if has[j]:
                u = len(sets[i] | sets[j])
                J[i, j] = J[j, i] = len(sets[i] & sets[j]) / u
    return J


def coexpression(diseases: list[str], gene_sets: list[np.ndarray]) -> np.ndarray:
    tpm = pl.read_parquet(DATA / "processed" / "gtex_tpm.parquet")
    M = tpm.pivot(on="tissue", index="gene", values="tpm")
    genes = M["gene"].to_list()
    X = np.log2(M.drop("gene").to_numpy() + 1)
    X = (X - X.mean(1, keepdims=True)) / np.maximum(X.std(1, keepdims=True), 1e-9)
    gi = {g: i for i, g in enumerate(genes)}
    names = c.interactome().names
    prof = np.full((len(diseases), X.shape[1]), np.nan)
    for k, s in enumerate(gene_sets):
        rows = [gi[names[g]] for g in s if names[g] in gi]
        if len(rows) >= 5:
            prof[k] = X[rows].mean(0)
    ok = ~np.isnan(prof).any(1)
    R = np.full((len(diseases), len(diseases)), np.nan)
    R[np.ix_(ok, ok)] = np.corrcoef(prof[ok])
    return R


# ------------------------------------------------------------------ run
def run() -> dict:
    t0 = time.time()
    G = c.disease_genes()
    diseases = c.analysis_diseases()
    sets = [np.array(sorted(G[d])) for d in diseases]
    union = np.array(sorted({g for s in sets for g in s}))
    gene_dist = _bfs_rows(union)
    DS = c.bfs_to_sets(sets)
    np.save(CACHE / "DS.npy", DS)
    (CACHE / "DS_diseases.txt").write_text("\n".join(diseases))
    dAA, sAB = separation_matrix(sets, gene_dist, DS)
    t_sep = time.time() - t0

    sym = symptom_similarity(diseases)
    drg = drug_jaccard(diseases)
    cox = coexpression(diseases, sets)

    iu = np.triu_indices(len(diseases), 1)
    pairs = pl.DataFrame({"a": np.array(diseases)[iu[0]], "b": np.array(diseases)[iu[1]], "s_ab": sAB[iu],
                          "symptom_sim": sym[iu], "drug_jaccard": drg[iu], "coexpression_r": cox[iu]})
    rel = np.array([c.related(a, b) for a, b in zip(pairs["a"], pairs["b"])])
    pairs = pairs.filter(pl.Series(~rel))
    pairs.write_parquet(c.NETSCI / "separation_pairs.parquet")
    pl.DataFrame({"disease": diseases, "d_AA": dAA, "n_genes": [len(s) for s in sets]}) \
        .write_parquet(c.NETSCI / "separation_dAA.parquet")

    # confounders: GWAS share of each disease's genes, and HPO annotation depth
    cur = c.disease_genes(curated_only=True)
    gwas_frac = {d: 1 - len(cur.get(d, ())) / len(G[d]) for d in diseases}
    hpo_n = _hpo_counts(diseases)
    pairs = pairs.with_columns(
        pl.col("a").replace_strict(gwas_frac).alias("gwas_frac_a"), pl.col("b").replace_strict(gwas_frac).alias("gwas_frac_b"),
        pl.col("a").replace_strict(hpo_n, default=0).alias("hpo_terms_a"),
        pl.col("b").replace_strict(hpo_n, default=0).alias("hpo_terms_b"))
    pairs.write_parquet(c.NETSCI / "separation_pairs.parquet")
    strata = {
        "all_pairs": pl.lit(True),
        "both_mostly_curated_genes": (pl.col("gwas_frac_a") < 0.5) & (pl.col("gwas_frac_b") < 0.5),
        "both_mostly_gwas_genes": (pl.col("gwas_frac_a") >= 0.5) & (pl.col("gwas_frac_b") >= 0.5),
        "both_>=20_hpo_terms": (pl.col("hpo_terms_a") >= 20) & (pl.col("hpo_terms_b") >= 20),
    }
    stratified = {k: _tests(pairs.filter(f)) for k, f in strata.items()}
    confounders = {
        "spearman_sAB_vs_mean_gwas_fraction": float(spearmanr(
            pairs["s_ab"], (pairs["gwas_frac_a"] + pairs["gwas_frac_b"]) / 2).statistic),
        "spearman_sAB_vs_min_hpo_terms": float(spearmanr(
            pairs["s_ab"], np.minimum(pairs["hpo_terms_a"], pairs["hpo_terms_b"])).statistic),
        "spearman_coexpression_vs_min_gene_count": float(spearmanr(pairs["coexpression_r"], np.minimum(
            pairs["a"].replace_strict({d: len(G[d]) for d in diseases}),
            pairs["b"].replace_strict({d: len(G[d]) for d in diseases}))).statistic),
    }
    tests = stratified["all_pairs"]
    s = pairs["s_ab"].to_numpy()
    stats = {
        "method": "Menche 2015 network separation", "diseases": len(diseases), "genes_in_union": len(union),
        "pairs_tested": pairs.height, "pairs_excluded_ancestor_descendant": int(rel.sum()),
        "overlapping_pairs_sAB_lt_0": int((s < 0).sum()),
        "fraction_overlapping": round(float((s < 0).mean()), 4),
        "median_sAB": float(np.median(s)), "median_dAA": float(np.nanmedian(dAA)),
        "tests": tests, "stratified_tests": stratified, "confounders": confounders, "seconds_separation": round(t_sep, 1), "seconds": round(time.time() - t0, 1),
    }
    c.write_json("separation", stats)
    figure(pairs, tests)
    summary(stats)
    return stats


LAYERS = (("symptom_sim", "symptom similarity"), ("drug_jaccard", "shared approved drugs (Jaccard)"),
          ("coexpression_r", "tissue co-expression (Pearson r)"))


def _tests(pairs: pl.DataFrame) -> dict:
    out = {}
    s = pairs["s_ab"].to_numpy()
    for col, label in LAYERS:
        v = pairs[col].to_numpy()
        ok = ~np.isnan(v)
        ov, sep = v[ok & (s < 0)], v[ok & (s >= 0)]
        if len(ov) < 10 or len(sep) < 10:
            out[col] = {"label": label, "pairs_with_data": int(ok.sum()), "note": "too few pairs"}
            continue
        u = mannwhitneyu(ov, sep, alternative="greater")
        rho = spearmanr(s[ok], v[ok])
        out[col] = {"label": label, "pairs_with_data": int(ok.sum()),
                    "overlapping_pairs": len(ov), "separated_pairs": len(sep),
                    "mean_overlapping": float(ov.mean()), "mean_separated": float(sep.mean()),
                    "ratio": float(ov.mean() / sep.mean()) if sep.mean() else None,
                    "mannwhitney_greater_p": float(u.pvalue),
                    "spearman_rho_sAB": float(rho.statistic), "spearman_p": float(rho.pvalue)}
    return out


def _hpo_counts(diseases: list[str]) -> dict[str, int]:
    e = c.edges().filter(pl.col("predicate") == "HAS_PHENOTYPE").select("subject", "object")
    anc = c.ancestors()
    want = set(diseases)
    terms: dict[str, set] = defaultdict(set)
    for d, t in e.iter_rows():
        if d in want:
            terms[d].add(t)
        for a in anc.get(d, ()):
            if a in want:
                terms[a].add(t)
    return {d: len(terms.get(d, ())) for d in diseases}


def _binned(s, v, edges):
    ok = ~np.isnan(v)
    s, v = s[ok], v[ok]
    mids, means, ses = [], [], []
    for lo, hi in itertools.pairwise(edges):
        m = (s >= lo) & (s < hi)
        if m.sum() >= 30:
            mids.append((lo + hi) / 2)
            means.append(v[m].mean())
            ses.append(v[m].std(ddof=1) / np.sqrt(m.sum()))
    return np.array(mids), np.array(means), np.array(ses)


def figure(pairs: pl.DataFrame, tests: dict) -> None:
    cur = pairs.filter((pl.col("gwas_frac_a") < 0.5) & (pl.col("gwas_frac_b") < 0.5))
    fig, axes = new_fig(1, 3, (12, 3.8))
    for ax, (col, label) in zip(axes, LAYERS):
        for sub, colr, lab in ((pairs, GRAY, "all pairs"), (cur, BLUE, "both diseases mostly curated genes")):
            s = sub["s_ab"].to_numpy()
            x, m, se = _binned(s, sub[col].to_numpy(), np.quantile(s, np.linspace(0, 1, 13)))
            if len(x) == 0:
                continue
            ax.fill_between(x, m - 1.96 * se, m + 1.96 * se, color=colr, alpha=0.18, linewidth=0)
            ax.plot(x, m, color=colr, marker="o", markersize=4, label=lab)
        ax.axvline(0, color=TEXT2, lw=1, ls="--")
        ax.set_title(label, loc="left", fontsize=9, color=TEXT)
        ax.set_xlabel("network separation s_AB  (< 0: modules overlap)")
    axes[0].set_ylabel("mean similarity of disease pair (95% CI)")
    axes[0].legend(frameon=False, fontsize=7.5)
    finish(fig, FIGURES / "separation_vs_similarity.png",
           f"{pairs.height:,} disease pairs, binned by s_AB quantile. Source: reports/netsci/separation_pairs.parquet")


def summary(st: dict) -> None:
    def table(tests):
        return "\n".join(
            f"| {t['label']} | {t['mean_overlapping']:.4f} | {t['mean_separated']:.4f} | {t['ratio']:.2f}x | "
            f"{t['spearman_rho_sAB']:+.3f} | {t['mannwhitney_greater_p']:.1e} |"
            for t in tests.values() if "ratio" in t)
    hdr = "| Similarity | overlapping (s<0) | separated (s>=0) | ratio | Spearman rho vs s_AB | MW p (overlap > sep) |\n|---|---|---|---|---|---|"
    S = st["stratified_tests"]
    a, cu, gw, hp = (S["all_pairs"]["symptom_sim"], S["both_mostly_curated_genes"]["symptom_sim"],
                     S["both_mostly_gwas_genes"]["symptom_sim"], S["both_>=20_hpo_terms"]["symptom_sim"])
    cf = st["confounders"]
    (c.NETSCI / "separation.md").write_text(f"""# Network separation and disease similarity

**Finding.** Of {st['pairs_tested']:,} disease pairs, {st['overlapping_pairs_sAB_lt_0']:,}
({100 * st['fraction_overlapping']:.1f}%) have overlapping interactome modules (s_AB < 0).

* Overlapping pairs share **{S['all_pairs']['drug_jaccard']['ratio']:.1f}x** more approved drugs and have
  more similar tissue-expression profiles, across all pairs.
* **Symptoms: Menche et al.'s result reproduces only where the data are comparable.** Across all pairs,
  overlapping modules are *not* more symptom-similar ({a['ratio']:.2f}x). Among pairs where both
  diseases' genes are mostly curated (Mendelian) links, overlapping pairs are **{cu['ratio']:.2f}x** more
  symptom-similar (one-sided Mann-Whitney p = {cu['mannwhitney_greater_p']:.1e}, {cu['overlapping_pairs']:,}
  overlapping of {cu['pairs_with_data']:,} pairs). With both diseases annotated by >= 20 HPO terms the
  overlapping pairs are {hp['ratio']:.2f}x more similar (p = {hp['mannwhitney_greater_p']:.1e}), but the
  rank correlation across all s_AB values is positive (rho = {hp['spearman_rho_sAB']:+.2f}), so that
  stratum is mixed. Among GWAS-dominated pairs the rank test finds no difference
  (p = {gw['mannwhitney_greater_p']:.1e}; the {gw['ratio']:.2f}x mean ratio comes from a few outlying pairs).
* Why the pooled result flips: the GWAS share of a disease's genes correlates with s_AB
  (Spearman {cf['spearman_sAB_vs_mean_gwas_fraction']:+.2f}). Pleiotropic GWAS genes make common complex
  diseases look overlapping, and those diseases have sparse HPO annotation
  (rho(s_AB, min HPO terms) = {cf['spearman_sAB_vs_min_hpo_terms']:+.2f}). Pooling mixes two populations.

## All pairs
{hdr}
{table(S['all_pairs'])}

## Both diseases mostly curated genes (GWAS share < 50%)
{hdr}
{table(S['both_mostly_curated_genes'])}

## Both diseases mostly GWAS genes
{hdr}
{table(S['both_mostly_gwas_genes'])}

**Method.** {st['diseases']:,} diseases with 20-500 interactome genes ({st['genes_in_union']:,} distinct genes).
Ancestor/descendant pairs excluded ({st['pairs_excluded_ancestor_descendant']:,}). Definitions in the
module docstring of `dig/netsci/separation.py`.

**Caveats.** Tissue co-expression is computed on each disease's *mean* gene profile, which flattens
toward a common profile as gene sets grow (rho(co-expression, smaller gene-set size) =
{cf['spearman_coexpression_vs_min_gene_count']:+.2f}); treat its absolute level with caution. Gene and
phenotype propagation make siblings share annotations by construction. HPO annotates rare disease far
more densely than common disease. A negative s_AB says two gene sets are close in an incomplete,
literature-biased interactome; it is not a mechanism.
""")


if __name__ == "__main__":
    import json
    print(json.dumps(run(), indent=2))
