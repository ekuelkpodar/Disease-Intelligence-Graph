"""Write reports/netsci/README.md: one line per analysis, every number read from its JSON report."""
import json

from . import common as c


def run() -> str:
    j = {n: json.loads((c.NETSCI / f"{n}.json").read_text()) for n in
         ("disease_modules", "separation", "diamond", "drug_proximity", "diseasome", "multiplex", "centrality",
          "embeddings")}
    m, s, d, p = j["disease_modules"], j["separation"], j["diamond"], j["drug_proximity"]
    ds, mx, ce, em = j["diseasome"], j["multiplex"], j["centrality"], j["embeddings"]
    lg_path = c.NETSCI / "locus_to_gene.json"
    lg = json.loads(lg_path.read_text()) if lg_path.exists() else None
    st = s["stratified_tests"]
    cur, allp = st["both_mostly_curated_genes"]["symptom_sim"], st["all_pairs"]["symptom_sim"]
    gl = {k: v for k, v in ds["layers"].items() if not v.get("too_small")}
    rc = ce["robustness_core_graph"]["giant_at_10pct"]
    text = f"""# Network-science results (Phase 4)

Each analysis has a JSON report (numbers), a markdown summary (finding, method, caveats) and a figure
in `reports/figures/`. All numbers below are read from those JSON files by `dig/netsci/index.py`.

| # | Analysis | Headline | Report |
|---|---|---|---|
| 1 | Disease modules (Menche 2015) | {m['significant_fdr_0.05']:,} of {m['diseases_tested']:,} diseases ({100 * m['fraction_significant']:.0f}%) form significant interactome modules (FDR < 0.05) | [disease_modules.md](disease_modules.md) |
| 2 | Network separation s_AB (Menche 2015) | overlapping modules share {st['all_pairs']['drug_jaccard']['ratio']:.1f}x more drugs; symptom similarity {cur['ratio']:.2f}x higher for curated-gene pairs but {allp['ratio']:.2f}x pooled (GWAS confounding) | [separation.md](separation.md) |
| 3 | DIAMOnD (Ghiassian 2015) | hidden disease genes recovered at a median {d['median_fold_enrichment']:.0f}x the random rate | [diamond.md](diamond.md) |
| 4 | Drug proximity (Guney 2016) | known indications ranked with AUROC {p['auroc_neg_z']:.2f}; {p['hypotheses_z_le_-2']:,} proximal unapproved pairs (hypotheses) | [drug_proximity.md](drug_proximity.md) |
| 5 | Diseasome (Goh 2007, Zhou 2014) | NMI vs MONDO categories {min(v['nmi_vs_mondo_category'] for v in gl.values()):.2f}-{max(v['nmi_vs_mondo_category'] for v in gl.values()):.2f}; {ds['seemingly_unrelated_pairs']:,} cross-category pairs linked in >= 2 layers | [diseasome.md](diseasome.md) |
| 6 | Multiplex (Battiston 2014) | highest layer overlap Jaccard {max(mx['layer_overlap_jaccard'].values()):.3f}; {mx['diseases_linked_in_all_layers']} diseases linked in all {len(mx['layers'])} layers | [multiplex.md](multiplex.md) |
| 7 | Centrality & robustness | 10% hub removal leaves {100 * rc['targeted']:.0f}% giant component vs {100 * rc['random']:.0f}% for random removal | [centrality.md](centrality.md) |
| 8 | Embeddings & link prediction | AUROC {em['results']['uniform']['embedding_logreg']['auroc']:.3f} (logistic regression, random negatives); {em['results']['popularity']['embedding_cosine']['auroc']:.3f} (cosine, popularity-matched negatives) vs Adamic-Adar {em['results']['uniform']['adamic_adar']['auroc']:.3f} | [embeddings.md](embeddings.md) |
{f"| 9 | Locus-to-gene vs nearest gene (Mountjoy 2021) | L2G top gene ≠ nearest gene at {100 * lg['fraction_l2g_ne_nearest']:.0f}% of {lg['loci']:,} GWAS loci ({100 * lg['fraction_confident_l2g_ne_nearest']:.0f}% of confident loci); {100 * lg['fraction_l2g_ne_nearest_tss_only']:.0f}% with the TSS-only shortcut | [locus_to_gene.md](locus_to_gene.md) |" if lg else ""}

Predictions (`predictions/`) are hypotheses, kept out of the curated graph:
`drug_repurposing_hypotheses.parquet`, `gene_disease_link_predictions.parquet`.
"""
    (c.NETSCI / "README.md").write_text(text)
    return text


if __name__ == "__main__":
    print(run())
