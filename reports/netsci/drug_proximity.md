# Drug-disease network proximity

**Finding.** Drugs sit closer to the interactome modules of diseases they are approved for:
proximity z ranks known indications with AUROC 0.65 (AUPRC 0.023 vs a
0.011 baseline) over 888,894 drug-disease pairs. 27%
of approved pairs are proximal (z <= -2) vs 9% of other pairs.
Raw closest distance gives AUROC 0.69; median per-disease AUROC
0.63 over 531 diseases.

## Proximal, unapproved pairs (**hypothesis, not a recommendation**)
7,315 pairs have z <= -2 and no approved indication anywhere in the
disease's MONDO lineage; 39 of them are already in clinical trials.
Full table: `predictions/drug_repurposing_hypotheses.parquet`.

Most proximal disease for each of the 15 most proximal drugs (one row per drug):

| Drug | Disease | z | targets | in trials |
|---|---|---|---|---|
| ACAMPROSATE | focal epilepsy | -11.52 | 23 | no |
| GABAPENTIN | alcohol-related disorders | -11.33 | 26 | no |
| BEPRIDIL | alcohol-related disorders | -11.28 | 26 | no |
| GABAPENTIN ENACARBIL | alcohol-related disorders | -11.05 | 26 | no |
| PHLOROGLUCINOL | alcohol-related disorders | -10.92 | 26 | no |
| SULOCTIDIL | alcohol-related disorders | -10.73 | 26 | no |
| CENOBAMATE | inborn disorder of amino acid metabolism | -9.87 | 26 | no |
| SIFALIMUMAB | narcolepsy | -9.74 | 13 | no |
| PRIMIDONE | amino acid metabolism disease | -9.66 | 26 | no |
| CARFILZOMIB | nicotine dependence | -8.35 | 38 | no |
| BORTEZOMIB | nicotine dependence | -8.31 | 38 | no |
| ROCILETINIB | tauopathy | -8.12 | 1 | no |
| IXAZOMIB | nicotine dependence | -7.91 | 38 | no |
| CETUXIMAB SAROTALOCAN | Alzheimer disease | -7.86 | 1 | no |
| OCRIPLASMIN | autosomal dominant disease | -7.70 | 33 | no |

16% of hypotheses involve drugs with >= 10 targets; for many of these (e.g. GABA-A or
calcium-channel subunit families) the targets are themselves a tight interactome cluster, which
drives z down. Treat very low z for such drugs with extra scepticism.

The same view restricted to drugs with <= 5 targets (easier to interpret):

| Drug | Disease | z | targets | in trials |
|---|---|---|---|---|
| ROCILETINIB | tauopathy | -8.12 | 1 | no |
| CETUXIMAB SAROTALOCAN | Alzheimer disease | -7.86 | 1 | no |
| NIMOTUZUMAB | cardiomyopathy | -6.83 | 1 | no |
| EFAPROXIRAL | hemoglobinopathy | -6.51 | 3 | no |
| FOMEPIZOLE | alcohol-related disorders | -6.23 | 3 | no |
| PERGOLIDE | alcohol-related disorders | -6.19 | 5 | no |
| NITROPRUSSIDE | tuberculosis | -6.09 | 3 | no |
| NITROGLYCERIN | tuberculosis | -5.99 | 3 | no |
| RIOCIGUAT | tuberculosis | -5.94 | 3 | no |
| ISOSORBIDE MONONITRATE | tuberculosis | -5.89 | 3 | no |
| EZOGABINE | clear cell adenocarcinoma | -5.87 | 5 | no |
| NITRIC OXIDE | tuberculosis | -5.84 | 3 | no |
| PENTAERYTHRITOL TETRANITRATE | tuberculosis | -5.77 | 3 | no |
| BRIAKINUMAB | telomere syndrome | -5.72 | 3 | no |
| ISOSORBIDE DINITRATE | tuberculosis | -5.71 | 3 | no |

**Method.** Guney et al., *Nat Commun* 2016. 1,674 approved drugs with interactome targets;
531 diseases with 20-500 genes and >= 3 such drugs. Null: 1,000
degree-matched random target and disease-gene sets.

**Caveats.** These are network hypotheses, not evidence of efficacy or safety, and not medical
advice. Proximity cannot tell an activating drug from an inhibiting one, so a proximal drug can
just as well worsen a disease. Drugs with many targets, and diseases with many genes, have more
chances to be close. Approved indications are biased toward diseases whose biology is
well studied, which also makes their interactome neighbourhoods denser.
