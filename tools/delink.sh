#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")/.."
TARGET=build/target

if [ ! -s "$TARGET/units.txt" ]; then
  echo "Write the units list first: uv run python -m bodecomp.split" >&2
  exit 1
fi

uv run python -m bodecomp.hemo export build --only text.obj,relocs.tsv,symbols.tsv
# unitsplit writes the units of today's list and keeps every other file, so a unit
# of an older list would stay.
rm -rf "$TARGET/units"
uv run python -m bodecomp.unitsplit
