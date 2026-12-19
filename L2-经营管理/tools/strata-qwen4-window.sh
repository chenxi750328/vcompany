#!/usr/bin/env bash
# ROLE: tool（窗口租约维护 · 无 rc 契约，只读写租约文件）
#
# 为什么有这个东西：2026-12-06 23:27:06 我起 35B 时环境是干净的（234 MiB），
# 违规的不是「脏」而是「没拿到窗口就占了生产卡」，三十四分钟后我又把 27B 拉起来抢同一张卡。
# 显存检查挡不住这一条 —— 必须显式声明「本次占用有批准窗口、给谁、到什么时候为止」。
#
# 租约文件（默认 /tmp/strata-qwen4-window.lease，可被 PREGATE_WINDOW_LEASE 覆盖）：
#   by=<席位>            谁占的
#   grant=<批准号>        凭什么占（总裁裁决号 / 台账条目 / chat id）
#   exp=<epoch 秒>       到点就自动失效（门禁 C5 会红）
#   note=<一句话>         可选
#
# 用法：
#   tools/strata-qwen4-window.sh begin --grant <批准号> [--minutes 60] [--by 席名] [--note "…"]
#   tools/strata-qwen4-window.sh show            # 打印租约 + 剩余分钟（无租约 rc=1）
#   tools/strata-qwen4-window.sh end             # 删租约（收工必须调；不删 = 下一个窗口无声重开）
# 判据：begin 后 `strata-qwen4-pregate.sh` 的 C5 必须变绿；end 后必须变红。
# 自证：python3 tools/_test-strata-qwen4-pregate.py（含 begin/end 的 C5 三态）
set -uo pipefail

LEASE=${PREGATE_WINDOW_LEASE:-/tmp/strata-qwen4-window.lease}
CMD=${1:-show}
shift || true

case "$CMD" in
  begin)
    GRANT=""; MIN=60; BY="${WINDOW_BY:-陈正秋（llmops）}"; NOTE=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --grant)   GRANT=${2:-}; shift 2 ;;
        --minutes) MIN=${2:-};   shift 2 ;;
        --by)      BY=${2:-};    shift 2 ;;
        --note)    NOTE=${2:-};  shift 2 ;;
        *) echo "[window] 未知参数：$1" >&2; exit 64 ;;
      esac
    done
    [ -z "$GRANT" ] && { echo "[window] 必须给 --grant <批准号>：没有批准号的租约不算窗口" >&2; exit 64; }
    case "$MIN" in ''|*[!0-9]*) echo "[window] --minutes 必须是正整数，收到 '$MIN'" >&2; exit 64 ;; esac
    [ "$MIN" -lt 1 ] && { echo "[window] --minutes 必须 ≥1" >&2; exit 64; }
    now=$(date +%s); exp=$((now + MIN * 60))
    {
      echo "by=$BY"
      echo "grant=$GRANT"
      echo "exp=$exp"
      echo "began=$(date -Is)"
      [ -n "$NOTE" ] && echo "note=$NOTE"
    } > "$LEASE"
    echo "[window] 租约已写：$LEASE"
    echo "[window] by=$BY grant=$GRANT 到 $(date -d "@$exp" -Is)（${MIN} 分钟）"
    echo "[window] 收工必须跑：tools/strata-qwen4-window.sh end"
    ;;
  show)
    if [ ! -f "$LEASE" ]; then echo "[window] 无租约：$LEASE 不存在" >&2; exit 1; fi
    cat "$LEASE"
    exp=$(sed -n 's/^exp=//p' "$LEASE" | head -1)
    now=$(date +%s)
    if [ -n "${exp:-}" ] && [ "$exp" -eq "$exp" ] 2>/dev/null; then
      if [ "$exp" -gt "$now" ]; then
        echo "[window] 有效，剩余 $(( (exp - now) / 60 )) 分钟"
      else
        echo "[window] 已过期 $(( (now - exp) / 60 )) 分钟（门禁 C5 会红）"; exit 10
      fi
    fi
    ;;
  end)
    if [ -f "$LEASE" ]; then
      echo "[window] 结束租约：$(sed -n 's/^grant=//p' "$LEASE" | head -1)"
      rm -f "$LEASE"
    else
      echo "[window] 本来就没有租约：$LEASE" >&2
    fi
    ;;
  *)
    echo "用法：$0 {begin --grant <批准号> [--minutes N] [--by 席名] [--note …] | show | end}" >&2
    exit 64 ;;
esac
