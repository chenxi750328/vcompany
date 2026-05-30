#!/usr/bin/env bash
# 修复 VP/18793 cursor-local 链路：统一 cx agent、凭证、清僵尸、重启代理
set -euo pipefail

CX_AGENT="/home/cx/.local/bin/agent"
AUTH_JSON="/home/cx/.config/cursor/auth.json"
OPENCLAW_JSON="/root/.openclaw/openclaw.json"
PROXY_JS="/root/.openclaw/extensions/openclaw-cursor-brain/mcp-server/streaming-proxy.mjs"
PORT=18793

echo "=== VP Cursor Brain Fix ==="

# 1) openclaw.json：18793 必须用 cx 新版 agent（非 root 2026.05.24）
if [[ -f "$OPENCLAW_JSON" ]]; then
  python3 <<'PY'
import json
from pathlib import Path
p = Path("/root/.openclaw/openclaw.json")
cfg = json.loads(p.read_text(encoding="utf-8"))
plug = cfg.setdefault("plugins", {}).setdefault("entries", {}).setdefault("openclaw-cursor-brain", {})
pc = plug.setdefault("config", {})
pc["cursorPath"] = "/home/cx/.local/bin/agent"
pc.pop("workspaceDir", None)  # schema 不允许，会导致 gateway 起不来
p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("OK openclaw.json cursorPath ->", pc["cursorPath"])
PY
fi

# 2) streaming-proxy：补 auth.json 凭证 + 子进程 HOME=cx
if [[ -f "$PROXY_JS" ]] && ! grep -q 'CX_AUTH_JSON' "$PROXY_JS"; then
  python3 <<'PY'
from pathlib import Path
p = Path("/root/.openclaw/extensions/openclaw-cursor-brain/mcp-server/streaming-proxy.mjs")
text = p.read_text(encoding="utf-8")
needle = "// Load CURSOR_API_KEY from agentfuture .env if not already in environment"
block = '''// CX_AUTH_JSON: load cx headless cred when root .env missing
const CX_AUTH_JSON = "/home/cx/.config/cursor/auth.json";
if (!process.env.CURSOR_API_KEY && existsSync(CX_AUTH_JSON)) {
  try {
    const aj = JSON.parse(readFileSync(CX_AUTH_JSON, "utf-8"));
    const k = aj.apiKey || aj.accessToken;
    if (k && typeof k === "string") process.env.CURSOR_API_KEY = k.trim();
  } catch {}
}

'''
if needle in text and block not in text:
    text = text.replace(needle, block + needle)
    p.write_text(text, encoding="utf-8")
    print("OK streaming-proxy.mjs auth.json loader")
else:
    print("SKIP streaming-proxy patch (already patched or needle missing)")
PY
  # HOME for spawn
  if ! grep -q 'CURSOR_AGENT_HOME' "$PROXY_JS"; then
    sed -i 's|...(process.platform !== "win32" && { SHELL: process.env.SHELL || "/bin/bash" }),|...(process.platform !== "win32" \&\& { SHELL: process.env.SHELL || "/bin/bash", HOME: process.env.CURSOR_AGENT_HOME || "/home/cx" }),|' "$PROXY_JS" 2>/dev/null || true
    echo "OK streaming-proxy HOME=/home/cx for child"
  fi
fi

# 3) 清僵尸 list-models（插件 discover 遗留）
Z=$(pgrep -cf 'agent.*--list-models' 2>/dev/null | head -1 || true)
Z=${Z:-0}
if [[ "${Z//[^0-9]/}" -gt 0 ]] 2>/dev/null; then
  pkill -f 'agent.*--list-models' 2>/dev/null || true
  sleep 1
  echo "Killed zombie list-models (was $Z)"
fi

# 4) 重启 18793 进程（gateway 会由插件再拉，先杀旧 node）
PID=$(ss -tlnp 2>/dev/null | grep ":${PORT} " | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | head -1)
if [[ -n "${PID:-}" ]]; then
  kill "$PID" 2>/dev/null || true
  sleep 2
  echo "Stopped old proxy pid=$PID on :$PORT"
fi
if systemctl is-active openclaw-gateway.service &>/dev/null; then
  if systemctl reload openclaw-gateway.service 2>/dev/null; then
    echo "Reloaded openclaw-gateway.service"
  elif sudo -n systemctl restart openclaw-gateway.service 2>/dev/null; then
    echo "Restarted openclaw-gateway.service (sudo)"
  else
  NODE=/root/.nvm/versions/node/v22.22.2/bin/node
  if ! ss -tlnp 2>/dev/null | grep -q ":${PORT} "; then
    CURSOR_PROXY_PORT=$PORT HOME=/home/cx nohup "$NODE" "$PROXY_JS" >>/tmp/cursor-proxy-18793.log 2>&1 &
    sleep 2
    echo "Started streaming-proxy on :$PORT (manual nohup)"
  fi
  fi
else
  echo "WARN: openclaw-gateway.service not active; start gateway manually"
fi

sleep 3

# 5) 验收
echo "--- probe list-models (15s) ---"
export HOME=/home/cx
CURSOR_API_KEY="$(python3 -c "import json; print(json.load(open('$AUTH_JSON')).get('apiKey',''))" 2>/dev/null || true)"
export CURSOR_API_KEY
timeout 15 "$CX_AGENT" --list-models 2>&1 | head -5 || echo "list-models: FAIL/TIMEOUT"
echo "--- probe 18793 chat (25s) ---"
curl -s -m 25 http://127.0.0.1:${PORT}/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"composer-2-fast","messages":[{"role":"user","content":"只回复：ok"}],"stream":false}' \
  | head -c 400
echo
echo "=== done; run: /home/cx/vcompany/scripts/vp-cursor-cli-dfx.sh ==="
