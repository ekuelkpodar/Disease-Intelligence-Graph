import json
import sys

from .bench import run
from .splits import SPLITS

if __name__ == "__main__":
    out = run([a for a in sys.argv[1:] if a in SPLITS] or None)
    print(json.dumps(out["reproduction"], indent=2))
