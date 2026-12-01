"""Shared figure style (dataviz skill reference palette; light surface, recessive axes)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

SURFACE, TEXT, TEXT2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
BLUE, GRAY = "#257de0", "#b9b9b9"
# categorical slots, fixed order (dataviz reference palette, light mode; validated by the skill)
CATEGORICAL = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SCATTER_MAX_SERIES = 3  # all-pairs CVD limit for scatter/bubble forms (palette.md); fold the rest to "Other"
SEQ = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

plt.rcParams.update({
    "font.size": 8.5, "axes.edgecolor": GRID, "axes.labelcolor": TEXT2, "xtick.color": TEXT2,
    "ytick.color": TEXT2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True, "figure.facecolor": SURFACE,
    "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE, "lines.linewidth": 2,
})


def new_fig(rows: int = 1, cols: int = 1, size=(7, 4)):
    fig, axes = plt.subplots(rows, cols, figsize=size, dpi=200)
    return fig, axes


def finish(fig, path: Path, source_note: str) -> Path:
    fig.text(0.01, 0.005, source_note, fontsize=6.5, color=TEXT2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(path)
    plt.close(fig)
    return path
