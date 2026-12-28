#!/usr/bin/env bash
# ROLE: gate（启动前环境门禁 · 有 rc 契约）
#
# 为什么有这个东西：2026-12-06 夜里三次事故，全是「人肉记得检查」失败的 ——
#   ① 27B 在我跑 4×124K 时被 ollama CLI 自动拉回来（pid 1886496），prefill 从 6,364 掉到 146.7 tok/s；
#   ② 引擎已在跑时再起一个，serve.server 报 `port 8123 is already in use`，包装进程活着而引擎死了；
#   ③ 23:27:06 我在没有批准窗口的情况下用 PARALLEL=2 起了 35B 占生产卡，23:34 又把 27B 拉起来，
#      两个模型抢同一张 24,564 MiB 卡，prefill 5,600→~100 tok/s，VP 两条真实请求 284 s / 748 s 后 BrokenPipe。
# 所以把检查做成门禁：不干净 / 没窗口 ⇒ 不起。
#
# 判据（五查 + 两告警）：
#   C1 GPU 探针本身要能跑起来：gpu-check.py rc=0 才算有 GPU；rc=2 是「工具没找到」≠「没有 GPU」，两者不许混。
#   C2 不许有常驻模型进程：`llama-server --model`（27B/embedding）、`strata-q4-lite --serve`、`serve.server --engine strata`。
#      一张 4090 同时放不下 27B(23,680 MiB) 和 35B-A3B(11.49 GB 权重 + 4 路 KV)。
#   C3 显存必须已释放：memory.used > PREGATE_VRAM_MAX_MIB（默认 2000）⇒ 有东西没退干净（WSL2 分页回收要几秒）。
#   C4 端口不许被占：PORT（默认 8123）已有监听 ⇒ 拒绝再起。
#   C5 必须有窗口租约：PREGATE_WINDOW_LEASE（默认 /tmp/strata-qwen4-window.lease）存在、含 by= / grant= / exp= 且未过期。
#      「环境干净」不等于「可以占生产卡」—— 事故③ 的环境是干净的（234 MiB），违规的是没有窗口。
#      租约由 tools/strata-qwen4-window.sh begin|end 维护。
#   W1 时钟告警（不阻断）：clocks.sm < 1000 MHz 说明别的负载在抢；WSL2 下 `-lgc` 锁不上，只能告警。
#   W2 自证钩子自曝：PREGATE_PS_PATTERN 被设置 ⇒ C2 判据不是生产判据，显式喊一声。
#
# 两种模式：
#   （默认）35B 启动前：C1-C5 + W1/W2
#   --for-27b      反向门禁（起 27B 之前跑）：C1/C3/C4 同口径，C2 只查 35B 引擎（不许把 27B 自己算脏），不查租约。
#                  事故③ 的反方向（35B 在跑时起 27B）就靠这个挡。
#
# rc 契约：
#   0  放行（可能有 WARN）
#   10 环境不干净 / 无窗口租约：常驻模型进程 / 显存未释放 / 端口被占 / 租约缺失或过期
#   2  GPU 探针缺失（≠ 没有 GPU，不许据此下「没有 GPU」的结论）
#   3  GPU 探针报错
#   64 参数错误
#
# 用法：
#   tools/strata-qwen4-pregate.sh                 # 门禁本体（供启动脚本调用）
#   tools/strata-qwen4-pregate.sh --report-only   # 只报告不改 rc（DRY_RUN 展开配置时用）
#   tools/strata-qwen4-pregate.sh --for-27b       # 起 27B 之前跑（反向阻断）
# 覆盖：OVERRIDE="<理由>" 显式跳过 rc=10，会打印 [pregate][OVERRIDE] 并记一行 /tmp/strata-qwen4-pregate-override.log。
# 自证：python3 tools/_test-strata-qwen4-pregate.py（五阶：坏环境变红 / 干净+租约变绿 / 负控 / C5 三态 / 反向模式）
set -uo pipefail

MODE=gate
REPORT_ONLY=0
for a in "$@"; do
  case "$a" in
    --report-only) REPORT_ONLY=1 ;;
    --for-27b)     MODE=pre27b ;;
    *) echo "[pregate] 未知参数：$a（只认 --report-only / --for-27b）" >&2; exit 64 ;;
  esac
done

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
VRAM_MAX=${PREGATE_VRAM_MAX_MIB:-2000}
SM_MIN=${PREGATE_SM_MIN:-1000}
PORT=${PORT:-8123}
LEASE=${PREGATE_WINDOW_LEASE:-/tmp/strata-qwen4-window.lease}

if [ "$MODE" = "pre27b" ]; then TOTAL=4; DOMAIN="27B 启动前（反向）"; else TOTAL=5; DOMAIN="35B 启动前"; fi

fails=()
warns=()
passed=0

add_fail() { fails+=("$1"); echo "[pregate][FAIL] $1" >&2; }
add_warn() { warns+=("$1"); echo "[pregate][WARN] $1" >&2; }
ok() { passed=$((passed + 1)); echo "[pregate] ok: $1"; }

# —— C1 GPU 探针 ——
gc_out=$(python3 "$HERE/gpu-check.py" --json 2>/dev/null)
gc_rc=$?
case "$gc_rc" in
  0) ok "C1 GPU 探针可用（gpu-check.py rc=0）" ;;
  2) add_fail "C1 GPU 探针缺失（gpu-check.py rc=2）：只能证明「没查到」，不能证明「没有 GPU」⇒ 不启动"
     echo "[pregate] rc=2 出口"; exit 2 ;;
  *) add_fail "C1 GPU 探针报错（gpu-check.py rc=$gc_rc）⇒ 不启动"; exit 3 ;;
esac

# —— C2 常驻模型进程 ——
# 用方括号模式避免匹配到本脚本自己的命令行（2026-12-06 踩过：pkill -f 把调用它的 shell 杀了）
# PREGATE_PS_PATTERN 是自证钩子：允许把模式换成本测试用的假进程名，不改判据逻辑（W2 会自曝）。
DEFAULT_PATTERN='[l]lama-server|[s]trata-q4-lite --serve|[s]erve\.server --engine strata'
if [ "$MODE" = "pre27b" ]; then
  # 反向模式：只查 35B 引擎，不许把 27B 自己算成脏
  DEFAULT_PATTERN='[s]trata-q4-lite --serve|[s]erve\.server --engine strata'
fi
if [ -n "${PREGATE_PS_PATTERN:-}" ]; then
  add_warn "W2 使用测试专用进程模式 PREGATE_PS_PATTERN='${PREGATE_PS_PATTERN}' ⇒ 本次 C2 判据不是生产判据，仅用于自证"
  PS_PATTERN="$PREGATE_PS_PATTERN"
else
  PS_PATTERN="$DEFAULT_PATTERN"
fi
resident=$(ps -eo pid=,comm=,args= 2>/dev/null | grep -E "$PS_PATTERN" || true)
if [ -n "$resident" ]; then
  while IFS= read -r line; do
    [ -z "${line// /}" ] && continue
    add_fail "C2 有常驻模型进程：$(echo "$line" | sed 's/  */ /g' | cut -c1-160)"
  done <<< "$resident"
else
  ok "C2 无常驻模型进程"
fi

# —— C3 显存 ——
used=$(command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
if [ -n "${used:-}" ] && [ "$used" -eq "$used" ] 2>/dev/null; then
  if [ "$used" -gt "$VRAM_MAX" ]; then
    add_fail "C3 显存未释放：${used} MiB > ${VRAM_MAX} MiB（等回收或先退干净）"
  else
    ok "C3 显存已释放：${used} MiB ≤ ${VRAM_MAX} MiB"
  fi
else
  add_fail "C3 读不到 memory.used（nvidia-smi 查询失败）⇒ 无法证明环境干净"
fi

# —— C4 端口 ——
port_owner=$(ss -ltnp 2>/dev/null | awk -v p=":$PORT" '$4 ~ p"$" {print}' || true)
if [ -n "$port_owner" ]; then
  add_fail "C4 端口 $PORT 已被占用：$(echo "$port_owner" | head -1 | sed 's/  */ /g')"
else
  ok "C4 端口 $PORT 空闲"
fi

# —— C5 窗口租约（仅 35B 方向）——
if [ "$MODE" = "gate" ]; then
  if [ ! -f "$LEASE" ]; then
    add_fail "C5 无窗口租约：$LEASE 不存在 ⇒ 没拿到批准窗口不许占生产卡（2026-12-06 23:27 事故）"
  else
    l_by=$(sed -n 's/^by=//p' "$LEASE" | head -1)
    l_grant=$(sed -n 's/^grant=//p' "$LEASE" | head -1)
    l_exp=$(sed -n 's/^exp=//p' "$LEASE" | head -1)
    now=$(date +%s)
    if [ -z "$l_by" ] || [ -z "$l_grant" ] || [ -z "${l_exp:-}" ]; then
      add_fail "C5 租约缺字段（需 by= / grant= / exp=）：by='${l_by:-}' grant='${l_grant:-}' exp='${l_exp:-}'"
    elif ! [ "$l_exp" -eq "$l_exp" ] 2>/dev/null; then
      add_fail "C5 租约 exp 不是整数：'$l_exp'"
    elif [ "$l_exp" -le "$now" ]; then
      add_fail "C5 窗口租约已过期：exp=$l_exp ≤ now=$now（by=$l_by grant=$l_grant，已超 $(( (now - l_exp) / 60 )) 分钟）"
    else
      ok "C5 窗口租约有效：by=$l_by grant=$l_grant 剩余 $(( (l_exp - now) / 60 )) 分钟"
    fi
  fi
fi

# —— W1 时钟告警（不阻断）——
sm=$(command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=clocks.sm --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
if [ -n "${sm:-}" ] && [ "$sm" -eq "$sm" ] 2>/dev/null; then
  if [ "$sm" -lt "$SM_MIN" ]; then
    add_warn "W1 时钟偏低：clocks.sm ${sm} MHz < ${SM_MIN} MHz ⇒ 有别的负载在抢，测出来的数不可信（WSL2 锁不上时钟，只能告警）"
  else
    echo "[pregate] ok(W1): 时钟正常 clocks.sm ${sm} MHz"
  fi
fi

# —— 结论 ——
if [ "${#fails[@]}" -eq 0 ]; then
  echo "[pregate] 域=${DOMAIN} 坏项=无 通过数=${TOTAL}/${TOTAL}" >&2
  exit 0
fi

echo "[pregate] 域=${DOMAIN} 坏项=${#fails[@]} 项 通过数=${passed}/${TOTAL}" >&2
if [ -n "${OVERRIDE:-}" ]; then
  echo "[pregate][OVERRIDE] 显式跳过 rc=10，理由：${OVERRIDE}" >&2
  echo "$(date -Is) domain=$DOMAIN port=$PORT override=${OVERRIDE}" >> /tmp/strata-qwen4-pregate-override.log 2>/dev/null || true
  exit 0
fi
if [ "$REPORT_ONLY" = 1 ]; then
  echo "[pregate][report-only] 不改 rc（DRY_RUN 展开配置）" >&2
  exit 0
fi
if [ "$MODE" = gate ]; then
  echo "[pregate] 拒绝启动。修干净、拿窗口租约（tools/strata-qwen4-window.sh begin --grant <批准号>），或 OVERRIDE=\"<理由>\" 显式跳过。" >&2
else
  echo "[pregate] 拒绝启动。先把 35B 引擎退干净并回收显存（反向模式不看窗口租约），或 OVERRIDE=\"<理由>\" 显式跳过。" >&2
fi
exit 10
