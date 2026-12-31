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


def _au(v: dict) -> str:
    return f"{v['median_auroc']:.3f} ({v['auroc_ci'][0]:.3f}–{v['auroc_ci'][1]:.3f})"


def regulatory_md(s: dict | None = None) -> None:
    s = s or load_json("regulatory")
    b, a, ts, tb = s["build"], s["locus_agreement"], s["time_split"], s["textbook"]
    lab = {"popularity": "Popularity (21.09 degree)", "l2g": "L2G (max over loci)", "re2g": "rE2G support (max over loci)",
           "re2g_or_l2g": "max(rE2G, L2G)"}

    def table(k: str) -> str:
        sc = ts[k]["scorers"]
        rows = []
        for n in ("popularity", "l2g", "re2g", "re2g_or_l2g"):
            v = sc[n]
            d = "" if n == "popularity" else f"{v['delta_vs_popularity_mean']:+.3f} ({v['delta_vs_popularity_ci'][0]:+.3f} to {v['delta_vs_popularity_ci'][1]:+.3f})"
            r = "" if v.get("median_residual_auroc") is None else f"{v['median_residual_auroc']:.3f}"
            rows.append(f"| {lab[n]} | {_au(v)} | {v['median_auprc']:.3f} | {d} | {r} | {100 * v['positives_with_score']:.0f}% |")
        return "\n".join(rows)
    fair = ts["time_split_genes_non_gwas"]["scorers"]
    dd = fair["re2g_minus_l2g"]
    verdict = ("rE2G beats L2G" if dd["ci"][0] > 0 else "L2G beats rE2G" if dd["ci"][1] < 0 else "rE2G and L2G are indistinguishable")
    beat = [n for n in ("l2g", "re2g") if fair[n]["delta_vs_popularity_ci"][0] > 0]
    tested = [t for t in tb if t["tested"]]
    hits = [t for t in tested if t.get("best_expected_rank") and t["best_expected_rank"] <= 10]
    tbrows = "\n".join(f"| {t['name']} | {t['expected']} | " + (f"{t['best_expected_rank'] or '–'} of {t['biosamples']} | {'; '.join(t['top5'][:3])} |"
                                                            if t["tested"] else "not tested (too few loci) | |") for t in tb)
    write_md("regulatory", f"""
# Enhancer → gene (ENCODE-rE2G) on GWAS loci: does it add to L2G?

**Finding.** On new gene-disease associations from non-GWAS evidence (the fair test), {verdict}
(per-disease AUROC difference {dd['mean']:+.3f}, 95% CI {dd['ci'][0]:+.3f} to {dd['ci'][1]:+.3f}, {ts['time_split_genes_non_gwas']['diseases']} diseases).
{('Beats popularity: ' + ', '.join(lab[n] for n in beat) + '.') if beat else 'Neither beats the popularity baseline.'}
At loci scored by both, the top rE2G gene is the top L2G gene in {100 * a['fraction']:.0f}% ({a['top_gene_agrees']:,} of
{a['loci_with_both']:,}); where they disagree, the rE2G gene has an L2G score in {a['disagree_re2g_gene_has_l2g']:,} loci
(median L2G {a['disagree_re2g_gene_median_l2g']:.2f}). The expected cell type or tissue ranks in the top 10 biosamples for
{len(hits)} of {len(tested)} textbook diseases.

**Coverage.** {b['loci_with_enhancer_link']:,} of {b['gwas_loci_mapped_to_mondo']:,} GWAS credible sets mapped to MONDO have a
95%-set variant inside an rE2G enhancer ({b['locus_gene_links']:,} locus-gene links to {b['genes_linked']:,} genes over
{b['biosamples']} biosamples); {s['disease_gene_pairs']:,} disease-gene pairs over {s['diseases_with_support']:,} diseases after
propagation up MONDO.

**Time split, new associations from non-GWAS sources** ({ts['time_split_genes_non_gwas']['diseases']} diseases,
{ts['time_split_genes_non_gwas']['positives']:,} positives)

| Scorer | median AUROC (95% CI) | median AUPRC | Δ AUROC vs popularity (95% CI) | residual AUROC over popularity | positives with a score |
|---|---|---|---|---|---|
{table('time_split_genes_non_gwas')}

**Time split, all new associations** ({ts['time_split_genes']['diseases']} diseases; circular for L2G, shown for completeness)

| Scorer | median AUROC (95% CI) | median AUPRC | Δ AUROC vs popularity (95% CI) | residual AUROC over popularity | positives with a score |
|---|---|---|---|---|---|
{table('time_split_genes')}

**Where does the genetics act? Textbook check** (biosamples ranked by enrichment z of the disease's locus PP mass in
their enhancers)

| Disease | expected (pattern) | rank of best matching biosample | top 3 biosamples |
|---|---|---|---|
{tbrows}

**Method.** support(locus, gene) = Σ over 95%-set variants of PP × the best rE2G score of an enhancer of that gene
containing the variant; disease support = max over loci, propagated up MONDO. Disease × biosample enrichment = share of
the disease's locus PP mass inside the biosample's enhancers ÷ the fraction of the genome those enhancers cover (merged
intervals); z from a binomial approximation over loci. Scores are compared within each disease, excluding genes
already associated in 21.09; zero-score ties are broken at random; CIs bootstrap diseases.

**Caveats.** Both L2G and rE2G use 26.09 GWAS, which includes studies published after 21.09, so neither is a clean
prospective test; the comparison between them is like for like. The all-associations split is circular for L2G (its
GWAS positives are L2G ≥ 0.5). OT keeps only rE2G links at score ≥ 0.6. Biosample enrichment is a heuristic, not
S-LDSC; enhancer-dense biosamples (immune cells) have more power. Biosamples are ENCODE samples (cell lines,
primary cells, tissues), not single-cell types; Phase 3b adds the single-cell view.
""")


def celltype_genetic_md(s: dict | None = None) -> None:
    s = s or load_json("celltype_genetic")
    hpa = {x["disease"]: x for x in s.get("hpa_lens", [])}
    tb = s["textbook"]
    tested = [t for t in tb if t["tested"]]
    top3 = sum(1 for t in tested if t["rank"] and t["rank"] <= 3)
    top10 = sum(1 for t in tested if t["rank"] and t["rank"] <= 10)
    h_top3 = sum(1 for t in tested if (hpa.get(t["disease"], {}).get("best_rank") or 999) <= 3)
    fc = s.get("cell_level_check", [])
    rho = sorted(x["spearman_z"] for x in fc)
    same_top = sum(1 for x in fc if x["top_cell_level"] == x["top_pseudobulk"])
    fid = (f"For the {len(fc)} textbook disease terms, the full per-cell scDRS normalisation and the pseudobulk shortcut give "
           f"cell-type z-scores with Spearman ρ {rho[0]:.3f}–{rho[-1]:.3f} (median {rho[len(rho) // 2]:.3f}) and the same top cell type "
           f"in {same_top} of {len(fc)}.") if fc else ""

    def row(t: dict) -> str:
        h = hpa.get(t["disease"], {})
        hr = f"{h['best_rank']} of {h['of']}" if h.get("best_rank") else "–"
        if not t["tested"]:
            return f"| {t['disease']} | not tested (too few weighted genes) | | | {hr} |"
        r = f"{t['rank']} of {t['of']}" if t["rank"] else f"not found ({t['of']} types)"
        q = f"{t['best_q']:.3f}" if t.get("best_q") is not None else ""
        return f"| {t['disease']} | {r} | {q} | {'; '.join(t['top3'])} | {hr} |"
    write_md("celltype_genetic", f"""
# Genetics-weighted cell types (scDRS-style) on Tabula Sapiens

**Finding.** The expected cell type ranks in the top 3 for {top3} of {len(tested)} textbook diseases (top 10: {top10});
the expression-only HPA lens (v2) puts it in the top 3 for {h_top3} of the same {len(tested)}.
{s['diseases_with_significant_type']:,} of {s['diseases']:,} diseases have at least one cell type at FDR ≤ 5%
({s['significant']:,} of {s['tests']:,} disease × cell-type tests). The test is calibrated: for {s['calibration']['random_sets']} random gene
sets, {100 * s['calibration']['share_p_below_005_pooled']:.1f}% of cell types have p < 0.05 (normal-tail p:
{100 * s['calibration']['share_p_below_005_normal_tail']:.1f}%). So almost every disease has *some* cell type
where its genes are more specific than mean- and variance-matched control genes; read the ranking, not the p-value.

| Disease | rank of expected cell type | q | top 3 cell types (Tabula Sapiens) | HPA lens rank (v2) |
|---|---|---|---|---|
{chr(10).join(row(t) for t in tb)}

**Data.** Tabula Sapiens in CZ CELLxGENE Census {s['census_version']} (CC BY 4.0): {s['cells']:,} primary 10x cells sampled
(≤ {s['n_per_type']} per cell type) over {s['cell_types']} cell types and {s['tissues']} tissues; {s['genes']:,} protein-coding
genes; log1p counts per 10k.

**Method.** scDRS (Zhang et al. 2022) with two documented approximations: gene weights are curated causal genes
(1.0) and GWAS L2G scores (max over credible sets, propagated up MONDO; weight ≥ {s['w_min']}, top {s['max_genes']}),
instead of MAGMA z-scores; genes are standardised across cells instead of scDRS's technical-variance model. Per cell:
weighted mean standardised expression of the disease genes, normalised by {s['k_ctrl']} control gene sets matched on
mean and variance bins; per cell type: mean score, z and Monte-Carlo p against the same statistic for the control
sets, a pooled-null p (every control set's z in every cell type) and Benjamini-Hochberg over all tests. Third deviation: scDRS normalises every cell by its own control scores before
averaging; skipping that makes the cell-type mean linear, so it is computed from a cell type × gene pseudobulk
(seconds per disease instead of minutes). {fid}

**Caveats.** Cells are sampled per cell type, so rare and common types weigh equally. Controls match genes on mean and variance, not on
cell-type specificity, so tissue-restricted disease genes produce many significant cell types; medullary thymic
epithelial cells, which express thousands of tissue-restricted antigens (AIRE), rank high for many diseases for that
reason. The textbook patterns were fixed before the
run: Tabula Sapiens has no "basal cell of epidermis", and its generic "basal cell" (2nd for epidermolysis bullosa) may
be airway or epidermal, so that pair counts as not found. Mendelian diseases are driven by their curated genes,
so for them this is a weighted expression lens rather than a GWAS one. Tabula Sapiens lacks some cell types (e.g. few
retinal and enteric neural cells), which caps what any lens can find there.
""")


def protein_biomarker_md(s: dict | None = None) -> None:
    s = s or load_json("protein_biomarker")
    ks, tb, ct = s["known_share"], s["textbook"], s["cis_and_trans"]
    ts = s["time_split"]["time_split_genes_non_gwas"]
    lab = {"popularity": "Popularity (21.09 degree)", "l2g": "L2G (max over loci)", "eqtl_coloc": "eQTL coloc (max CLPP)",
           "pqtl_coloc": "cis-pQTL coloc (max CLPP)", "pqtl_cis_and_trans": "cis + trans pQTL coloc"}
    rows = []
    for n in ("popularity", "l2g", "eqtl_coloc", "pqtl_coloc", "pqtl_cis_and_trans"):
        v = ts["scorers"][n]
        d = "" if n == "popularity" else f"{v['delta_vs_popularity_mean']:+.3f} ({v['delta_vs_popularity_ci'][0]:+.3f} to {v['delta_vs_popularity_ci'][1]:+.3f})"
        rows.append(f"| {lab[n]} | {_au(v)} | {d} | {100 * v['positives_with_score']:.1f}% |")
    krow = {"pqtl": "cis-pQTL coloc (shipped)", "pqtl_cis_and_trans": "cis + trans pQTL coloc", "eqtl": "eQTL coloc"}
    krows = "\n".join(f"| {krow[k]} | {v['pairs']:,} | {100 * v['share_known']:.2f}% | {100 * v['null_mean']:.2f}% | {v['fold']:.1f}× | {v['p_perm']:.3f} |"
                      for k, v in ks.items())
    found = [t for t in tb if t["found"]]
    signed = [t for t in found if t.get("expected") is not None]
    agree = [t for t in signed if t["direction"] == t["expected"]]
    arrow = {1: "↑ risk", -1: "↓ risk", 0: "split"}
    exp = {1: "↑ risk", -1: "↓ risk", None: "not settled"}
    tbrows = "\n".join(f"| {t['gene']} | {t['disease']} | " + (f"{t['clpp']:.2f} | {arrow[t['direction']]} |" if t["found"] else "not colocalising | |")
                       + f" {exp[t.get('expected')]} |" for t in tb)
    dg = s["deng"]
    write_md("protein_biomarker", f"""
# Plasma proteins → disease: cis-pQTL × GWAS colocalisation

**Finding.** {s['pairs']:,} protein–disease pairs ({s['genes']:,} proteins, {s['diseases']:,} diseases) share a causal
variant between a cis-pQTL and a GWAS credible set. {s['edges_shipped']:,} ship as the new `PROTEIN_BIOMARKER_OF` edges (gene → disease,
statistical; {s['edges_dropped_disease_not_in_mondo']} pairs dropped because Open Targets maps them to MONDO terms absent from DIG's MONDO release). {100 * ks['pqtl']['share_known']:.1f}% of these pairs are disease genes already known from non-GWAS evidence,
{ks['pqtl']['fold']:.1f}× the rate with disease labels shuffled (eQTL coloc: {ks['eqtl']['fold']:.1f}×). Including
trans-pQTLs gives {ct['pairs']:,} pairs but only {ks['pqtl_cis_and_trans']['fold']:.1f}× enrichment, because trans hubs move
hundreds of proteins at once, so they are not shipped. {len(found)} of {len(tb)} textbook protein–disease pairs colocalise; where
the literature fixes the direction, {len(agree)} of {len(signed)} match it. As a predictor of *new* disease genes it is no better than chance
(scores {100 * ts['scorers']['pqtl_coloc']['positives_with_score']:.1f}% of positives). Read it as a mechanism label on known
associations, not a discovery tool.

**Known disease genes among colocalising pairs** (non-GWAS Open Targets 26.09 evidence, score ≥ 0.5;
1,000 permutations of disease labels)

| Pairs | n | already known | expected (shuffled) | fold | p |
|---|---|---|---|---|---|
{krows}

**Textbook pairs** (direction: effect on disease risk of alleles that raise the plasma protein)

| Protein | Disease | max CLPP | direction | expected |
|---|---|---|---|---|
{tbrows}

**Time split, new associations from non-GWAS sources** ({ts['diseases']} diseases, {ts['positives']:,} positives)

| Scorer | median AUROC (95% CI) | Δ AUROC vs popularity (95% CI) | positives with a score |
|---|---|---|---|
{chr(10).join(rows)}

**Coverage.** {s['proteins_measured']:,} proteins have pQTL studies (UKB-PPP EUR, Sun 2018). Of the {s['genes']:,} colocalising
proteins, {s['gene_overlap_with_eqtl']:,} also colocalise through an eQTL for some disease and {s['genes_pqtl_only']:,} only
through the pQTL; {s['pairs_also_eqtl']:,} of the {s['pairs']:,} pairs are also eQTL-coloc pairs. Direction: {s['direction']['risk_up']:,}
pairs raise risk with higher protein, {s['direction']['risk_down']:,} lower it.

**Observational check (Deng et al., Cell 2025).** {dg['note'] if not dg['available'] else 'Tables present: ' + ', '.join(dg['files'])}.
That source is CC BY-NC: it can only validate locally and never ships.

**Method.** eCAVIAR CLPP = Σ over shared 95%-set variants of PP_GWAS × PP_pQTL; pairs with CLPP ≥ 0.01. cis = Open Targets
`isTransQtl` false. Edge score = max CLPP over locus pairs; direction = sign of the CLPP-weighted product of effect signs.
Time-split scores are propagated up MONDO (max).

**Caveats.** Colocalisation is not Mendelian randomisation: LD with a nearby causal gene, and pQTLs that are really
protein-altering variants changing antibody binding (epitope effects on the Olink assay), both give colocalisation
without the protein level mattering. UKB-PPP is European-ancestry Olink; plasma levels need not reflect tissue
levels. The GWAS side uses 26.09 credible sets, so the time split is not fully prospective.
""")


def metabolomics_md(s: dict | None = None) -> None:
    s = s or load_json("metabolomics")
    g, c, ch, tb, ml = s["gwas"], s["coloc"], s["chebi"], s["textbook"], s["metabolights"]
    top3 = [t for t in tb if t["rank"] and t["rank"] <= 3]
    top10 = [t for t in tb if t["rank"] and t["rank"] <= 10]
    rows = "\n".join(f"| {t['trait']} | {t['disease']} | " + (f"{t['rank']} of {t['diseases_reached']} | {t['loci']:,} |" if t["found"] else "not colocalising | |")
                     for t in tb)
    mrow = ("" if not ml.get("available") else f"""
**MetaboLights** (EB-eye dump, {ml['studies']:,} studies). The `disease` field is filled in {ml['disease_field_filled']} studies.
{ml['human_studies']:,} are human; {ml['human_studies_title_names_mondo_disease']:,} of those name a MONDO disease in the title
({ml['distinct_mondo_diseases_in_titles']} distinct diseases). {ml['studies_with_chebi']:,} studies list ChEBI-identified metabolites
({ml['distinct_chebi']:,} distinct ChEBI ids), but without per-metabolite effect sizes or case/control direction.
Usable as a pointer to experimental data, not as metabolite–disease evidence.
""")
    write_md("metabolomics", f"""
# Metabolomics without HMDB: what open data can supply (evaluation, report only)

**Finding.** Metabolite GWAS colocalisation is a usable open source of metabolite–disease links. {c['traits']:,} of
{g['traits']:,} metabolite and lipid traits share a causal variant with at least one of {c['diseases']:,} diseases
({c['trait_disease_pairs']:,} trait–disease pairs; {c['clpp_ge_0_5']:,} with CLPP ≥ 0.5). It ranks the textbook disease in the top 3 for
{len(top3)} of {len(tb)} classic analytes (top 10: {len(top10)}). Two problems keep it out of the graph for now. First, it is dense:
each textbook trait reaches {min(t['diseases_reached'] for t in tb)}–{max(t['diseases_reached'] for t in tb)} diseases. Second, {ch['with_chebi_xref']} of {ch['metabolite_traits']:,} EFO metabolite traits
carry a ChEBI cross-reference in the Open Targets export, so they cannot join DIG's ChEBI-keyed metabolite nodes. MetaboLights
cannot fill the gap: no disease annotation, no effect sizes.

**GWAS side.** {g['studies']:,} GWAS Catalog studies of {g['traits']:,} traits (descendants of EFO "metabolite measurement" and
"lipid measurement", plus urate, glucose, bilirubin and serum creatinine); {g['traits_single_named_metabolite']:,} traits are a
single named metabolite (not a ratio or an unidentified "X-" feature).

**Textbook check** (expected disease's rank among all diseases colocalising with the trait, by distinct disease loci)

| Trait | Expected disease | rank | colocalising disease loci |
|---|---|---|---|
{rows}
{mrow}
**What would make this shippable.** (1) A trait → ChEBI map: the EFO OWL's logical definitions or ChEBI's own name
table (both need a licence-gate entry). (2) A specificity filter: keep a trait–disease pair only when it beats the
trait's background rate of colocalisation across diseases (as 4a's permutation does). (3) Direction, which the
coloc already records, checked against known biology (higher urate → gout).

**Caveats.** Colocalisation counts here are inflated by the many GWAS of the same trait (glucose: hundreds of studies)
and by large disease GWAS. Ranks use raw locus counts, so diseases with large GWAS are favoured. Not
Mendelian randomisation.
""")


def perturbation_md(s: dict | None = None) -> None:
    s = s or load_json("perturbation")
    ev, rp, ta = s["evaluation"], s.get("replicability_lincs_vs_tahoe"), s["tahoe"]
    gb = f"{ta['stream']['gb_read']:.1f} GB" if ta.get("stream") else "full"
    lab = {"reversal_lincs": "LINCS L1000 consensus", "reversal_tahoe": "Tahoe-100M pseudobulk"}
    split_lab = {"time_split_indications": "Time split (new late-phase indications, 21.09 → 26.09)",
                 "zero_shot_disease": "Zero-shot disease (category held out)"}
    rows, beats, chance = [], [], []
    for sp, by in ev.items():
        for k, r in by.items():
            if "scorers" not in r:
                rows.append(f"| {split_lab[sp]} | {lab[k]} | {r['diseases']} | | | {r['note']} |")
                continue
            v, p = r["scorers"][k], r["scorers"]["popularity"]
            d = f"{v['delta_vs_popularity_mean']:+.3f} ({v['delta_vs_popularity_ci'][0]:+.3f} to {v['delta_vs_popularity_ci'][1]:+.3f})"
            rows.append(f"| {split_lab[sp]} | {lab[k]} | {r['diseases']} / {r['candidate_drugs']:,} | {_au(v)} | {_au(p)} | {d} |")
            if v["delta_vs_popularity_ci"][0] > 0:
                beats.append(f"{lab[k]} on {sp}")
            if v["auroc_ci"][0] > 0.5:
                chance.append(f"{lab[k]} on {split_lab[sp].split(' (')[0].lower()}")
    rep = ("" if not rp or "same_drug_median_cosine" not in rp else
           f"""**Do the two drug sources agree?** For the {rp['shared_drugs']} drugs profiled by both, the same drug's LINCS and Tahoe
signatures have median cosine {rp['same_drug_median_cosine']:.3f}, against {rp['random_pair_median_cosine']:.3f} for random drug pairs;
{100 * rp['share_same_above_null_95pct']:.0f}% of same-drug pairs exceed the 95th percentile of random pairs
(one-sided Mann–Whitney p = {rp['p_mannwhitney']:.1e}). Different cell lines, platforms and doses, so low agreement is expected.
""")
    write_md("perturbation", f"""
# Perturbation signatures: does reversing a disease's expression signature find its drugs?

**Finding.** {('Beats popularity: ' + '; '.join(beats) + '.') if beats else 'No signature source beats the popularity baseline on either split.'}
{('Better than chance (AUROC CI above 0.5): ' + '; '.join(chance) + '.') if chance else 'No source is distinguishable from chance.'}
Signature reversal is a weak, largely independent signal, kept as one input for the Phase 5 ensemble rather than
a stand-alone predictor.

**Data.** {s['disease_signatures']} diseases have an Expression Atlas signature with ≥ 10 differentially expressed landmark
genes (of {s['landmark_genes']} L1000 landmarks). Drugs: LINCS {s['lincs']['drugs']:,} (ChEMBL-mapped DrugBank consensus
signatures); Tahoe-100M {ta.get('drugs', 0)} drugs over {ta.get('cell_lines', 0)} cancer cell lines from {ta['shards']:,} streamed
shards, {ta.get('drugs_mapped_to_chembl', 0)} matched to ChEMBL by name ({ta['drugs_with_signature']} with a signature after merging salts).

| Split | Drug signatures | diseases / drugs evaluated | reversal AUROC (95% CI) | popularity AUROC | Δ vs popularity (95% CI) |
|---|---|---|---|---|---|
{chr(10).join(rows)}

{rep}
**Method.** Disease signature = mean log2 fold change per landmark gene over Expression Atlas contrasts (OT 26.09 evidence;
genes not called differentially expressed = 0). LINCS: consensus moderated z (Himmelstein et al., figshare 3085426,
from GSE92742 level 5). Tahoe: DESeq2 Wald statistic vs DMSO at each drug × cell line's highest dose, averaged over cell
lines; the {gb} table was streamed shard by shard and only landmark rows kept. Drug signatures are z-scored across
genes. Reversal = −cosine(disease, drug). Each source is evaluated only on the drugs it covers and on diseases with a
signature and ≥ 1 positive among those drugs, against popularity on the same restricted split.

**Caveats.** Expression Atlas gives only significant genes, so disease signatures are sparse. Tahoe profiles cancer
cell lines and LINCS mostly cancer lines too: non-cancer disease tissue is not modelled. Drug name matching to ChEMBL
can miss or mis-map salts and synonyms. Few diseases pass all filters on the time split, so CIs are wide.
""")


def _lead(x: dict) -> str:
    """A factor's top three features over its two strongest layers (from the JSON, not hand-labelled)."""
    vs = sorted(x["top_features"], key=lambda v: -x["r2_per_view"][v])[:2]
    return "; ".join(", ".join(t[0] for t in x["top_features"][v][:3]) for v in vs if x["top_features"][v])


def _phase4_glance() -> str:
    """One line per Phase 4 layer, read from that layer's report JSON (skipped if the report is missing)."""
    out = []
    try:
        p = load_json("protein_biomarker")
        k, t = p["known_share"]["pqtl"], p["time_split"]["time_split_genes"]["scorers"]["pqtl_coloc"]
        out.append(f"- **4a Proteomics** ([protein_biomarker.md](protein_biomarker.md)): {p['pairs']:,} cis-pQTL × GWAS "
                   f"protein–disease pairs ({p['genes']} proteins, {p['diseases']} diseases); {k['share_known'] * 100:.1f}% are "
                   f"known disease genes vs {k['null_mean'] * 100:.2f}% shuffled ({k['fold']:.1f}×), but time-split AUROC "
                   f"{t['median_auroc']:.3f}. Ships as PROTEIN_BIOMARKER_OF ({p['edges_shipped']:,} edges).")
    except (FileNotFoundError, KeyError):
        pass
    try:
        m = load_json("metabolomics")
        tb = m["textbook"]
        out.append(f"- **4b Metabolomics** ([metabolomics.md](metabolomics.md)): {m['coloc']['traits']:,} metabolite GWAS traits "
                   f"colocalise with {m['coloc']['diseases']:,} diseases; textbook pairs top-3 "
                   f"{sum(1 for x in tb if x['rank'] and x['rank'] <= 3)}/{len(tb)}, top-10 "
                   f"{sum(1 for x in tb if x['rank'] and x['rank'] <= 10)}/{len(tb)}; {m['chebi']['with_chebi_xref']} ChEBI "
                   f"cross-references. Report only.")
    except (FileNotFoundError, KeyError):
        pass
    try:
        q = load_json("perturbation")
        cells, sig = [], 0
        for sp, by in q["evaluation"].items():
            for k, r in by.items():
                if "scorers" in r:
                    v, pp = r["scorers"][k], r["scorers"]["popularity"]
                    sig += v["delta_vs_popularity_ci"][0] > 0
                    cells.append(f"{k.removeprefix('reversal_')} {sp.split('_')[0]} {v['median_auroc']:.2f} vs {pp['median_auroc']:.2f}")
        out.append(f"- **4c Perturbation** ([perturbation.md](perturbation.md)): signature-reversal AUROC vs popularity: "
                   f"{'; '.join(cells)}; {sig} of {len(cells)} beat popularity (Δ CI above 0). Kept as a weak input for Phase 5, not shipped.")
    except (FileNotFoundError, KeyError):
        pass
    return ("**Phase 4 at a glance.**\n\n" + "\n".join(out)) if out else ""


def omics_integration_md(s: dict | None = None) -> None:
    s = s or load_json("omics_integration")
    f, V = s["factors"], s["views"]
    cross = [x for x in f if x["factor"] in s["cross_category_factors"]]
    e2 = sorted(x["eta2_category"] for x in f)
    med = e2[len(e2) // 2]

    def feats(x: dict) -> str:
        return "; ".join(f"*{v.replace('_', ' ')}*: " + ", ".join(t[0] for t in ts[:4]) for v, ts in x["top_features"].items() if ts)
    rows = "\n".join(f"| {x['factor']} | {x['r2_total']:.1f} | " + " | ".join(f"{x['r2_per_view'][v]:.1f}" for v in V)
                     + f" | {x['eta2_category']:.2f} | {', '.join(x['top_diseases'][:3])} |" for x in f)
    detail = "\n".join(f"- **Factor {x['factor']}** ({x['r2_total']:.1f}% variance; η² {x['eta2_category']:.2f}). {feats(x)}. "
                       f"High: {', '.join(x['top_diseases'][:4])}. Low: {', '.join(x['bottom_diseases'][:3])}." for x in f)
    hist = ", ".join(f"{n} layers: {c}" for n, c in s["layer_count_histogram"].items())
    dropped = "; ".join(f"{v} ({why})" for v, why in s.get("views_dropped", {}).items()) or "none"
    write_md("omics_integration", f"""
# Multi-omics integration (MOFA+): shared axes across disease layers

**Finding.** {s['factors_fitted']} factors over {s['diseases']:,} diseases with ≥ 3 independent layers ({hist}).
{sum(1 for x in f if x['eta2_category'] >= s['eta2_threshold'])} of {len(f)} factors have η² ≥ {s['eta2_threshold']} by MONDO top-level category
(median {med:.2f}, so category explains a modest share even of those); {len(cross)} cut across categories
(η² < {s['eta2_threshold']} with ≥ 1% variance explained: factors {', '.join(str(x['factor']) for x in cross) or 'none'}), and those are
small ({', '.join(f"{x['r2_total']:.1f}%" for x in cross) or '–'} of variance). The two largest factors are led by
{_lead(f[0])} and by {_lead(f[1])}, which reflects what the cohort is: {s['samples_per_view']['metabolites']:,} of the {s['diseases']:,} diseases have
metabolite-GWAS colocalisation and {s['samples_per_view']['proteins']:,} have cis-pQTL colocalisation, but only
{s['samples_per_view'].get('phenotypes', 0)} have HPO phenotypes. This is an integration of common-disease GWAS seen through
several lenses, not an independent multi-omics atlas.

{_phase4_glance()}

**Variance explained (%) per layer and factor**, η² by MONDO category, top diseases

| Factor | total | {' | '.join(v.replace('_', ' ') for v in V)} | η² | highest-loading diseases |
|---|---|{'---|' * len(V)}---|---|
{rows}

**Factors in detail** (top-weighted features per layer, for layers where the factor explains ≥ 0.5%)

{detail}

**Coverage.** Diseases per layer: {', '.join(f"{v.replace('_', ' ')} {n:,}" for v, n in s['samples_per_view'].items())}.
Features per layer: {', '.join(f"{v.replace('_', ' ')} {n:,}" for v, n in s['features_per_view'].items())}. Dropped views: {dropped}.

**Method.** MOFA+ (mofapy2) with {s['factors_fitted']} factors, ARD and spike-and-slab priors on weights, views scaled to
unit variance, Gaussian likelihood for every view (the Bernoulli likelihood diverged on these sparse binary matrices).
Diseases are direct MONDO annotations (no propagation). Binary layers keep features seen in ≥ 5 diseases (≤ 500 most
frequent). Missing layers are missing values, not zeros. η² = share of a factor's variance explained by the disease's
MONDO top-level category.

**Deviation.** The plan counts ≥ 3 layers. Tissues and cell types are computed from the disease genes, so they are fitted
but not counted; proteins and metabolites are GWAS colocalisations and also share the genes' GWAS origin, which is
why these layers co-occur.

**Caveats.** Factor numbering and signs are arbitrary. Parent and child MONDO terms (e.g. "coronary artery disorder"
and "coronary atherosclerosis") both enter when both carry direct annotations, so some factors are partly
redundant disease groupings. A single seed and K; factors with < 1% variance are not robust.
""")


# ------------------------------------------------------------------------------------------------ Phase 5
def _bench_rows(names: list[str]) -> str:
    """Leaderboard rows for the named scorers on every split (from benchmark.json), or '' if not benchmarked yet."""
    b = load_json("benchmark")
    if not b:
        return ""
    rows = []
    for sp, s in b["splits"].items():
        lb = {r["scorer"]: r for r in s["leaderboard"]}
        for n in names:
            if n in lb and "delta_vs_popularity_mean" in lb[n]:
                r = lb[n]
                rows.append(f"| {sp} | {n} | {r['median_auroc']:.3f} ({r['median_auroc_ci'][0]:.3f}–{r['median_auroc_ci'][1]:.3f}) "
                            f"| {lb['popularity']['median_auroc']:.3f} | {r['delta_vs_popularity_mean']:+.3f} "
                            f"({r['delta_vs_popularity_ci'][0]:+.3f} to {r['delta_vs_popularity_ci'][1]:+.3f}) "
                            f"| {100 * r['beats_popularity_share']:.0f}% |")
    if not rows:
        return ""
    return ("| Split | Scorer | median AUROC (95% CI) | popularity | Δ mean vs popularity (95% CI) | beats popularity |\n"
            "|---|---|---|---|---|---|\n" + "\n".join(rows))


def text_md(s: dict | None = None) -> None:
    s = s or load_json("text")
    ab = s["map_ablation"]["blocks"]
    keys = [("knn10_share_gene", "10-NN share a curated gene"), ("knn10_same_category", "10-NN same MONDO category"),
            ("auroc_shared_gene_pairs", "AUROC, gene-sharing pairs")]
    t = "\n".join(f"| {b} | " + " | ".join(f"{v[k]:.3f}" for k, _ in keys) + " |" for b, v in ab.items())
    d = {k: ab["pubmedbert"][k] - ab["tfidf"][k] for k, _ in keys}
    lk = s["leakage"]
    bench = _bench_rows(["text_gene_centroid", "text_disease_gene", "text_similar_diseases"])
    write_md("text", f"""
# Text embeddings (Phase 5a): a biomedical sentence encoder replaces TF-IDF in the Map

**Finding.** On the Map's held-out-structure test ({s['map_ablation']['diseases']:,} diseases), the PubMedBERT sentence
encoder changes the share of 10 nearest neighbours that share a curated gene by {d['knn10_share_gene']:+.3f}, the share in the
same MONDO category by {d['knn10_same_category']:+.3f}, and the AUROC for gene-sharing disease pairs by
{d['auroc_shared_gene_pairs']:+.3f}, relative to TF-IDF. The Map's text block now uses the encoder (PCA to 64-d); TF-IDF is kept
as an ablation.

| Text block | {' | '.join(n for _, n in keys)} |
|---|---|---|---|
{t}

**Gene text leakage audit.** For time-split positives (new 2021→2026 associations), the gene's text names the disease
(label or synonym) in {100 * lk['share_positive_text_names_disease']:.2f}% of pairs, against {100 * lk['share_random_pair']:.2f}% of random
disease-gene pairs and {100 * lk['share_training_pair']:.2f}% of training (pre-2021) pairs
({lk['ratio_positive_vs_random']:.1f}× random). Gene summaries are a 2026 snapshot, so some of what a text scorer "predicts" on the
time split may be text written after the association was found.

{('**Text scorers on the benchmark** (from `benchmark.json`):' + chr(10) + chr(10) + bench) if bench else ''}

**Method.** Encoders: {', '.join(f"{k} = {v['model']}@{v['revision'][:7]} ({v['pooling']} pooling)" for k, v in s['encoders'].items())}; local
inference, 256 tokens, L2-normalised. Disease text: MONDO label, synonyms, definition. Gene text ({s['gene_text']['genes']:,} genes; {s['gene_text']['with_ncbi_summary']:,}
with an NCBI Gene summary): symbol, approved name, NCBI summary, UniProt function (OT 26.09). Scorers: text_gene_centroid
(GenePT-style centroid of the disease's training genes), text_disease_gene (disease text vs gene text, no labels),
text_similar_diseases (drugs of the 25 nearest training diseases in text space, lineage excluded).

**Caveats.** BioLORD-2023 was not used (it needs UMLS and SNOMED CT licences). Text sees names, so category agreement is
partly lexical. The encoder was not fine-tuned on DIG.
""")


def trials_md(s: dict | None = None) -> None:
    s = s or load_json("trials")
    sc, m, hn = s["stop_category"], s["mapped"], s["hard_negatives"]
    cats = ", ".join(f"{k} {v:,}" for k, v in sc.items())
    write_md("trials", f"""
# Clinical-trial labels (Phase 5f): failed trials as hard negatives

**Finding.** {s['studies_interventional_drug']:,} interventional drug/biological trials; {s['stopped']:,} were terminated, suspended or
withdrawn ({s['stopped_with_reason']:,} with a reason). Stop reasons: {cats}. {m['trials_with_pair']:,} trials map to at least one
MONDO disease × ChEMBL drug pair ({m['pairs']:,} distinct pairs, {m['diseases']:,} diseases, {m['drugs']:,} drugs).
**{hn['pairs']:,} hard negatives** ({hn['diseases']} diseases, {hn['drugs']} drugs): a phase ≥ 2 trial stopped for efficacy and the pair
never reached phase ≥ 3 or approval. They are used in `benchmark.md` ("held-out positives vs trial failures") and as
counter-evidence in Phase 5e; never as graph edges.

**Method.** ClinicalTrials.gov API v2 bulk export, streamed from the zip (never unpacked). Conditions: CT.gov's derived
MeSH condition terms, mapped to MONDO through MONDO's MeSH cross-references (exact id). Interventions: name and other
names, mapped to ChEMBL parents through Open Targets 26.09 drug names, synonyms and trade names (exact,
case-insensitive, parenthetical dose text removed). why_stopped: keyword rules with precedence efficacy > safety >
business > enrolment > other; known-answer tests in `tests/test_trials_v3.py`.

**Caveats.** Keyword rules miss free-text reasons and cannot tell "futility for this dose" from "the drug does not
work". Exact MeSH and name matching under-maps (combination products, codes like ABC-123). A failed trial for one
population or line of therapy is not proof the drug never works for the disease. ClinicalTrials.gov terms were not
read in full, so the data stay local (data/processed, gitignored) and never reach the web bundle.
""")


def hypotheses_md(s: dict | None = None) -> None:
    s = s or load_json("hypotheses")
    a, pc = s["against"], s["probability_by_counter_evidence"]
    agree = " · ".join(f"{k}: {v:,}" for k, v in sorted(s["components_top10_hist"].items(), key=lambda kv: int(kv[0])))
    nets = " · ".join(f"{k}: {v:,}" for k, v in sorted(s["networks_supporting_hist"].items(), key=lambda kv: int(kv[0])))
    write_md("hypotheses", f"""
# Hypotheses with uncertainty and counter-evidence (Phase 5e)

**Finding.** Of {s['hypotheses']:,} drug-repurposing hypotheses ({s['diseases']} diseases), the ensemble scores {s['scored_by_ensemble']:,};
median calibrated probability {s['ensemble_probability_median']:.4f}. {s['in_conformal_90']:,} fall inside the disease's 90% conformal set and
{s['in_conformal_80']:,} inside the 80% set. {a['any_of_harmful_contraindicated_trials']:,} carry at least one strong piece of counter-evidence
(harmful direction {a['likely_harmful']:,}; contraindicated in the disease lineage {a['contraindicated_in_lineage']:,}; a trial in the lineage
failed for efficacy {a['trials_failed_efficacy']:,} or stopped for safety {a['trials_stopped_safety']:,}). Median probability with counter-evidence
{pc['with']:.4f}, without {pc['without']:.4f}. {a['target_safety_events_any']:,} hypotheses involve a drug whose targets have a recorded safety
liability (common; shown, not counted as evidence against).

**Robustness.** Components (of {len(s['components'])}) ranking the drug in the disease's top 10%: {agree}. Interactomes supporting
(Phase 1): {nets}. Supporting paths from the path model exported for {s['with_paths']:,} hypotheses (top 5 per disease).

**Method.** Production split: current graph, every current indication as a training label. Components:
{', '.join(s['components'])}. Calibration and conformal thresholds come from the zero-shot split's cross-fitted stacker
(thresholds: {', '.join(f"{100 * (1 - float(k)):.0f}% set p ≥ {v:.4f}" for k, v in s['conformal_thresholds'].items())}). Counter-evidence: MeDIC
contraindications (text-mined), Phase 2 signed label, OT target safety events, ClinicalTrials.gov (local only).

**Caveats.** The conformal guarantee is marginal over zero-shot held-out positives, not per hypothesis, and assumes
production diseases resemble the zero-shot ones. Covariates use the mean and SD saved from the zero-shot fit, but
production popularity counts every current indication while zero-shot popularity excluded the hidden lineage, so
production scores sit on a shifted popularity distribution. A covariate that was constant on the zero-shot split
(the earlier-trial flag) is ignored. Ranks use the stacker logit; the calibrated probability has ties. Paths
are gradient-importance paths of one model, an explanation of the model, not of biology.
""")


# ------------------------------------------------------------------------------------------------ Phase 6
def trajectories_md(s: dict | None = None) -> None:
    s = s or load_json("trajectories")
    m, r = s["multilayer"], s["reducibility"]
    ages = s["ages"]
    sens = "\n".join(f"| {x['omega']} | {x['communities_reported']} | {x['spanning_ge_2_ages']} | {x['trajectories']} "
                     f"| {100 * x['codes_in_more_than_one_community']:.0f}% | {x['seed_ari_mean']:.2f} |" for x in s["omega_sensitivity"])
    a = s["all_significant_pairs"]

    def traj_rows(ts: list[dict]) -> str:
        rows = []
        for t in ts:
            first = t["ages"][0]
            start = ", ".join(f"{n} ({c})" if n != c else c for c, n in t["by_age"][first][:5])
            later = "; ".join(f"{g}: {', '.join(v[:4])}" for g, v in t["entering"].items() if g != first and v)
            rows.append(f"| {t['community']} | {t['n_codes']} | {t['ages'][0]} to {t['ages'][-1]} | {start} | {later or '–'} |")
        return "| Community | ICD codes | Ages | Codes at the first age | Codes entering later |\n|---|---|---|---|---|\n" + "\n".join(rows)
    sx = s["sex_specific"]
    if sx["run"]:
        sex = "\n".join(f"- **{k.capitalize()}**: {v['communities_reported']} communities, {v['trajectories']} spanning ≥ {s['min_span']} "
                        f"consecutive age groups; {100 * v['codes_in_more_than_one_community']:.0f}% of codes change community with age."
                        for k, v in sx.items() if k != "run")
    else:
        sex = f"**Not run:** {sx['reason']}. The committed pair table pools the sexes."
    g = s["genetic"]
    if g["run"]:
        o = g["overall"]
        gen = (f"On the {g['network']} interactome, {o['edges_with_genes']:,} of {o['edges']:,} within-community comorbidity pairs have "
               f"disease genes on both sides; {100 * o['non_genetic_share']:.0f}% of those share no gene and have non-overlapping modules "
               "(s_AB ≥ 0). Per trajectory community: "
               + "; ".join(f"#{k} {100 * v['non_genetic_share']:.0f}% of {v['edges_with_genes']}" for k, v in g["by_trajectory"].items()
                           if v["non_genetic_share"] is not None) + ".")
    else:
        gen = f"**Not run:** {g['reason']}."
    js = sorted(r["js_distance"].items(), key=lambda kv: kv[1])
    steps = "\n".join(f"| {x['n_layers']} | {('+'.join(x['merged'][0]) + ' ∪ ' + '+'.join(x['merged'][1])) if x['merged'] else '(all layers separate)'} "
                      f"| {'–' if x['distance'] is None else format(x['distance'], '.3f')} | {x['q']:.4f} |" for x in r["steps"])
    groups = "; ".join(" + ".join(x) for x in r["redundant_groups"]) or "none"
    kept = ", ".join(" + ".join(x) for x in r["best_layers"])
    rs = "\n".join(f"- Diseases in ≥ {x['min_layers']} layers ({x['diseases']:,}): best at {x['best_n_layers']} layer(s) "
                   f"({', '.join(' + '.join(g) for g in x['best_layers'])}), q = {x['best_q']:.4f}; "
                   f"first merge {'+'.join(x['first_merge'][0])} ∪ {'+'.join(x['first_merge'][1])} (distance {x['first_merge_distance']:.3f})."
                   for x in s["reducibility_sensitivity"])
    write_md("trajectories", f"""
# Comorbidity across the life course and redundant disease layers (Phase 6)

## Age-layered comorbidity network

**Finding.** {m['codes']} ICD-10 codes form {m['state_nodes']:,} (code, age group) state nodes over {len(ages)} ten-year age layers. Leiden
finds {m['communities']} communities, {m['communities_reported']} with at least {s['min_codes']} codes; {m['spanning_ge_2_ages']} of those span two or
more age layers and **{m['trajectories']} span at least {s['min_span']} consecutive age groups** ("population trajectories"). Among codes
present in two or more age layers, {100 * m['codes_in_more_than_one_community']:.0f}% sit in a different community at different ages.
Agreement between {s['seeds']} random seeds: adjusted Rand index {m['seed_ari_mean']:.2f} (minimum {m['seed_ari_min']:.2f}).

Comorbidity pairs per age layer ({', '.join(ages)}): {', '.join(f'{x:,}' for x in m['intra_edges_per_age'])}. The network grows with age,
so most communities start in mid-life.

{traj_rows(s['trajectories'])}

**Sensitivity to the inter-layer coupling ω.** The number of trajectories depends on ω: weak coupling splits communities by age
layer and strong coupling ties each code to itself. ω = {s['omega']} is the reported setting; nothing was tuned against an outcome.

| ω | communities (≥ {s['min_codes']} codes) | spanning ≥ 2 ages | spanning ≥ {s['min_span']} consecutive | codes changing community | seed ARI |
|---|---|---|---|---|---|
{sens}

Without the backbone filter (all {s['pairs_significant']:,} significant pairs instead of {s['pairs_backbone']:,}): {a['communities_reported']}
communities, {a['trajectories']} spanning ≥ {s['min_span']} consecutive age groups, seed ARI {a['seed_ari_mean']:.2f}.

**Sex-specific networks.** {sex}

**Genetic vs non-genetic share (s_AB).** {gen}

**Method.** Source: {s['source']}. A layer per age group; an edge when the pair is significant in that age group (Mantel-Haenszel
OR > 1, BH q < 0.01, from v2) and in the overall disparity backbone; weight ln OR scaled to mean 1 per layer. The same code in
consecutive age groups is linked with weight ω × Jaccard index of its partner sets. Communities: Leiden, modularity, on the
supra-graph. Row-level output: `reports/v3/trajectory_communities.parquet`.

**Caveats.** These are not patient trajectories. The public release has cross-sectional pair counts per stratum, so the order of
diagnoses within a patient is never observed; a community spanning age groups means the same codes stay comorbid as the
population ages, not that patients move through them. Austria only, hospital stays only, 1997 to 2014. Modularity has a
resolution limit and the result depends on ω (table above). Three-character ICD-10 codes are coarse. The largest
communities hold most of their codes in one or two age groups (figure `reports/figures/v3_trajectories.png`), so "spans
three age groups" can rest on a few persistent codes. Seed agreement is moderate: individual memberships are not stable.

## Which disease-disease layers are redundant?

**Finding.** Of {len(r['layers'])} disease-disease layers on {r['diseases']:,} diseases, structural reducibility is highest
(q = {r['best_q']:.4f}) with **{r['best_n_layers']} layer(s)**: {kept}. Redundant groups (merged before the peak): {groups}.
The closest pair of layers is {js[0][0].replace('|', ' and ')} (Jensen-Shannon distance {js[0][1]:.3f}); the most different is
{js[-1][0].replace('|', ' and ')} ({js[-1][1]:.3f}). A distance near 1 means two layers connect almost entirely different diseases.

| Layers left | Merge | Jensen-Shannon distance | q |
|---|---|---|---|
{steps}

Layer sizes: {'; '.join(f"{k} {v['edges']:,} links over {v['diseases_with_a_link']:,} diseases" for k, v in r['layers_info'].items()) if 'layers_info' in r else '; '.join(f"{k}: entropy {v:.2f} bits" for k, v in r['entropy'].items())}.
Layers too small to compare: {', '.join(r['too_small']) or 'none'}.

**Does the choice of diseases change it?**

{rs or 'Not run.'}

**Method.** De Domenico, Nicosia, Arenas and Latora (Nat Commun 2015). Each layer is an unweighted graph on the diseases present
in at least {r['min_layers']} layers; density matrix = Laplacian / trace; Von Neumann entropy; layers are merged greedily by
Jensen-Shannon distance (aggregate = sum of the adjacency matrices); q = 1 − mean layer entropy / entropy of the full aggregate.

**Caveats.** Layers differ in coverage by an order of magnitude, so part of every distance is "which diseases are annotated at
all", not different biology. Edges are unweighted because weights mean different things in different layers. The projection
thresholds (cosine ≥ 0.3, share ≥ 1) were fixed in v1 and not varied here. q measures distinguishability of structure, not
usefulness for prediction.
""")


# ------------------------------------------------------------------------------------------------ close-out
V3_REPORTS = [("benchmark", "0 and 5", "Benchmark: every scorer on every split"),
              ("interactomes", "1", "Four interactomes"), ("signed", "2", "Signed hypotheses"),
              ("regulatory", "3a", "Enhancer to gene (ENCODE-rE2G)"), ("celltype_genetic", "3b", "Genetics-weighted cell types"),
              ("protein_biomarker", "4a", "Plasma protein biomarkers"), ("metabolomics", "4b", "Metabolomics without HMDB"),
              ("perturbation", "4c", "Perturbation signatures"), ("omics_integration", "4d", "Multi-omics factors"),
              ("text", "5a", "Text embeddings"), ("trials", "5f", "Clinical-trial labels (local only)"),
              ("hypotheses", "5e", "Hypotheses with uncertainty and counter-evidence"),
              ("trajectories", "6", "Life-course comorbidity and redundant layers"), ("data_card", "7d", "Data card"),
              ("signed_r3", "R3", "Direction labels re-tested on a larger signed graph"),
              ("novelty", "R9", "How novel is each hypothesis?"),
              ("metabolite_links", "R4", "Specific metabolite-disease links from colocalisation"),
              ("comorbidity_replication", "R7", "Austrian comorbidity pairs checked against Denmark"),
              ("fusion_r6", "R6", "Fusing the disease-disease layers"), ("enrichment_map", "R9", "Pathway enrichment map per disease")]


def _first_finding(md: str) -> str:
    """The report's own first finding paragraph (already generated from its JSON), on one line."""
    paras = [p.strip() for p in md.split("\n\n")]
    for p in paras:
        if p.startswith(("**Finding", "**Nothing beats", "**Beats popularity", "**Reproduction")):
            return " ".join(p.split())
    body = [p for p in paras if p and not p.startswith(("#", "|", "Numbers are read", "Generated by"))]
    return " ".join(body[0].split()) if body else ""


def readme_md() -> None:
    """reports/v3/README.md: one row per report, quoting the finding the report itself generated from its JSON."""
    from ..eval.common import V3
    from ..eval.report import readme_table
    rows, missing = [], []
    for name, phase, title in V3_REPORTS:
        f = V3 / f"{name}.md"
        if not f.exists():
            missing.append(f"{title} (`{name}.md`, Phase {phase})")
            continue
        rows.append(f"### Phase {phase}: [{title}]({name}.md)\n\n{_first_finding(f.read_text())}")
    write_md("README", "# v3 findings\n\nGenerated by `dig/v3/index.py` (`readme_md`). Each paragraph is the first finding of the linked "
             "report, which is itself generated from `reports/v3/<name>.json`. Nothing here is typed by hand.\n\n"
             "## Does anything beat popularity?\n\n" + readme_table() + "\n\n" + "\n\n".join(rows)
             + ("\n\n## Not generated yet\n\n" + "\n".join(f"- {m}: needs a run on a machine with the data." for m in missing) if missing else ""))


def signed_r3_md(s: dict | None = None) -> None:
    """Roadmap R3: the Phase 2 direction test on every signed graph and counting rule (reports/v3/signed_r3.md)."""
    s = s or load_json("signed_r3")
    p, st = s["params"], s["settings"]
    names = {"time_split_indication": "new late-phase indications", "contraindication": "contraindications"}

    def cell(v: dict, k: str) -> str:
        r = v["validation"].get(k)
        return "not available" if r is None else f"{_or(r)}, {r['pairs_a']:,} / {r['pairs_b']:,} pairs"
    rows = "\n".join(
        f"| {v['graph']} | {v['variant']} | {v['edges']:,} | {v['coverage']['pairs_scored']:,} "
        f"({100 * v['coverage']['share_of_pairs_scored']:.1f}%) | {v['labels']['likely_therapeutic']:,} / "
        f"{v['labels']['likely_harmful']:,} | {cell(v, 'time_split_indication')} | {cell(v, 'contraindication')} | "
        f"{'**yes**' if v['passes'] else 'no'} |" for v in st.values())
    crow = "\n".join(
        f"| {v['graph']} | {v['variant']} | {100 * c['share_of_directed_risk_genes_in_graph']:.1f}% of {c['directed_risk_genes']:,} | "
        f"{c['signed_drug_targets_in_graph']:,} of {c['signed_drug_targets']:,} | {c['median_informative_genes_when_scored']:.0f} | "
        f"{c['pairs_reaching_half_of_the_disease_genes']:,} | {c['diseases_with_any_scored_pair']:,} of {c['diseases']:,} |"
        for v in st.values() for c in [v["coverage"]])
    ok = s["settings_passing"]
    if ok:
        finding = (f"{len(ok)} of {s['settings_tried']} settings pass the rule fixed in advance ({', '.join(ok)}). With "
                   f"{s['settings_tried']} settings tried, treat a single pass as a lead to re-test, not as validation.")
    else:
        finding = (f"None of the {s['settings_tried']} settings passes the rule fixed in advance. Direction labels stay "
                   "exploratory.")
    extra = s["extra_signed_sources"]
    graph_note = (f"Signed sources beside SIGNOR: {', '.join(extra)}. Merged graph: {s['merged']['edges']:,} edges, "
                  f"{s['merged']['conflicting_pairs_dropped']:,} pairs dropped because sources disagree on the sign, "
                  f"{s['merged']['edges_in_more_than_one_source']:,} edges in more than one source."
                  if extra else
                  "No signed source beside SIGNOR has been approved and ingested, so this run cannot test whether a "
                  "larger graph helps. It tests only whether counting every route instead of shortest paths helps, and "
                  "it measures how much of the question SIGNOR can address.")
    write_md("signed_r3", f"""
# Direction labels re-tested: larger signed graph and path counting

**Finding.** {finding}

**What was run.** {graph_note}

Method: the Phase 2 test (`reports/v3/signed.md`), unchanged in labels, thresholds and outcomes. `shortest` is Phase 2's
rule (shortest paths up to {p['max_depth_shortest']} edges). `walks` counts every directed walk up to {p['max_len_walks']}
edges; a gene's sign is (up - down) / (up + down). A setting passes only if the 95% interval of the odds ratio is above 1
for both {' and '.join(names[k] for k in p['pass_on'])}. The rule and all parameters were fixed before any run.

| Graph | Counting | Signed edges | Pairs scored (share of all pairs) | Labelled therapeutic / harmful | Odds ratio, {names['time_split_indication']} | Odds ratio, {names['contraindication']} | Passes |
|---|---|---|---|---|---|---|---|
{rows}

## Coverage: can the graph address the question at all?

| Graph | Counting | Directed risk genes in the graph | Signed drug targets in the graph | Median informative genes per scored pair | Pairs reaching half of the disease's directed genes | Diseases with any scored pair |
|---|---|---|---|---|---|---|
{crow}

## Caveats

- Walks are not simple paths: a route through a feedback loop is counted more than once.
- The disease side is unchanged: a risk direction exists only for genes with a genetic direction-of-effect estimate.
  If few risk genes are in the signed graph, no counting rule can fix that.
- Adverse-event outcomes are left out of the pass rule because Phase 2 found them confounded by indication.
- Odds ratios compare labelled pairs only; most pairs are `direction_unknown`.
""")


def novelty_md(s: dict | None = None) -> None:
    s = s or load_json("novelty")
    n, i = s["hypotheses"], s["inputs"]
    q = lambda d: f"{d['median']:.2f} (quartiles {d['q25']:.2f} to {d['q75']:.2f})" if d else "not available"
    share = lambda k, of=n: f"{k:,} of {of:,} ({100 * k / of:.0f}%)" if of else "none"
    nt = s["hypotheses_with_target_papers"]
    tdl = s.get("tdl")
    tdl_text = (f"Of {tdl['hypotheses_with_a_level']:,} hypotheses with a development level for at least one target, "
                f"{share(tdl['all_targets_Tclin'], tdl['hypotheses_with_a_level'])} have only Tclin targets, "
                f"{share(tdl['any_target_Tbio_or_Tdark'], tdl['hypotheses_with_a_level'])} have a Tbio or Tdark target and "
                f"{share(tdl['any_target_Tdark'], tdl['hypotheses_with_a_level'])} a Tdark one."
                if tdl else "Not available in this run: `data/processed/gene_tdl.parquet` was not found (`make fetch-r2 && make r2-ingest` "
                "on the data machine, then `python -m dig.v3.novelty`).")
    bt = s.get("by_trial_status")
    trial = (f"""
**In trials against untested.** {bt['in_trials']['hypotheses']:,} hypotheses are already in clinical trials: median target percentile
{q(bt['in_trials']['target_pct_median'])}, disease percentile {q(bt['in_trials']['disease_pct'])}. The other
{bt['untested']['hypotheses']:,}: {q(bt['untested']['target_pct_median'])} and {q(bt['untested']['disease_pct'])}. The first group is small, so read
the comparison as a description, not a test.
""" if bt else "")
    write_md("novelty", f"""
# How novel is each hypothesis? (roadmap R9, item 3)

Numbers are read from `novelty.json`; one row per hypothesis is in `hypothesis_novelty.parquet`. This report describes
the hypotheses. It adds no score and changes no ranking.

**Finding.** For the {n:,} drug-repurposing hypotheses ({s['drugs']:,} drugs, {s['diseases']:,} diseases), the median target of a
hypothesis sits at paper percentile {q(s['target_pct_median'])}, where 0.50 is the median protein-coding gene and 1 the most
studied; the least-studied target sits at {q(s['least_studied_pct'])}. In {share(s['all_targets_above_median_gene'], nt)} hypotheses with paper counts, every mechanism target is
more studied than the median gene; {share(s['any_target_below_median_gene'], nt)} have at least one target below it and
{share(s['with_an_understudied_target'])} have a target in the bottom quarter. On the disease side the percentile is
{q(s['disease_pct'])} among diseases with a paper count, and {share(s['disease_below_median_disease'], s['hypotheses_with_disease_papers'])}
hypotheses with a disease count concern a disease below the median. {share(s['least_target_and_disease_below_median'])} combine a
below-median target with a below-median disease.

![Paper percentiles of targets and diseases](../figures/v3_novelty.png)

**Per drug.** One drug appears in many hypotheses. Over the {s['drugs']:,} distinct drugs, the median target percentile is
{q(s['per_drug']['target_pct_median'])}, the least-studied target's percentile {q(s['per_drug']['least_studied_pct'])}, and
{share(s['per_drug']['with_an_understudied_target'], s['drugs'])} drugs have an understudied target.
{trial}
**Target development level (Pharos/TCRD).** {tdl_text}

**Method.** Targets are the drug's mechanism targets (`reports/v2/drug_targets_full.parquet`, source `mechanism`); measured
off-targets are left out. Paper counts are PubTator3 mentions per gene (`reports/v2/gene_attention.parquet`) and per disease
(`reports/v2/attention.parquet`). A percentile is the share of protein-coding genes (or diseases) with a paper count that have
strictly fewer papers. A hypothesis's targets are summarised by the median percentile and by the least-studied target.

**Caveats.**
- Mechanism targets of a drug are drugged genes, so a high target percentile is expected by construction. It is not
  evidence for or against a hypothesis; it says the hypothesis does not rest on a little-known gene.
- A count of 0 is a mapping gap, not "unstudied": {i['genes_without_papers']:,} genes and {i['diseases_without_papers']:,} diseases have
  no count and are left out of every percentile. {n - nt:,} hypotheses have no target with a count and
  {n - s['hypotheses_with_disease_papers']:,} have no disease count. A disease without a MeSH term is more likely to be a rare or narrowly
  defined one, so the disease percentile describes the mapped part only and probably overstates how well studied the
  hypotheses' diseases are.
- Nothing here measures whether the drug-disease pair itself has been studied. The project has no open pair-level
  literature table; the "in clinical trials" flag is the only pair-level signal.
- Paper counts and development levels are current (2026). They describe today's knowledge and are not used as
  features; used that way on a time split they would be a leak.
- Popular diseases have more hypotheses for the same reason they have more of everything, so the disease percentile
  is not a statement about the method.
""")

def replication_md(s: dict | None = None) -> None:
    s = s or load_json("comorbidity_replication")
    p, c, ph, d = s["pairs"], s["communities"], s.get("phecodes"), s["danish_tables"]
    w, g = p["westergaard"], p["siggaard"]
    pct = lambda x: "not available" if x is None else f"{100 * x:.0f}%"
    frac = lambda k: f"{k['reproduced']:,} of {k['listed']:,} ({pct(k['reproduced_share_of_listed'])})"
    row = lambda name, k: (f"| {name} | {k['pairs']:,} | {k['listed']:,} | {k['reproduced']:,} | {pct(k['reproduced_share_of_listed'])} "
                           f"| {k['opposite']:,} | {k['inconclusive']:,} | {k['not_listed']:,} |")
    a, o = w["all_significant"], w["danish_pairs_not_austrian"]
    higher = (a["reproduced_share_of_listed"] or 0) > (o["reproduced_share_of_listed"] or 0)
    t = w["austrian_vs_not"]
    orr = "not defined" if t["odds_ratio"] is None else f"{t['odds_ratio']:.1f}"
    verdict = (f"That is higher than among listed Danish pairs over the same codes that are not Austrian comorbidity pairs "
               f"({frac(o)}; odds ratio {orr}, Fisher exact p = {t['p']:.2g})." if higher else
               f"That is NOT higher than among listed Danish pairs over the same codes that are not Austrian comorbidity pairs "
               f"({frac(o)}; odds ratio {orr}, Fisher exact p = {t['p']:.2g}), so the Austrian pairs are not reproduced by this test.")
    rho = w["size_rank_correlation"]
    size = (f"Across the {rho['pairs']:,} Austrian pairs with a Danish estimate, the rank correlation between the Austrian odds ratio and "
            f"the Danish relative risk is {rho['spearman']:.2f}." if rho else "Too few pairs to compare sizes.")
    ref = c["reference"]
    comm_rows = "\n".join(
        f"| {r['community']} | {r['codes']} | {r['ages']} | {r['listed']:,} | {pct(r['reproduced_share'])} | {r['q']:.2g} "
        f"| {'yes' if r['is_reproduced'] else 'no'} | {r['strict']['listed']:,} | "
        f"{'–' if r['strict'].get('q') is None else format(r['strict']['q'], '.2g')} |"
        for r in c["rows"] if r["testable"])
    phe = (f"""
## Phecodes (roadmap R7, item 2)

Phecode Map 1.2 states no licence, so it is used locally and only these counts are written. Rule, fixed in advance: a
three-character code takes the phecode of its own row in the map, or else the one phecode all its subcodes share;
two codes are in the same group when their phecodes have the same integer part.

- {ph['codes_mapped']:,} of {ph['codes']:,} Austrian codes map to one phecode ({ph['phecodes']:,} phecodes in {ph['phecode_groups']:,} groups);
  {ph['codes_unmapped']:,} do not and are left out below.
- {ph['pairs_same_group']:,} of {ph['pairs_both_mapped']:,} significant pairs with both codes mapped ({pct(ph['same_group_share'])}) join two codes of
  the same phecode group, and {ph['backbone_same_group']:,} of {ph['backbone_both_mapped']:,} backbone pairs. Such a pair is closer to
  "two codes for one condition" than to comorbidity.
- In Denmark, same-group pairs are reproduced in {frac(ph['westergaard_same_group'])} listed cases and different-group pairs in
  {frac(ph['westergaard_different_group'])}.

Because the Austrian data stops at three characters, phecodes can only merge its codes, not split them: the finer
grouping the roadmap hoped for is not available from this data.
""" if ph else """
## Phecodes (roadmap R7, item 2)

Not run: the phecode map was not found (`make fetch-r7`).
""")
    write_md("comorbidity_replication", f"""
# Are the Austrian comorbidity pairs seen in a second country? (roadmap R7)

Numbers are read from `comorbidity_replication.json`; one row per Austrian pair is in
`comorbidity_replication_pairs.parquet`. The rules were fixed in `dig/v3/replication.py` before the results were read.

**Second country.** Denmark, two tables from the Danish National Patient Registry: {s['sources']['westergaard']}, with
{d['westergaard_pairs']:,} code pairs, and {s['sources']['siggaard']}, with {d['siggaard_pairs']:,}. Both give a relative risk of a later
diagnosis after an earlier one, one row per order. An Austrian pair counts as **reproduced** in the first table when
the lower credible bound of the relative risk is above 1 in at least one order, and as **opposite** when the upper
bound is below 1 in every listed order.

**Finding, pairs.** Of {p['austrian_pairs']:,} significant Austrian pairs, {a['listed']:,} are listed in the Westergaard table and
{frac(a)} of those are reproduced; {a['opposite']:,} point the opposite way. For the backbone the figure is {frac(w['backbone'])}.
{verdict} Most Danish pairs that are listed at all have a relative risk above 1, so the comparison
rate is high and the gain is {100 * ((a['reproduced_share_of_listed'] or 0) - (o['reproduced_share_of_listed'] or 0)):.0f} percentage points. {100 * a['not_listed'] / a['pairs']:.0f}% of the Austrian pairs are not listed in Denmark and are not
tested here. {size}

| Pairs | All | Listed in Denmark | Reproduced | Share of listed | Opposite | Inconclusive | Not listed |
|---|---|---|---|---|---|---|---|
{row("Austrian significant", a)}
{row("Austrian backbone", w["backbone"])}
{row("Danish pairs over the same codes, not Austrian", o)}

In the Siggaard table, which holds only pairs that passed that paper's filter, {g['all_significant']['listed']:,} Austrian pairs are
listed and {g['all_significant']['reproduced']:,} have a relative risk above 1 in some order ({g['backbone']['reproduced']:,} of
{g['backbone']['listed']:,} listed backbone pairs). {p['both_tables']['reproduced_in_both']:,} pairs are reproduced in both tables and
{p['both_tables']['listed_in_neither']:,} are listed in neither. The two tables come from the same registry and research group, so
agreement between them is not a second confirmation.

![Replication of Austrian pairs in Denmark](../figures/v3_comorbidity_replication.png)

**Finding, life-course communities.** Of {c['communities']} communities, {c['testable']} have at least {c['min_listed']} code pairs listed
in Denmark and can be tested; **{c['reproduced']} of those {c['testable']} are reproduced** (their pairs are reproduced more often than
the {pct(ref['share'])} of {ref['listed']:,} listed pairs of life-course codes that never share a community; one-sided Fisher exact
test, q < {c['q_max']}). This test is not independent of the pair result, because communities were built from Austrian
pairs. The stricter version compares only Austrian significant pairs, inside a community against outside
({pct(c['reference_strict']['share'])} of {c['reference_strict']['listed']:,} reproduced outside): {c['reproduced_strict']} of {c['testable_strict']} communities pass it.
A community is tested as a set of codes; its ages are not.

| Community | Codes | Age groups | Pairs listed | Reproduced | q | Reproduced? | Strict: pairs | Strict: q |
|---|---|---|---|---|---|---|---|---|
{comm_rows}
{phe}
## What this does not show

- The two countries measure different things: Austria an odds ratio for hospital stays with both diagnoses, pooled
  over age, sex and period; Denmark a relative risk of a later diagnosis, including outpatient contacts. A pair can
  be real in both and differ in size, and a Danish relative risk below 1 in one order is common.
- "Not listed" is not a negative: the Danish tables leave out rare pairs, and the second one all pairs that failed
  its filter.
- "Not Austrian" pairs are those missing from the committed table: tested and not significant, or under 10 patients.
- One second country only. Not done: {"; ".join(s['not_done'])}.
- Both are administrative data. Agreement can reflect shared coding habits as well as shared biology.
""")


if __name__ == "__main__":
    readme_md()


def metabolite_links_md(s: dict | None = None) -> None:
    """Roadmap R4 step 1: the specificity filter on metabolite-GWAS colocalisation (reports/v3/metabolite_links.md)."""
    s = s or load_json("metabolite_links")
    m, i, p, tb = s["method"], s["input"], s["pairs"], s["textbook"]
    d = p["direction"]
    kept_tb, right = sum(t["kept"] for t in tb), sum(t["kept"] and t["direction_matches"] for t in tb)

    def num(v, fmt):
        return "not found" if v is None else format(v, fmt)
    rows = "\n".join(
        f"| {t['trait']} | {t['disease']} | {'yes' if t['kept'] else 'no'} | {num(t['k'], ',')} | {num(t['expected'], '.1f')} | "
        f"{num(t['q'], '.2g')} | {num(t['rank'], ',')} of {t['diseases_tested']:,} | {t['diseases_kept']:,} | "
        f"{'not found' if t['direction'] is None else {1: 'raises risk', -1: 'lowers risk', 0: 'mixed'}[t['direction']]} "
        f"({'as expected' if t['direction_matches'] else 'not as expected'}) |" for t in tb)
    write_md("metabolite_links", f"""
# Specific metabolite-disease links from metabolite-GWAS colocalisation

**Finding.** The specificity filter keeps {p['kept']:,} of {p['tested']:,} trait-disease pairs
({100 * p['kept_share']:.1f}%): {p['traits_with_a_kept_pair']:,} metabolite traits and {p['diseases_with_a_kept_pair']:,} diseases
(median {p['kept_per_trait_median']:.0f} diseases per trait, at most {p['kept_per_trait_max']:,}). It keeps {kept_tb} of {len(tb)} textbook
pairs, {right} of them with the expected direction. These are statistical links keyed by EFO trait. They are not in the
graph: they cannot join the metabolite nodes until a trait-to-ChEBI map is approved.

**Input.** {i['colocalisation_rows']:,} colocalisation rows between metabolite GWAS and disease GWAS (Open Targets credible
sets, the Phase 4b table), {i['rows_with_a_region']:,} with a positioned lead variant, in {i['regions']:,} regions of
{m['region_bp'] // 1_000_000} Mb, over {i['traits']:,} traits and {i['diseases']:,} diseases.

**Method.** A region counts once per trait-disease pair, however many studies report it. For each pair, k is the number
of regions where the trait and the disease colocalise, K the trait's regions with any disease, n the disease's regions
with any trait, N all regions. p is the hypergeometric probability of k or more by chance ({m['test']}). A pair is kept
when k is at least {m['min_regions']} and q is at most {m['q_max']}. {p['one_region_only']:,} pairs rest on one region and
are never kept. Direction is labelled only when at least {100 * m['direction_share']:.0f}% of the pair's regions agree.
All thresholds were fixed before the first run.

**Direction of kept pairs.** Higher metabolite goes with higher risk: {d['raises_risk']:,}; with lower risk:
{d['lowers_risk']:,}; mixed: {d['mixed']:,}.

## Textbook check

| Trait | Expected disease | Kept | Shared regions (k) | Expected by chance | q | Rank among the trait's diseases | Diseases kept for the trait | Direction |
|---|---|---|---|---|---|---|---|---|
{rows}

## Caveats

- Shared genetic signal is not causation. This is not Mendelian randomisation.
- Pleiotropic regions (GCKR, FADS, APOE and others) carry many traits and many diseases, so they add to many pairs.
- A 1 Mb region can hold more than one signal, and one signal can straddle two regions.
- The test conditions on regions where some metabolite and some disease colocalise, so it measures specificity
  within that set, not against the whole genome.
- Diseases with small GWAS have few regions and can rarely reach k = {m['min_regions']}; absence of a link is not evidence
  of no link.
- The GWAS are current, so any scorer built from these pairs is leaky on the time split and must be marked so.

**Not done:** {'; '.join(s['not_done'])}.
""")


def fusion_r6_md(s: dict | None = None) -> None:
    """Roadmap R6: similarity network fusion of the disease-disease layers (reports/v3/fusion_r6.md)."""
    s = s or load_json("fusion_r6")
    par, u, loo, v, p6 = s["parameters"], s["universe"], s["leave_one_out"], s["verdict"], s.get("phase6")
    f3 = lambda x: "not available" if x is None else f"{x:.3f}"
    ci = lambda d: f"{d['mean']:+.3f} ({d['low']:+.3f} to {d['high']:+.3f})"
    rows = "\n".join(
        f"| {h} | {r['diseases']:,} | {r['links_sampled']:,} | {f3(r['auroc']['fused'])} | {f3(r['auroc']['average'])} | {f3(r['auroc']['degree'])} "
        f"| {r['best_single']} {f3(r['auroc_single'][r['best_single']])} | {ci(r['fused_minus_average'])} | {ci(r['fused_minus_degree'])} "
        f"| {'yes' if r['fused_beats_both'] else 'no'} |" for h, r in loo.items())
    wins = v["layers_where_fused_beats_average_and_degree"]
    verdict = (f"**Fusion adds something by the rule set beforehand**: on {len(wins)} of {v['of']} held-out layers ({', '.join(wins)}) "
               f"the fused network ranks the held-out links better than both the plain average and the degree baseline "
               f"({v['needed']} were needed)." if v["fusion_adds_something"] else
               f"**Fusion does not pass the rule set beforehand**: the fused network beats both the plain average and the degree "
               f"baseline on {len(wins)} of {v['of']} held-out layers{' (' + ', '.join(wins) + ')' if wins else ''}; {v['needed']} were needed.")
    below = [h for h, r in loo.items() if r["auroc"]["fused"] < r["auroc"]["degree"]]
    deg = (f" On {len(below)} of {v['of']} layers ({', '.join(below)}) the degree baseline alone, which knows only how many links each "
           f"disease has in the other layers, ranks the held-out links better than the fused network." if below else
           " The fused network is above the degree baseline on every held-out layer.")
    dc = s.get("diffusion_check")
    if dc:
        dv = dc["verdict"]
        dwins = dv["layers_where_fused_beats_diffused_average"]
        dsent = (f" A follow-up check, added after these results were read, asked whether that is more than diffusion: against the "
                 f"same diffusion applied to the plain average, fusion is ahead on {len(dwins)} of {dv['of']} held-out layers"
                 f"{' (' + ', '.join(dwins) + ')' if dwins else ''}; {dv['needed']} were needed, so by that rule "
                 + ("**fusing across layers adds more than diffusion alone**." if dv["fusion_is_more_than_diffusion"] else
                    "**the gain is not shown to be more than diffusion** (the table below has each layer)."))
        drows = "\n".join(f"| {h} | {r['links_sampled']:,} | {f3(r['auroc']['fused'])} | {f3(r['auroc']['diffused_average'])} "
                          f"| {ci(r['fused_minus_diffused_average'])} | {'yes' if r['fused_beats_diffused_average'] else 'no'} |"
                          for h, r in dc["layers"].items())
        match = ("The fused AUROCs in this check equal those of the first run." if dc.get("fused_auroc_matches_first_run") else
                 "The fused AUROCs in this check were not confirmed equal to those of the first run.")
        if v["fusion_adds_something"] and not dv["fusion_is_more_than_diffusion"]:
            # one headline for both results, so the first cannot be quoted alone
            verdict = ("**Fusing the layers ranks held-out links better than a plain average, but not better than simply "
                       "diffusing that average.** " + verdict.replace("**", ""))
        dsection = f"""**Follow-up: is it fusion, or just diffusion?** Added on {dc['added']}; it is analysis number {dc['analyses_run']}
on these layers, and its rule was written in the module before it was run. The plain average scores every pair with
no direct link in another layer as zero, so anything that spreads similarity through shared neighbours could beat it.
The matched comparison applies the same diffusion (same neighbours, iterations and normalisation) to the plain
average as one view. {match}

| Held-out layer | Links sampled | Fused | Diffused average | Fused minus diffused average | Fused ahead |
|---|---|---|---|---|---|
{drows}
"""
        dcaveat = ("- The follow-up comparison was chosen after the first results were read. It makes the test harder, not easier, "
                   "but it is a second analysis and should be read as one.")
    else:
        dsent, dsection = "", ""
        dcaveat = ("- The plain average scores every pair with no direct link in another layer as zero, while fusion spreads\n"
                   "  similarity through shared neighbours. So the gain may come from diffusion of any kind, not from this fusion\n"
                   "  method in particular; a simple diffused average was not compared.")
    pc = lambda x: "not available" if x is None else format(x, ".0%")
    follows = "\n".join(f"| {n} | {x['diseases']:,} | {pc(x['mean_share_of_fused_top_k'])} | {pc(x.get('mean_ceiling'))} "
                        f"| {pc(x.get('share_of_ceiling'))} |" for n, x in s["fused_follows"].items())
    layer_rows = "\n".join(f"| {n} | {x['edges']:,} | {x['diseases_with_a_link']:,} |" for n, x in u["layers"].items())
    if p6 and p6.get("spearman") is not None:
        direction = ("Layers that Phase 6 found closer also predict each other's links better" if p6["spearman"] < 0 else
                     "Layers that Phase 6 found closer do not predict each other's links better")
        groups = "; ".join(" + ".join(g) for g in p6["redundant_groups"]) or "none"
        inside = (f"Inside the group Phase 6 called redundant ({groups}) the mean cross-prediction is {f3(p6['inside_group_mean'])}, "
                  f"outside it {f3(p6['outside_group_mean'])}." if p6["inside_group_mean"] is not None and p6["outside_group_mean"] is not None
                  else "The inside-against-outside comparison is not available.")
        phase6 = (f"{direction}: the rank correlation between the Phase 6 Jensen-Shannon distance and the mean AUROC of one layer "
                  f"for the other's links is {p6['spearman']:+.2f} over {p6['n_pairs']} layer pairs (p = {p6['p_value']:.3g}; "
                  f"{p6['n_pairs']} points, so a weak test). {inside} The two analyses do not use the same diseases or weights: "
                  f"Phase 6 used unweighted layers on {p6['universe_diseases']:,} diseases, this one weighted layers on {u['diseases']:,}.")
        pair_rows = "\n".join(f"| {q['a']} | {q['b']} | {q['js_distance']:.3f} | {q['cross_auroc']:.3f} | {'yes' if q['same_phase6_group'] else 'no'} |"
                              for q in sorted(p6["pairs"], key=lambda q: q["js_distance"]))
        phase6 += f"""

| Layer | Layer | Phase 6 distance | Cross-prediction AUROC | Same Phase 6 group |
|---|---|---|---|---|
{pair_rows}"""
    else:
        phase6 = "The Phase 6 result was not available, so this comparison was not made."
    write_md("fusion_r6", f"""
# Does fusing the disease-disease layers add anything? (roadmap R6)

Numbers are read from `fusion_r6.json`. Every rule was fixed in `dig/v3/fusion_r6.py` before the results were read,
and {par['settings_tried']} setting was tried.

**Question.** DIG has several disease-disease networks, one per kind of shared evidence. Phase 6 measured how
redundant they are. This asks the complementary question: if the layers are fused into one network, does the result
carry more than a plain average of them, or more than knowing which diseases are well connected?

**Method.** Similarity network fusion (Wang et al., 2014) with its published defaults (K = {par['k']} neighbours,
{par['t']} iterations) on the committed diseasome projections, restricted to the {u['diseases']:,} diseases present in at
least {u['min_layers']} layers (chosen so that dense matrices fit an 8 GB laptop). A disease with no link in a layer
tells that layer nothing; that handling is this module's choice, not part of the published method. Each layer in
turn is held out: the other layers are fused, and the fused scores are used to rank the held-out layer's links
above an equal number of non-links, among diseases that have a link in that layer (up to {par['pairs']:,} of each,
AUROC). The comparisons are the plain mean of the other layers without diffusion, and a degree baseline: the product
of the two diseases' numbers of links in the other layers.

| Layer | Links | Diseases with a link |
|---|---|---|
{layer_rows}

**Finding.** {verdict}{deg}{dsent}

| Held-out layer | Diseases | Links sampled | Fused | Plain average | Degree | Best single layer | Fused minus average | Fused minus degree | Beats both |
|---|---|---|---|---|---|---|---|---|---|
{rows}

Differences are shown with a 95% interval from a paired bootstrap over the sampled pairs
({par['bootstrap']} resamples). "Best single layer" is picked after the fact and is an upper reference, not a method.

![Fusion of the disease-disease layers](../figures/v3_fusion_r6.png)

{dsection}
**How much of each layer is in the fused network.** With all layers fused, the share of a disease's {par['k']} strongest
fused neighbours that are also its neighbours in a given layer, averaged over diseases with a link in that layer. A
disease with few neighbours in a layer cannot score high, so the share mostly reflects how dense the layer is. The
ceiling is the highest share possible, and the last column is the share as a fraction of that ceiling.

| Layer | Diseases | Share of fused top {par['k']} | Ceiling | Share of the ceiling |
|---|---|---|---|---|
{follows}

**Against Phase 6.** {phase6}

**Caveats.**
- This is interpretation, not prediction. Every layer is current data and nothing is held out in time; a layer
  "predicting" another only means the two overlap.
- Pairs that share a disease are not independent, so the intervals are too narrow.
- The layers share inputs: MONDO parents and children tend to share genes, phenotypes and pathways alike, so part
  of any agreement between layers is the ontology.
- The universe leaves out diseases present in fewer than {u['min_layers']} layers, which are the less studied ones.
{dcaveat}
- One fusion method with its default settings. A different method could behave differently; none was tried.
- Nothing here enters the graph, the store or `predictions/`. A fused similarity is not a link.
""")


def enrichment_attention(rho: float | None) -> str:
    """The sentence about gene count and enriched pathways, worded from the sign and size of the rank correlation.
    The thresholds only choose words (0.3 and 0.6); they change no number."""
    if rho is None:
        return "The number of enriched pathways could not be compared with the number of disease genes."
    head = f"The rank correlation between a disease's number of genes and its number of enriched pathways is {rho:+.2f}"
    if rho >= 0.6:
        return head + (": diseases with more known genes get more enriched pathways. How many genes are known for a "
                       "disease depends on how much it has been studied, so pathway counts are not comparable between diseases.")
    if rho >= 0.3:
        return head + (": diseases with more known genes tend to get more enriched pathways, so part of the difference "
                       "between diseases is how much each has been studied.")
    if rho > -0.3:
        return head + (": in this run the number of enriched pathways does not follow the number of genes. That does "
                       "not remove the attention problem inside a disease, where well-studied genes carry more pathway annotations.")
    return head + (": diseases with more genes have fewer enriched pathways here, which is not what an attention effect "
                   "alone would give; look at the per-disease table before reading anything into it.")


def enrichment_map_md(s: dict | None = None) -> None:
    """Roadmap R9 item 2: pathway enrichment map per disease (reports/v3/enrichment_map.md)."""
    s = s or load_json("enrichment_map")
    r = s["rules"]

    def num(v, f=".0f"):
        return "not available" if v is None else format(v, f)
    share = s["diseases_with_a_pathway"] / s["diseases"] if s["diseases"] else None
    rho = s["pathways_vs_genes_spearman"]
    attention = enrichment_attention(rho)
    top = sorted(s["per_disease"].items(), key=lambda kv: (-kv[1]["pathways"], kv[0]))[:10]
    rows = "\n".join(f"| {d} | {v['genes_in_universe']:,} | {v['pathways']:,} | {v['clusters']:,} |" for d, v in top)
    write_md("enrichment_map", f"""
# Pathway enrichment map per disease (roadmap R9)

Numbers are read from `enrichment_map.json`. Every rule is fixed in `dig/v3/enrichment_map.py`.

**Finding.** Of {s['diseases']:,} diseases with a tested module, {s['diseases_with_a_pathway']:,} ({num(share, '.0%')}) have at least one
enriched Reactome pathway; among those the median is {num(s['median_pathways'])} pathways, which fall into a median of
{num(s['median_clusters'])} groups of overlapping pathways. {attention} This is a reading aid for a disease's genes, not a
result about mechanism.

**Method.** Disease genes are the curated and GWAS (L2G >= 0.5) genes, read through the shippable-edge filter and
inherited up the disease hierarchy. The universe is the {s['universe_genes']:,} genes with at least one pathway;
{num(s['genes_outside_universe_share'], '.0%')} of disease-gene links fall outside it and are left out. Each of the
{s['pathways_tested']:,} pathways with {r['min_size']} to {r['max_size']} genes (of {s['pathways']:,}) is tested for each disease with a
one-sided hypergeometric test, corrected within the disease (Benjamini-Hochberg). A pathway is kept at q < {r['q_max']}
with at least {r['min_overlap']} disease genes. Two kept pathways are linked when the smaller one shares at least
{r['min_coef']:.0%} of its genes with the other. In total {s['enrichment_rows']:,} disease-pathway rows and {s['links']:,} links.

Diseases with the most enriched pathways:

| Disease | Genes in the universe | Enriched pathways | Groups |
|---|---|---|---|
{rows}

**Caveats.**
- Pathway annotation follows research attention, and so do known disease genes. Enrichment is partly both having
  been studied.
- The test assumes genes are annotated independently; pathways overlap and are nested, so the q-values are not
  independent across pathways.
- Genes inherited from child diseases make a parent disease's list long, and long lists enrich more pathways.
- Reactome only, lowest-level pathways. No other pathway source was tried.
- The link threshold is this module's choice and was not checked against the published tool's defaults.
- Evidence type: statistical. Nothing here enters the graph, the store or `predictions/`.
""")
