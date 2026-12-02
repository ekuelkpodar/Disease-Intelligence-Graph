"""Known answers for the nearest-gene rules used in dig/netsci/locus_to_gene.py."""
import numpy as np

from dig.netsci.locus_to_gene import nearest, nearest_body


def toy_index():
    # chr1 genes (start, end, strand -> TSS):
    #   A  1,000- 3,000 (+) TSS 1,000      B  4,000- 5,000 (-) TSS 5,000
    #   F  5,100-40,000 (+) TSS 5,100  (long gene head-to-head with B, like FTO / RPGRIP1L)
    #   C 20,000-21,000 (+) TSS 20,000 (nested inside F)
    genes = [("A", 1_000, 3_000, 1_000), ("B", 4_000, 5_000, 5_000), ("F", 5_100, 40_000, 5_100),
             ("C", 20_000, 21_000, 20_000)]
    by_tss = sorted(genes, key=lambda g: g[3])
    by_start = sorted(genes, key=lambda g: g[1])
    return {"1": {"tss": np.array([g[3] for g in by_tss]), "tss_ids": np.array([g[0] for g in by_tss]),
                  "start": np.array([g[1] for g in by_start]), "end": np.array([g[2] for g in by_start]),
                  "btss": np.array([g[3] for g in by_start]), "ids": np.array([g[0] for g in by_start]),
                  "maxlen": max(g[2] - g[1] for g in genes)}}


def test_nearest_tss_ignores_gene_bodies():
    idx = toy_index()
    assert nearest(idx, "1", 2_000) == ("A", 1_000)
    assert nearest(idx, "1", 5_040) == ("B", 40)      # B's TSS is 40 bp away, F's 60 bp
    assert nearest(idx, "1", 12_000) == ("F", 6_900)
    assert nearest(idx, "X", 1_000) == (None, None)


def test_nearest_body_prefers_the_containing_gene():
    idx = toy_index()
    # intronic hit in the long gene F, closer to B's TSS: body-aware says F (the FTO case)
    assert nearest_body(idx, "1", 5_300) == ("F", 200, True)
    assert nearest(idx, "1", 5_300)[0] == "F"
    assert nearest_body(idx, "1", 9_000) == ("F", 3_900, True)
    # nested genes: both F and C contain the variant; the closer TSS wins
    assert nearest_body(idx, "1", 20_500) == ("C", 500, True)
    # intergenic: falls back to the nearest TSS
    assert nearest_body(idx, "1", 3_600) == ("B", 1_400, False)
    assert nearest_body(idx, "1", 60_000) == ("C", 40_000, False)
