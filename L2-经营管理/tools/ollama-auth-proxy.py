#!/usr/bin/env python3
"""tools/ollama-auth-proxy.py — 给本地 Ollama 加 Bearer 鉴权，供公网隧道暴露

背景（总裁 2026-11-02）：Cursor 的 Override OpenAI Base URL 由 Cursor 云端代发，
私网地址一律 403（"Access to private networks is forbidden"）。要让 Cursor 用本地
QW27B，只能把本地端点暴露成公网 https（cloudflared 隧道）。隧道是公网的，必须先加锁。

特性：
  - 仅放行 /v1/models 与 /v1/chat/completions（其余 404）
  - 校验 Authorization: Bearer <KEY>（KEY 从 --key 或环境变量 OLLAMA_PROXY_KEY）
  - 透明转发到上游 Ollama（默认 127.0.0.1:11434），支持 SSE 流式
  - 每次请求记一行日志（不记录正文）
"""
import http.client
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ALLOWED = {"/v1/models", "/v1/chat/completions", "/v1/completions", "/api/tags"}
UPSTREAM = ("127.0.0.1", 8310)
KEY = ""
LOG = "/home/cx/dptest/reports/ollama-auth-proxy.log"


def log(line):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {line}\n")
    except Exception:
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静音默认日志
        pass

    def _deny(self, code, msg):
        body = json.dumps({"error": {"message": msg, "type": "proxy_error"}}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self):
        auth = self.headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            return False
        return auth[7:].strip() == KEY

    def _proxy(self, method):
        path = self.path.split("?")[0]
        if path not in ALLOWED:
            log(f"404 path={path}")
            return self._deny(404, f"path not allowed: {path}")
        if not self._auth_ok():
            log(f"401 path={path} from={self.client_address[0]}")
            return self._deny(401, "invalid api key")

        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else None

        conn = http.client.HTTPConnection(*UPSTREAM, timeout=1800)
        headers = {"content-type": self.headers.get("content-type", "application/json")}
        if body:
            headers["content-length"] = str(len(body))
        try:
            conn.request(method, self.path, body=body, headers=headers)
            resp = conn.getresponse()
        except Exception as e:
            log(f"502 path={path} err={e}")
            return self._deny(502, f"upstream error: {e}")

        log(f"{resp.status} {method} {path}")
        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() in ("transfer-encoding", "connection", "content-length"):
                continue
            self.send_header(k, v)
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()

        try:
            while True:
                chunk = resp.read(4096)
                if not chunk:
                    break
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except Exception as e:
            log(f"stream-abort path={path} err={e}")
        finally:
            conn.close()

    def do_GET(self):
        self._proxy("GET")

    def do_POST(self):
        self._proxy("POST")


def main():
    global KEY
    ap = _UP()
    ap.add_argument("--port", type=int, default=11435)
    ap.add_argument("--upstream-port", type=int, default=8310)
    ap.add_argument("--key", default=os.environ.get("OLLAMA_PROXY_KEY", ""))
    args = ap.parse_args()
    KEY = args.key.strip()
    global UPSTREAM
    UPSTREAM = ("127.0.0.1", args.upstream_port)
    if not KEY:
        print("缺少 --key 或 OLLAMA_PROXY_KEY", file=sys.stderr)
        return 2
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    log(f"proxy start port={args.port} upstream={UPSTREAM[0]}:{UPSTREAM[1]}")
    print(f"listening 127.0.0.1:{args.port} -> {UPSTREAM[0]}:{UPSTREAM[1]}")
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
