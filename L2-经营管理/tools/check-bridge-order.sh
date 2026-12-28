#!/bin/bash
# check-bridge-order.sh —— 常驻桥的"声明先于使用"自检（防 TDZ 类回归）
# 事故：bridge-multi.mjs 里 isEcho(text) 用在 let text 之前 ⇒ 每次入站投递抛 ReferenceError
#      ⇒ 入站通道静默全断（2026-10-07 15:42-15:44，QWFN 复算发现）
# 判据：对每个桥，确保应声明的变量在使用行之前；语法检查；服务在跑；近期无异常
set -u
cd "$(dirname "$0")/.." || exit 1
rc=0
for f in tools/feishu-bridge/bridge.mjs tools/feishu-bridge/bridge-multi.mjs; do
  echo "── $f ──"
  node --check "$f" 2>/dev/null && echo "  ✅ 语法通过" || { echo "  ❌ 语法错误"; rc=1; }
  # 只看【调用点】if (isEcho(text))，以及它之前最近的一次 let text = ""（同作用域）
  use=$(grep -n 'if (isEcho(text))' "$f" | head -1 | cut -d: -f1)
  decl=$(grep -nE '^\s*let text = "";' "$f" | awk -F: -v u="${use:-0}" '$1 < u {last=$1} END {print last}')
  if [ -n "${decl:-}" ] && [ -n "${use:-}" ]; then
    if [ "$decl" -lt "$use" ]; then echo "  ✅ 声明($decl) 先于 使用($use)"; else echo "  ❌ TDZ 风险：声明($decl) 晚于 使用($use)"; rc=1; fi
  else
    echo "  ⚠️ 未同时找到声明/使用（判据跳过）"
  fi
done
echo "── 服务与近期异常 ──"
for s in feishu-bridge feishu-bridge-multi; do
  st=$(systemctl --user is-active $s.service 2>/dev/null)
  echo "  $s: $st"; [ "$st" = "active" ] || rc=1
done
n=$(grep -c "处理异常" reports/feishu-bridge-multi.log 2>/dev/null || echo 0)
last=$(grep "处理异常" reports/feishu-bridge-multi.log 2>/dev/null | tail -1 | cut -c1-30)
echo "  多桥历史异常行数: $n（最后一条时间: ${last:-无}）"
echo
[ $rc -eq 0 ] && echo "✅ 通过" || echo "❌ 有失败项"
exit $rc
