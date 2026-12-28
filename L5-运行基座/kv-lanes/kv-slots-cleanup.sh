#!/bin/bash
# Keep the newest 8 fp-*.bin slot snapshots. In-use files are never deleted.
set -u
DIR=/mnt/wsl-models/kv-slots
KEEP=8
[ -d "$DIR" ] || exit 0

declare -A OPEN=()
for fd in /proc/[0-9]*/fd/*; do
  target=$(readlink "$fd" 2>/dev/null) || continue
  case "$target" in
    "$DIR"/fp-*.bin) OPEN["$target"]=1 ;;
  esac
done

mapfile -t FILES < <(find "$DIR" -maxdepth 1 -type f -name 'fp-*.bin' -printf '%T@\t%p\n' | sort -nr | cut -f2-)

kept=0
removed=0
for f in "${FILES[@]}"; do
  if [[ -n "${OPEN[$f]:-}" ]]; then
    kept=$((kept + 1))
    continue
  fi
  if (( kept < KEEP )); then
    kept=$((kept + 1))
    continue
  fi
  rm -f -- "$f"
  echo "removed $(basename "$f")"
  removed=$((removed + 1))
done
echo "kv-slots-cleanup kept=$kept removed=$removed total_before=${#FILES[@]}"
