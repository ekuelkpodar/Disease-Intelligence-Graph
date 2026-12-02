# Research attention vs evidence (the attention iceberg)

**Finding.** Attention is concentrated: the top 1% of diseases account for 39%
of disease-paper mentions (Gini 0.89). Paper counts rise with genetic evidence (Spearman rho
0.57 over 4,556 diseases) but loosely, so diseases with the same genetic
evidence differ by orders of magnitude in attention. Papers track hospital prevalence with Spearman rho 0.60 over 248 diseases with an exact ICD-10 match.
5,021 diseases with genes have no paper count because no MeSH/OMIM cross-reference links
them to a PubTator concept; that is a mapping gap, not an absence of research, and they are left out of the fit.

Fewest papers for their genetic evidence (>= 10 genes, MeSH/OMIM concept not shared with another
MONDO class; residual in log10 papers):

| Disease | papers | genes | residual |
|---|---|---|---|
| thrombocytopenia 4 | 44 | 26 | -2.52 |
| placenta praevia | 11,267 | 647 | -2.49 |
| placental abruption | 13,373 | 638 | -2.40 |
| urolithiasis | 15,710 | 614 | -2.30 |
| hearing loss, autosomal recessive | 507 | 74 | -2.23 |
| microphthalmia, isolated, with coloboma | 33 | 11 | -2.04 |
| ocular hypotension | 4,081 | 191 | -2.03 |
| sialolithiasis | 2,241 | 121 | -1.95 |
| refractive error | 28,020 | 484 | -1.88 |
| non-syndromic X-linked intellectual disability | 286 | 32 | -1.87 |
| hyperpituitarism | 1,900 | 92 | -1.82 |
| dyshidrosis | 766 | 53 | -1.81 |

Most papers for their genetic evidence (same filters):

| Disease | papers | genes | residual |
|---|---|---|---|
| neoplasm | 4,418,881 | 22 | 2.59 |
| non-small cell lung carcinoma | 233,156 | 10 | 1.86 |
| metabolic syndrome X | 231,752 | 10 | 1.85 |
| bacterial infectious disease | 345,401 | 13 | 1.85 |
| viral infectious disease | 411,676 | 16 | 1.78 |
| neurodegenerative disease | 496,488 | 22 | 1.64 |
| brain disorder | 322,403 | 18 | 1.59 |
| hepatitis B virus infection | 182,029 | 13 | 1.57 |
| kidney cancer | 142,109 | 12 | 1.52 |
| intellectual disability | 246,207 | 17 | 1.51 |
| alcohol-related disorders | 140,634 | 12 | 1.51 |
| intracerebral hemorrhage | 115,471 | 11 | 1.49 |

**Method.** PubTator3 (12,841 disease concepts), counted once per PMID; MeSH/OMIM xrefs to MONDO; when
several MeSH ids map to one disease the largest count is used. OLS on log10 scales.

**Caveats.** PubTator's disease recognition misses and merges names; a MeSH heading can be broader than the MONDO class
it maps to (shared concepts are flagged in `attention.parquet`). Genetic evidence is itself shaped by attention (more
studied diseases get more GWAS), so the residual understates the gap. Some gene counts are inflated by GWAS of related
quantitative traits that Open Targets maps to the disease (a disease-level "thrombocytopenia" can inherit platelet-count
loci); check the Genes tab before reading a residual as neglect. Papers measure attention, not quality.
