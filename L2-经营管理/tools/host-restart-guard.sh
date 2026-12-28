#!/bin/bash
# 重启后守护：宿主 40s 内没起来就自动摘掉 dsh-session-mail 并重启（保证 GUI 一定能回来）
LOG=/home/cx/dptest/reports/restart-guard.log
PKG=/home/cx/.dsh-02/profiles/web/package.json
echo "[$(date '+%F %T')] guard 启动，等待宿主..." >> "$LOG"
for i in $(seq 1 8); do
  sleep 10
  CODE=$(curl -s -o /dev/null -w '%{http_code}' -m 5 http://127.0.0.1:3081/ 2>/dev/null)
  if [ "$CODE" != "000" ]; then echo "[$(date '+%F %T')] 宿主已起 (HTTP $CODE)，guard 退出" >> "$LOG"; exit 0; fi
  echo "[$(date '+%F %T')] 第 $i 次探测: HTTP $CODE" >> "$LOG"
done
echo "[$(date '+%F %T')] ⚠️ 宿主 80s 未起 → 回滚：摘掉 session-mail 插件" >> "$LOG"
cp -a "$PKG" "$PKG.guard-bak-$(date +%m%d-%H%M)" 2>/dev/null
python3 - <<'PY' >> "$LOG" 2>&1
import json, pathlib
p = pathlib.Path('/home/cx/.dsh-02/profiles/web/package.json')
d = json.loads(p.read_text())
b = (((d.get('dsh') or {}).get('profile') or {}).get('bundles'))
if isinstance(b, list):
    d['dsh']['profile']['bundles'] = [x for x in b if 'session-mail' not in json.dumps(x)]
    p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    print("bundles 已摘除 session-mail")
else:
    print("未找到 bundles 列表，需人工处理")
PY
systemctl --user restart dsh-02-web.service >> "$LOG" 2>&1
sleep 15
CODE=$(curl -s -o /dev/null -w '%{http_code}' -m 5 http://127.0.0.1:3081/ 2>/dev/null)
echo "[$(date '+%F %T')] 回滚后宿主: HTTP $CODE" >> "$LOG"
