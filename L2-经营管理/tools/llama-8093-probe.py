#!/usr/bin/env python3
"""27B(8093) 真调用探针 + 受理队列/拒绝计数采样（只读，2026-11-24 CTO/DP）

为什么需要：2026-11-24 03:16 出现「/health 探活 200，而 llm-proxy 真实调用被拒
`upstream down http://127.0.0.1:8093 ([Errno 111] Connection refused)`」并存的矛盾。
只打 /health 探不出这类问题，必须**真跑一次最小 chat completion**。

三层探针（每样本）：
  L1 TCP connect   —— 直接 socket.connect(127.0.0.1:8093)，秒级，能区分「没人 listen（RST）」与「慢/排队」
  L2 GET /health   —— 现有的存活判据
  L3 POST /v1/chat/completions（max_tokens=1, stream=false）—— 真跑一次生成，代理转发的那条路径
另采：ss 的 Recv-Q（8093 受理队列已排队长度）、/proc/net/tcp 里 8093 的 accept 队列、
      nstat 的 ListenOverflows / ListenDrops / TCPBacklogDrop / TcpAttemptFails 增量。

用法：
  python3 tools/llama-8093-probe.py --once            # 一次（watchdog 用，非零退出=真调用失败）
  python3 tools/llama-8093-probe.py --samples 120 --interval 0.5
  python3 tools/llama-8093-probe.py --samples 10 --json
台账：reports/llama-8093-probe.jsonl（append-only，每样本一行）

判定（verdict）：
  OK               三层全过
  REFUSED@tcp      connect 直接被拒（ECONNREFUSED）⇒ 那一刻该端口上没有 listener
  HEALTH_FAIL      TCP 通但 /health 非 200
  REFUSED@upstream chat 返回 503 且 body 含 upstream down / Connection refused
  QUEUE_FULL       无人拒绝但 Recv-Q 逼近 backlog（512）⇒ 排队型故障
  EMPTY_OK         生成成功但 0 token（后端空响应，属另一类故障）
  SLOW             chat 成功但耗时 > slow_seconds
"""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

HOST = "127.0.0.1"
PORT = 8093
HEALTH = f"http://{HOST}:{PORT}/health"
CHAT = f"http://{HOST}:{PORT}/v1/chat/completions"
MODEL = "qwen3.8:27b-128k"
LEDGER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "reports", "llama-8093-probe.jsonl")
NSTAT_KEYS = ("TcpExtListenOverflows", "TcpExtListenDrops", "TcpExtTCPBacklogDrop", "TcpAttemptFails")


def _listen_queue(port=PORT):
    """受理队列长度（accept queue 里已排队的连接数）。

    2026-11-24 CTO/DP 修正：**本机 /proc/net/tcp 根本不含 8093 这一行**
    （实测 /proc/net/tcp 只有 48 个 LISTEN、无 1F99；llama-server 自己的
    /proc/<pid>/net/tcp 同样没有，但 `ss` 用 netlink 能看到）
    ⇒ 之前从 /proc/net/tcp 读到的「队列恒 0」是**读了一张不含目标的表**，无效。
    改为 netlink（ss -ltn 的 Recv-Q），/proc 只作兜底。
    """
    try:
        out = subprocess.run(["ss", "-ltn", f"sport = :{port}"],
                             capture_output=True, text=True, timeout=8).stdout
        for line in out.splitlines():
            p = line.split()
            if len(p) >= 5 and p[0] == "LISTEN":
                return int(p[1]), "ss-netlink"      # Recv-Q
    except Exception:
        pass
    want = f"{port:04X}"
    try:
        with open("/proc/net/tcp", encoding="ascii", errors="replace") as f:
            next(f)
            for line in f:
                p = line.split()
                if len(p) < 6:
                    continue
                if not p[1].upper().endswith(":" + want) or p[3] != "0A":
                    continue
                return int(p[5], 16), "proc-net-tcp"   # 列序：tx_queue rx_queue
    except Exception:
        pass
    return None, "none"


def _nstat():
    try:
        out = subprocess.run(["nstat", "-az"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return {}
    d = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 2 and p[0] in NSTAT_KEYS:
            try:
                d[p[0]] = int(p[1])
            except ValueError:
                pass
    return d


def _connect(timeout=2.0):
    t0 = time.time()
    try:
        s = socket.create_connection((HOST, PORT), timeout=timeout)
        s.close()
        return True, (time.time() - t0) * 1000, ""
    except Exception as e:
        return False, (time.time() - t0) * 1000, f"{type(e).__name__}: {e}"


def _health(timeout=8):
    t0 = time.time()
    try:
        with urllib.request.urlopen(HEALTH, timeout=timeout) as r:
            r.read(200)
            return r.status, (time.time() - t0) * 1000, ""
    except urllib.error.HTTPError as e:
        return e.code, (time.time() - t0) * 1000, e.read(200).decode("utf-8", "replace")
    except Exception as e:
        return 0, (time.time() - t0) * 1000, f"{type(e).__name__}: {e}"


def _chat(timeout=120, max_tokens=1):
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": max_tokens,
        "stream": False,
    }).encode()
    req = urllib.request.Request(CHAT, data=body, headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(4000).decode("utf-8", "replace")
            return r.status, (time.time() - t0) * 1000, raw
    except urllib.error.HTTPError as e:
        return e.code, (time.time() - t0) * 1000, e.read(600).decode("utf-8", "replace")
    except Exception as e:
        return 0, (time.time() - t0) * 1000, f"{type(e).__name__}: {e}"


def sample(slow_ms=5000, light=False):
    tcp_ok, tcp_ms, tcp_err = _connect()
    queue, qsrc = _listen_queue()
    health_status, health_ms, health_body = _health() if tcp_ok else (0, 0.0, "skipped(tcp refused)")
    if light:
        chat_status, chat_ms, chat_body = (-1, 0.0, "skipped(light)")
    else:
        chat_status, chat_ms, chat_body = (0, 0.0, "skipped(tcp refused)") if not tcp_ok else _chat()
    out_tokens = None
    if chat_status == 200:
        m = re.search(r'"completion_tokens"\s*:\s*(\d+)', chat_body)
        out_tokens = int(m.group(1)) if m else None
    verdict = "OK"
    if not tcp_ok:
        verdict = "REFUSED@tcp"
    elif health_status != 200:
        verdict = "HEALTH_FAIL"
    elif chat_status == -1:
        verdict = "OK"
    elif chat_status == 200 and (out_tokens or 0) == 0:
        verdict = "EMPTY_OK"
    elif chat_status != 200:
        low = (chat_body or "").lower()
        verdict = "REFUSED@upstream" if ("upstream down" in low or "connection refused" in low) else "CHAT_FAIL"
    elif chat_ms > slow_ms:
        verdict = "SLOW"
    elif queue is not None and queue > 400:
        verdict = "QUEUE_FULL"
    return {
        "ts": round(time.time(), 3),
        "at": time.strftime("%F %T"),
        "verdict": verdict,
        "tcp_ok": tcp_ok, "tcp_ms": round(tcp_ms, 1), "tcp_err": tcp_err,
        "health": health_status, "health_ms": round(health_ms, 1),
        "chat": chat_status, "chat_ms": round(chat_ms, 1),
        "out_tokens": out_tokens,
        "accept_queue": queue,
        "queue_src": qsrc,
        "chat_err": "" if chat_status == 200 else (chat_body or "")[:300],
        **_nstat(),
    }


def main():
    ap = _UP(description="27B(8093) 真调用探针")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--samples", type=int, default=1)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-ledger", action="store_true")
    ap.add_argument("--slow-ms", type=float, default=5000)
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--light", action="store_true", help="只做 TCP+health+队列采样（高频抓窗口用）")
    a = ap.parse_args()
    n = 1 if a.once else max(1, a.samples)
    rows = []
    for i in range(n):
        r = sample(slow_ms=a.slow_ms, light=a.light)
        rows.append(r)
        if not a.no_ledger:
            try:
                os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
                with open(LEDGER, "a", encoding="utf-8") as f:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            except Exception:
                pass
        if not a.json:
            print(f"{r['at']}  {r['verdict']:<16} tcp={r['tcp_ms']:>6.1f}ms "
                  f"health={r['health']}/{r['health_ms']:.0f}ms chat={r['chat']}/{r['chat_ms']:.0f}ms "
                  f"queue={r['accept_queue']} {r['chat_err'][:80]}",
                  flush=True)
        if i + 1 < n:
            time.sleep(a.interval)
    if a.json:
        print(json.dumps(rows if n > 1 else rows[0], ensure_ascii=False, indent=1))
    bad = [r for r in rows if r["verdict"] not in ("OK", "SLOW")]
    if bad:
        print(f"\n!! {len(bad)}/{len(rows)} 样本异常，首个: {bad[0]['verdict']} {bad[0]['chat_err'][:120]}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
