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


def _or(v: dict) -> str:
    return f"{v['odds_ratio']:.2f} ({v['ci'][0]:.2f}–{v['ci'][1]:.2f})"


def signed_md(s: dict | None = None) -> None:
    s = s or load_json("signed")
    p, net, gd, dt, cov, val, sens, hyp = (s["params"], s["signed_network"], s["gene_direction"], s["drug_targets"],
                                          s["coverage"], s["validation"], s["sensitivity"], s["hypotheses"])
    gdd, gdp = gd["direct"], gd["propagated"]
    ge = gd["genetic_vs_expression"]
    names = {"contraindication": "MeDIC / curated contraindications", "onsides_adverse_event": "OnSIDES label adverse events",
             "faers_adverse_event": "FAERS significant ADRs (OT)",
             "onsides_adverse_event_excl_indicated": "OnSIDES adverse events, excluding pairs approved in the disease lineage",
             "faers_adverse_event_excl_indicated": "FAERS significant ADRs, excluding pairs approved in the disease lineage", "time_split_indication": "New phase ≥ 3 indications after 21.09 (time split)",
             "approved_indication": "Approved indications (sanity check, not held out)"}
    rows = "\n".join(
        f"| {names[k]} | {v['a'].replace('likely_', '')} vs {v['b'].replace('likely_', '')} | {v['pairs_a']:,} / {v['pairs_b']:,} "
        f"| {100 * v['rate_a']:.2f}% / {100 * v['rate_b']:.2f}% / {100 * v['rate_unknown']:.2f}% | {_or(v)} | {v['diseases_with_both']:,} |"
        for k, v in val.items())

    def verdict(v: dict) -> str:
        return "yes" if v["ci"][0] > 1 else ("reversed" if v["ci"][1] < 1 else "not significant")
    vd = "; ".join(f"{names[k].split(' (')[0]}: {verdict(v)}" for k, v in val.items())
    srows = "\n".join(f"| {name.replace('_', ' ')} | {_or(v['contraindication'])} | {_or(v['approved_indication'])} |"
                      for name, v in sens.items())
    lab = cov["labels"]
    by = hyp["by_label"]
    rob = hyp["network_robust_by_label"]
    held_out = [k for k in val if k not in ("approved_indication",)]
    ok = [k for k in held_out if val[k]["ci"][0] > 1]
    headline = ("The direction labels do not predict any held-out outcome: they are exploratory, not validated."
                if not ok else f"The direction labels predict {len(ok)} of {len(held_out)} held-out outcomes.")
    write_md("signed", f"""
# Signed therapeutic hypotheses: does the drug push disease genes the right way?

**Finding.** {headline} Do the labels point the right way (odds-ratio 95% CI above 1)? {vd}.
Of {cov['pairs_scored']:,} drug-disease pairs with at least one informative gene, {lab['likely_therapeutic']:,} are labelled
likely_therapeutic, {lab['likely_harmful']:,} likely_harmful and {lab['direction_unknown']:,} direction_unknown. Of the
{hyp['hypotheses']:,} v1 repurposing hypotheses: {', '.join(f'{k} {v:,}' for k, v in sorted(by.items()))}
(network-robust subset: {', '.join(f'{k} {v:,}' for k, v in sorted(rob.items()))}).

| Outcome | comparison (a vs b) | pairs a / b | outcome rate a / b / unknown | odds ratio a vs b (95% CI) | diseases with both labels |
|---|---|---|---|---|---|
{rows}

**Sensitivity** (odds ratios: harmful vs therapeutic for contraindications, therapeutic vs harmful for approved indications):

| Setting | contraindication | approved indication |
|---|---|---|
| main (depth {p['max_depth']}, ≥ {p['min_genes']} gene, genetic direction) | {_or(val['contraindication'])} | {_or(val['approved_indication'])} |
{srows}

**Inputs.**
- Signed network: SIGNOR, {net['edges']:,} directed protein → protein edges over {net['genes']:,} genes
  ({net['positive']:,} activating, {net['negative']:,} inhibiting; {net['conflicting_pairs_dropped']:,} pairs with both signs dropped).
- Gene risk direction (genetic): {gdd['coloc_calls']:,} disease-gene calls from GWAS × molecular-QTL colocalisation
  ({gd['coloc_pairs']:,} colocalising credible-set pairs, CLPP ≥ {p['clpp_min']}) and {gdd['burden_calls']:,} from LoF gene burden;
  {gdd['genetic_calls']:,} combined. Where both exist they agree on {gdd['coloc_agrees_burden']:,} of {gdd['coloc_vs_burden_both']:,} pairs.
  After propagation up MONDO: {gdp['genetic_pairs']:,} pairs over {gdp['genetic_diseases']:,} diseases.
  Expression direction (Expression Atlas) agrees with the genetic direction on {ge['agree']:,} of {ge['pairs']:,} pairs
  ({100 * (ge['fraction'] or 0):.0f}%); it is used only as a sensitivity analysis.
- Drug direction: {dt['signed']:,} of {dt['edges']:,} drug-target edges signed from ChEMBL action type
  ({dt['inhibiting']:,} inhibiting, {dt['activating']:,} activating).
- Coverage: {cov['diseases_with_direction_in_network']:,} diseases have a directed risk gene in SIGNOR; {cov['drugs_with_signed_seed']:,} drugs
  have a signed target in it.

**Method.** A drug sets its targets' activity to its action sign; the sign is propagated along shortest directed
SIGNOR paths (≤ {p['max_depth']} edges; per gene, the majority over all shortest paths, with the agreement fraction).
Therapeutic consistency = mean over reached genes with a genetic risk direction r of (propagated sign × −1 × r).
Labels were fixed before validation: likely_therapeutic if consistency ≥ {p['label_threshold']}, likely_harmful if
≤ −{p['label_threshold']}, otherwise direction_unknown. Outcomes count for a disease when recorded for it or a MONDO
subtype. Odds ratios use a 0.5 Haldane correction; 95% CIs come from {p['n_boot']:,} bootstrap resamples of diseases.

**Caveats.** Coverage is the main limit: SIGNOR is curated signalling, so most drug-disease pairs are not reachable,
and "direction_unknown" usually means "not testable". The GWAS × QTL colocalisation is a lightweight eCAVIAR CLPP on
the 95% credible sets, not OT's coloc/COLOC-PIP table, and its eQTL direction is tissue-agnostic. Adverse-event
outcomes match MedDRA terms to disease names exactly and miss most synonyms, and they are confounded by indication
(a label or FAERS report often names the disease the drug is given for); the "excluding pairs approved in the
disease lineage" rows remove the known indications and were added after the first run showed this pattern. Approved indications are not held out
(the drugs were often developed against these genes), so that row is a sanity check, not a test.
""")
