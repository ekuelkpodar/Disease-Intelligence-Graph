"""Serialise one cell's RNA counts into the text EmbeddingGemma for Biomedicine was trained on.

Format (model card, read 2026-12-18; reference code: Google-Health/embeddinggemma-biomed, Apache-2.0):
  1. keep genes on the canonical list (18,080 human protein-coding HGNC symbols, `canonical_genes.tsv`; the list
     leaves out MALAT1 and cytosolic ribosomal genes, so filtering comes BEFORE normalising);
  2. normalise the cell to 10,000 counts and take log1p;
  3. header: the number of expressed genes and a histogram of all expressed genes' values in bins of 0.5
     (values of 7.5 or more counted in the 7.5 bin; empty bins left out);
  4. up to the 2,048 most expressed genes, highest first, grouped into tiers of equal value.

    Expressed genes: 6. Expression histogram (log1p, bin=0.5): 4.0:2 5.5:1 6.0:2 7.5:1. Genes: 9.03: CD74; 6.44: CD3E, CD3D; ...

The string is passed to the text-only model with no task instruction and max_seq_length 6400.

The input is RAW COUNTS OF ONE CELL. Bulk or averaged (pseudo-bulk) profiles are not described by the model card and
would be out of distribution; `serialise_cell` refuses non-integer counts unless told otherwise.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from pathlib import Path

import numpy as np

TOP_N_GENES = 2048
TARGET_SUM = 10_000.0
BIN, CLAMP = 0.5, 7.5


def read_canonical(path: str | Path) -> list[str]:
    """Symbols from canonical_genes.tsv (columns canonical_id, canonical_symbol)."""
    out = []
    with open(path, encoding="utf-8") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        col = head.index("canonical_symbol")
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) > col and parts[col]:
                out.append(parts[col])
    return out


def serialise_cell(counts: dict[str, float] | Iterable[tuple[str, float]], canonical: set[str] | None = None,
                   top_n: int = TOP_N_GENES, allow_non_integer: bool = False) -> str:
    """Text for one cell. `counts`: gene symbol -> raw count, in the cell's own gene order (ties keep that order).
    `canonical`: the symbols to keep; None keeps all (only right if the caller filtered already)."""
    items = list(counts.items() if isinstance(counts, dict) else counts)
    kept = [(g, float(c)) for g, c in items if c and c > 0 and (canonical is None or g in canonical)]
    if not allow_non_integer and any(abs(c - round(c)) > 1e-6 for _, c in kept):
        raise ValueError("counts are not integers: the format expects raw counts of one cell, not normalised or averaged values")
    total = sum(c for _, c in kept)
    if not kept or total <= 0:
        return "Expressed genes: 0. Expression histogram (log1p, bin=0.5): . Genes: "
    value = {g: float(np.float32(math.log1p(c / total * TARGET_SUM))) for g, c in kept}
    hist: dict[float, int] = {}
    for v in value.values():
        b = min(math.floor(v / BIN) * BIN, CLAMP)
        hist[b] = hist.get(b, 0) + 1
    header = " ".join(f"{b:.1f}:{n}" for b, n in sorted(hist.items()))
    order = sorted(range(len(kept)), key=lambda j: -kept[j][1])[:top_n]            # stable: ties keep input order
    tiers: list[tuple[float, list[str]]] = []
    for j in order:
        g, c = kept[j]
        if tiers and tiers[-1][0] == c:
            tiers[-1][1].append(g)
        else:
            tiers.append((c, [g]))
    genes = "; ".join(f"{value[gs[0]]:.2f}: {', '.join(gs)}" for _, gs in tiers)
    return f"Expressed genes: {len(kept)}. Expression histogram (log1p, bin=0.5): {header}. Genes: {genes}"


def serialise_matrix(X, genes: list[str], canonical: set[str] | None = None, top_n: int = TOP_N_GENES) -> list[str]:
    """One string per row of a cells x genes count matrix (dense or scipy sparse)."""
    out = []
    for i in range(X.shape[0]):
        row = X[i]
        row = np.asarray(row.todense()).ravel() if hasattr(row, "todense") else np.asarray(row).ravel()
        nz = np.flatnonzero(row)
        out.append(serialise_cell([(genes[j], float(row[j])) for j in nz], canonical, top_n))
    return out
