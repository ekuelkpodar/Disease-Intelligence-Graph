# Are the Austrian comorbidity pairs seen in a second country? (roadmap R7)

Numbers are read from `comorbidity_replication.json`; one row per Austrian pair is in
`comorbidity_replication_pairs.parquet`. The rules were fixed in `dig/v3/replication.py` before the results were read.

**Second country.** Denmark, two tables from the Danish National Patient Registry: Westergaard et al., Nat Commun 2019, Supplementary Data 3 (CC BY 4.0), with
27,081 code pairs, and Siggaard et al., Nat Commun 2020, Supplementary Data 1 (CC BY 4.0), with 46,891. Both give a relative risk of a later
diagnosis after an earlier one, one row per order. An Austrian pair counts as **reproduced** in the first table when
the lower credible bound of the relative risk is above 1 in at least one order, and as **opposite** when the upper
bound is below 1 in every listed order.

**Finding, pairs.** Of 12,568 significant Austrian pairs, 4,841 are listed in the Westergaard table and
3,897 of 4,841 (80%) of those are reproduced; 67 point the opposite way. For the backbone the figure is 676 of 781 (87%).
That is higher than among listed Danish pairs over the same codes that are not Austrian comorbidity pairs (5,366 of 7,991 (67%); odds ratio 2.0, Fisher exact p = 5.7e-62). Most Danish pairs that are listed at all have a relative risk above 1, so the comparison
rate is high and the gain is 13 percentage points. 61% of the Austrian pairs are not listed in Denmark and are not
tested here. Across the 4,584 Austrian pairs with a Danish estimate, the rank correlation between the Austrian odds ratio and the Danish relative risk is 0.61.

| Pairs | All | Listed in Denmark | Reproduced | Share of listed | Opposite | Inconclusive | Not listed |
|---|---|---|---|---|---|---|---|
| Austrian significant | 12,568 | 4,841 | 3,897 | 80% | 67 | 877 | 7,727 |
| Austrian backbone | 1,476 | 781 | 676 | 87% | 19 | 86 | 695 |
| Danish pairs over the same codes, not Austrian | 7,991 | 7,991 | 5,366 | 67% | 61 | 2,564 | 0 |

In the Siggaard table, which holds only pairs that passed that paper's filter, 4,157 Austrian pairs are
listed and 3,106 have a relative risk above 1 in some order (593 of
722 listed backbone pairs). 1,550 pairs are reproduced in both tables and
5,503 are listed in neither. The two tables come from the same registry and research group, so
agreement between them is not a second confirmation.

![Replication of Austrian pairs in Denmark](../figures/v3_comorbidity_replication.png)

**Finding, life-course communities.** Of 83 communities, 20 have at least 10 code pairs listed
in Denmark and can be tested; **16 of those 20 are reproduced** (their pairs are reproduced more often than
the 70% of 5,084 listed pairs of life-course codes that never share a community; one-sided Fisher exact
test, q < 0.05). This test is not independent of the pair result, because communities were built from Austrian
pairs. The stricter version compares only Austrian significant pairs, inside a community against outside
(80% of 1,498 reproduced outside): 8 of 20 communities pass it.
A community is tested as a set of codes; its ages are not.

| Community | Codes | Age groups | Pairs listed | Reproduced | q | Reproduced? | Strict: pairs | Strict: q |
|---|---|---|---|---|---|---|---|---|
| 0 | 134 | 6 | 1,773 | 75% | 1.2e-05 | yes | 1,247 | 0.91 |
| 1 | 148 | 6 | 2,043 | 77% | 5e-09 | yes | 1,432 | 0.58 |
| 2 | 33 | 8 | 216 | 91% | 6e-13 | yes | 158 | 7e-08 |
| 3 | 175 | 4 | 2,528 | 75% | 9.8e-06 | yes | 1,689 | 0.78 |
| 4 | 166 | 3 | 2,405 | 76% | 9.6e-08 | yes | 1,661 | 0.69 |
| 5 | 34 | 7 | 138 | 82% | 0.0016 | yes | 108 | 0.29 |
| 6 | 24 | 7 | 160 | 90% | 5e-09 | yes | 136 | 2e-05 |
| 7 | 45 | 8 | 219 | 80% | 0.0011 | yes | 170 | 0.29 |
| 8 | 25 | 8 | 138 | 92% | 1.6e-09 | yes | 103 | 0.0058 |
| 9 | 21 | 7 | 69 | 0% | 1 | no | 64 | 1 |
| 10 | 16 | 7 | 51 | 92% | 0.00025 | yes | 47 | 0.026 |
| 11 | 41 | 6 | 252 | 92% | 7.5e-16 | yes | 206 | 7.4e-09 |
| 12 | 14 | 8 | 34 | 88% | 0.016 | yes | 29 | 0.11 |
| 13 | 10 | 8 | 16 | 88% | 0.11 | no | 16 | 0.49 |
| 14 | 21 | 8 | 85 | 100% | 6e-13 | yes | 65 | 4e-06 |
| 15 | 44 | 3 | 212 | 91% | 5.1e-12 | yes | 190 | 4.3e-06 |
| 16 | 12 | 8 | 43 | 81% | 0.079 | no | 33 | 0.29 |
| 17 | 7 | 8 | 21 | 100% | 0.00094 | yes | 19 | 0.035 |
| 18 | 11 | 5 | 25 | 60% | 0.95 | no | 23 | 1 |
| 22 | 6 | 7 | 12 | 100% | 0.017 | yes | 12 | 0.13 |

## Phecodes (roadmap R7, item 2)

Phecode Map 1.2 states no licence, so it is used locally and only these counts are written. Rule, fixed in advance: a
three-character code takes the phecode of its own row in the map, or else the one phecode all its subcodes share;
two codes are in the same group when their phecodes have the same integer part.

- 587 of 768 Austrian codes map to one phecode (495 phecodes in 301 groups);
  181 do not and are left out below.
- 284 of 6,407 significant pairs with both codes mapped (4%) join two codes of
  the same phecode group, and 73 of 815 backbone pairs. Such a pair is closer to
  "two codes for one condition" than to comorbidity.
- In Denmark, same-group pairs are reproduced in 223 of 238 (94%) listed cases and different-group pairs in
  1,845 of 2,303 (80%).

Because the Austrian data stops at three characters, phecodes can only merge its codes, not split them: the finer
grouping the roadmap hoped for is not available from this data.

## What this does not show

- The two countries measure different things: Austria an odds ratio for hospital stays with both diagnoses, pooled
  over age, sex and period; Denmark a relative risk of a later diagnosis, including outpatient contacts. A pair can
  be real in both and differ in size, and a Danish relative risk below 1 in one order is common.
- "Not listed" is not a negative: the Danish tables leave out rare pairs, and the second one all pairs that failed
  its filter.
- "Not Austrian" pairs are those missing from the committed table: tested and not significant, or under 10 patients.
- One second country only. Not done: age layers (no Danish table has age strata); sex-specific pairs (the committed Austrian table is pooled over sex); direction of pairs (the Austrian age ordering is not in the committed tables); a third country (Catalonia and England are held at the licence gate).
- Both are administrative data. Agreement can reflect shared coding habits as well as shared biology.
