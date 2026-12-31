#!/bin/bash
# Adds a function to config/symbols.txt for each address of a list in which hemo finds
# no mistake. The list is build/target/candidates.txt, or the file of the first argument.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
LIST=${1:-$ROOT/build/target/candidates.txt}
if [ ! -s "$LIST" ]; then
  echo "Write the address list first: uv run python -m bodecomp.gaps candidates" >&2
  exit 1
fi
LIST="$(cd "$(dirname "$LIST")" && pwd)/$(basename "$LIST")"
cd "$ROOT"
uv run python -m bodecomp.gaps create --list "$LIST"
