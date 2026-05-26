#!/bin/bash
# 安装 VP Cursor 唤醒 hook（用户级 + 仓内引用）
set -euo pipefail
HOOK_PY=/home/cx/.cursor/hooks/vp-cursor-wake.py
mkdir -p /home/cx/.cursor/hooks
install -m 755 /home/cx/vcompany/scripts/vp-cursor-wake.py "$HOOK_PY"
install -m 644 /home/cx/vcompany/scripts/vp_brain_prompts.py /home/cx/.cursor/hooks/vp_brain_prompts.py
cp -f /home/cx/vcompany/.cursor/hooks.json /home/cx/.cursor/hooks.json
cp -f /home/cx/vcompany/.cursor/hooks.json /home/cx/agentfuture/.cursor/hooks.json
echo "OK: $HOOK_PY + ~/.cursor/hooks.json + agentfuture/.cursor/hooks.json"
echo "请在 Cursor Settings → Hooks 确认 Loaded，或重启 Cursor。"
