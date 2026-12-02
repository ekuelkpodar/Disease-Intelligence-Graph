#!/usr/bin/env bash
# v3 Phase 1e: cross-check DIG's disease modules with nf-core/diseasemodulediscovery (DOMINO, DIAMOnD, ROBUST, ...)
# on a few diseases and the STRING / HuRI networks. Optional: skips cleanly when Nextflow or Docker is missing.
#   scripts/run_nfcore_dmd.sh [MONDO:0004975 MONDO:0005148 ...]
# Inputs are written by `python -m dig.v3.nfcore_inputs`; outputs go to data/v3_cache/nfcore_dmd/ (git-ignored).
set -euo pipefail
cd "$(dirname "$0")/.."
PIPELINE_VERSION="1.0.0"
OUT=data/v3_cache/nfcore_dmd
if ! command -v nextflow >/dev/null 2>&1; then
  echo "nextflow not found: skipping nf-core/diseasemodulediscovery (install: https://www.nextflow.io/docs/latest/install.html)"; exit 0
fi
if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "docker not available: skipping nf-core/diseasemodulediscovery"; exit 0
fi
DISEASES=("${@:-MONDO:0004975 MONDO:0005148 MONDO:0005011}")
.venv/bin/python -m dig.v3.nfcore_inputs ${DISEASES[@]} --out "$OUT/inputs"
for net in string huri; do
  for f in "$OUT"/inputs/seeds_*.txt; do
    name=$(basename "$f" .txt)
    nextflow run nf-core/diseasemodulediscovery -r "$PIPELINE_VERSION" -profile docker \
      --seeds "$f" --network "$OUT/inputs/network_${net}.tsv" --id_space ensembl \
      --outdir "$OUT/${net}/${name}" -resume
  done
done
echo "done: $OUT"
