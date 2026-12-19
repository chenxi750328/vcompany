#!/usr/bin/env bash
# 27B 路径低频冒烟（VP 2026-11-24 04:24 条件②：不许因为 CI 走 flash 就丢掉 27B 覆盖）
#
# 为什么单列：CI-18 走口径 B（钉 deepseek-flash），验的是 preset/persona/路由；
# 27B 是 -np 1 单槽，忙时排队 283s+ 会让"环境噪声"顶替"产品缺陷" ⇒ 不能进 CI 每次跑。
# 本脚本低频跑（默认每 6h，见 smoke-27b.timer）或手工跑，**每次留痕 reports/evidence/smoke-27b/**。
#
# 判据口径（写死，省得下一个人再问）：
#   exit 0 = 27B 路径真的跑通（回答到达且 turn 收口）
#   exit 3 = TIMEOUT_ENV（27B 单槽排队/加载导致的超时）⇒ 记为「环境未验证」，**不改 CI 红绿**
#   exit 1 = 真缺陷（会话能建但回答为空/报错）
#   忙时跳过 = SKIPPED(busy)，不产生假红也不假装验证过
set -u
BASE=/home/cx/dptest
OUT="$BASE/reports/evidence/smoke-27b"
mkdir -p "$OUT"
TS=$(date '+%Y%m%d-%H%M%S')
LOG="$OUT/$TS.txt"
KEEP=20

{
  echo "# 27B 路径冒烟 $TS"
  echo "## 0) 忙闲判定（忙则跳过，不抢单槽）"
  BUSY=$(python3 - "$BASE" <<'PY'
import json, sys, urllib.request
base = sys.argv[1]
try:
    with urllib.request.urlopen("http://127.0.0.1:8093/slots", timeout=5) as r:
        data = json.load(r)
    busy = any(isinstance(s, dict) and (s.get("is_processing") or s.get("state") == "processing") for s in (data if isinstance(data, list) else data.get("slots", [])))
    print("1" if busy else "0")
except Exception as e:
    print("unknown:%s" % str(e)[:60])
PY
)
  echo "busy=$BUSY"
  # VP 2026-11-24 04:4x「防静默绿」：连续跳过 ≥12 次（≈72 分钟）必须发 warn 并把该窗口记为
  # UNVERIFIED(busy_72m)。否则 27B 一直忙 ⇒ 探针一直"绿" ⇒「一直没验证过」和「一直正常」在台账上一样。
  STREAK_F=/home/cx/dptest/reports/evidence/smoke-27b/skip-streak.json
  streak_bump() {  # $1 = reason；返回累计次数
    python3 - "$STREAK_F" "$1" <<'PYEOF'
import json, sys, time, os
f, reason = sys.argv[1], sys.argv[2]
os.makedirs(os.path.dirname(f), exist_ok=True)
try:
    d = json.load(open(f))
except Exception:
    d = {"streak": 0, "since": None, "reason": reason}
d["streak"] = int(d.get("streak") or 0) + 1
d["since"] = d.get("since") or time.strftime("%Y-%m-%dT%H:%M:%S%z")
d["reason"] = reason
d["last"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
json.dump(d, open(f, "w"), ensure_ascii=False)
print(d["streak"])
PYEOF
  }
  streak_reset() { python3 - "$STREAK_F" <<'PYEOF'
import json, sys, os
f = sys.argv[1]
try:
    os.remove(f)
except OSError:
    pass
PYEOF
  }
  if [ "$BUSY" = "1" ]; then
    N=$(streak_bump busy)
    echo "verdict=SKIPPED(busy)  — 27B 单槽正在服务，按纪律不抢（本次为连续第 ${N} 次跳过）"
    if [ "$N" -ge 12 ]; then
      echo "verdict=UNVERIFIED(busy_72m) — 连续跳过 ${N} 次（≈$((N*6)) 分钟）27B 路径**未被验证过**，不是绿"
      # TSK-DEL-0505：原来这里硬编码生产事件文件 ⇒ 夹具无法隔离。走 argv，复用 GUARD_SYS_EVENTS。
      python3 - "${GUARD_SYS_EVENTS:-/home/cx/dptest/reports/system-events.jsonl}" <<'PYEOF'
import json, datetime, sys
with open(sys.argv[1], "a", encoding="utf-8") as f:
    f.write(json.dumps({"ts": datetime.datetime.now().isoformat(),
                        "kind": "smoke-27b-unverified",
                        "detail": "连续跳过 >=12 次，27B 路径未被验证（UNVERIFIED busy_72m）"},
                       ensure_ascii=False) + "\n")
PYEOF
    fi
    exit 0
  fi
  if [ "${BUSY#unknown}" != "$BUSY" ]; then
    N=$(streak_bump probe-failed)
    echo "verdict=SKIPPED(probe-failed) — /slots 不可达：$BUSY（连续第 ${N} 次）"
    if [ "$N" -ge 12 ]; then
      echo "verdict=UNVERIFIED(probe_72m) — 连续 ${N} 次取不到 /slots，27B 路径**未被验证过**"
    fi
    exit 0
  fi
  streak_reset
  echo
  echo "## 1) 真跑一次会话（**不传 --select-model** ⇒ 用会话默认模型 = 本地 27B）"
  TOK=$(sed -n 's/.*token=\([^& ]*\).*/\1/p' /home/cx/.dsh-02/url.txt | head -1)
  if [ -z "${TOK:-}" ]; then echo "verdict=ENV_FAIL — url.txt 无 token"; exit 3; fi
  timeout 600 python3 -u "$BASE/tools/dsh02-smoke-session.py" \
    --url http://127.0.0.1:3081 --token "$TOK" --preset vcompany-chenxiaojiu \
    --prompt "只回复：OK" --timeout 540 --archive-after --archive-wait 90
  RC=$?
  echo "smoke_exit=$RC"
  case $RC in
    0) echo "verdict=OK（27B 路径跑通）" ;;
    3) echo "verdict=TIMEOUT_ENV（27B 单槽排队/加载超时；不计产品红，但要看到这一行）" ;;
    *) echo "verdict=FAIL（真缺陷：能建会话但无回答/报错）" ;;
  esac
  exit $RC
} 2>&1 | tee "$LOG"

# 只留最近 KEEP 份，避免 evidence 目录膨胀
ls -1t "$OUT"/*.txt 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
