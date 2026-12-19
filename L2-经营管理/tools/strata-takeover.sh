#!/usr/bin/env bash
# tools/strata-takeover.sh — 让 strata.service（系统级 systemd 单元）重新接管 8080
# 背景（复算 2026-10-10 15:0x）：strata.service 自 11:39:33 起 inactive(dead)；
# 8080 由手工启动的实例（python serve/server.py，pid 见动态检测）提供，非托管 ⇒ restart-guard/gpu-mutex 管不到它。
# 总裁 2026-10-10 15:13 裁定：让 strata.service 重新接管。
# 落格：reports/strata-takeover.jsonl（append-only 审计台账）
set -uo pipefail
LOG=/home/cx/dptest/reports/strata-takeover.jsonl
say(){ echo "[strata-takeover] $*"; python3 -c "import json,sys,datetime;print(json.dumps({'ts':datetime.datetime.now().astimezone().isoformat(),'event':sys.argv[1],'detail':sys.argv[2]},ensure_ascii=False))" "$1" "$2" >> "$LOG"; }

# 1) 找到非 systemd 托管的 8080 实例
PID=$(pgrep -f "serve/server.py --engine strata.*--port 8080" | head -1)
if [ -z "$PID" ]; then
  say "noop" "没有手工实例，直接确保 systemd 单元运行"
else
  CG=$(cat /proc/$PID/cgroup 2>/dev/null)
  if echo "$CG" | grep -q "strata.service"; then
    say "noop" "pid $PID 已在 strata.service 控制组内，无需接管"
  else
    say "kill_manual" "pid=$PID cgroup=$CG 非托管，SIGINT 优雅停止"
    kill -INT "$PID" 2>/dev/null || true
    for i in $(seq 1 30); do
      pgrep -f "serve/server.py --engine strata.*--port 8080" >/dev/null || break
      sleep 2
    done
    pgrep -f "serve/server.py --engine strata.*--port 8080" >/dev/null && { say "force_kill" "优雅停止超时，SIGTERM"; kill -TERM "$PID" 2>/dev/null || true; sleep 5; }
  fi
fi

# 2) 启动 systemd 单元
sudo -n systemctl start strata.service
say "unit_start" "systemctl start strata.service rc=$?"

# 3) 等待健康
ok=0
for i in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --noproxy '*' http://127.0.0.1:8080/health || echo 000)
  if [ "$code" = "200" ]; then ok=1; break; fi
  sleep 2
done
if [ "$ok" = "1" ]; then
  say "healthy" "8080 健康，接管完成"
else
  say "unhealthy" "60 次轮询后仍不可达，需人工介入"
fi
sudo -n systemctl status strata.service --no-pager | head -6
