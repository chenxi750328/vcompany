#!/usr/bin/env python3
"""measure.py —— 只做计量的透明反向代理（回答"我们自己发了多少 token"）

为什么需要：cursor-bridge 等路由不向 DSH 上报 usage（台账 token=0 ✗）⇒ 花钱看不见。
本代理放在 provider 端口前面，逐请求记录【我们自己送出去的】规模，不依赖 provider 上报 ✓

记录字段（reports/token-ledger.jsonl）：
  ts, listen, upstream, method, path, model, req_bytes, est_in_tok, resp_bytes,
  reported_in, reported_out(若响应里有 usage ✓ 没有就 null), status, ms
用法： measure.py --listen 8093 --upstream http://127.0.0.1:45201
"""
from __future__ import annotations
import argparse, json, pathlib, re, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

A = None
LEDGER = pathlib.Path("/home/cx/dptest/reports/token-ledger.jsonl")
LOCK = threading.Lock()
STAT = {"req": 0, "in_tok": 0, "out_tok": 0, "bytes": 0}


def est_tokens(b: bytes) -> int:
    s = b.decode("utf-8", "replace")
    cjk = len(re.findall(r"[\u3000-\u9fff]", s))
    return cjk + max(0, len(s) - cjk) // 4


def model_of(body: bytes) -> str:
    m = re.search(rb'"model"\s*:\s*"([^"]{1,60})"', body or b"")
    return m.group(1).decode("utf-8", "replace") if m else ""


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "measure/1.0"

    def log_message(self, *a): pass

    def do_GET(self): self._fwd("GET", b"")
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self._fwd("POST", self.rfile.read(n) if n else b"")

    def _fwd(self, method, body):
        t0 = time.time()
        rec = {"ts": t0, "listen": A.listen, "upstream": A.upstream, "method": method,
               "path": self.path, "model": model_of(body) if method == "POST" else "",
               "req_bytes": len(body or b""), "est_in_tok": est_tokens(body) if method == "POST" else 0}
        try:
            req = urllib.request.Request(A.upstream + self.path, data=body or None, method=method)
            for k, v in self.headers.items():
                if k.lower() not in ("host", "content-length", "connection"):
                    req.add_header(k, v)
            with urllib.request.urlopen(req, timeout=600) as r:
                data, code = r.read(), r.status
        except urllib.error.HTTPError as e:
            data, code = e.read(), e.code
        except Exception as e:
            rec.update(status="ERR", err=str(e)[:120], ms=round((time.time() - t0) * 1000))
            with LOCK: self._write(rec)
            self.send_response(504); self.send_header("Content-Length", "0"); self.end_headers(); return
        rec["status"] = code
        rec["resp_bytes"] = len(data or b"")
        rec["ms"] = round((time.time() - t0) * 1000)
        try:
            j = json.loads((data or b"{}").decode("utf-8", "replace"))
            u = j.get("usage") or {}
            rec["reported_in"] = u.get("prompt_tokens")
            rec["reported_out"] = u.get("completion_tokens")
        except Exception:
            rec["reported_in"] = rec["reported_out"] = None
        with LOCK: self._write(rec)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data or b"")))
        self.end_headers()
        self.wfile.write(data or b"")

    def _write(self, rec):
        STAT["req"] += 1
        STAT["in_tok"] += rec.get("est_in_tok") or 0
        STAT["bytes"] += rec.get("req_bytes") or 0
        try:
            LEDGER.parent.mkdir(parents=True, exist_ok=True)
            with open(LEDGER, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass


def main():
    global A
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, required=True)
    ap.add_argument("--upstream", required=True)
    A = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", A.listen), H)
    print(f"[measure] 127.0.0.1:{A.listen} -> {A.upstream}  (只记账，不改行为)", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
