# Does fusing the disease-disease layers add anything? (roadmap R6)

Numbers are read from `fusion_r6.json`. Every rule was fixed in `dig/v3/fusion_r6.py` before the results were read,
and 1 setting was tried.

**Question.** DIG has several disease-disease networks, one per kind of shared evidence. Phase 6 measured how
redundant they are. This asks the complementary question: if the layers are fused into one network, does the result
carry more than a plain average of them, or more than knowing which diseases are well connected?

**Method.** Similarity network fusion (Wang et al., 2014) with its published defaults (K = 20 neighbours,
20 iterations) on the committed diseasome projections, restricted to the 6,329 diseases present in at
least 3 layers (chosen so that dense matrices fit an 8 GB laptop). A disease with no link in a layer
tells that layer nothing; that handling is this module's choice, not part of the published method. Each layer in
turn is held out: the other layers are fused, and the fused scores are used to rank the held-out layer's links
above an equal number of non-links, among diseases that have a link in that layer (up to 20,000 of each,
AUROC). The comparisons are the plain mean of the other layers without diffusion, and a degree baseline: the product
of the two diseases' numbers of links in the other layers.

| Layer | Links | Diseases with a link |
|---|---|---|
| genes | 11,511 | 4,786 |
| gwas | 223 | 233 |
| symptoms | 51,908 | 5,765 |
| drugs | 3,440 | 523 |
| pathways | 88,883 | 5,874 |
| diagnostics | 241,369 | 3,790 |

**Finding.** **Fusing the layers ranks held-out links better than a plain average, but not better than simply diffusing that average.** Fusion adds something by the rule set beforehand: on 5 of 6 held-out layers (genes, symptoms, drugs, pathways, diagnostics) the fused network ranks the held-out links better than both the plain average and the degree baseline (4 were needed). The fused network is above the degree baseline on every held-out layer. A follow-up check, added after these results were read, asked whether that is more than diffusion: against the same diffusion applied to the plain average, fusion is ahead on 2 of 6 held-out layers (genes, symptoms); 4 were needed, so by that rule **the gain is not shown to be more than diffusion** (the table below has each layer).

| Held-out layer | Diseases | Links sampled | Fused | Plain average | Degree | Best single layer | Fused minus average | Fused minus degree | Beats both |
|---|---|---|---|---|---|---|---|---|---|
| genes | 4,786 | 11,511 | 0.959 | 0.878 | 0.534 | pathways 0.855 | +0.081 (+0.077 to +0.084) | +0.425 (+0.417 to +0.431) | yes |
| gwas | 233 | 223 | 0.921 | 0.925 | 0.570 | pathways 0.917 | -0.004 (-0.024 to +0.016) | +0.351 (+0.296 to +0.400) | no |
| symptoms | 5,765 | 20,000 | 0.810 | 0.644 | 0.486 | diagnostics 0.595 | +0.167 (+0.162 to +0.171) | +0.325 (+0.317 to +0.331) | yes |
| drugs | 523 | 3,440 | 0.716 | 0.574 | 0.559 | pathways 0.565 | +0.142 (+0.130 to +0.154) | +0.157 (+0.141 to +0.174) | yes |
| pathways | 5,874 | 20,000 | 0.737 | 0.580 | 0.539 | genes 0.546 | +0.157 (+0.152 to +0.163) | +0.199 (+0.192 to +0.206) | yes |
| diagnostics | 3,790 | 20,000 | 0.660 | 0.524 | 0.539 | symptoms 0.521 | +0.136 (+0.131 to +0.141) | +0.121 (+0.113 to +0.129) | yes |

Differences are shown with a 95% interval from a paired bootstrap over the sampled pairs
(200 resamples). "Best single layer" is picked after the fact and is an upper reference, not a method.

![Fusion of the disease-disease layers](../figures/v3_fusion_r6.png)

**Follow-up: is it fusion, or just diffusion?** Added on 2026-12-31, after the first results were read; it is analysis number 2
on these layers, and its rule was written in the module before it was run. The plain average scores every pair with
no direct link in another layer as zero, so anything that spreads similarity through shared neighbours could beat it.
The matched comparison applies the same diffusion (same neighbours, iterations and normalisation) to the plain
average as one view. The fused AUROCs in this check equal those of the first run.

| Held-out layer | Links sampled | Fused | Diffused average | Fused minus diffused average | Fused ahead |
|---|---|---|---|---|---|
| genes | 11,511 | 0.959 | 0.952 | +0.007 (+0.005 to +0.008) | yes |
| gwas | 223 | 0.921 | 0.915 | +0.006 (-0.006 to +0.017) | no |
| symptoms | 20,000 | 0.810 | 0.786 | +0.025 (+0.022 to +0.027) | yes |
| drugs | 3,440 | 0.716 | 0.718 | -0.002 (-0.008 to +0.002) | no |
| pathways | 20,000 | 0.737 | 0.744 | -0.006 (-0.008 to -0.004) | no |
| diagnostics | 20,000 | 0.660 | 0.668 | -0.008 (-0.011 to -0.005) | no |

**How much of each layer is in the fused network.** With all layers fused, the share of a disease's 20 strongest
fused neighbours that are also its neighbours in a given layer, averaged over diseases with a link in that layer. A
disease with few neighbours in a layer cannot score high, so the share mostly reflects how dense the layer is. The
ceiling is the highest share possible, and the last column is the share as a fraction of that ceiling.

| Layer | Diseases | Share of fused top 20 | Ceiling | Share of the ceiling |
|---|---|---|---|---|
| genes | 4,786 | 16% | 21% | 73% |
| gwas | 233 | 8% | 10% | 87% |
| symptoms | 5,765 | 24% | 57% | 42% |
| drugs | 523 | 19% | 44% | 42% |
| pathways | 5,874 | 50% | 78% | 63% |
| diagnostics | 3,790 | 29% | 82% | 35% |

**Against Phase 6.** Layers that Phase 6 found closer also predict each other's links better: the rank correlation between the Phase 6 Jensen-Shannon distance and the mean AUROC of one layer for the other's links is -0.76 over 15 layer pairs (p = 0.000907; 15 points, so a weak test). Inside the group Phase 6 called redundant (genes + symptoms + pathways + diagnostics) the mean cross-prediction is 0.567, outside it 0.542. The two analyses do not use the same diseases or weights: Phase 6 used unweighted layers on 10,176 diseases, this one weighted layers on 6,329.

| Layer | Layer | Phase 6 distance | Cross-prediction AUROC | Same Phase 6 group |
|---|---|---|---|---|
| genes | pathways | 0.584 | 0.700 | yes |
| symptoms | pathways | 0.681 | 0.546 | yes |
| genes | symptoms | 0.735 | 0.565 | yes |
| symptoms | diagnostics | 0.781 | 0.558 | yes |
| pathways | diagnostics | 0.823 | 0.512 | yes |
| gwas | drugs | 0.840 | 0.601 | no |
| genes | diagnostics | 0.862 | 0.522 | yes |
| drugs | pathways | 0.910 | 0.534 | no |
| gwas | pathways | 0.920 | 0.709 | no |
| genes | drugs | 0.959 | 0.507 | no |
| genes | gwas | 0.982 | 0.506 | no |
| symptoms | drugs | 0.986 | 0.504 | no |
| drugs | diagnostics | 0.992 | 0.503 | no |
| gwas | symptoms | 0.996 | 0.507 | no |
| gwas | diagnostics | 0.998 | 0.506 | no |

**Caveats.**
- This is interpretation, not prediction. Every layer is current data and nothing is held out in time; a layer
  "predicting" another only means the two overlap.
- Pairs that share a disease are not independent, so the intervals are too narrow.
- The layers share inputs: MONDO parents and children tend to share genes, phenotypes and pathways alike, so part
  of any agreement between layers is the ontology.
- The universe leaves out diseases present in fewer than 3 layers, which are the less studied ones.
- The follow-up comparison was chosen after the first results were read. It makes the test harder, not easier, but it is a second analysis and should be read as one.
- One fusion method with its default settings. A different method could behave differently; none was tried.
- Nothing here enters the graph, the store or `predictions/`. A fused similarity is not a link.
