"""v3 unified evaluation harness: splits, negatives, metrics, baselines and a scorer registry.

Every prediction method in DIG is judged here, on the same splits and with the same metrics, against explicit
popularity and literature baselines. Run with `make bench` (python -m dig.eval).
"""
