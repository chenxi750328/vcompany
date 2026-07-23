#!/usr/bin/env bash
# Sync repo skill mirror → ~/.cursor/skills/vc-ipd-compose
set -euo pipefail
REPO="${1:-/home/cx/vcompany}"
SRC="$REPO/skills/vc-ipd-compose"
DST="$HOME/.cursor/skills/vc-ipd-compose"
if [[ ! -d "$SRC" ]]; then
  echo "ERROR: missing $SRC" >&2
  exit 1
fi
mkdir -p "$DST"
rsync -a --delete "$SRC/" "$DST/"
echo "synced $SRC -> $DST"
