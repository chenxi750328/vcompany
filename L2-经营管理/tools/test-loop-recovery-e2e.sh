#!/usr/bin/env bash
# ============================================================================
# loop-recovery 恢复对称性修复 · 端到端验证（IPD PLAN §4.3 验证环境口径）
# 被测对象 = 真实 DSH web 宿主（独立 DSH_HOME 副本，端口 3092）+ 真实 cordis
#   总线 + 真实 dsh-goal / goal-round-driver / agent-loop + 真实 strata 模型
#   （本地零成本）+ 真实 bash 执行 + 真实 session.v4.jsonl.zstd 落盘。
# 驱动 = lrt-driver 插件（建会话/建 goal/点火/模拟总裁干预）；裁判 = 本脚本
#   （只读盘上 artifacts，不进进程、不调 API）。
# 场景：
#   rearm             主链路：定罪→cancel(hook)→pause→禁窗到期自动 resume→续跑
#   interfere-edit    禁窗内总裁 edit（revision+2）⇒ 到期插件不得 rearm
#   interfere-resume  禁窗内总裁手动 resume ⇒ 到期插件不得二次 rearm
# 用法：bash tools/test-loop-recovery-e2e.sh [rearm|interfere-edit|interfere-resume|all]
# ============================================================================
set -u
ROOT=/home/cx/dptest
D02=/home/cx/.local/dsh-02/node_modules/.bin/dsh
BASE=/home/cx/.dsh-verify
E2E=$ROOT/tools/lrt-e2e
LRLOG=$ROOT/reports/loop-recovery-e2e.log
PORT=3092
SCENE=${1:-all}
PASS=0; FAIL=0
ok(){ echo "  PASS  $1"; PASS=$((PASS+1)); }
ko(){ echo "  FAIL  $1"; FAIL=$((FAIL+1)); }
check(){ if [ "$2" -eq 0 ]; then ok "$1"; else ko "$1"; fi; }

run_scene(){
  local scene=$1
  echo "==================== 场景：$scene ===================="
  local H=$E2E/home-$scene
  rm -rf "$H"; mkdir -p "$E2E"
  cp -a "$BASE" "$H"
  rm -rf "$H/sessions" "$H/logs" "$H/data" "$H/storages"
  : > "$LRLOG"   # 测试专用 log，逐场景清空（断言只看本场景行）
  rm -f "$H/result.json" "$H/result.json.log"

  DSH_HOME=$H LRT_SCENE=$scene LRT_RESULT=$H/result.json LRT_WS=$H/ws \
    $D02 web --port $PORT --no-open >"$H/web.out" 2>"$H/web.err" &
  local WPID=$!
  trap "kill $WPID 2>/dev/null; wait $WPID 2>/dev/null" RETURN

  # 等点火（result.json 出现，最长 120s：宿主启动 + 15s 点火延迟 + 建会话）
  local i sid=''
  for i in $(seq 1 120); do
    [ -f "$H/result.json" ] && break
    kill -0 $WPID 2>/dev/null || { echo "web 进程早夭"; tail -5 "$H/web.err"; break; }
    sleep 1
  done
  if [ -f "$H/result.json" ] && python3 -c "import json;exit(0 if json.load(open('$H/result.json')).get('ok') else 1)" 2>/dev/null; then
    sid=$(python3 -c "import json;print(json.load(open('$H/result.json'))['sessionId'])")
    ok "A1 点火：真实会话已建（$sid）"
  else
    ko "A1 点火失败"; cat "$H/result.json" 2>/dev/null; tail -8 "$H/web.err" 2>/dev/null
    return
  fi

  # 轮询会话日志直到出现终止条件（最长 660s）
  local LOGGLOB="$H/sessions/*/$sid/session.v4.jsonl.zstd"
  local deadline=$(( $(date +%s) + 660 ))
  local verdict=''
  while [ $(date +%s) -lt $deadline ]; do
    local ev; ev=$(ls $LOGGLOB 2>/dev/null | head -1)
    if [ -n "$ev" ]; then
      verdict=$(zstd -dc "$ev" 2>/dev/null | SCENE=$scene python3 -c '
import sys, json, os
scene = os.environ["SCENE"]
abort_t = None; abort_hook = False; pause_t = None; resumes = []; cat_calls = 0
completed_after_resume = 0; first_resume_t = None
for line in sys.stdin:
    try: e = json.loads(line)
    except Exception: continue
    t = e.get("time", 0); ty = e.get("type"); d = e.get("data") or {}
    if ty == "tool/call" and d.get("name") == "bash" and "cat" in str(d.get("arguments", "")):
        cat_calls += 1
    if ty == "turn/end":
        r = d.get("reason") or {}
        if r.get("kind") == "aborted" and abort_t is None:
            abort_t = t
            inner = r.get("reason") or {}
            abort_hook = inner.get("kind") == "hook" and "loop-recovery" in str(inner.get("reason", ""))
        elif r.get("kind") == "completed" and first_resume_t and t > first_resume_t:
            completed_after_resume += 1
    if ty == "goal/change":
        op = d.get("operation")
        if op == "pause" and abort_t and pause_t is None and t >= abort_t:
            pause_t = t
        if op == "resume" and abort_t and t >= abort_t:
            resumes.append(t)
            if first_resume_t is None: first_resume_t = t
# 终止判定
if scene == "rearm":
    if abort_t and pause_t and len(resumes) >= 1 and completed_after_resume >= 1:
        print(f"DONE abort_hook={abort_hook} abort_t={abort_t} pause_t={pause_t} resumes={len(resumes)} cat={cat_calls} completed_after={completed_after_resume}"); sys.exit(0)
else:
    # 干预场景：abort + 100s 观察窗满才收官
    import time
    if abort_t and (time.time() * 1000 - abort_t) > 100_000:
        print(f"DONE abort_hook={abort_hook} abort_t={abort_t} pause_t={pause_t} resumes={len(resumes)} cat={cat_calls} completed_after={completed_after_resume}"); sys.exit(0)
print(f"WAIT abort_t={abort_t} pause_t={pause_t} resumes={len(resumes)} cat={cat_calls}")
')
      case "$verdict" in DONE*) break;; esac
    fi
    sleep 5
  done
  echo "  [观察] $verdict"

  # ---- 断言（全部从盘上 artifacts 复算）----
  echo "$verdict" | grep -q 'DONE' || { ko "Ax 超时未收官（660s）"; }
  local catN=$(echo "$verdict" | sed -n 's/.*cat=\([0-9]*\).*/\1/p')
  [ "${catN:-0}" -ge 4 ] && ok "A2 被测模型真实轮询（bash cat ×$catN）" || ko "A2 轮询次数不足（${catN:-0}）"
  echo "$verdict" | grep -q 'abort_hook=True' && ok "A3 turn/end aborted 内层=hook:loop-recovery/idle-spin" || ko "A3 abort 内层非 hook"
  echo "$verdict" | grep -qE 'pause_t=[0-9]' && ok "A4 abort 后驱动器联动 goal pause" || ko "A4 无 goal pause"
  local lr; lr=$(cat "$LRLOG" 2>/dev/null)
  if [ "$scene" = rearm ]; then
    local rN=$(echo "$verdict" | sed -n 's/.*resumes=\([0-9]*\).*/\1/p')
    [ "${rN:-0}" -ge 1 ] && ok "A5 禁窗到期自动 rearm（resume ×$rN，全程零人工）" || ko "A5 无自动 resume"
    local cN=$(echo "$verdict" | sed -n 's/.*completed_after=\([0-9]*\).*/\1/p')
    [ "${cN:-0}" -ge 1 ] && ok "A6 rearm 后 goal 轮真实续跑（completed ×$cN）" || ko "A6 rearm 后无续跑"
    echo "$lr" | grep -q '已自动 rearm' && ok "A7 loop-recovery 日志含 rearm 记录" || ko "A7 日志无 rearm 记录"
  else
    echo "$lr" | grep -q 'goal 状态已变' && ok "A5 插件识别状态已变、拒绝对销（防顶撞）" || ko "A5 插件未拒绝对销"
    if [ "$scene" = interfere-edit ]; then
      echo "$verdict" | grep -q 'resumes=0' && ok "A6 全程零 resume（edit 顶到 revision+2，插件不动）" || ko "A6 出现意外 resume"
    else
      echo "$verdict" | grep -q 'resumes=1' && ok "A6 resume 恰 1 次（总裁手动那次，插件未二次点火）" || ko "A6 resume 次数异常"
    fi
  fi
  kill $WPID 2>/dev/null; wait $WPID 2>/dev/null
  trap - RETURN
}

mkdir -p "$E2E"
case "$SCENE" in
  rearm|interfere-edit|interfere-resume) run_scene "$SCENE";;
  all) run_scene rearm; run_scene interfere-edit; run_scene interfere-resume;;
  *) echo "未知场景 $SCENE"; exit 2;;
esac

echo
echo "================ E2E 结果（scene=$SCENE）================"
echo "PASS=$PASS FAIL=$FAIL"
[ $FAIL -eq 0 ] && echo "E2E ALL GREEN" || echo "E2E HAS FAILURES"
exit $FAIL
