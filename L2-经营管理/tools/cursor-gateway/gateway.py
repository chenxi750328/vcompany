#!/usr/bin/env python3
"""
Cursor 多后端路由网关（2026-10-04）
====================================
Cursor 的 Settings → Models 只有 OpenAI 栏有 "Override OpenAI Base URL"（全局一个），
Anthropic/DeepSeek 栏没有 base URL 覆盖。所以「一个 URL 多后端」是唯一干净的路由方案：
Cursor 里选 model id == 选路由。

路由表（model id → 后端）：
  local-flash-next   → Strata 127.0.0.1:8080  (本地 256K, 免费, ~100 tok/s)
  local-27b          → Ollama 127.0.0.1:11434 (显存冲突时不可用，见 /v1/models 状态)
  deepseek-flash     → api.deepseek.com        (便宜档)
  deepseek-pro       → api.deepseek.com        (中档)
  auto               → 按启发式：短任务→本地，长上下文→deepseek

安全：
  - 绑定 0.0.0.0（Windows Cursor 需要访问 WSL 服务），但要求 Authorization 携带 token
  - token 在 ~/.dsh-02/gateway-token；Cursor 的 "OpenAI API Key" 字段填这个 token

可观测：每个请求落 JSONL（model/backend/tokens/latency）→ 8300 面板可查。

启动：systemctl --user start cursor-gateway
"""
import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("GATEWAY_PORT", "8100"))
TOKEN_FILE = os.environ.get("GATEWAY_TOKEN_FILE", "/home/cx/.dsh-02/gateway-token")
DS_KEY_FILE = os.environ.get("DS_KEY_FILE", "/home/cx/.dsh/.credentials.yaml")
LOG = os.environ.get("GATEWAY_LOG", "/home/cx/dptest/reviews-site/data/gateway-log.jsonl")
PROXY = os.environ.get("GATEWAY_UPSTREAM_PROXY", "")  # 如需走代理访问外网

BACKENDS = {
    "local-flash-next": {"url": "http://127.0.0.1:8080/v1/chat/completions", "auth": "Bearer local", "kind": "local"},
    "local-27b": {"url": "http://127.0.0.1:8310/v1/chat/completions", "auth": "Bearer ollama-local", "kind": "local"},
    "deepseek-flash": {"url": "https://api.deepseek.com/v1/chat/completions", "auth": None, "kind": "remote"},
    "deepseek-pro": {"url": "https://api.deepseek.com/v1/chat/completions", "auth": None, "kind": "remote"},
    "vc-auto": {"url": "http://127.0.0.1:8080/v1/chat/completions", "auth": "Bearer local", "kind": "local"},
}
ALIASES = {
    "qwen3.8-flash-next-q2_0": "local-flash-next",
    "qwen3.8:27b-96k": "local-27b",
    "qwen3.8:27b-64k": "local-27b",
    "qwen3.8:27b-16k": "local-27b",
    "qwen3.8:27b-32k": "local-27b",
    "qwen3.8:27b-256k": "local-27b",
    "qwen3.8:27b": "local-27b",
    "qwen3.8:27b-128k": "local-27b",
    "deepseek-v4-flash": "deepseek-flash",
    "deepseek-v4-pro": "deepseek-pro",
    # Cursor 自带 "Auto"，所以我们的路由档叫 vc-auto，避免撞名
    "auto": "vc-auto",
}


def resolve_route(model):
    """INV-5 fail-closed：未知 model id 返回 None，不回退到默认后端。"""
    route = ALIASES.get(model, model)
    return route if route in BACKENDS else None


DECISIONS = os.environ.get(
    "GATEWAY_DECISIONS",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "routing-decisions.jsonl"))
DESIGN_VERBS = re.compile(r"\b(architect|design|refactor|debug|analyze|analyse|evaluate|trace|root cause|audit)\b"
                          r"|跨模块|架构|重构|根因|评审|追溯|设计", re.I)
WO_RE = re.compile(r"\b((?:R|WO)-[A-Z]+(?:-[A-Z0-9]+)+|R-COG-\d+|WO-\d+)\b", re.I)
TIER_ROUTE = {"trivial": "local-flash-next", "standard": "deepseek-flash", "complex": "deepseek-pro"}
CLASS_RUBRIC = ("Classify the task: trivial = one command/probe/fact lookup; complex = cross-module design, "
                "architecture, multi-file debugging, long-document synthesis, multi-hop reasoning; standard = "
                "everything else. Reply ONLY JSON: {\"tier\":\"trivial|standard|complex\",\"confidence\":0.0-1.0}")
_cache = {}


def heuristic_tier(text):
    ln = len(text)
    code = "```" in text
    if ln < 200 and not code and not DESIGN_VERBS.search(text):
        return {"tier": "trivial", "by": "heuristic", "ambiguous": False}
    if ln >= 1200 or (code and DESIGN_VERBS.search(text)):
        return {"tier": "complex", "by": "heuristic", "ambiguous": False}
    return {"tier": "standard", "by": "heuristic", "ambiguous": True}


def llm_tier(text):
    body = {"model": "qwen3.8-flash-next-q2_0",
            "messages": [{"role": "user", "content": CLASS_RUBRIC + "\nTask: " + text[:1200]}],
            "max_tokens": 400, "temperature": 0}
    req = urllib.request.Request("http://127.0.0.1:8080/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer local"})
    with urllib.request.urlopen(req, timeout=25) as r:
        out = json.loads(r.read().decode())
    msg = (out.get("choices", [{}])[0].get("message") or {})
    # 推理模型可能把答案放在 reasoning_content，content 为 null
    text_out = msg.get("content") or msg.get("reasoning_content") or ""
    m = re.search(r"\{[\s\S]*\}", text_out)
    if not m:
        raise ValueError("no JSON from classifier")
    return json.loads(m[0])


def strip_context(text):
    """分档只看任务本体：剥离注入的 runtime context / system-reminder，否则长度虚高。"""
    text = re.sub(r"<system-reminder>[\s\S]*?</system-reminder>", "", text)
    text = re.sub(r"Current runtime context\.[\s\S]*?(?=\n\n)", "", text)
    return text.strip()


def decide_route(messages):
    text = strip_context(" ".join(str(m.get("content", "")) for m in messages))
    key = re.sub(r"\s+", " ", text.lower())[:400]
    if key in _cache:
        return _cache[key], True
    h = heuristic_tier(text)
    tier, by, conf = h["tier"], h["by"], None
    if h["ambiguous"]:
        try:
            l = llm_tier(text)
            tier, by, conf = l.get("tier", tier), "llm", l.get("confidence")
        except Exception as e:
            by = "heuristic-fallback"
        rec = {"tier": tier, "by": by, "confidence": conf, "route": TIER_ROUTE[tier], "ts": int(time.time() * 1000)}
    else:
        rec = {"tier": tier, "by": by, "confidence": None, "route": TIER_ROUTE[tier], "ts": int(time.time() * 1000)}
    _cache[key] = rec
    try:
        with open(DECISIONS, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return rec, False


def read_token():
    try:
        return open(TOKEN_FILE, encoding="utf-8").read().strip()
    except OSError:
        return ""


def deepseek_key():
    try:
        for line in open(DS_KEY_FILE, encoding="utf-8"):
            if "sk-" in line:
                return line.strip().split(":")[-1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def local_alive(url):
    try:
        req = urllib.request.Request(url.replace("/chat/completions", "/models"),
                                     headers={"Authorization": "Bearer local"})
        with urllib.request.urlopen(req, timeout=4) as r:
            return r.status == 200
    except Exception:
        return False


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _auth_ok(self):
        tok = read_token()
        if not tok:
            return True  # 未设置 token 时不强制（本地开发）
        h = self.headers.get("Authorization", "")
        return h.replace("Bearer ", "").strip() == tok

    def do_GET(self):
        if self.path.startswith("/v1/models"):
            models = []
            for mid in BACKENDS:
                models.append({"id": mid, "object": "model"})
            return self._send(200, {"object": "list", "data": models})
        if self.path == "/health":
            return self._send(200, {
                "ok": True,
                "backends": {k: local_alive(v["url"]) if v["kind"] == "local" else True for k, v in BACKENDS.items()},
            })
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/v1/chat/completions"):
            return self._send(404, {"error": "not found"})
        if not self._auth_ok():
            return self._send(401, {"error": "invalid gateway token"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception as e:
            return self._send(400, {"error": "bad json: %s" % e})

        model = payload.get("model", "vc-auto")
        route = resolve_route(model)
        if route is None:
            return self._send(400, {"error": "unknown route: %s" % model, "allowed": sorted(BACKENDS)})
        wo_id = self.headers.get("X-WO-Id") or payload.get("wo_id")
        decision = None
        if route == "vc-auto":
            decision, cached = decide_route(payload.get("messages", []))
            route = decision["route"]
            if not wo_id:
                msgs = " ".join(str(m.get("content", "")) for m in payload.get("messages", []))
                m = WO_RE.search(msgs)
                wo_id = m.group(0) if m else None
        if route not in BACKENDS:
            # INV-5 fail-closed：未知路由默认拒，不静默回退
            return self._send(400, {"error": "unknown route: %s" % route,
                                    "allowed": sorted(BACKENDS)})
        backend = BACKENDS[route]

        body = dict(payload)
        body["model"] = {"local-flash-next": "qwen3.8-flash-next-q2_0",
                         "local-27b": "qwen3.8:27b-96k",
                         "deepseek-flash": "deepseek-v4-flash",
                         "deepseek-pro": "deepseek-v4-pro"}[route]

        headers = {"Content-Type": "application/json"}
        if backend["kind"] == "local":
            headers["Authorization"] = backend["auth"]
        else:
            key = deepseek_key()
            if not key:
                return self._send(500, {"error": "no deepseek key configured"})
            headers["Authorization"] = "Bearer " + key

        t0 = time.time()
        try:
            req = urllib.request.Request(backend["url"], data=json.dumps(body).encode(), headers=headers)
            if PROXY and backend["kind"] == "remote":
                req = urllib.request.Request(backend["url"], data=json.dumps(body).encode(), headers=headers)
                # urllib 自动读 http_proxy/https_proxy 环境变量
            with urllib.request.urlopen(req, timeout=180) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
        except Exception as e:
            return self._send(502, {"error": "upstream failure: %s" % e})

        elapsed = time.time() - t0
        try:
            parsed = json.loads(raw.decode())
            usage = parsed.get("usage", {})
        except Exception:
            parsed, usage = None, {}
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": int(time.time() * 1000),
                "wo_id": wo_id,
                "requested_model": model,
                "route": route,
                "tier": (decision or {}).get("tier"),
                "tier_by": (decision or {}).get("by"),
                "kind": backend["kind"],
                "latency_s": round(elapsed, 2),
                "input_tokens": usage.get("prompt_tokens") or usage.get("input_tokens"),
                "output_tokens": usage.get("completion_tokens") or usage.get("output_tokens"),
            }) + "\n")
        self._send(200, raw, "application/json")

    def log_message(self, fmt, *args):
        sys.stderr.write("[cursor-gateway] %s\n" % (fmt % args))


if __name__ == "__main__":
    if not os.path.exists(TOKEN_FILE):
        import secrets
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(secrets.token_urlsafe(16))
        print("generated gateway token ->", TOKEN_FILE)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("cursor-gateway listening on 0.0.0.0:%d" % PORT)
    srv.serve_forever()
