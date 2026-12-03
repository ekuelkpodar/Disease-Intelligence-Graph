"""Known answer for the 4b textbook ranking: dense traits are ranked by distinct disease loci."""
import polars as pl

import dig.v3.metabolomics as MB


def test_textbook_rank_by_distinct_loci(monkeypatch):
    monkeypatch.setattr(MB, "TEXTBOOK", [("urate measurement", "MONDO:G", "gout")])
    p = pl.DataFrame({"trait_name": ["urate measurement"] * 5, "disease": ["MONDO:H", "MONDO:H", "MONDO:H", "MONDO:G", "MONDO:G"],
                      "studyLocusId": ["a", "a", "a", "b", "c"], "clpp": [0.9, 0.8, 0.7, 0.5, 0.4]})
    r = MB.textbook(p)[0]
    assert r["rank"] == 1 and r["loci"] == 2 and r["diseases_reached"] == 2
