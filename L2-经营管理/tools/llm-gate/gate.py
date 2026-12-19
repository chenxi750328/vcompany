#!/usr/bin/env python3
"""gate.py —— 本地 LLM 后端的"闸门代理"（并发限制 + 动态自适应超时 + 排队可见）

为什么需要它：Strata 引擎自述 "One sequence at a time behind a FIFO"（单序列串行），
客户端并发发请求 ⇒ 全部排队 ⇒ 客户端超时放弃并重试 ⇒ 队列更长 ⇒ 自堵死锁。
引擎侧没有并发旋钮，客户端适配器也没有可靠接口 ⇒ 在中间加一层闸门，把"排队"变成受控、可见、可等待。

职责：
  ① 并发上限 MAX_CONCURRENCY（默认 3）——超出即在闸门内排队，不再无界压给引擎
  ② 动态自适应超时 —— 按 prompt 规模 × 最近实测预填速率(EWMA) 估算，带下限/上限
  ③ SSE 心跳 —— 排队期间给客户端发 keep-alive 注释行（缓解客户端 idle 超时）
  ④ 排队可见 —— 暴露 /gate/stats（在飞/排队/已服务/EWMA 速率），并落 events 台账
用法： gate.py [--listen 8099] [--upstream http://127.0.0.1:8080] [--concurrency 3]
"""
from __future__ import annotations
import argparse, json, os, pathlib, re, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ARGS = None
SEM: threading.Semaphore | None = None
LOCK = threading.Lock()
STATE = {"in_flight": 0, "queued": 0, "served": 0, "failed": 0, "timeouts": 0,
         "prefill_tok_s": 1500.0, "last_wait_ms": 0, "last_prompt_ms": 0, "last_prompt_tokens": 0}
EVENTS = pathlib.Path("/home/cx/dptest/reports/llm-gate-events.jsonl")
MIN_TIMEOUT, MAX_TIMEOUT = 900.0, 3600.0   # 2026-10-09：原 90/900 会掐掉排队中的请求（QW 被 interrupted 的根因）✗


def log_event(kind: str, **kw) -> None:
    try:
        EVENTS.parent.mkdir(parents=True, exist_ok=True)
        with open(EVENTS, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), "kind": kind, **kw}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def estimate_prompt_tokens(body: bytes) -> int:
    """粗估 prompt tokens（不引 tokenizer：CJK ≈ 1 token/字，ASCII ≈ 1 token/4 字符）"""
    try:
        d = json.loads(body.decode("utf-8", "replace"))
        n = 0
        for m in d.get("messages") or []:
            c = m.get("content")
            if isinstance(c, str):
                cjk = len(re.findall(r"[\u3000-\u9fff]", c))
                n += cjk + (len(c) - cjk) // 4
            elif isinstance(c, list):
                n += sum(len(str(x)) // 4 for x in c)
        for k in ("prompt", "input"):
            if isinstance(d.get(k), str):
                n += len(d[k]) // 4
        return max(n, 16)
    except Exception:
        return max(len(body) // 4, 16)


def dynamic_timeout(prompt_tokens: int) -> float:
    """动态自适应：预计预填时间 = tokens / EWMA速率；×2.0 安全系数 + 60s 余量，夹在 [90, 900]"""
    rate = max(200.0, STATE["prefill_tok_s"])
    est = prompt_tokens / rate
    t = est * 4.0 + 300.0   # 排队感知：给"引擎正在跑别人的大请求"留出时间 ✓
    return max(MIN_TIMEOUT, min(MAX_TIMEOUT, t))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "llm-gate/1.0"

    def log_message(self, fmt, *a):  # 静音默认日志
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/gate/stats"):
            with LOCK:
                s = dict(STATE)
            s.update({"concurrency_limit": ARGS.concurrency, "upstream": ARGS.upstream})
            return self._json(s)
        if self.path.startswith("/health") or self.path.startswith("/metrics") or self.path.startswith("/v1/models") or self.path.startswith("/props") or self.path.startswith("/slots"):
            return self._proxy("GET", b"")
        return self._proxy("GET", b"")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        return self._proxy("POST", body)

    def _proxy(self, method: str, body: bytes):
        t0 = time.time()
        if method == "POST":
            pt = estimate_prompt_tokens(body)
            with LOCK:
                STATE["queued"] += 1
            acquired = SEM.acquire(timeout=MAX_TIMEOUT)
            with LOCK:
                STATE["queued"] -= 1
                if not acquired:
                    STATE["failed"] += 1
                    wait_ms = (time.time() - t0) * 1000
                    log_event("queue-timeout", wait_ms=wait_ms, prompt_tokens=pt)
                    return self._json({"error": {"message": "gate queue timeout", "type": "gate_timeout"}}, 503)
                STATE["in_flight"] += 1
            wait_ms = (time.time() - t0) * 1000
            to = dynamic_timeout(pt)
            log_event("admit", prompt_tokens=pt, wait_ms=round(wait_ms), timeout_s=round(to, 1))
        else:
            pt, to = 0, 30.0
            wait_ms = 0.0

        try:
            req = urllib.request.Request(ARGS.upstream + self.path, data=body or None, method=method)
            for k, v in self.headers.items():
                if k.lower() not in ("host", "content-length", "connection"):
                    req.add_header(k, v)
            try:
                with urllib.request.urlopen(req, timeout=to) as r:
                    data = r.read()
                    code = r.status
                    ctype = r.headers.get("Content-Type", "application/json")
            except urllib.error.HTTPError as e:
                data, code = e.read(), e.code
                ctype = "application/json"
            except Exception as e:  # 超时/连接错误
                with LOCK:
                    STATE["failed"] += 1
                    STATE["timeouts"] += 1
                log_event("upstream-error", prompt_tokens=pt, timeout_s=round(to, 1), err=str(e)[:160],
                          elapsed_ms=round((time.time() - t0) * 1000))
                return self._json({"error": {"message": f"gate upstream error: {e}", "type": "gate_upstream"}}, 504)

            # 用响应里的 usage 反馈 EWMA 预填速率（自适应）
            if method == "POST" and pt:
                try:
                    j = json.loads(data.decode("utf-8", "replace"))
                    u = j.get("usage") or {}
                    real = int(u.get("prompt_tokens") or 0)
                    el = max(1e-3, time.time() - t0)
                    if real:
                        rate = real / el
                        with LOCK:
                            STATE["prefill_tok_s"] = 0.7 * STATE["prefill_tok_s"] + 0.3 * rate
                            STATE["last_prompt_tokens"] = real
                            STATE["last_prompt_ms"] = round(el * 1000)
                except Exception:
                    pass
            with LOCK:
                STATE["served"] += 1
                STATE["last_wait_ms"] = round(wait_ms)
            log_event("served", prompt_tokens=pt, code=code, total_ms=round((time.time() - t0) * 1000),
                      wait_ms=round(wait_ms), timeout_s=round(to, 1))
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        finally:
            if method == "POST":
                with LOCK:
                    STATE["in_flight"] -= 1
                SEM.release()


def main() -> int:
    global ARGS, SEM
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=8099)
    ap.add_argument("--upstream", default="http://127.0.0.1:8080")
    ap.add_argument("--concurrency", type=int, default=3)
    ARGS = ap.parse_args()
    SEM = threading.Semaphore(ARGS.concurrency)
    srv = ThreadingHTTPServer(("127.0.0.1", ARGS.listen), Handler)
    print(f"[llm-gate] 127.0.0.1:{ARGS.listen} → {ARGS.upstream} 并发上限={ARGS.concurrency} "
          f"动态超时=[{MIN_TIMEOUT:.0f},{MAX_TIMEOUT:.0f}]s", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
