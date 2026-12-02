"""Run v2 analyses: `python -m dig.v2 [name ...]`."""
import importlib
import json
import sys
import time

ORDER = ["comorbidity", "endophenotypes", "targets", "safety", "gwas_builder", "celltype", "attention", "foodome",
         "timesplit", "map", "index"]

if __name__ == "__main__":
    want = sys.argv[1:] or ORDER
    timings = {}
    for name in ORDER:
        if name in want:
            t = time.time()
            print(f"== {name}", flush=True)
            importlib.import_module(f"dig.v2.{name}").run()
            timings[name] = round(time.time() - t, 1)
    print(json.dumps(timings, indent=2))
