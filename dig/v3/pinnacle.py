"""v3 Phase 3c: PINNACLE cell-type-contextual protein embeddings (Li, Zitnik et al., Nat Methods 2024; CC BY 4.0).

The figshare release stores the embeddings as a PyTorch zip (`pinnacle_protein_embed.pth`: dict cell-type index ->
float tensor proteins x dims) and the labels as a Python dict literal. Both are read WITHOUT torch and without
executing pickled code: the labels with ast.literal_eval, the tensors with a restricted unpickler that resolves only
the handful of names a tensor file needs (OrderedDict, torch._utils._rebuild_tensor_v2, *Storage types) and
refuses everything else.

Output (for the Phase 5 cell-type-aware scorer): data/processed/v3_pinnacle.parquet with one row per
(cell type, protein): context, gene symbol, Ensembl id (via DIG's gene names), embedding (list[float32]).
"""
from __future__ import annotations

import ast
import json
import pickle
import zipfile
from collections import OrderedDict
from pathlib import Path

import numpy as np
import polars as pl

from ..config import PROCESSED, RAW

SRC = RAW / "pinnacle" / "extracted"
OUT = PROCESSED / "v3_pinnacle.parquet"
DTYPES = {"FloatStorage": np.float32, "DoubleStorage": np.float64, "HalfStorage": np.float16, "LongStorage": np.int64,
          "IntStorage": np.int32, "BoolStorage": np.bool_}


class _Storage:
    def __init__(self, dtype):
        self.dtype = dtype


def _rebuild_tensor_v2(storage, offset, size, stride, *_):
    arr, _numel = storage
    if not size:
        return arr[offset]
    return np.lib.stride_tricks.as_strided(arr[offset:], shape=tuple(size),
                                           strides=tuple(s * arr.itemsize for s in stride)).copy()


class _SafeUnpickler(pickle.Unpickler):
    def __init__(self, f, zf: zipfile.ZipFile, prefix: str):
        super().__init__(f)
        self.zf, self.prefix = zf, prefix

    def find_class(self, module, name):
        if (module, name) == ("collections", "OrderedDict"):
            return OrderedDict
        if (module, name) == ("torch._utils", "_rebuild_tensor_v2"):
            return _rebuild_tensor_v2
        if module == "torch" and name in DTYPES:
            return _Storage(DTYPES[name])
        raise pickle.UnpicklingError(f"refusing to load {module}.{name}")

    def persistent_load(self, pid):
        kind, storage_type, key, _location, numel = pid
        if kind != "storage" or not isinstance(storage_type, _Storage):
            raise pickle.UnpicklingError(f"unexpected persistent id {pid!r}")
        raw = self.zf.read(f"{self.prefix}/data/{key}")
        return np.frombuffer(raw, dtype=storage_type.dtype, count=numel), numel


def load_pth(path: Path) -> object:
    """Load a PyTorch zip-format tensor file into numpy arrays, refusing any non-tensor object."""
    with zipfile.ZipFile(path) as zf:
        pkl = next(n for n in zf.namelist() if n.endswith("/data.pkl"))
        prefix = pkl.rsplit("/", 1)[0]
        with zf.open(pkl) as f:
            return _SafeUnpickler(f, zf, prefix).load()


def labels(path: Path) -> dict:
    return ast.literal_eval(path.read_text())


def build() -> dict:
    emb = load_pth(SRC / "pinnacle_protein_embed.pth")
    lab = labels(SRC / "pinnacle_protein_labels_dict.txt")
    # The label lists also hold 374 metagraph rows (CCI_* cell-type nodes, BTO:* tissues, "Sanity Check *"); the
    # protein rows that remain line up with the per-context tensors in the file's (insertion) order. Verified.
    meta = [str(k).startswith(("CCI_", "BTO", "Sanity Check")) for k in lab["Cell Type"]]
    names = [k for k, m in zip(lab["Cell Type"], meta, strict=True) if not m]
    prots = [k for k, m in zip(lab["Name"], meta, strict=True) if not m]
    sym2id = {}
    for gid, sym in pl.read_parquet(PROCESSED / "nodes_gene.parquet", columns=["id", "name"]).drop_nulls().iter_rows():
        sym2id.setdefault(sym.upper(), gid)
    # labels are flat lists aligned with the concatenation of the per-context tensors, in key order
    rows_ctx, rows_sym, vecs = [], [], []
    pos = 0
    for k in emb:
        m = np.asarray(emb[k])
        if len(set(names[pos:pos + m.shape[0]])) != 1:
            raise ValueError(f"context {k}: labels span several cell types")
        rows_ctx += names[pos:pos + m.shape[0]]
        rows_sym += prots[pos:pos + m.shape[0]]
        vecs.append(m.astype(np.float32))
        pos += m.shape[0]
    if pos != len(prots):
        raise ValueError(f"labels ({len(prots)}) do not match embeddings ({pos})")
    V = np.vstack(vecs)
    df = pl.DataFrame({"context": rows_ctx, "symbol": rows_sym,
                       "gene": [sym2id.get(str(s).upper()) for s in rows_sym]}).with_columns(
        pl.Series("embedding", V, dtype=pl.Array(pl.Float32, V.shape[1])))
    df.write_parquet(OUT)
    ctx = df["context"].unique()
    return {"rows": df.height, "dims": int(V.shape[1]), "contexts": ctx.len(), "metagraph_rows_skipped": int(sum(meta)),
            "proteins": df["symbol"].n_unique(), "mapped_to_ensembl": float(df["gene"].is_not_null().mean())}


if __name__ == "__main__":
    from ..eval.common import write_json
    s = build()
    write_json("pinnacle", s)
    print(json.dumps(s, indent=2))
