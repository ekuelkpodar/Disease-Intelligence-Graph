"""The PINNACLE loader reads PyTorch zip tensors without torch and refuses any other pickled object.
The pickle below is assembled from opcodes (protocol 2), the same structure torch.save writes:
OrderedDict({7: _rebuild_tensor_v2(<persistent storage '0', FloatStorage>, 0, (2, 3), (3, 1), False)})."""
import collections
import pickle
import zipfile

import numpy as np
import pytest

from dig.v3.pinnacle import load_pth


def _s(x: str) -> bytes:                       # BINUNICODE
    b = x.encode()
    return b"X" + len(b).to_bytes(4, "little") + b


PKL = (b"\x80\x02" + b"ccollections\nOrderedDict\n" + b")R"
       + b"K\x07"
       + b"ctorch._utils\n_rebuild_tensor_v2\n"
       + b"(" + b"(" + _s("storage") + b"ctorch\nFloatStorage\n" + _s("0") + _s("cpu") + b"K\x06" + b"tQ"
       + b"K\x00" + b"K\x02K\x03\x86" + b"K\x03K\x01\x86" + b"\x89" + b"tR"
       + b"s.")


def _zip(path, pkl: bytes, arr: np.ndarray):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("archive/data.pkl", pkl)
        z.writestr("archive/data/0", arr.astype(np.float32).tobytes())


def test_reads_tensor(tmp_path):
    a = np.arange(6, dtype=np.float32).reshape(2, 3)
    _zip(tmp_path / "e.pth", PKL, a)
    out = load_pth(tmp_path / "e.pth")
    assert list(out) == [7] and np.array_equal(out[7], a)


def test_refuses_other_globals(tmp_path):
    _zip(tmp_path / "bad.pth", pickle.dumps(collections.Counter(a=1), protocol=2), np.zeros(1))
    with pytest.raises(pickle.UnpicklingError, match="refusing"):
        load_pth(tmp_path / "bad.pth")
