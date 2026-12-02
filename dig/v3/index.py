"""Render reports/v3/*.md from the JSON each analysis writes (no hand-typed numbers)."""
from __future__ import annotations

from ..eval.common import load_json, write_md

NET_LABEL = {"string": "STRING 12.5 physical ≥ 700 (integrated literature)", "huri": "HuRI via IntAct (binary Y2H)",
             "bioplex": "BioPlex 3.0 (AP-MS; local only)", "consensus": "Consensus (edge in ≥ 2 method classes)"}


def interactomes_md(s: dict | None = None) -> None:
    s = s or load_json("interactomes")
    nets = list(s["networks"])
    m, p, h = s["modules"], s["proximity"], s["hypotheses"]
    t1 = "\n".join(
        f"| {NET_LABEL.get(n, n)} | {v['lcc_genes']:,} | {v['lcc_edges']:,} | {m['significant'][n + '|degree']['tested']:,} "
        f"| {100 * m['significant'][n + '|degree']['fraction']:.0f}% | {100 * m['significant'][n + '|degree+literature']['fraction']:.0f}% "
        f"| {m['literature_null_effect'][n]['median_z_degree']:.2f} → {m['literature_null_effect'][n]['median_z_degree_lit']:.2f} "
        f"| {p['auroc_known_neg_z'][n]['auroc']:.3f} |" for n, v in s["networks"].items())
    t2 = "\n".join(f"| {k.replace('|', ' vs ')} | {v['tested_on_both']:,} | {v['sig_a']} / {v['sig_b']} | {v['sig_both']} | {v['jaccard']:.2f} "
                   f"| {p['spearman_z'][k]['pairs']:,} | {p['spearman_z'][k]['rho']:.2f} |" for k, v in m["jaccard"].items())
    by = h["by_n_networks_supporting"]
    t3 = " · ".join(f"{k} networks: {v:,}" for k, v in by.items())
    lit = m["literature_null_effect"]["string"]
    best = max(nets, key=lambda n: p["auroc_known_neg_z"][n]["auroc"])
    jmin = min(m["jaccard"].items(), key=lambda kv: kv[1]["jaccard"])
    jmax = max(m["jaccard"].items(), key=lambda kv: kv[1]["jaccard"])
    lb = {r["scorer"]: r for r in load_json("benchmark")["splits"]["zero_shot_disease"]["leaderboard"]}

    def _zs(name: str) -> str:
        r = lb[name]
        c = r["delta_vs_popularity_ci"]
        return (f"{name} {r['delta_vs_popularity_mean']:+.3f} ({c[0]:+.3f} to {c[1]:+.3f}; "
                f"{100 * r['mean_coverage']:.0f}% of drugs)")
    zs = "; ".join(_zs(n) for n in ("proximity_closest", "proximity_closest@huri", "proximity_closest@bioplex",
                                       "proximity_closest@consensus") if n in lb)
    write_md("interactomes", f"""
# Interactomes: how much do DIG's network conclusions depend on the network?

**Finding.** Module significance and drug proximity change substantially with the interactome. Agreement on which
diseases form a significant module ranges from Jaccard {jmin[1]['jaccard']:.2f} ({jmin[0].replace('|', ' vs ')}) to
{jmax[1]['jaccard']:.2f} ({jmax[0].replace('|', ' vs ')}). Of the {h['hypotheses']:,} v1 repurposing hypotheses (STRING,
z ≤ {h['z_threshold']}), {h['network_robust']:,} are supported on at least {h['robust_min_networks']} of {len(nets)} networks
("network-robust"); {h['tested_on_all_networks']:,} could be tested on all {len(nets)}. Matching random gene sets on
literature as well as degree moves STRING's median module z from {lit['median_z_degree']:.2f} to
{lit['median_z_degree_lit']:.2f}: {lit['significant_degree_only']} diseases are significant only under the degree null.
Recovering known indications by proximity works best on {best} (AUROC {p['auroc_known_neg_z'][best]['auroc']:.3f}).

| Network | LCC genes | LCC edges | diseases tested (20-500 genes) | significant modules, degree null | significant, degree + literature null | median module z (degree → +literature) | proximity AUROC, known indications |
|---|---|---|---|---|---|---|---|
{t1}

| Pair | diseases testable on both | significant (a / b) | significant on both | Jaccard | drug-disease pairs on both | Spearman of proximity z |
|---|---|---|---|---|---|---|
{t2}

**Does network prediction survive leaving STRING?** (zero-shot split of `make bench`; each network compared with
popularity on the candidates it covers): {zs}. On STRING the network scorers beat popularity; on the networks not
built from the literature the gain is within noise, so much of the zero-shot "network signal" travels through
literature-derived edges.

Hypotheses by number of supporting networks: {t3}. Per-hypothesis z on every network and `n_networks_supporting`
are in `predictions/drug_repurposing_hypotheses_v3_networks.parquet`.

**Method.** Each network's largest connected component; disease genes (curated + GWAS L2G ≥ 0.5, propagated up
MONDO) restricted to it. Module LCC z with {s['n_perm']} random gene sets per disease and null, BH-FDR per network and
null, computed on the one-sided normal p of z (the empirical p, floored at 1/(n+1), is kept in the parquet). Proximity: closest distance from approved drugs' targets to the disease genes, z against {s['n_perm']}
degree-matched random target sets with the disease genes fixed (the faster null of the v3 benchmark, not v1's
two-sided one), on v1's 531 diseases and approved drugs. A hypothesis is supported on a network if z ≤ {h['z_threshold']} there.

**Caveats.** HuRI covers about half the genome and BioPlex comes from two cell lines, so many diseases and drugs
cannot be tested on them; "not supported" often means "not testable" (see `n_networks_tested`). STRING's physical
subnetwork already includes much of BioPlex and HuRI through its experimental channel, so STRING agreement with them
is partly shared data, and the consensus network contains STRING edges, so it is not literature-free. BioPlex has no stated licence: it is used for these statistics only and never exported.
The predicted-structure network (Cong/Baker 2025, CC0) is approved but Dryad refuses automated downloads; it needs a
manual download into `data/raw/ppi_predicted_2025/`.
""")
