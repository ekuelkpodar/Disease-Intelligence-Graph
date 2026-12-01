"""Run every Phase 2 ingest in dependency order: `python -m dig.ingest [module ...]`."""
import json
import sys
import time

from . import drugs, ewas, genes_curated, hmdb, hpo, merge, mondo_axioms, omics_gene, ot

ORDER = [("mondo_axioms", mondo_axioms), ("hpo", hpo), ("omics_gene", omics_gene),
         ("genes_curated", genes_curated), ("ewas", ewas), ("drugs", drugs), ("ot", ot), ("hmdb", hmdb),
         ("merge", merge)]

if __name__ == "__main__":
    want = set(sys.argv[1:]) or {n for n, _ in ORDER}
    timings = {}
    for name, mod in ORDER:
        if name not in want:
            continue
        t = time.time()
        print(f"== {name}", flush=True)
        mod.run()
        timings[name] = round(time.time() - t, 1)
        print(f"   {timings[name]}s", flush=True)
    print(json.dumps(timings, indent=2))
