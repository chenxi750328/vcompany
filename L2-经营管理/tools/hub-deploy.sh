#!/usr/bin/env bash
# hub-deploy.sh — 集成分支整树部署 + 部署纪律核对（TSK-DEL-0343）
#
# 纪律（G25 被 G28 覆盖回退事故的产物）：
#   1) restart **前**逐项核对「已验收 commit 在运行树」：git merge-base --is-ancestor，缺一个就拒绝重启
#   2) 每次部署落 deploy-manifest（commit/时间/操作者/验收单号/核对结果）
#   3) restart 后跑一组冒烟（G18/G25/G27 关键端点）并记录
#
# 用法：
#   bash tools/hub-deploy.sh --check-only                       # 只做核对（只读，可随时跑/第二席复核）
#   bash tools/hub-deploy.sh --branch g29b --commits c8d08c3,54739d5,43ef141 \
#        --tasks TSK-DSH-ROOM-20261118-093819,TSK-DSH-EXAM3-20261118-155456 \
#        --operator chenzhengfei --window "16:35"
#
# 退出码：0=通过（或 check-only 全绿）；2=核对失败拒绝部署；3=冒烟失败；4=参数错
set -uo pipefail

HOST=root@47.99.199.218
REPO=/root/home/cx/agent-jianghu
KEY=${HUB_SSH_KEY:-/home/cx/.ssh/ailiecs1.pem}
BRANCH=""; COMMITS=""; TASKS=""; OPERATOR=""; WINDOW=""; CHECK_ONLY=0; SKIP_RESTART=0
LOCAL_EVID=/home/cx/dptest/reports/evidence

while [[ $# -gt 0 ]]; do
  case "$1" in
    --branch) BRANCH="$2"; shift 2 ;;
    --commits) COMMITS="$2"; shift 2 ;;
    --tasks) TASKS="$2"; shift 2 ;;
    --operator) OPERATOR="$2"; shift 2 ;;
    --window) WINDOW="$2"; shift 2 ;;
    --check-only) CHECK_ONLY=1; shift ;;
    --no-restart) SKIP_RESTART=1; shift ;;
    *) echo "未知参数: $1" >&2; exit 4 ;;
  esac
done

ssh_cmd() { ssh -i "$KEY" -o StrictHostKeyChecking=no -o ConnectTimeout=10 -o BatchMode=yes "$HOST" "$@"; }
log() { echo "[$(date +%H:%M:%S)] $*"; }

# ── 1) 核对：运行树是否包含全部已验收 commit ──────────────────────────
log "核对运行树（$REPO）是否包含已验收 commit：${COMMITS:-<未指定>}"
CHECK_JSON=$(ssh_cmd "cd $REPO && HEAD=\$(git rev-parse --short HEAD); BR=\$(git rev-parse --abbrev-ref HEAD); \
  RES=''; FAIL=0; \
  for c in $(echo "${COMMITS:-}" | tr ',' ' '); do \
    if git merge-base --is-ancestor \$c HEAD 2>/dev/null; then RES=\"\$RES{\\\"commit\\\":\\\"\$c\\\",\\\"in_tree\\\":true},\"; \
    else RES=\"\$RES{\\\"commit\\\":\\\"\$c\\\",\\\"in_tree\\\":false},\"; FAIL=1; fi; \
  done; \
  echo \"{\\\"head\\\":\\\"\$HEAD\\\",\\\"branch\\\":\\\"\$BR\\\",\\\"target_branch\\\":\\\"$BRANCH\\\",\\\"commits\\\":[\${RES%,}],\\\"fail\\\":\$FAIL}\"")
echo "$CHECK_JSON" | python3 -m json.tool
FAIL=$(echo "$CHECK_JSON" | python3 -c "import sys,json;print(json.load(sys.stdin)['fail'])")

if [[ "$FAIL" == "1" ]]; then
  log "❌ 核对失败：运行树缺少已验收 commit —— **拒绝 restart**（这就是 G25 被覆盖回退的场景）"
  echo "$CHECK_JSON" > "$LOCAL_EVID/hub-deploy-refused-$(date +%Y%m%d-%H%M%S).json"
  exit 2
fi
log "✅ 核对通过：全部已验收 commit 都在运行树"

if [[ $CHECK_ONLY -eq 1 ]]; then log "check-only 模式：不做部署、不重启"; exit 0; fi

# ── 2) restart（需先拿窗口） ──────────────────────────────────────────
if [[ $SKIP_RESTART -eq 1 ]]; then
  log "跳过 restart（--no-restart）"
else
  log "restart jianghu-hub（窗口：${WINDOW:-未声明}）"
  ssh_cmd "systemctl restart jianghu-hub && sleep 4 && systemctl is-active jianghu-hub" || { log "restart 失败"; exit 3; }
fi

# ── 3) 冒烟（G18 判卷契约 / G25 房态+空串400 / G27 约战列表） ──────────
log "冒烟：G18 / G25 / G27 关键端点"
SMOKE_PY=$(cat <<'PY'
import json, urllib.request, urllib.error
B = "http://127.0.0.1:8765"
def code(u):
    try:
        with urllib.request.urlopen(u, timeout=10) as r: return r.status
    except urllib.error.HTTPError as e: return e.code
    except Exception: return 0
out = {}
out["openapi"] = code(B + "/openapi.json")
out["rooms_empty"] = code(B + "/chat/rooms?room=")
out["duel"] = code(B + "/duel/charters?limit=1")
try:
    with urllib.request.urlopen(B + "/chat/messages?room=lobby&limit=1", timeout=10) as r:
        out["room_status"] = json.load(r).get("room_status")
except Exception:
    out["room_status"] = None
try:
    with urllib.request.urlopen(B + "/openapi.json", timeout=10) as r:
        props = json.load(r)["components"]["schemas"].get("ExamEvaluateOut", {}).get("properties", {})
        out["exam_schema"] = "ok" if ("pass_threshold" in props and "score_passed" in props) else "missing"
except Exception:
    out["exam_schema"] = "missing"
print(json.dumps(out))
PY
)
SMOKE=$(echo "$SMOKE_PY" | base64 -w0 | { read -r B64; ssh_cmd "echo $B64 | base64 -d | python3 -"; })
echo "$SMOKE" | python3 -m json.tool
SMOKE_OK=$(echo "$SMOKE" | python3 -c "
import sys, json
d = json.load(sys.stdin)
ok = (d.get('openapi') == 200 and d.get('exam_schema') == 'ok' and d.get('rooms_empty') == 400
      and d.get('room_status') in ('lobby', 'missing') and d.get('duel') == 200)
print(1 if ok else 0)")

# ── 4) 落 manifest（运行树 + 本地各一份） ─────────────────────────────
TS=$(date +%Y%m%d-%H%M%S)
MANIFEST=$(python3 - "$TS" "$OPERATOR" "$TASKS" "$WINDOW" "$CHECK_JSON" "$SMOKE" "$SMOKE_OK" <<'PY'
import json, sys, datetime
ts, operator, tasks, window, check, smoke, ok = sys.argv[1:8]
m = {"manifest_id": ts, "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
     "operator": operator or "unknown", "accepted_tasks": [t for t in (tasks or "").split(",") if t],
     "window": window or "", "tree_check": json.loads(check), "smoke": json.loads(smoke),
     "smoke_ok": bool(int(ok)), "host": "47.99.199.218:/root/home/cx/agent-jianghu"}
print(json.dumps(m, ensure_ascii=False, indent=2))
PY
)
echo "$MANIFEST" | ssh_cmd "cat > $REPO/deploy-manifest-latest.json; echo wrote"
mkdir -p "$LOCAL_EVID"; echo "$MANIFEST" > "$LOCAL_EVID/hub-deploy-manifest-$TS.json"
log "manifest：本机 $LOCAL_EVID/hub-deploy-manifest-$TS.json ｜ 运行树 $REPO/deploy-manifest-latest.json"

if [[ "$SMOKE_OK" != "1" ]]; then log "❌ 冒烟失败（见 manifest）"; exit 3; fi
log "✅ 部署完成：核对通过 → restart → 冒烟通过 → manifest 已落"
