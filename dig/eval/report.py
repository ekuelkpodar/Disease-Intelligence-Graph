"""Render reports/v3/benchmark.md from reports/v3/benchmark.json (no hand-typed numbers)."""
from __future__ import annotations

from .common import load_json, write_md

TITLES = {
    "time_split_genes": "Time split, genes: OT 21.09 -> 26.09 genetic associations",
    "time_split_indications": "Time split, indications: drug-disease pairs reaching phase >= 3 after 21.09",
    "zero_shot_disease": "Zero-shot diseases: all indications of the disease and its MONDO lineage hidden",
    "random_edge": "Random edge hold-out (legacy; leaks time)",
}


def _ci(c) -> str:
    return f"{c[0]:.3f}–{c[1]:.3f}"


def _f(x, nd=3) -> str:
    return "–" if x is None else f"{x:.{nd}f}"


def table(s: dict) -> str:
    k = s["k"]
    lit = s["task"] == "gene"
    head = ("| Scorer | median AUROC (95% CI) | mean AUROC | Δ mean vs popularity (95% CI) | beats popularity "
            f"| AUROC, pop-matched negatives {'| AUROC, literature-matched ' if lit else ''}| residual over popularity "
            f"| mean AUPRC | hits@{k} | MRR |\n")
    head += "|" + "---|" * (10 + lit) + "\n"
    rows = []
    for r in s["leaderboard"]:
        name = r["scorer"] + (" ⚠ leaky" if r["leaky"] else "")
        if r.get("mean_coverage", 1) < 0.999:
            name += (f" (covers {100 * r['mean_coverage']:.0f}% of candidates, {r['diseases']} diseases; popularity "
                     f"{r['popularity_median_auroc_same']:.3f} on the same candidates)")
        if r["scorer"] == "popularity":
            name = f"**{name}**"
        delta = (f"{r['delta_vs_popularity_mean']:+.3f} ({r['delta_vs_popularity_ci'][0]:+.3f} to "
                 f"{r['delta_vs_popularity_ci'][1]:+.3f})") if "delta_vs_popularity_mean" in r else "–"
        beats = f"{100 * r['beats_popularity_share']:.0f}%" if "beats_popularity_share" in r else "–"
        rows.append(f"| {name} | {r['median_auroc']:.3f} ({_ci(r['median_auroc_ci'])}) | {r['mean_auroc']:.3f} | {delta} "
                    f"| {beats} | {_f(r['median_auroc_pop_matched'])} "
                    + (f"| {_f(r['median_auroc_lit_matched'])} " if lit else "")
                    + f"| {_f(r['median_auroc_resid_pop'])} | {r['mean_auprc']:.3f} | {r['mean_hits_k']:.3f} | {r['mean_mrr']:.3f} |")
    return head + "\n".join(rows)


def top_of_list(s: dict) -> str:
    lb = [r for r in s["leaderboard"] if not r["leaky"]]
    pr = max(lb, key=lambda r: r["mean_auprc"])
    hk = max(lb, key=lambda r: r["mean_hits_k"])
    return (f"Top of the list (non-leaky): best mean AUPRC is {pr['scorer']} ({pr['mean_auprc']:.3f}), best "
            f"hits@{s['k']} is {hk['scorer']} ({hk['mean_hits_k']:.3f}). AUROC rewards ranking the whole candidate "
            "list; AUPRC and hits@k reward the first few candidates, which is what a user reads.")


def verdict(s: dict) -> str:
    lb = [r for r in s["leaderboard"] if not r["leaky"]]
    pop = next(r for r in lb if r["scorer"] == "popularity")
    others = [r for r in lb if r["scorer"] not in ("popularity", "random")]
    sig = [r for r in others if r["delta_vs_popularity_ci"][0] > 0]
    best = max(others, key=lambda r: r["mean_auroc"])
    if sig:
        names = ", ".join(f"{r['scorer']} ({r['delta_vs_popularity_mean']:+.3f})" for r in sorted(sig, key=lambda r: -r["delta_vs_popularity_mean"]))
        return (f"**Beats popularity** (paired 95% CI of the mean AUROC difference above 0): {names}. "
                f"Popularity: median {pop['median_auroc']:.3f}.")
    return (f"**Nothing beats popularity.** Best non-leaky scorer: {best['scorer']} (mean AUROC {best['mean_auroc']:.3f}, "
            f"difference {best['delta_vs_popularity_mean']:+.3f}, 95% CI {best['delta_vs_popularity_ci'][0]:+.3f} to "
            f"{best['delta_vs_popularity_ci'][1]:+.3f}); popularity median {pop['median_auroc']:.3f}.")


def phase5(s: dict) -> str:
    """Calibration, conformal coverage, ensemble weights and the failed-trial test for one split."""
    p5, out = s["phase5"], []
    st = p5.get("stacker")
    if st:
        w = ", ".join(f"{k} {v:.2f}" for k, v in sorted(st["weights_mean"].items(), key=lambda kv: -abs(kv[1])) if k != "intercept")
        zero = [k for k in st["components"] if st["weights_mean"][k] < 1e-6]
        conf = "; ".join(f"target {100 * c['target_coverage']:.0f}%: covered {100 * c['coverage']:.1f}% of held-out positives with a "
                         f"median set of {c['median_set_size']:.0f} candidates ({100 * c['median_set_share']:.1f}%)"
                         for c in st["conformal"].values())
        out.append(f"**Stacker** (cross-fitted over {st['groups']} disease groups). Mean weights: {w}. "
                   + (f"Weight 0 (no added value given the rest): {', '.join(zero)}. " if zero else "")
                   + f"Calibration: ECE {st['ece']:.4f} at a base rate of {st['base_rate']:.4f}. Conformal sets: {conf}.")
    pn = p5.get("pathnet")
    if pn:
        out.append(f"**Path model** (NBFNet re-implementation): {pn['nodes']:,} nodes, {pn['edges']:,} directed edges, "
                   f"{len(pn['relations'])} relation types, {len(pn['groups'])} model(s) (training pairs: "
                   + ", ".join(f"{g['train_pairs']:,}" for g in pn["groups"]) + f"), {pn['steps']} steps, {pn['dim']}-d, "
                   f"{pn['layers']} layers, " + (f"{pn['seconds']:,} s." if pn["seconds"] else "training time not recorded (model reused from an earlier run)."))
    hn = {k: v for k, v in p5.get("hard_negatives", {}).items() if v.get("auroc") is not None}
    if hn:
        n = next(iter(hn.values()))
        rows = "\n".join(f"| {k} | {v['auroc']:.3f} |" for k, v in sorted(hn.items(), key=lambda kv: -kv[1]["auroc"]))
        out.append(f"**Held-out positives vs trial failures.** {n['positives']:,} positives against {n['negatives']:,} "
                   "evaluated disease-drug pairs whose phase >= 2 trial stopped for efficacy (ClinicalTrials.gov; never "
                   "reached phase >= 3). Pooled AUROC on per-disease rank percentiles; 0.5 = cannot tell a future success "
                   "from a failure.\n\n| Scorer | AUROC, positives vs efficacy failures |\n|---|---|\n" + rows)
    return "\n\n".join(out)


def benchmark_md() -> None:
    b = load_json("benchmark")
    rp = b["reproduction"]
    parts = ["# v3 benchmark: every scorer on every split\n",
             ("Numbers are read from `reports/v3/benchmark.json` (generated by `make bench`); per-disease rows are in "
              "`reports/v3/benchmark_per_disease.parquet`; figure: `reports/figures/v3_benchmark.png`.\n")]
    if rp.get("checked"):
        parts.append(f"**Reproduction check.** The harness reproduces the v2 time split (`reports/v2/timesplit.json`, "
                     f"{rp['diseases_v2']} diseases) with a largest absolute difference of {rp['max_abs_diff']:.4f} across "
                     f"median/mean AUROC and hits@100 of {len(rp['diffs'])} scorers (tolerance {rp['tolerance']}): "
                     f"**{'passed' if rp['passed'] else 'FAILED'}**.\n")
    for k, s in b["splits"].items():
        parts.append(f"## {TITLES.get(k, k)}\n")
        parts.append(f"{s['diseases']} diseases, {s['candidates']:,} candidates, {s['positives']:,} held-out positives"
                     + (f", {s['folds']} folds" if s["folds"] > 1 else "") + ".\n")
        parts.append(verdict(s) + "\n")
        parts.append(top_of_list(s) + "\n")
        parts.append(table(s) + "\n")
        if s["notes"]:
            parts.append("Notes: " + " ".join(s["notes"]) + "\n")
        if s.get("phase5"):
            parts.append(phase5(s) + "\n")
    parts.append("""## How to read this

- **Δ vs popularity** is the paired mean difference in per-disease AUROC with a bootstrap 95% CI over diseases.
  A scorer beats popularity only if the whole interval is above 0.
- **Pop-matched / literature-matched**: negatives are drawn from the same popularity (or PubTator paper-count) decile
  as each positive, so the covariate itself scores about 0.5; what remains is signal beyond it. Popularity is
  near 0.5 by construction under its own matching.
- **Residual over popularity**: AUROC after regressing the score's rank on popularity's rank; 0.5 = nothing beyond
  popularity. Popularity itself is exactly 0.5.
- **⚠ leaky**: node2vec was trained on the current (2026) graph, which contains the held-out labels; re2g_support is
  built from 26.09 credible sets, the source of the time split's positives. Shown only to show how much a leak
  inflates a number; never used in the ensembles.
- **Ensembles** combine only non-leaky components. The stacker's weights for a disease are learned from other
  diseases' held-out labels (cross-fitting), so its row is optimistic by however much "which method works" transfers
  between diseases; Borda learns nothing from labels.
- **shared_target and earlier_trial** are the simple rules a drug scorer has to beat on the indications time split,
  beyond popularity: "the drug shares a target with a drug this disease already had" and "the pair already had an
  earlier-phase trial". Both are legitimate 2021 knowledge. A scorer that beats popularity there but not
  shared_target has mostly rediscovered the drug class. Drug targets are current ChEMBL mechanisms, so shared_target
  and every target-based scorer may see mechanisms annotated after 2021.
- **Partial coverage** (scorers on HuRI / BioPlex / consensus): only candidates the network covers are ranked, and
  the Δ vs popularity compares against popularity on exactly those candidates.
- Gene tasks rank all interactome genes; drug tasks rank drugs with at least one interactome target, and score a
  drug by averaging gene scores over its targets.
""")
    write_md("benchmark", "\n".join(parts))
