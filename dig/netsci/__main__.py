"""Run every Phase 4 analysis: `python -m dig.netsci [name ...]`."""
import json
import sys
import time

from . import centrality, diamond, diseasome, embeddings, index, modules, multiplex, proximity, separation

ORDER = [("modules", modules), ("separation", separation), ("diamond", diamond), ("proximity", proximity),
         ("diseasome", diseasome), ("multiplex", multiplex), ("centrality", centrality), ("embeddings", embeddings), ("index", index)]

if __name__ == "__main__":
    want = set(sys.argv[1:]) or {n for n, _ in ORDER}
    timings = {}
    for name, mod in ORDER:
        if name in want:
            t = time.time()
            print(f"== {name}", flush=True)
            mod.run()
            timings[name] = round(time.time() - t, 1)
    print(json.dumps(timings, indent=2))
