#!/usr/bin/env bash
# vcloop LOOP tick · 桥接 AG 消费小脑 wake（idle 判断 + 长 idle 健康 wake）
# 用法: bridge-vcloop-loop.sh [interval_sec] [chenfangsi|chenfangzhu]
# LOOP 轨 arm：本脚本 stdout + notify_on_output ^AGENT_LOOP_WAKE_<channel>
# 禁止：裸 bash while echo（无 idle 判断）；nohup 且未绑本 Composer notify
set -euo pipefail
VC="/home/cx/vcompany"
cd "$VC"
INTERVAL="${1:-1800}"
CHANNEL="${2:-chenfangsi}"
IDLE_HEALTH_SEC="${IDLE_HEALTH_SEC:-3600}"
WAKE="$VC/data/${CHANNEL}/.bridge-wake.json"
STATE="$VC/data/${CHANNEL}/.vcloop-loop-state.json"
SENTINEL="AGENT_LOOP_WAKE_${CHANNEL}"

tick() {
  python3 scripts/bridge-loop-bridge.py "$CHANNEL" --once 2>/dev/null | tail -1 || true
  python3 - "$CHANNEL" "$WAKE" "$STATE" "$SENTINEL" "$IDLE_HEALTH_SEC" <<'PY'
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

channel, wake_path, state_path, sentinel, idle_health_sec = sys.argv[1:6]
idle_health_sec = int(idle_health_sec)
wake_p = Path(wake_path)
state_p = Path(state_path)
vc = Path("/home/cx/vcompany")
pending = sum(
    1
    for d in (vc / "data" / channel / "processing", vc / "data" / channel / "inbox")
    if d.is_dir()
    for _ in d.glob("*.json")
)

def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()

def load_state() -> dict:
    if state_p.is_file():
        try:
            return json.loads(state_p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}

def save_state(st: dict) -> None:
    state_p.parent.mkdir(parents=True, exist_ok=True)
    state_p.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def unconsumed_wake() -> bool:
    if not wake_p.is_file():
        return False
    try:
        w = json.loads(wake_p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return not (w.get("cursor") or {}).get("consumed")

def emit(reason: str, prompt: str) -> None:
    payload = {
        "channel": channel,
        "reason": reason,
        "prompt": prompt,
        "wakeFile": str(wake_p),
        "pending": pending,
    }
    print(f"{sentinel} " + json.dumps(payload, ensure_ascii=False), flush=True)
    save_state({"idle_since": None, "last_emit": now_iso(), "last_reason": reason})

st = load_state()
base_prompt = (
    f"读 data/{channel}/.bridge-wake.json 与 processing/inbox；"
    "有未消费 wake 或积压则按 AGENTS.md 处理并写 outbox"
)

if unconsumed_wake() or pending > 0:
    emit("work_pending", base_prompt)
    sys.exit(0)

# idle
idle_since = st.get("idle_since")
if not idle_since:
    idle_since = now_iso()
    save_state({**st, "idle_since": idle_since, "last_idle_log": now_iso()})
    print(
        f"[{datetime.now().astimezone().strftime('%H:%M:%S')}] "
        f"[vcloop-B] idle channel={channel} pending={pending}",
        flush=True,
    )
    sys.exit(0)

try:
    age = (datetime.now().astimezone() - datetime.fromisoformat(idle_since)).total_seconds()
except ValueError:
    age = 0

if age >= idle_health_sec:
    emit(
        "idle_health_check",
        base_prompt
        + f"；已连续 idle 约 {int(age // 60)} 分钟，复核是否小脑误判或漏检 inbox",
    )
else:
    print(
        f"[{datetime.now().astimezone().strftime('%H:%M:%S')}] "
        f"[vcloop-B] idle channel={channel} pending={pending} idle_sec={int(age)}",
        flush=True,
    )
PY
  python3 scripts/ag_loop_health_lib.py record --role "${CHANNEL}" --kind bridge_tick 2>/dev/null || true
}

echo "[$(date +%H:%M:%S)] [vcloop-B] up interval=${INTERVAL}s channel=${CHANNEL} idle_health=${IDLE_HEALTH_SEC}s pattern=^${SENTINEL}"
tick
while true; do
  sleep "$INTERVAL"
  tick
done
