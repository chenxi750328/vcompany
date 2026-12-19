#!/usr/bin/env python3
"""35B(8123) 存活探针 + 受理队列采样（只读，2026-12-08 陈正秋）

为什么需要：35B 的 watchdog（tools/llama-8123-watchdog.py）里有 deep_probe，
它调 `python3 tools/llama-8123-probe.py --once --json/--light`，但**这个文件此前不存在**，
于是每次深探都 `deep_probe 输出不可解析 rc=2`，等于探测形同虚设。

与 27B(8093) 探针的**关键差异（必须知道）**：
  35B 是 `-np 1`（只有一个物理槽），而 llm-proxy 把「同一会话槽位快照」按 lane 存到
  NVMe（kv-slots-35b）并在切 lane 时 restore 回来。
  如果本探针**直连 8123 真跑一次生成**，llama.cpp 会把槽里现有 prompt 前缀擦成 "ping"，
  代理那边仍以为 `_active` 这条 lane 的 70k 前缀还在槽里 ⇒ 下一条真实请求不再 restore，
  直接冷 prefill 10–13 s。**所以真调用会把在用的缓存打掉，是有代价的探针。**

因此：默认只做 L1 TCP + L2 /health + 队列采样（light），verdict 仍是 OK；
真调用（L3）需显式 `LLAMA_8123_PROBE_CHAT=1` 才允许，且**永远只告警、不重启**。

用法：
  python3 tools/llama-8123-probe.py --once --light --json   # watchdog 每分钟
  python3 tools/llama-8123-probe.py --once --json           # watchdog 每 5 分钟（chat 仍受 env 闸门）
  LLAMA_8123_PROBE_CHAT=1 python3 tools/llama-8123-probe.py --once --json   # 显式真调用
台账：reports/llama-8123-probe.jsonl（append-only，每样本一行）

判定（verdict）：
  OK               通（light 模式只证明 TCP+health+队列正常，chat 记为 -1/skipped）
  REFUSED@tcp      connect 直接被拒（ECONNREFUSED）⇒ 那一刻该端口上没有 listener
  HEALTH_FAIL      TCP 通但 /health 非 200（**35B 重启期间就是这个**：503 Loading model / shutting down）
  REFUSED@upstream chat 返回 503 且 body 含 upstream down / Connection refused
  QUEUE_FULL       无人拒绝但 Recv-Q 逼近 backlog（512）⇒ 排队型故障
  EMPTY_OK         生成成功但 0 token
  SLOW             chat 成功但耗时 > slow_ms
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
PORT = 8123
HEALTH = f"http://{HOST}:{PORT}/health"
CHAT = f"http://{HOST}:{PORT}/v1/chat/completions"
MODEL = "qwen4-35b-a3b-128k"
LEDGER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "reports", "llama-8123-probe.jsonl")
NSTAT_KEYS = ("TcpExtListenOverflows", "TcpExtListenDrops", "TcpExtTCPBacklogDrop", "TcpAttemptFails")


def _listen_queue(port=PORT):
    """受理队列长度（accept queue 里已排队的连接数）。

    2026-11-24 CTO/DP 修正：**本机 /proc/net/tcp 根本不含 8123 这一行**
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


def _chat_allowed():
    """真调用闸门：35B 单槽，直连生成会打掉代理复用的槽内前缀（见文件头）。"""
    return os.environ.get("LLAMA_8123_PROBE_CHAT", "0").strip() in ("1", "true", "yes", "on")


def sample(slow_ms=5000, light=False):
    tcp_ok, tcp_ms, tcp_err = _connect()
    queue, qsrc = _listen_queue()
    health_status, health_ms, health_body = _health() if tcp_ok else (0, 0.0, "skipped(tcp refused)")
    if light:
        chat_status, chat_ms, chat_body = (-1, 0.0, "skipped(light)")
    elif not _chat_allowed():
        # 35B 单槽：直连真调用会把在用 lane 的槽内前缀擦掉（见文件头），默认不做
        chat_status, chat_ms, chat_body = (-1, 0.0, "skipped(chat-gate: 单槽防擦缓存, 需 LLAMA_8123_PROBE_CHAT=1)")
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
    ap = _UP(description="35B(8123) 存活探针（默认不直连真调用）")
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
