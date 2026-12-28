#!/usr/bin/env bash
# sesscompact-batch.sh —— 批量压缩 >=N MB 的会话：停一次服务 → 全部压 → 双门禁 → 启动
# 用法：sesscompact-batch.sh [最小MB，默认50]
set -uo pipefail
MINMB="${1:-50}"
TOOL=/home/cx/dptest/tools/sesscompact.py
GATE=/home/cx/dptest/tools/sesscompact-gate.py
SESS=/home/cx/.dsh-02/sessions

TARGETS=()
while IFS= read -r p; do
  d=$(dirname "$p")
  [ -f "$d/session.compact.manifest.json" ] && continue
  TARGETS+=("$d")
done < <(find "$SESS" -name 'session.v4.jsonl.zstd' -size "+${MINMB}M" 2>/dev/null | sort -r)

echo "  目标 ${#TARGETS[@]} 个（>=${MINMB}MB 且未压缩）"
[ ${#TARGETS[@]} -eq 0 ] && exit 0

systemctl --user stop dsh-02-web
sleep 3
echo -n "  服务已停: "; systemctl --user is-active dsh-02-web

OK=0; FAIL=0; FAILED=()
for d in "${TARGETS[@]}"; do
  short=$(basename "$d" | cut -c9-16)
  echo
  echo "---------- $short ----------"
  if python3 "$TOOL" compact "$d" >/tmp/cb_$short.log 2>&1; then
    if python3 "$TOOL" verify "$d" >/tmp/vb_$short.log 2>&1 && python3 "$GATE" "$d" >/tmp/gb_$short.log 2>&1; then
      echo "  ✓ 通过"
      OK=$((OK+1))
    else
      echo "  ✗ 门禁失败，回滚"
      cp -p "$d/session.v4.jsonl.zstd.orig-0366" "$d/session.v4.jsonl.zstd"
      rm -f "$d/session.cold.v1.jsonl.zstd" "$d/session.cold.index.json" "$d/session.compact.manifest.json"
      FAIL=$((FAIL+1)); FAILED+=("$short")
    fi
  else
    echo "  ✗ 压缩失败，回滚"
    [ -f "$d/session.v4.jsonl.zstd.orig-0366" ] && cp -p "$d/session.v4.jsonl.zstd.orig-0366" "$d/session.v4.jsonl.zstd"
    rm -f "$d/session.cold.v1.jsonl.zstd" "$d/session.cold.index.json" "$d/session.compact.manifest.json"
    FAIL=$((FAIL+1)); FAILED+=("$short")
  fi
done

echo
echo "=== 成功 $OK / 失败 $FAIL ==="
[ ${#FAILED[@]} -gt 0 ] && echo "  失败: ${FAILED[*]}"

systemctl --user start dsh-02-web
for i in $(seq 1 45); do
  sleep 1
  C=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:3081/ 2>/dev/null)
  if [ "$C" != "000" ]; then echo "  服务就绪 ${i}s"; break; fi
done
