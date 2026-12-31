#!/bin/bash
# Writes strings.tsv into build/, or into the folder of the first argument.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$ROOT/build}
mkdir -p "$OUT"
# hemo runs in the repo, so the output path is made absolute.
OUT=$(cd "$OUT" && pwd)
cd "$ROOT"
uv run python -m bodecomp.hemo export "$OUT" --only strings.tsv
