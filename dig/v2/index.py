"""Write reports/v2/README.md: one line per v2 analysis, every number read from its JSON report."""
from . import common as c


def run() -> str:
    j = {n: c.load_json(n) for n in ("comorbidity", "endophenotypes", "targets", "safety", "gwas_builder", "celltype",
                                     "attention", "foodome", "timesplit", "map")}
    rows = []

    def add(k, title, text):
        if j[k]:
            rows.append(f"| {title} | {text} | [{k}.md]({k}.md) |")
    cm = j["comorbidity"]
    add("comorbidity", "Comorbidity (Austria, Klimek group data)", cm and
        f"{cm['backbone_edges']:,} backbone edges of {cm['significant_positive']:,} significant pairs; "
        f"{100 * cm['non_genetic_share_backbone']:.0f}% of genetically annotated backbone pairs have no shared-gene basis")
    e = j["endophenotypes"]
    add("endophenotypes", "Endophenotype modules", e and
        f"{e['diseases_proximal_to_any']:,} of {e['diseases']:,} diseases proximal to >= 1 of 4 modules; {e['diseases_proximal_to_all']} to all")
    t = j["targets"]
    add("targets", "Off-targets, proximity re-run", t and
        f"median targets {t['median_targets_moa']:g} -> {t['median_targets_full']:g}; AUROC {t['auroc_moa']:.3f} -> {t['auroc_full']:.3f}; "
        f"hypotheses {t['hypotheses_moa']:,} -> {t['hypotheses_full']:,}")
    s = j["safety"]
    add("safety", "Safety lens", s and
        f"AE-module proximity vs label AEs: median AUROC {s['median_auroc_onsides_full']:.2f} over {s['panel_size']} events")
    g = j["gwas_builder"]
    b = g and g.get("t2d_best_in_range")
    add("gwas_builder", "GWAS module builder", g and (
        f"type 2 diabetes in range at -log10 p >= {b['neg_log10_p']:g}, L2G >= {b['l2g_min']:g}: z = {b['l2g']['z']:.1f} (exploratory)" if b else "see report"))
    ct = j["celltype"]
    add("celltype", "Cell-type lens (HPA single cell)", ct and
        f"{ct['diseases_with_enriched_cell_type']:,} of {ct['diseases']:,} diseases enriched; textbook cell type top-3 in {ct['sanity_top3']}/{ct['sanity_n']}")
    a = j["attention"]
    add("attention", "Research attention iceberg", a and
        f"top 1% of diseases hold {100 * a['share_papers_top1pct_diseases']:.0f}% of mentions; papers vs genes rho {a['spearman_papers_genes']:.2f}")
    f = j["foodome"]
    add("foodome", "Foodome, EGCG test", f and (
        f"EGCG AUROC {f['egcg']['auroc']:.2f}; median {f['median_auroc']:.2f} over {f['validated_compounds']} polyphenols" if f.get("egcg")
        else f"median AUROC {f['median_auroc']} over {f['validated_compounds']} polyphenols"))
    ts = j["timesplit"]
    add("timesplit", "Time-split holdout (21.09 -> 26.09)", ts and
        f"popularity {ts['results']['popularity']['median_auroc']:.3f} vs multimodal {ts['results']['multimodal']['median_auroc']:.3f} "
        f"vs RWR {ts['results']['RWR']['median_auroc']:.3f} median AUROC")
    mp = j["map"]
    add("map", "The Map (Phase 3): fused embedding, regions, projection audit", mp and
        f"{mp['regions']} regions; fused 10-NN same category {mp['evaluation']['fused']['knn10_same_category']:.2f}; "
        f"shared-gene backbone at alpha 0.05 keeps {mp['projection_audit']['genes']['backbone_0_05']:,} of {mp['projection_audit']['genes']['edges']:,} links")
    text = ("# v2 science results (Phase 2)\n\nEach analysis has a JSON report (numbers), a markdown summary (finding, method,\n"
            "caveats) and usually a figure in `reports/figures/`. Every number below is read from the JSON files by\n"
            "`dig/v2/index.py`.\n\n| Analysis | Headline | Report |\n|---|---|---|\n" + "\n".join(rows) + "\n\n"
            "Predictions stay in `predictions/` and the `*.parquet` files here, outside the curated graph. FooDB and CTD are\n"
            "used on the build machine only (licences); their rows are never exported.\n")
    (c.V2 / "README.md").write_text(text)
    return text


if __name__ == "__main__":
    print(run())
