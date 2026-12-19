#!/usr/bin/env python3
"""One OpenAI-compatible door for local models, plus ops page and KV lane switch."""
import hashlib
import json
import os
import re
import socket
import subprocess
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

CFG = os.environ.get("LLM_PROXY_CFG", "/home/cx/dptest/llm-proxy/upstreams.json")
LOG = "/home/cx/dptest/kv-lanes/llama-128k.log"
# 2026-10-29 修复：必须与 llama-server 的 --slot-save-path 一致（在 kv-lanes/run-128k.sh）。
# 原值 /home/cx/dptest/kv-lanes/slots 是 10-27 迁盘前的旧目录，迁盘只改了启动脚本、
# 没改这里 ⇒ os.path.isfile() 恒 False ⇒ 日志 121 次 cold(no snapshot)、0 次 restore、
# 每次请求白存 11~18s 却从未命中，全部全量重 prefill。现改为读服务端同款目录，可用环境变量覆盖。
LANE_DIR = os.environ.get('LANE_DIR', '/mnt/wsl-models/kv-slots')
LANE_SWITCH_ENABLED = True  # disk slots; cache-ram 16G ~2 hot in RAM
LLAMA = "http://127.0.0.1:8093"

# ── 两级 KV 缓存（2026-12-08 总裁令：35B 也按 27B 的 NVMe 玩法做一层）──────────────────
# L1 热层 = llama-server 自己的 --cache-ram（宿主内存，进程内，容量受 RAM 上限约束）
# L2 冷层 = NVMe 槽位文件（proxy 驱动 /slots/0?action=save|restore，跨进程/跨重启）
# 事实依据（/home/cx/llama-b13046-128/llama-server --help 实测）：本版只有 --cache-ram 与
# --slot-save-path，**没有** --cache-ssd / --cache-disk ⇒ 想吃到 NVMe 只能由 proxy 驱动槽位 API。
# 每个上游一套独立上下文：槽位目录 / ACTIVE_LANE / LANE_META / base URL 都不能混（跨模型、
# 跨进程的 .bin 格式不兼容，实测 400 invalid slot save file）。
LANE_CTX = {
    "27b": {"base": LLAMA, "dir": LANE_DIR, "active": None, "meta": {}, "epoch": 0},
    "35b": {"base": os.environ.get("LLAMA_35B", "http://127.0.0.1:8123"),
            "dir": os.environ.get("LANE_DIR_35B", "/mnt/wsl-models/kv-slots-35b"),
            "active": None, "meta": {}},
}
RECENT = deque(maxlen=40)
# 2026-12-06 陈正秋（TSK-GRV-0387，VP 口径②「看不出模型身份」）：RECENT 只在内存、上限 40 条、
# 重启即丢 ⇒ 事后无法回答「这一轮是谁答的」。这里另落一份 append-only 的每请求选路台账，
# 代理重启不丢、可 grep、可和 DSH 的 usage 逐条对齐。只写日志，不参与任何判断。
ROUTES_LOG = os.environ.get("LLM_PROXY_ROUTES_LOG", "/home/cx/dptest/reports/llm-proxy-routes.jsonl")
LOCK = threading.Lock()
LANE_LOCK = threading.Lock()
FAIR_COND = threading.Condition(LOCK)   # TSK-DEL-0357：公平排队等待/唤醒（复用 LOCK）
ACTIVE_LANE = None
LANE_META = {}
REQLOG_SEQ = [0]  # lane_id -> {n_tokens, updated}
LANE_SAFE = re.compile(r"^[\w.\-]{1,120}$")

# ── 指纹并发闸（总裁 2026-10-29：proxy 侧并发 3，用 KV 换入换出顶住）────────────
# 两层职责必须分开：
#   INFLIGHT（信号量，默认 3） = 允许多少条会话同时在途（排队上限，超时回 429 + 位次）
#   LANE_LOCK（槽独占）        = 同一时刻只有一条请求真正占用 llama 的那个槽
# 只有这样做才安全：lane 的 save/restore 必须在"请求真正发给 llama 之前"完成，
# 若两条请求同时越过 LANE_LOCK，后者的 switch_lane 会把前者正在用的 KV 覆盖掉。
# 所以"并发 3"= 3 条会话在途、轮流占槽，每条进出时按指纹 diff KV 快照（换入/换出）。
MAX_INFLIGHT = int(os.environ.get("MAX_INFLIGHT", "3"))
INFLIGHT_WAIT_SEC = float(os.environ.get("INFLIGHT_WAIT_SEC", "120"))
# 2026-11-19 TSK-DEL-0364：上游超时可配（原硬编码 600s，短于 DSH 侧 3600s ⇒ 排队超 600s 即被代理切断）。
UPSTREAM_TIMEOUT_SEC = int(os.environ.get("PROXY_UPSTREAM_TIMEOUT_SEC", "1800"))
INFLIGHT = threading.Semaphore(MAX_INFLIGHT)
INFLIGHT_STATE = {"inflight": 0, "waiting": 0, "max": MAX_INFLIGHT, "rejected": 0, "peak": 0}
# 2026-11-19 TSK-DEL-0364：优雅摘流开关。置 on 后新请求立即 503（type=draining），
# 在途请求照常完成；供 tools/proxy-safe-restart.sh 在重启前摘流。内存态，随重启复位。
DRAINING = {"on": False}


# ── TSK-DEL-0357：会话级公平排队（每会话最多 1 在途 + 跨会话 FIFO 轮转）─────────
# 背景：MAX_INFLIGHT 全局串行时，一会话的长生成会无限阻塞其它会话（等待无上界）。
# 口径：per-session 上限 1；跨会话按到达顺序轮转（前人释放后，队列中最早「本会话无在途」者进）。
PER_SESSION_MAX = int(os.environ.get("PER_SESSION_MAX_INFLIGHT", "1"))
FAIR_QUEUE = []              # [{session, time, admitted}]
FAIR_INFLIGHT = {}           # session -> count
INFLIGHT_STATE.update({"sessions": 0})


def _fair_try_admit_locked():
    """持 LOCK 时调用：在容量允许下，按 FIFO 轮转把队首可进者放行。"""
    while FAIR_QUEUE and sum(FAIR_INFLIGHT.values()) < MAX_INFLIGHT:
        for idx, ent in enumerate(FAIR_QUEUE):
            if FAIR_INFLIGHT.get(ent["session"], 0) < PER_SESSION_MAX:
                FAIR_INFLIGHT[ent["session"]] = FAIR_INFLIGHT.get(ent["session"], 0) + 1
                ent["admitted"] = True
                FAIR_QUEUE.pop(idx)
                return
        else:
            break


def session_key_of(headers, payload):
    """会话键：优先 body.metadata.session_id（DSH pi-ai 本地路由会带），
    其次 X-Session-Id 等头，最后退回 lane 指纹（尽力而为，可能一请求一键）。"""
    try:
        md = (payload or {}).get("metadata") or {}
        sid = md.get("session_id")
        if sid:
            return "s:" + str(sid)[:80]
    except Exception:
        pass
    for k in ("X-Session-Id", "X-Chat-Id", "X-Lane-Id", "x-session-id", "x-chat-id", "x-lane-id",
              "X-Conversation-Id", "x-conversation-id"):
        v = headers.get(k)
        if v:
            return "h:" + sanitize_lane(str(v))
    lane, _ = lane_id_from_request(headers, payload)
    return "l:" + str(lane)


def acquire_inflight(session="anon"):
    """占用在途名额（会话级公平）。返回 (ok, waited_sec)。"""
    t0 = time.time()
    with LOCK:
        if (FAIR_INFLIGHT.get(session, 0) < PER_SESSION_MAX
                and sum(FAIR_INFLIGHT.values()) < MAX_INFLIGHT):
            FAIR_INFLIGHT[session] = FAIR_INFLIGHT.get(session, 0) + 1
            INFLIGHT_STATE["inflight"] = sum(FAIR_INFLIGHT.values())
            INFLIGHT_STATE["peak"] = max(INFLIGHT_STATE["peak"], INFLIGHT_STATE["inflight"])
            INFLIGHT_STATE["sessions"] = len(FAIR_INFLIGHT)
            return True, 0.0
        ent = {"session": session, "time": t0, "admitted": False}
        FAIR_QUEUE.append(ent)
        INFLIGHT_STATE["waiting"] = len(FAIR_QUEUE)
        deadline = t0 + INFLIGHT_WAIT_SEC
        while True:
            _fair_try_admit_locked()
            if ent["admitted"]:
                INFLIGHT_STATE["waiting"] = len(FAIR_QUEUE)
                INFLIGHT_STATE["inflight"] = sum(FAIR_INFLIGHT.values())
                INFLIGHT_STATE["peak"] = max(INFLIGHT_STATE["peak"], INFLIGHT_STATE["inflight"])
                INFLIGHT_STATE["sessions"] = len(FAIR_INFLIGHT)
                return True, time.time() - t0
            rem = deadline - time.time()
            if rem <= 0:
                if ent in FAIR_QUEUE:
                    FAIR_QUEUE.remove(ent)
                INFLIGHT_STATE["waiting"] = len(FAIR_QUEUE)
                INFLIGHT_STATE["rejected"] += 1
                return False, time.time() - t0
            FAIR_COND.wait(rem)


def release_inflight(session="anon"):
    with LOCK:
        if session in FAIR_INFLIGHT:
            FAIR_INFLIGHT[session] = max(0, FAIR_INFLIGHT[session] - 1)
            if FAIR_INFLIGHT[session] == 0:
                del FAIR_INFLIGHT[session]
        INFLIGHT_STATE["inflight"] = sum(FAIR_INFLIGHT.values())
        INFLIGHT_STATE["sessions"] = len(FAIR_INFLIGHT)
        _fair_try_admit_locked()
        FAIR_COND.notify_all()

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>本地模型运维</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; font: 14px/1.45 "Segoe UI", "Microsoft YaHei", sans-serif; background: #121418; color: #e6e6e6; }
  header { padding: 16px 22px 8px; display: flex; justify-content: space-between; align-items: baseline; }
  h1 { font-size: 18px; margin: 0; font-weight: 600; }
  .sub { color: #9aa3ad; font-size: 12px; }
  main { padding: 8px 22px 28px; display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  section { background: #1c2128; border: 1px solid #2c333d; border-radius: 8px; padding: 12px 14px; }
  section.wide { grid-column: 1 / -1; }
  h2 { margin: 0 0 8px; font-size: 13px; color: #9aa3ad; font-weight: 600; letter-spacing: .04em; }
  table { width: 100%; border-collapse: collapse; }
  td, th { text-align: left; padding: 4px 6px; border-bottom: 1px solid #2a313a; vertical-align: top; }
  th { color: #9aa3ad; font-weight: 500; }
  .ok { color: #7dcea0; }
  .pause { color: #f0c674; }
  .bad { color: #e07a7a; }
  .bar { height: 8px; background: #2a313a; border-radius: 4px; overflow: hidden; margin-top: 6px; }
  .bar > span { display: block; height: 100%; background: #6cb6ff; }
  pre { margin: 0; white-space: pre-wrap; font: 12px/1.4 ui-monospace, Consolas, monospace; color: #c9d1d9; }
  .muted { color: #9aa3ad; }
</style>
</head>
<body>
<header>
  <h1>本地模型运维</h1>
  <div class="sub" id="stamp">读取中…</div>
</header>
<main>
  <section>
    <h2>资源</h2>
    <div id="res">…</div>
  </section>
  <section>
    <h2>运行中的模型</h2>
    <div id="live">…</div>
  </section>
  <section>
    <h2>服务</h2>
    <div id="svc">…</div>
  </section>
  <section>
    <h2>上游</h2>
    <div id="up">…</div>
  </section>
  <section class="wide">
    <h2>KV 多路（shm lanes）</h2>
    <div id="lanes">…</div>
  </section>
  <section class="wide">
    <h2>最近解码（llama-server 日志）</h2>
    <pre id="evals">…</pre>
  </section>
  <section class="wide">
    <h2>经过代理的最近请求</h2>
    <div id="recent">…</div>
  </section>
</main>
<script>
function gi(n) {
  if (n === undefined || n === null || isNaN(n)) return "—";
  return (n / 1073741824).toFixed(1) + " GiB";
}
function cls(s) {
  if (s === "active") return "ok";
  if (s === "failed" || s === "inactive") return "pause";
  return "bad";
}
function esc(s) {
  return String(s ?? "").replace(/[&<>]/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c];
  });
}
async function tick() {
  const r = await fetch("/api/status", { cache: "no-store" });
  const d = await r.json();
  document.getElementById("stamp").textContent = d.time + "  ·  每 5 秒刷新";
  const g = d.gpu || {};
  const m = d.mem || {};
  const sh = d.shm || {};
  const gp = g.total_mib ? Math.round(100 * g.used_mib / g.total_mib) : 0;
  document.getElementById("res").innerHTML =
    "<table><tr><td>显存</td><td>" + (g.used_mib || "—") + " / " + (g.total_mib || "—") + " MiB · 利用率 " + (g.util ?? "—") + "% · " + (g.temp_c ?? "—") + "°C</td></tr>" +
    "<tr><td>内存 used / available</td><td>" + gi(m.used) + " / " + gi(m.available) + "（共 " + gi(m.total) + "）</td></tr>" +
    "<tr><td>页缓存</td><td>" + gi(m.cache) + " <span class='muted'>可丢弃。Windows 的 vmmem 要等 WSL 回收才下降</span></td></tr>" +
    "<tr><td>交换分区</td><td>" + gi(m.swap_used) + "</td></tr>" +
    "<tr><td>/dev/shm</td><td>" + gi(sh.used) + " / " + gi(sh.size) + "</td></tr></table>" +
    "<div class='bar'><span style='width:" + gp + "%'></span></div>";
  const lv = d.live || {};
  document.getElementById("live").innerHTML =
    "<table><tr><td>进程上下文</td><td>" + (lv.n_ctx || "—") + "</td></tr>" +
    "<tr><td>KV</td><td>" + esc(lv.cache_k || "—") + " / " + esc(lv.cache_v || "—") + "</td></tr>" +
    "<tr><td>活跃 lane</td><td>" + esc(d.active_lane || "—") + "</td></tr>" +
    "<tr><td>并发在途 / 上限</td><td>" + ((d.inflight||{}).inflight ?? 0) + " / " + ((d.inflight||{}).max ?? "—") + ((d.inflight||{}).waiting ? " <span class='pause'>排队 " + d.inflight.waiting + "</span>" : "") + ((d.inflight||{}).rejected ? " <span class='bad'>已拒 " + d.inflight.rejected + "</span>" : "") + "</td></tr>" +
    "<tr><td>名字后缀</td><td class='muted'>96k / 128k / 256k 不改变正在跑的窗口，窗口就是上面的 n_ctx</td></tr></table>";
  document.getElementById("svc").innerHTML = "<table><tr><th>单元</th><th>状态</th><th></th></tr>" +
    (d.services || []).map(function (s) {
      return "<tr><td>" + esc(s.name) + "</td><td class='" + cls(s.state) + "'>" + esc(s.label) + "</td><td class='muted'>" + esc(s.note) + "</td></tr>";
    }).join("") + "</table>";
  document.getElementById("up").innerHTML = "<table><tr><th>上游</th><th></th></tr>" +
    (d.upstreams || []).map(function (u) {
      return "<tr><td>" + esc(u.name) + "</td><td class='" + (u.ok ? "ok" : "bad") + "'>" + (u.ok ? "通" : "不通") + " " + esc(u.detail) + "</td></tr>";
    }).join("") + "</table>";
  const lanes = d.lanes || [];
  document.getElementById("lanes").innerHTML = lanes.length
    ? "<table><tr><th>文件</th><th>大小</th><th>tokens</th></tr>" + lanes.map(function (x) {
        return "<tr><td>" + esc(x.name) + "</td><td>" + gi(x.bytes) + "</td><td>" + esc(x.n_tokens ?? "") + "</td></tr>";
      }).join("") + "</table>"
    : "<span class='muted'>还没有 lane 文件。走 27B 的 chat 会按会话 save/restore 到 /home/cx/dptest/kv-lanes/slots。</span>";
  document.getElementById("evals").textContent = (d.evals && d.evals.length) ? d.evals.join("\n") : "日志里还没有 eval time";
  const rows = d.recent || [];
  document.getElementById("recent").innerHTML = rows.length ? "<table><tr><th>时间</th><th>模型</th><th>lane</th><th>切换</th><th>状态</th><th>耗时</th><th>解码</th></tr>" +
    rows.slice().reverse().map(function (x) {
      return "<tr><td>" + esc(x.ts) + "</td><td>" + esc(x.model || x.path) + "</td><td>" + esc(x.lane || "") + "</td><td>" + esc(x.lane_action || "") + "</td><td>" + esc(x.status) + "</td><td>" + esc(x.ms) + " ms</td><td>" + esc(x.tok_s || "") + "</td></tr>";
    }).join("") + "</table>" : "<span class='muted'>打开页面之后还没有请求经过代理。</span>";
}
tick();
setInterval(tick, 5000);
</script>
</body>
</html>
"""


def load():
    with open(CFG, encoding="utf-8") as f:
        return json.load(f)


def _pick_raw(model, cfg):
    name = (model or "").lower()
    ups = cfg["upstreams"]
    if name.startswith("qwen3.8-flash-next") or name.startswith("strata"):
        return ups["strata"]
    # 2026-12-05 陈正秋：Qwen4-35B-A3B（Strata 引擎，8123）独立上游，别落进 27b 缺省
    if name.startswith("qwen4") and ups.get("qwen4"):
        return ups["qwen4"]
    if name.startswith("qwen3.8:27b") or name.startswith("qwen3.8-27b"):
        return ups["27b"]
    if name.startswith("llama") or name.startswith("qwen3:") or name.startswith("qwen2"):
        return ups["ollama"]
    return ups["27b"]


def is_27b_upstream(base, cfg):
    return (base or "").rstrip("/") == (cfg["upstreams"].get("27b") or "").rstrip("/")


def is_35b_upstream(base, cfg):
    """35B（llama.cpp :8123，qwen4 线）也吃 NVMe 槽位层（2026-12-08 总裁令）。"""
    return (base or "").rstrip("/") == (cfg["upstreams"].get("qwen4") or "").rstrip("/")


def lane_ctx_for(base, cfg):
    """按上游挑槽位上下文；非 lane 上游返回 None。"""
    if is_35b_upstream(base, cfg):
        return LANE_CTX["35b"]
    if is_27b_upstream(base, cfg):
        return LANE_CTX["27b"]
    return None



# ── failover：27B 掉线时把 27B 的流量改投活着的上游（2026-12-06 陈正秋）──────────
# —— 27B 上游健康守卫（总裁 2026-12-06 裁定：**只告警不接管**）——
# 背景：2026-12-06 03:05 我本人给代理加了「27B 探测失败 ⇒ 自动把 base 改到 35A」的桥（tsk-GRV-0387），
#       结果 27B 停机期间全网流量被静默降级到 35B，而代理仍回声 model=qwen3.8:27b-128k，
#       观察面（日志/UI 显示 27b）与执行面（35A 应答）分离，掩盖了 11h28m 的生产事故。
# 裁定：探测失败只落 [ALERT] + 上台请示；**base 一律不改**，27B 的请求照实报错（503 upstream_down）。
#       宁可让错误显形，也不许静默换马。恢复由总裁裁决（接回 27B / 显式切 35A / 换模型）。
# 开关：LLM_PROXY_ALERT=off 可全局停用；去重窗口 LLM_PROXY_ALERT_DEDUPE（默认 1800s）。
ALERT_PROBE_TIMEOUT = float(os.environ.get("LLM_PROXY_PROBE_TIMEOUT", "0.25"))
ALERT_LOG = os.environ.get("LLM_PROXY_ALERT_LOG", "/home/cx/dptest/reports/llm-proxy-alerts.jsonl")
ALERT_DEDUPE_SEC = float(os.environ.get("LLM_PROXY_ALERT_DEDUPE", "1800"))
STAGE_TOOL = "/home/cx/dptest/tools/stage-president-item.py"
_alert_last = {}
_alert_lock = threading.Lock()


def tcp_alive(base, timeout=ALERT_PROBE_TIMEOUT):
    """对 upstream base 做一次 TCP connect。Connection refused 立刻返回，不拖时间。"""
    try:
        u = urlsplit(base if "://" in (base or "") else "http://" + (base or ""))
        host = u.hostname or "127.0.0.1"
        port = u.port or (443 if u.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def _alert_once(key, row, stage_args):
    """同一上游在去重窗口内只落一条台账 + 只上台一次。返回 True=本次新发。"""
    now = time.time()
    with _alert_lock:
        if now - _alert_last.get(key, 0.0) < ALERT_DEDUPE_SEC:
            return False
        _alert_last[key] = now
    try:
        with open(ALERT_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(row, ts=now), ensure_ascii=False) + "\n")
    except Exception as e:
        note({"alert_log_error": str(e)})
    try:
        subprocess.Popen(["/usr/bin/python3", STAGE_TOOL] + stage_args,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except Exception as e:
        note({"stage_spawn_error": str(e)})
    return True


def guard_27b(base, cfg):
    if os.environ.get("LLM_PROXY_ALERT", "on").lower() in ("off", "0", "false", "no"):
        return base
    if not is_27b_upstream(base, cfg):
        return base
    if tcp_alive(base):
        with _alert_lock:
            _alert_last.pop((base or "").rstrip("/") or "27b", None)
        return base
    key = (base or "").rstrip("/") or "27b"
    up = upstream_name(base, cfg)
    fresh = _alert_once(key, {
        "severity": "ALERT", "kind": "upstream_down", "upstream": up, "base": base,
        "action": "warn_only_no_reroute", "emitter": "llm-proxy",
    }, [
        "--category", "UPSTREAM_DOWN",
        "--doc", "/home/cx/dptest/llm-proxy/upstreams.json",
        "--target", str(up or base),
        "--note", ("本地 27B 上游 %s 探测失败（TCP 不通）。按总裁 2026-12-06 裁定只告警不接管："
                   "未改 base、流量未重路由到 35A。请裁决：接回 / 显式切 35A / 换模型。" % (base or "?")),
        "--by", "chenzhengqiu",
    ])
    note({"alert": "[ALERT] upstream_down", "base": base, "upstream": up,
          "staged": bool(fresh), "ts": time.time()})
    return base


def pick(model, cfg):
    return guard_27b(_pick_raw(model, cfg), cfg)


# 兼容旧名（外部脚本可能 import）；行为已是「只告警不接管」
failover_target = guard_27b

def note(row):
    with LOCK:
        RECENT.append(row)


def upstream_name(base, cfg):
    """base URL 反查上游名（ports → 名字由 upstreams.json 决定，只读）。"""
    b = (base or "").rstrip("/")
    for name, url in (cfg.get("upstreams") or {}).items():
        if (url or "").rstrip("/") == b:
            return str(name)
    return "?"


def route_log(row):
    """每请求一行「谁应答的」。append-only JSONL，写失败不影响转发。"""
    try:
        with open(ROUTES_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:
        try:
            slog("route_log failed: %s" % e)
        except Exception:
            pass


def run(args, timeout=3, user=False):
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = "/usr/lib/wsl/lib:" + env.get("LD_LIBRARY_PATH", "")
    if user:
        uid = os.getuid()
        env["XDG_RUNTIME_DIR"] = "/run/user/%d" % uid
        env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/%d/bus" % uid
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return 1, str(e)


def service_states():
    sys_units = ["llama-kv-lanes", "ollama", "strata", "openclaw-gateway"]
    user_units = ["llm-proxy", "dsh-web", "dsh-02-web", "hermes-gateway"]
    notes = {
        "llama-kv-lanes": "27B，端口 8093",
        "ollama": "端口 11434，当前不承载 27B",
        "strata": "暂停（hold），不是崩溃",
        "openclaw-gateway": "",
        "llm-proxy": "本页，端口 8310",
        "dsh-web": "DSH 0.1，端口 3080",
        "dsh-02-web": "DSH 0.2，端口 3081",
        "hermes-gateway": "",
    }
    rows = []
    for user, units in ((False, sys_units), (True, user_units)):
        code, out = run(["systemctl"] + (["--user"] if user else []) + ["is-active"] + units, user=user)
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        if len(lines) < len(units):
            lines = lines + ["unknown"] * (len(units) - len(lines))
        for name, state in zip(units, lines):
            label = state
            if name == "strata" and state in ("failed", "inactive"):
                label = "暂停"
            elif state == "active":
                label = "运行"
            rows.append({"name": name, "state": state, "label": label, "note": notes.get(name, "")})
    return rows


def probe(url, timeout=1.5):
    try:
        with urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read(12000)
    except HTTPError as e:
        return e.code, e.read(500)
    except Exception as e:
        return 0, str(e).encode()


def live_llama():
    info = {"n_ctx": None, "cache_k": "", "cache_v": ""}
    code, body = probe(LLAMA + "/props", 2)
    if code == 200:
        try:
            g = json.loads(body).get("default_generation_settings") or {}
            info["n_ctx"] = g.get("n_ctx")
        except Exception:
            pass
    code, out = run(["pidof", "llama-server"], timeout=1)
    pid = out.split()[0] if code == 0 and out.split() else ""
    if pid:
        try:
            raw = open("/proc/%s/cmdline" % pid, "rb").read().replace(b"\0", b" ").decode()
            parts = raw.split()
            for flag, key in (("--cache-type-k", "cache_k"), ("--cache-type-v", "cache_v")):
                if flag in parts:
                    i = parts.index(flag)
                    if i + 1 < len(parts):
                        info[key] = parts[i + 1]
        except Exception:
            pass
    return info


def mem_info():
    code, out = run(["free", "-b"], timeout=2)
    mem, swap = {}, {}
    for ln in out.splitlines():
        p = ln.split()
        if ln.startswith("Mem:") and len(p) >= 7:
            mem = {
                "total": int(p[1]), "used": int(p[2]), "free": int(p[3]),
                "shared": int(p[4]), "cache": int(p[5]), "available": int(p[6]),
            }
        elif ln.startswith("Swap:") and len(p) >= 3:
            swap = {"used": int(p[2])}
    mem["swap_used"] = swap.get("used", 0)
    code, df = run(["df", "-B1", "/dev/shm"], timeout=2)
    shm = {"size": 0, "used": 0, "avail": 0}
    lines = [ln for ln in df.splitlines() if ln.strip()]
    if len(lines) >= 2:
        p = lines[-1].split()
        if len(p) >= 4:
            shm = {"size": int(p[1]), "used": int(p[2]), "avail": int(p[3])}
    return mem, shm


def gpu_info():
    code, out = run([
        "nvidia-smi",
        "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu",
        "--format=csv,noheader,nounits",
    ], timeout=4)
    gpu = {}
    line = out.strip().splitlines()[0] if out.strip() else ""
    parts = [x.strip() for x in line.split(",")]
    if len(parts) >= 4 and parts[0].isdigit():
        gpu = {
            "used_mib": int(parts[0]),
            "total_mib": int(parts[1]),
            "util": int(parts[2]) if parts[2].isdigit() else None,
            "temp_c": int(parts[3]) if parts[3].isdigit() else None,
        }
    return gpu


def eval_lines():
    try:
        with open(LOG, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 262144))
            text = f.read().decode("utf-8", "replace")
    except Exception:
        return []
    lines = [ln.strip() for ln in text.splitlines() if "eval time" in ln]
    return lines[-6:]


def list_lanes():
    rows = []
    try:
        os.makedirs(LANE_DIR, exist_ok=True)
        for name in sorted(os.listdir(LANE_DIR)):
            if not name.endswith(".bin"):
                continue
            path = os.path.join(LANE_DIR, name)
            try:
                sz = os.path.getsize(path)
                lid = name[:-4]
                meta = LANE_META.get(lid) or {}
                rows.append({"name": name, "bytes": sz, "size": sz, "n_tokens": meta.get("n_tokens")})
            except OSError:
                pass
    except OSError:
        pass
    return rows


def upstream_rows(cfg):
    rows = []
    ups = cfg["upstreams"]
    checks = [("27b", ups["27b"] + "/health")]
    checks.append(("ollama", ups["ollama"] + "/api/tags"))
    checks.append(("strata", ups["strata"] + "/health"))
    if ups.get("qwen4"):
        checks.append(("qwen4", ups["qwen4"] + "/health"))
    for name, url in checks:
        code, body = probe(url, 1.5)
        ok = code == 200
        detail = "HTTP %s" % code if code else body.decode("utf-8", "replace")[:80]
        if name == "strata" and not ok:
            detail = "暂停，8080 没有进程"
        rows.append({"name": name, "ok": ok, "detail": detail})
    return rows


def status():
    mem, shm = mem_info()
    return {
        "time": time.strftime("%H:%M:%S"),
        "gpu": gpu_info(),
        "mem": mem,
        "shm": shm,
        "services": service_states(),
        "upstreams": upstream_rows(load()),
        "live": live_llama(),
        "evals": eval_lines(),
        "recent": list(RECENT),
        "lanes": list_lanes(),
        "active_lane": ACTIVE_LANE,
        "inflight": dict(INFLIGHT_STATE),
    }


def timings_of(body):
    tok_s = ""
    try:
        obj = json.loads(body)
    except Exception:
        return tok_s
    t = obj.get("timings") or {}
    if t.get("predicted_per_second"):
        tok_s = "%.1f tok/s" % float(t["predicted_per_second"])
    if t.get("prompt_n") is not None:
        tok_s = (tok_s + " prompt_n=%s" % t.get("prompt_n")).strip()
    for k in ("cache_n", "n_cache", "cache_tokens"):
        if t.get(k) is not None:
            tok_s = (tok_s + " cache_n=%s" % t.get(k)).strip()
            break
    return tok_s


def _usage_from_obj(obj):
    """从 OpenAI/llama.cpp 响应里抽 prompt/completion/cache。
    2026-12-08 陈正秋：交替频率台账用，不参与判断。"""
    if not isinstance(obj, dict):
        return {}
    out = {}
    u = obj.get("usage") or {}
    if isinstance(u, dict):
        for src, dst in (("prompt_tokens", "prompt_tokens"),
                         ("completion_tokens", "completion_tokens"),
                         ("total_tokens", "total_tokens")):
            if u.get(src) is not None:
                out[dst] = u.get(src)
        details = u.get("prompt_tokens_details") or {}
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            out["cached_tokens"] = details.get("cached_tokens")
    t = obj.get("timings") or {}
    if isinstance(t, dict):
        if out.get("prompt_tokens") is None and t.get("prompt_n") is not None:
            out["prompt_tokens"] = t.get("prompt_n")
        if out.get("completion_tokens") is None and t.get("predicted_n") is not None:
            out["completion_tokens"] = t.get("predicted_n")
        for k in ("cache_n", "n_cache", "cache_tokens", "prompt_cached_n"):
            if out.get("cached_tokens") is None and t.get(k) is not None:
                out["cached_tokens"] = t.get(k)
                break
        if t.get("prompt_per_second") is not None:
            out["prompt_tok_s"] = t.get("prompt_per_second")
        if t.get("predicted_per_second") is not None:
            out["completion_tok_s"] = t.get("predicted_per_second")
    return out


def _absorb_usage(dst, src):
    if not isinstance(dst, dict) or not isinstance(src, dict):
        return
    for k, v in src.items():
        if v is not None:
            dst[k] = v


def lane_filename(lane_id):
    return "%s.bin" % lane_id


def sanitize_lane(raw):
    s = (raw or "").strip()
    if not s:
        return ""
    s = s.replace("/", "-").replace("\\", "-").replace(" ", "-")
    if not LANE_SAFE.match(s):
        s = hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]
    return s[:120]


def _content_text(content):
    if isinstance(content, list):
        bits = []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                bits.append(str(c.get("text") or ""))
            elif isinstance(c, str):
                bits.append(c)
        return "\n".join(bits)
    return str(content or "")


def _diag_lane(lane, parts, why):
    """2026-11-20 临时诊断（总裁批）：只打印，不参与任何判断。

    目的：确认 lane 到底由什么内容决定、一次性 lane 的 user0 是什么。
    定位完成后连同 .bak-diag-* 备份一起回滚。
    """
    try:
        head = parts[0][:90] if parts else ""
        tail = parts[-1][:90] if parts else ""
        slog("DIAG lane=%s why=%s nparts=%d first=%r last=%r"
             % (lane, why, len(parts), head, tail))
    except Exception:
        pass


# ---- 逐条消息指纹（2026-11-30 总裁批的 A 方案，只读、不参与任何判断）----
# 目的：lane 相似度掉到 0.26 时，能直接指出「第几条消息变了、什么角色、开头是什么」，
# 用来判「中途动态注入」（system-reminder / 技能目录 / 记忆块 / 压缩摘要）是哪一种。
LANE_SIG = {}          # lane -> 上次请求的逐条指纹列表
LANE_SIG_MAX = 400     # 单 lane 记忆的消息条数上限，防内存膨胀


def _msg_sig(messages):
    """[role缩写:内容sha1前8位] ，按消息顺序。"""
    out = []
    for m in (messages or []):
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")[:1]
        txt = _content_text(m.get("content"))
        out.append("%s:%s" % (role, hashlib.sha1(txt.encode("utf-8", "replace")).hexdigest()[:8]))
        if len(out) >= LANE_SIG_MAX:
            break
    return out


def _msg_divergence(lane, messages, sig):
    """和该 lane 上一次请求逐条比对，返回 (首个不同下标, 角色, 开头40字)。

    三种情况分开：
      同长度且全同      -> (None, "", "")            正常增量
      第 i 条内容变了    -> (i, role, head)           中途注入/改写
      条数变了无内容差异 -> (min(len), "-", "append")  纯追加
    """
    prev = LANE_SIG.get(lane)
    try:
        if prev is None:
            return (None, "first", "")
        n = min(len(prev), len(sig))
        for i in range(n):
            if prev[i] != sig[i]:
                head = ""
                if i < len(messages) and isinstance(messages[i], dict):
                    head = _content_text(messages[i].get("content"))[:40].replace("\n", " ")
                role = str(messages[i].get("role") or "")[:1] if i < len(messages) else "?"
                return (i, role, head)
        if len(sig) != len(prev):
            return (n, "-", "append" if len(sig) > len(prev) else "truncate")
        return (None, "", "")
    finally:
        pass


def lane_id_from_request(headers, payload):
    for key in ("X-Session-Id", "X-Chat-Id", "X-Lane-Id", "x-session-id", "x-chat-id", "x-lane-id"):
        v = headers.get(key)
        if v:
            _l = sanitize_lane(v)
            _diag_lane(_l, ["[header] " + key + "=" + str(v)], "header")
            return _l, "header"
    for key in ("X-Conversation-Id", "x-conversation-id"):
        v = headers.get(key)
        if v:
            return sanitize_lane(v), "header"
    msgs = (payload or {}).get("messages") or []
    parts = []
    first_user = None
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        if role == "system":
            parts.append("system:" + _content_text(m.get("content"))[:6000])
        elif role == "user" and first_user is None:
            first_user = _content_text(m.get("content"))[:2000]
    if first_user is not None:
        parts.append("user0:" + first_user)
    if not parts:
        prompt = (payload or {}).get("prompt")
        if prompt:
            digest = hashlib.sha256(str(prompt)[:8000].encode("utf-8")).hexdigest()[:16]
            _l = sanitize_lane("fp-" + digest)
            _diag_lane(_l, ["[prompt] " + str(prompt)[:90]], "prompt_fp")
            return _l, "prompt_fp"
        model = str((payload or {}).get("model") or "default")
        _l = sanitize_lane("anon-" + hashlib.sha256(model.encode()).hexdigest()[:12])
        _diag_lane(_l, ["[anon] model=" + model], "anon")
        return _l, "anon"
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]
    _l = sanitize_lane("fp-" + digest)
    _diag_lane(_l, parts, "fingerprint")
    return _l, "fingerprint"


def slot_action(action, filename, timeout=120, base=None):
    if not LANE_SWITCH_ENABLED:
        return 501, {'error': 'lane_switch_disabled'}
    # base 必须由调用方按上游传进来：写死 :8093 会让 35B 的 save/restore 打错进程
    # （2026-12-08 前的实况：35B 走了这条分支也只操作 27B，35B 槽位目录永远空）。
    url = "%s/slots/0?action=%s" % ((base or LLAMA).rstrip("/"), action)
    body = json.dumps({"filename": filename}).encode()
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, {"raw": raw.decode("utf-8", "replace")[:200]}
    except HTTPError as e:
        return e.code, {"error": e.read().decode("utf-8", "replace")[:300]}
    except Exception as e:
        return 0, {"error": str(e)}


def slog(msg):
    print("[lane] %s" % msg, flush=True)


# ── 2026-11-19：异常救援压缩（总裁批：仅故障时临时用 DeepSeek，不得成为常态）──
_RESCUE_STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".context-rescue-state.json")


def _deepseek_key():
    """从 DSH 凭据库读 DEEPSEEK_API_KEY（不落日志）。"""
    try:
        import re as _re
        txt = open(os.path.expanduser("~/.dsh-02/.credentials.yaml"), encoding="utf-8").read()
        m = _re.search(r"DEEPSEEK_API_KEY:\s*['\"]?([A-Za-z0-9_\-]+)", txt)
        return m.group(1) if m else None
    except Exception:
        return None


def _rescue_budget_ok():
    """限流：每小时最多 CONTEXT_RESCUE_MAX_PER_HOUR 次（默认 6），防变成常态。"""
    import json as _json
    limit = int(os.environ.get("CONTEXT_RESCUE_MAX_PER_HOUR", "6"))
    try:
        st = _json.load(open(_RESCUE_STATE, encoding="utf-8"))
    except Exception:
        st = {}
    now = time.time()
    calls = [t for t in (st.get("calls") or []) if now - t < 3600]
    if len(calls) >= limit:
        return False
    calls.append(now)
    st["calls"] = calls
    try:
        _json.dump(st, open(_RESCUE_STATE, "w", encoding="utf-8"))
    except Exception:
        pass
    return True


def rescue_summarize(text):
    """调用 DeepSeek 把将被裁掉的历史压成要点摘要；失败返回 None（调用方退化为纯裁剪）。"""
    import json as _json
    key = _deepseek_key()
    if not key:
        slog("context-rescue: 无 DEEPSEEK_API_KEY，跳过")
        return None
    if not _rescue_budget_ok():
        slog("context-rescue: 超出每小时配额，跳过")
        return None
    base = os.environ.get("DEEPSEEK_BASE", "https://api.deepseek.com")
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
    body = _json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": "你在做会话历史压缩。把对话压成要点摘要，保留：结论、决策、未完成事项、关键数据与文件路径、失败原因。不要编造，不要客套话，800 字内。"},
            {"role": "user", "content": text[:120000]},
        ],
        "max_tokens": 1200, "stream": False,
    }).encode("utf-8")
    try:
        req = Request(base.rstrip("/") + "/v1/chat/completions", data=body,
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                      method="POST")
        t0 = time.time()
        with urlopen(req, timeout=120) as resp:
            data = _json.loads(resp.read().decode("utf-8"))
        out = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        slog("context-rescue: ok %dms prompt=%s completion=%s" % (
            int((time.time() - t0) * 1000), usage.get("prompt_tokens"), usage.get("completion_tokens")))
        try:
            with open("/home/cx/dptest/reports/evidence/context-rescue.jsonl", "a", encoding="utf-8") as f:
                f.write(_json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "model": model,
                                     "prompt_tokens": usage.get("prompt_tokens"),
                                     "completion_tokens": usage.get("completion_tokens"),
                                     "ms": int((time.time() - t0) * 1000)}, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return out.strip() or None
    except Exception as e:
        slog("context-rescue: failed %s" % e)
        return None


def estimate_prompt_tokens(payload):
    if not isinstance(payload, dict):
        return 0
    msgs = payload.get("messages")
    if isinstance(msgs, list):
        # 2026-11-19 修：原先一律 chars//4 严重低估中文（实测约 1.5 字符/token ⇒ 低估约 2.7 倍），
        # 导致 220k 真实 tokens 被估成 82k，硬闸形同虚设。改为 CJK 感知估算。
        def _est(text):
            if not text:
                return 0
            cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef")
            other = len(text) - cjk
            # 2026-12-08 陈正秋：1.5 仍偏低。实测 7 万字纯中文 → 上游 usage 报 70,065 tokens（≈1.0 字/token），
            # 估算只有 46,667 ⇒ 硬闸没触发、70k 原样送引擎。改按 1.0 估（宁可多裁，不可漏裁）。
            return int(cjk / 1.0 + other / 4) + 1

        n = 0
        for m in msgs:
            if isinstance(m, dict):
                n += _est(_content_text(m.get("content")))
                tcs = m.get("tool_calls")
                if tcs:
                    n += _est(json.dumps(tcs, ensure_ascii=False))
        return max(1, n)
    prompt = payload.get("prompt")
    if isinstance(prompt, str):
        return max(1, len(prompt) // 4)
    return 0


def slot_save(lane_id, ctx, tag="save"):
    """把当前槽位落到 NVMe：先写 <lane>.bin.new，比对后再原子替换正式文件。

    为什么要中转（2026-12-08 事故）：llama-server 的 save 是**就地截断写**。
      · 一次很小的请求（32 token 探测）收尾照样 save ⇒ 直接把该 lane 原来的大快照
        （实测 1,431,811,088 B / 70,041 token）覆盖成 220 MB 的小状态，冷层快照没了；
      · 写的过程中读文件会看到 0 字节（我一度误判成「文件坏了」）。
    中转 + 原子 os.replace ⇒ 正式文件永远要么是旧的完整快照，要么是新的完整快照。

    回归保护：进程被重启（槽位里的 KV 全没了）后，若本请求只跑了很少 token，会把
    「重启前那个 epoch 写的」大快照覆盖成小状态。判据 = 快照 epoch 与当前 epoch 不一致
    且 n_saved 掉到已存值的 85% 以下 ⇒ 只跳过这一次（下一次 epoch 对齐后正常覆盖，
    所以 DSH 压缩导致的合法瘦身只多付一次 restore 代价，不会永久卡住）。
    """
    _dir = ctx["dir"]
    final = lane_filename(lane_id)
    tmp = final + ".new"
    code, info = slot_action("save", tmp, base=ctx["base"])
    if code != 200:
        slog("%s lane=%s FAIL %s" % (tag, lane_id, info))
        try:
            os.remove(os.path.join(_dir, tmp))
        except OSError:
            pass
        return "fail:%s" % code
    n = (info or {}).get("n_saved")
    ms = ((info or {}).get("timings") or {}).get("save_ms")
    prev = (ctx["meta"].get(lane_id) or {})
    pn = prev.get("n_tokens")
    if (pn is not None and n is not None
            and prev.get("epoch", -1) != ctx.get("epoch", 0)
            and n < int(pn) * 0.85):
        try:
            os.remove(os.path.join(_dir, tmp))
        except OSError:
            pass
        slog("%s lane=%s SKIP 回落 n_saved=%s < 已存 %s（上游重启后的小状态，保留旧快照）"
             % (tag, lane_id, n, pn))
        return "skip_regress:%s<%s" % (n, pn)
    try:
        os.replace(os.path.join(_dir, tmp), os.path.join(_dir, final))
    except OSError as e:
        slog("%s lane=%s replace FAIL %s" % (tag, lane_id, e))
        return "replace_err:%s" % e
    ctx["meta"][lane_id] = {"n_tokens": n, "updated": time.time(), "epoch": ctx.get("epoch", 0)}
    slog("%s lane=%s n_saved=%s ms=%s" % (tag, lane_id, n, ms))
    return "ok n=%s ms=%s" % (n, ms)


def upstream_ready(base, timeout=0.6):
    """上游是否「真的能服务」——必须是 HTTP /health == 200，不能用 TCP。

    2026-12-08 事故：`systemctl restart llama-qwen4-35b` 期间，旧进程优雅退出时仍在
    8123 上回 503 "server is shutting down"，新进程**在加载模型时就已经绑定同一个端口**
    并回 503 "Loading model"。所以 TCP connect 全程成功 ⇒ tcp_alive 永远 True ⇒
    重启检测失效（本次实测：19s 的不可用窗口一行 epoch 日志都没有）。
    /health 200 才是「KV 缓存真的回来且可用」的唯一可靠信号。
    """
    try:
        u = urlsplit(base if "://" in (base or "") else "http://" + (base or ""))
        root = "%s://%s" % (u.scheme or "http", u.netloc)
        # 必须用文件顶部 from urllib.request import Request, urlopen 绑定的名字：
        # 写 urllib.request.urlopen 会 NameError（模块里没有 import urllib 这个名字），
        # 而 NameError 被下面的 except 吞掉 ⇒ 永远 False。2026-12-08 就栽在这。
        req = Request(root + "/health", method="GET")
        with urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def lane_epoch_watch():
    """每 5s 探一次各上游；掉线再回来 = 进程重启 = RAM 里那个槽位的 KV 全丢了。

    2026-12-08 实测缺陷：不认这件事，ctx["active"] 会一直停在重启前的 lane 上，
    下一条同 lane 的请求命中 `if _active == lane_id: return "keep"` ⇒ **静默冷 prefill**
    （连一行 restore 日志都没有，70k 上下文的请求退化成 10.7s 全量预填）。
    这里在重启后把 active 清掉、epoch+1，下一条请求就会老实走 NVMe restore。
    """
    down, _miss = {}, {}
    _hb = [0]
    while True:
        try:
            for _k, _c in LANE_CTX.items():
                _alive = upstream_ready(_c["base"], 0.6)
                if not _alive:
                    # 连续 2 次探不到才算掉线：大上下文 prefill 期间 0.3s 探活可能超时，
                    # 误判成重启只是多付一次 restore，但没必要让它频繁发生。
                    _miss[_k] = _miss.get(_k, 0) + 1
                    if _miss[_k] >= 2:
                        down[_k] = True
                    continue
                _miss[_k] = 0
                if down.get(_k):
                    _c["active"] = None
                    _c["epoch"] = _c.get("epoch", 0) + 1
                    slog("lane ctx=%s 上游重启 → 槽位缓存作废 epoch=%s（下条请求走 restore）"
                         % (_k, _c["epoch"]))
                down[_k] = False
            _hb[0] += 1
            if _hb[0] % 12 == 0:
                # 极性必须显式：down 为 True = 该上游当前被判下线（不是"活着"）。
                # 2026-12-08 之前这里打 `27b=True` 被读成"27b 活着"，实际含义相反。
                slog("lane watch 心跳 %s miss=%s"
                     % (", ".join("%s=%s" % (_k, "DOWN" if down.get(_k) else "up")
                                  for _k in LANE_CTX), _miss))
        except Exception as _e:
            slog("lane_epoch_watch err=%s" % _e)
        time.sleep(float(os.environ.get("LANE_WATCH_SEC", "5")))


def switch_lane(lane_id, payload=None, ctx=None):
    """Save previous lane if needed, restore target. Returns action label.

    ctx = LANE_CTX 里的一套（27b / 35b）。缺省仍是 27B，旧调用点行为不变。
    """
    if not LANE_SWITCH_ENABLED:
        return "lane_switch_disabled"
    global ACTIVE_LANE
    ctx = ctx or LANE_CTX["27b"]
    _active, _meta, _dir, _base = ctx["active"], ctx["meta"], ctx["dir"], ctx["base"]
    os.makedirs(_dir, exist_ok=True)
    if not lane_id:
        return "skip"
    if _active == lane_id:
        return "keep"
    actions = []
    if _active:
        _r = slot_save(_active, ctx, tag="save prev")
        actions.append("save:%s:%s" % (_active, _r.split()[0]))
    path = os.path.join(_dir, lane_filename(lane_id))
    saved_n = (_meta.get(lane_id) or {}).get("n_tokens")
    est = estimate_prompt_tokens(payload)
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        if saved_n is not None and est and est + 64 < int(saved_n) * 0.85:
            actions.append("rewind_risk est=%s saved_n=%s" % (est, saved_n))
            slog("lane=%s rewind_risk est=%s saved_n=%s -> expect full prefill" % (lane_id, est, saved_n))
        elif saved_n is not None and est and est >= int(saved_n):
            actions.append("prefix_extend est=%s saved_n=%s" % (est, saved_n))
            slog("lane=%s prefix_extend est=%s saved_n=%s" % (lane_id, est, saved_n))
        code, info = slot_action("restore", lane_filename(lane_id), base=_base)
        actions.append("restore:%s:%s" % (lane_id, code))
        if code == 200:
            ctx["active"] = lane_id
            if ctx is LANE_CTX["27b"]:
                ACTIVE_LANE = lane_id  # 旧 UI/列表只认这个全局，27B 路径继续同步
            n = (info or {}).get("n_restored")
            if n is not None:
                _meta[lane_id] = {"n_tokens": n, "updated": time.time(), "epoch": ctx.get("epoch", 0)}
            ms = ((info or {}).get("timings") or {}).get("restore_ms")
            if ms is not None:
                actions.append("restore_ms=%.0f" % float(ms))
            slog("restore lane=%s n_restored=%s ms=%s" % (lane_id, n, ms))
            return "+".join(actions)
        actions.append("restore_fail")
        slog("restore lane=%s FAIL %s (degrade)" % (lane_id, info))
    else:
        actions.append("cold:%s" % lane_id)
        slog("lane=%s cold (no snapshot)" % lane_id)
    ctx["active"] = lane_id
    if ctx is LANE_CTX["27b"]:
        ACTIVE_LANE = lane_id
    return "+".join(actions)


def save_lane(lane_id, ctx=None):
    """请求收尾把当前槽位落到 NVMe（L2 冷层）。

    2026-12-08：收尾 save 在 LANE_LOCK 里，一次大上下文 save 实测 0.9-1.5s，期间后面的
    请求全在排队 ⇒ 有等待者时直接让路。安全性由「下一次 switch_lane 切出时会 save」兜住
    （实测交替率 100%，即下一条请求必然替它存），进程重启时也有 slot_save 的回归保护兜底。
    LANE_TAIL_SAVE=always 可关掉这个让路。
    """
    global ACTIVE_LANE
    if not lane_id:
        return "skip"
    ctx = ctx or LANE_CTX["27b"]
    if os.environ.get("LANE_TAIL_SAVE", "defer") != "always":
        _w = INFLIGHT_STATE.get("waiting") or 0
        if _w > 0 or (INFLIGHT_STATE.get("inflight") or 0) > 1:
            slog("finalize save lane=%s SKIP 让路（waiting=%d inflight=%s，交给下次切出时保存）"
                 % (lane_id, _w, INFLIGHT_STATE.get("inflight")))
            return "save_deferred"
    _r = slot_save(lane_id, ctx, tag="finalize save")
    if _r.startswith("ok") or _r.startswith("skip_regress"):
        ctx["active"] = lane_id
        if ctx is LANE_CTX["27b"]:
            ACTIVE_LANE = lane_id
        return "save_ok " + _r
    return "save_%s" % _r



def close_upstream(resp):
    """Force-close upstream so llama-server drops the slot task."""
    if resp is None:
        return
    try:
        resp.close()
    except Exception:
        pass
    try:
        fp = getattr(resp, "fp", None)
        raw = getattr(fp, "raw", None) if fp is not None else None
        sock = getattr(raw, "_sock", None) if raw is not None else None
        if sock is not None:
            try:
                sock.shutdown(2)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass
    except Exception:
        pass


def pipe_sse(handler, resp, lane="", model="", t0=None, usage_out=None):
    """Copy upstream SSE to client. On client drop/write error, kill upstream ASAP.

    usage_out：可选 dict，边传边从 data: 行吸收 usage/timings（stream_options.include_usage）。
    """
    crlf = b"\r\n"
    client_gone = False
    _buf = b""
    try:
        while True:
            try:
                chunk = resp.read(4096)
            except Exception as e:
                slog("sse upstream read err: %s" % e)
                # T2：回 200 后上游中断必须报错，不得静默当成功
                if not client_gone:
                    try:
                        sse_event(handler, "error", {"error": {"message": "upstream read error: %s" % e,
                                                              "type": "upstream_error"}})
                    except Exception:
                        client_gone = True
                break
            if not chunk:
                break
            if usage_out is not None:
                try:
                    _buf += chunk
                    # 只保留尾部，防长流撑爆内存；usage 通常在末包
                    if len(_buf) > 65536:
                        _buf = _buf[-32768:]
                    while b"\n" in _buf:
                        line, _buf = _buf.split(b"\n", 1)
                        line = line.strip()
                        if not line.startswith(b"data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == b"[DONE]":
                            continue
                        try:
                            obj = json.loads(raw)
                        except Exception:
                            continue
                        _absorb_usage(usage_out, _usage_from_obj(obj))
                except Exception:
                    pass
            try:
                handler.wfile.write(("%X" % len(chunk)).encode() + crlf)
                handler.wfile.write(chunk)
                handler.wfile.write(crlf)
                handler.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as e:
                client_gone = True
                slog("sse client gone (%s) lane=%s model=%s ua=%s elapsed=%.1fs -> close upstream"
                     % (type(e).__name__, lane or "-", model or "-",
                        ((getattr(handler, "headers", None) and handler.headers.get("User-Agent")) or "-")[:40],
                        (time.time() - t0) if t0 else -1))
                break
            except OSError as e:
                client_gone = True
                slog("sse client write OSError %s lane=%s model=%s ua=%s -> close upstream"
                     % (e, lane or "-", model or "-",
                        ((getattr(handler, "headers", None) and handler.headers.get("User-Agent")) or "-")[:40]))
                break
        if not client_gone:
            try:
                handler.wfile.write(b"0" + crlf + crlf)
                handler.wfile.flush()
            except Exception:
                client_gone = True
                slog("sse trailer write failed -> close upstream")
    finally:
        close_upstream(resp)
    return client_gone


SSE_HEARTBEAT_SEC = float(os.environ.get("SSE_HEARTBEAT_SEC", "10"))


def _chunk_write(handler, data):
    """chunked 编码写一段并 flush。"""
    handler.wfile.write(("%X" % len(data)).encode() + b"\r\n" + data + b"\r\n")
    handler.wfile.flush()


def sse_event(handler, event, obj):
    data = json.dumps(obj, ensure_ascii=False).encode()
    _chunk_write(handler, b"event: " + event.encode() + b"\ndata: " + data + b"\n\n")


def sse_comment(handler, text):
    _chunk_write(handler, (": " + text + "\n\n").encode())


def sse_end(handler):
    handler.wfile.write(b"0\r\n\r\n")
    handler.wfile.flush()


def log_upstream_down(handler, base, err, path, model, t0, lane=None):
    """2026-11-24 CTO/DP：URLError 分支原本**一行日志都不写**（VP 指出），
    导致「探活绿、调用被拒」无法定位发起方。这里补一条结构化日志：
    ts / base / errno / reason / path / model / lane / 客户端 addr+UA+会话头 / 耗时。"""
    reason = getattr(err, "reason", err)
    errno_ = getattr(reason, "errno", None)
    hdrs = getattr(handler, "headers", None)
    try:
        ua = (hdrs.get("User-Agent") if hdrs else "") or ""
        sid = (hdrs.get("X-Dsh-Session") or hdrs.get("X-Session-Id")
               or hdrs.get("X-DSH-Session") or "") if hdrs else ""
        peer = getattr(handler, "client_address", None)
    except Exception:
        ua, sid, peer = "", "", None
    snap = {}
    try:
        # VP 2026-11-24：失败瞬间把 8093 的监听面拍下来（是否有 LISTEN、受理队列多深、拒绝计数）
        with open("/proc/net/tcp") as fh:
            rows = [ln.split() for ln in fh.read().splitlines()[1:] if ln.strip()]
        lis = [r for r in rows if r[1].lower().endswith(":1f99") and r[3] == "0A"]
        snap["listen_8093"] = [{"local": r[1], "st": r[3], "rxq": int(r[4].split(":")[0], 16),
                                "txq": int(r[4].split(":")[1], 16)} for r in lis]
        snap["listen_count"] = len(lis)
        with open("/proc/net/nf_conntrack") as fh:
            snap["conntrack_8093"] = sum(1 for ln in fh if "dport=8093" in ln)
    except Exception as ex:
        snap["snapshot_err"] = str(ex)[:80]
    rec = {
        "ts": time.strftime("%F %T"),
        "epoch_ms": int(time.time() * 1000),
        "base": base,
        "errno": errno_,
        "reason": str(reason)[:200],
        "path": path,
        "model": model,
        "lane": lane,
    }
    try:
        print("UPSTREAM_DOWN " + json.dumps({
            "ts": time.strftime("%F %T"),
            "epoch_ms": int(time.time() * 1000),
            "base": base,
            "errno": errno_,
            "reason": str(reason)[:200],
            "path": path,
            "model": model,
            "lane": lane,
            "peer": "%s:%s" % (peer[0], peer[1]) if peer else None,
            "ua": ua[:60],
            "sid_hdr": sid,
            "ms": int((time.time() - t0) * 1000),
            "snap": snap,
        }, ensure_ascii=False), flush=True)
        # VP 2026-11-24 04:02：失败路径必须**落盘**（journal 会被轮转，note() 只在内存）
        rec.update({"peer": "%s:%s" % (peer[0], peer[1]) if peer else None,
                    "ua": ua[:60], "sid_hdr": sid, "ms": int((time.time() - t0) * 1000), "snap": snap})
        _led = os.environ.get("UPSTREAM_DOWN_LEDGER",
                              "/home/cx/dptest/reports/llm-proxy-upstream-down.jsonl")
        with open(_led, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def _route_hdr(self):
        """把本次请求的实际上游写进响应头（2026-12-06 TSK-GRV-0387）。

        为什么要有：配置里的模型名（qwen3.8:27b-128k）只是**入口名**，不是谁来算的证据；
        响应体的 model 字段也只是上游自报/配置回显。真正能机械核对的只有两样：
        连接打到了哪个上游（本头）+ 落盘台账（ROUTES_LOG）。三样对齐才算定位。
        """
        try:
            for k, v in (getattr(self, "_route", None) or {}).items():
                if v not in (None, ""):
                    self.send_header(k, str(v))
        except Exception:
            pass

    def _json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self._route_hdr()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _html(self, text):
        data = text.encode()
        self.send_response(200)
        self._route_hdr()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        cfg = load()
        if path in ("/drain", "/undrain"):
            DRAINING["on"] = (path == "/drain")
            self._json(200, {"draining": DRAINING["on"], "inflight": INFLIGHT_STATE["inflight"]})
            return
        if DRAINING["on"] and path not in ("/", "/ops", "/api/status", "/health", "/v1/health"):
            self._json(503, {"error": {"message": "proxy draining: restart in progress, retry shortly",
                                       "type": "draining"}})
            return
        if path in ("/", "/ops"):
            self._html(PAGE)
            return
        if path == "/api/status":
            try:
                self._json(200, status())
            except Exception as e:
                self._json(500, {"error": str(e)})
            return
        if path in ("/health", "/v1/health"):
            self._json(200, {"ok": True, "upstreams": cfg["upstreams"], "active_lane": ACTIVE_LANE})
            return
        if path == "/v1/models":
            self._json(200, {
                "object": "list",
                "data": [{"id": mid, "object": "model"} for mid in cfg.get("models", [])],
            })
            return
        self._forward(b"", "GET", None, "")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(n) if n else b""
        path = self.path.split("?", 1)[0]
        if path in ("/drain", "/undrain"):
            DRAINING["on"] = (path == "/drain")
            self._json(200, {"draining": DRAINING["on"], "inflight": INFLIGHT_STATE["inflight"]})
            return
        if DRAINING["on"]:
            self._json(503, {"error": {"message": "proxy draining: restart in progress, retry shortly",
                                       "type": "draining"}})
            return
        self._forward(raw, "POST", None, "")

    def _context_guard(self, payload, model):
        """2026-11-19 陈小九：请求前硬闸（根治上下文越限自锁）。

        背景（实测）：DSH 的压缩只在「步骤之间」触发，而增长发生在步骤之内——
        单条工具结果可达 3.3 万 tokens，同一轮多个大结果直接把 prompt 从 9.8 万顶到 21.9 万，
        越过模型硬限后请求 400；而 400 的恢复要先压缩、压缩又要把 21.9 万发给同一个 128k 模型
        ⇒ 再 400 ⇒ 该会话此后每轮必失败（永久不可用）。

        这里在转发前做机械裁剪（不依赖 LLM）：
          · 超限时，从最老的 user/assistant 整组丢弃，直到估计 tokens ≤ 限额；
          · 永远保留 system 与最近若干轮；
          · 不切断 assistant(tool_calls) 与其后的 tool 结果（保证请求合法性）。
        模式由 CONTEXT_GUARD_MODE 控制：trim（默认）/ log（只记录不裁剪）/ off。
        """
        mode = os.environ.get("CONTEXT_GUARD_MODE", "trim").lower()
        if mode == "off" or not isinstance(payload, dict):
            return payload, None
        limit = int(os.environ.get("CONTEXT_GUARD_LIMIT", "65000"))
        # 2026-12-05 陈正秋：按模型前缀覆盖硬闸限额（窗口不同的模型不能共用 65000）。
        # 真源：upstreams.json 的 context_guard_limits，形如 {"qwen4": 110000}。
        try:
            for _pfx, _lim in (load().get("context_guard_limits") or {}).items():
                if (model or "").lower().startswith(str(_pfx).lower()):
                    limit = int(_lim)
                    break
        except Exception:
            pass
        before = estimate_prompt_tokens(payload)
        if before <= limit:
            return payload, None

        msgs = payload.get("messages")
        # 2026-12-08 陈正秋：删掉「≤3 条直通」。
        # 事故（35B 质量门 T7）：20 万字单条消息走这条直通 → 引擎静默截断到 ctx → 返回空字符串，
        # 用户看到「空回复」而非错误。少轮/单条超限必须同样裁剪。
        if not isinstance(msgs, list) or not msgs:
            return payload, None

        # A 治源头：单条消息（多为工具结果）超长先截断，保留头部与尾部，中间标注省略。
        # 实测：单条 tool/result 最大 3.3 万 tokens，一轮多条即可顶穿 128k 窗口。
        _cap_chars = int(os.environ.get("CONTEXT_GUARD_MSG_CHARS", "40000"))
        _truncated = 0
        for i, m in enumerate(msgs):
            if not isinstance(m, dict):
                continue
            c = m.get("content")
            if isinstance(c, str) and len(c) > _cap_chars:
                head = c[: int(_cap_chars * 0.7)]
                tail = c[-int(_cap_chars * 0.25):]
                m["content"] = (head + "\n…[截断 %d 字符 · 全文见会话日志]…\n" % (len(c) - _cap_chars) + tail)
                _truncated += 1
            elif isinstance(c, list):
                for part in c:
                    if isinstance(part, dict) and isinstance(part.get("text"), str) and len(part["text"]) > _cap_chars:
                        t = part["text"]
                        part["text"] = t[: int(_cap_chars * 0.7)] + "\n…[截断 %d 字符]…\n" % (len(t) - _cap_chars) + t[-int(_cap_chars * 0.25):]
                        _truncated += 1
        if _truncated:
            slog("context-guard: 截断 %d 条超长消息（单条上限 %d 字符）" % (_truncated, _cap_chars))

        # B 兜底（2026-12-08 陈正秋）：A 之后仍超限，且轮数不够砍（单条超长 / ≤3 条消息）时，
        # 反复对「最长的那条」做 head+tail 收缩，直到装进限额。不这么做就轮到引擎静默截断 → 空回复。
        _shrunk = 0
        while estimate_prompt_tokens({**payload, "messages": msgs}) > limit and _shrunk < 40:
            idx, best = -1, 0
            for i, m in enumerate(msgs):
                if not isinstance(m, dict):
                    continue
                c = m.get("content")
                n = len(c) if isinstance(c, str) else (
                    sum(len(p.get("text") or "") for p in c if isinstance(p, dict)) if isinstance(c, list) else 0)
                if n > best:
                    idx, best = i, n
            if idx < 0 or best < 400:
                break
            m = msgs[idx]
            c = m.get("content")
            if isinstance(c, str):
                m["content"] = (c[: int(len(c) * 0.5)] + "\n…[超限收缩 · 原文 %d 字符]…\n" % len(c)
                                + c[-int(len(c) * 0.2):])
            elif isinstance(c, list):
                for part in c:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        t = part["text"]
                        part["text"] = (t[: int(len(t) * 0.5)] + "\n…[超限收缩]…\n" + t[-int(len(t) * 0.2):])
            _shrunk += 1
        if _shrunk:
            slog("context-guard: 单条/少轮超限，收缩 %d 次（限额 %d tokens）" % (_shrunk, limit))

        kept = list(msgs)
        dropped = 0
        while estimate_prompt_tokens({**payload, "messages": kept}) > limit and len(kept) > 3:
            # 保护前两条（system/user 起始）与最后两条（最近输入）
            cut = None
            for i in range(1, max(1, len(kept) - 2)):
                m = kept[i]
                if not isinstance(m, dict):
                    continue
                role = m.get("role")
                if role in ("user", "assistant"):
                    cut = i
                    break
            if cut is None:
                break
            # 若该 assistant 后面紧跟 tool 结果，一并丢弃，避免孤立 tool 消息
            end = cut + 1
            while end < len(kept) - 2 and isinstance(kept[end], dict) and kept[end].get("role") == "tool":
                end += 1
            del kept[cut:end]
            dropped += (end - cut)

        # 异常救援：仅在「确实要裁剪」且 rescue 开启时，花一次 DeepSeek 换回信息量
        _rescued = False
        if mode != "log" and os.environ.get("CONTEXT_RESCUE", "1") == "1" and dropped > 0:
            _kept_ids = {id(x) for x in kept}
            _dt = []
            for m in msgs:
                if id(m) in _kept_ids or not isinstance(m, dict):
                    continue
                c = m.get("content")
                if isinstance(c, str):
                    _dt.append(str(m.get("role", "?")) + ": " + c)
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            _dt.append(str(m.get("role", "?")) + ": " + part["text"])
                if sum(len(x) for x in _dt) > 100000:
                    break
            if _dt:
                _summary = rescue_summarize("\n\n".join(_dt))
                if _summary:
                    _summary_content = "【历史摘要·异常救援生成·DeepSeek】\n" + _summary
                    # TSK-GRV-0369 治本：原实现 kept.insert(1,{role:system}) 在「首条已是 system」时
                    # 造成 [system,system,...]，Qwen Jinja 模板拒收（System message must be at the
                    # beginning）⇒ 27B 500。修复口径（CTO 定）：
                    #   首条已是 system ⇒ 摘要并入首条 system 的 content（不新增 system）
                    #   首条非 system  ⇒ 摘要 insert 到位置 0（成为唯一首条 system）
                    # 核心约束：开头永不出现连续两条 system。
                    if kept and isinstance(kept[0], dict) and kept[0].get("role") == "system":
                        _existing = kept[0].get("content")
                        if isinstance(_existing, str):
                            kept[0]["content"] = _existing + "\n\n" + _summary_content
                        elif isinstance(_existing, list):
                            kept[0]["content"] = _existing + [{"type": "text", "text": _summary_content}]
                        else:
                            kept[0]["content"] = _summary_content
                    else:
                        kept.insert(0, {"role": "system", "content": _summary_content})
                    _rescued = True

        after = estimate_prompt_tokens({**payload, "messages": kept})
        try:
            with open("/home/cx/dptest/reports/evidence/context-guard.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "model": model,
                                    "before_tokens": before, "after_tokens": after, "limit": limit,
                                    "dropped_messages": dropped, "truncated_messages": _truncated, "mode": mode, "rescued": _rescued}, ensure_ascii=False) + "\n")
        except Exception:
            pass
        if mode == "log":
            slog("context-guard[log]: %d -> 未裁剪（dropped 计划 %d）" % (before, dropped))
            return payload, {"before": before, "after": before, "dropped": 0, "mode": "log"}
        slog("context-guard[trim]: %d -> %d（丢弃 %d 条消息）" % (before, after, dropped))
        return {**payload, "messages": kept}, {"before": before, "after": after, "dropped": dropped, "mode": "trim"}

    # 2026-11-19 总裁令：DeepSeek flash/pro 分 S/M/L 三档，按统计定门限；平常走 S/M，高级任务走 L。
    # 门限来自实测分布（149,732 轮 / 380 会话）：
    #   p50=472  p75=9,587  p90=53,249  p95=77,108  p99=111,778  max=720,480
    #   ⇒ S=16k（覆盖 ~77% 轮次）  M=48k（覆盖 ~89%）  L=128k（覆盖 ~99%）
    # 用法：模型名带后缀 -s / -m / -l（如 deepseek-flash-m），代理去掉后缀转发真名，并按档位设 prompt 预算。
    _TIER_BUDGET = {"s": 16000, "m": 48000, "l": 128000}

    def _apply_tier(self, model):
        """返回 (真实模型名, 预算 tokens 或 None)。非分档名原样返回。"""
        if not model:
            return model, None
        low = model.lower()
        for suf, budget in self._TIER_BUDGET.items():
            if low.endswith("-" + suf):
                return model[: -len(suf) - 1], budget
        return model, None

    def _forward(self, raw, method, _unused_lane, _unused_action):
        cfg = load()
        model = ""
        payload = {}
        if raw:
            try:
                payload = json.loads(raw)
                model = payload.get("model") or ""
            except Exception:
                payload = {}
                model = ""
        # 2026-12-08 陈正秋：取样探测（仅 LLM_PROXY_TRACE 打开时写，不落正文）。
        # 目的：看清 DSH 到上游究竟传了哪些采样/思考字段，不再靠读适配器源码猜。
        if os.environ.get("LLM_PROXY_TRACE") and isinstance(payload, dict) and payload:
            try:
                _keys = ("model", "temperature", "top_p", "top_k", "max_tokens", "max_completion_tokens",
                         "reasoning_effort", "reasoning", "chat_template_kwargs", "chat_template_args",
                         "think", "metadata", "stream", "stream_options", "response_format", "stop")
                rec = {"ts": time.strftime("%F %T"), "path": self.path.split("?", 1)[0],
                       "all_keys": sorted(payload.keys()),
                       "sampling": {k: payload[k] for k in _keys if k in payload},
                       "n_msgs": len(payload.get("messages") or [])}
                with open(os.environ["LLM_PROXY_TRACE"], "a", encoding="utf-8") as _tf:
                    _tf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except Exception:
                pass
        base = pick(model, cfg)
        # 2026-12-06 TSK-GRV-0387：把「这次到底投给谁」固定到本请求上（响应头 + 落盘台账）。
        _upname = upstream_name(base, cfg)
        _fo = ""
        _want = base
        try:
            _want = _pick_raw(model, cfg)
            if (base or "").rstrip("/") != (_want or "").rstrip("/"):
                _fo = "%s->%s" % (upstream_name(_want, cfg), _upname)
        except Exception:
            pass
        self._route = {
            "X-Upstream": _upname,
            "X-Upstream-URL": base,
            "X-Model-Requested": model,
            "X-Failover": _fo,
        }
        path = self.path.split("?", 1)[0]
        # 2026-12-08：35B 也进 lane 层（NVMe 冷层），只是各用各的槽位目录。
        _lane_ctx = lane_ctx_for(base, cfg)
        use_lane = (
            method == "POST"
            and _lane_ctx is not None
            and path in ("/v1/chat/completions", "/chat/completions", "/v1/completions", "/completions", "/completion")
        )
        lane = ""
        lane_action = ""
        t0 = time.time()
        _usage = {}  # 2026-12-08：交替台账用，SSE/非流式都会往里吸 usage

        _guard = None
        _real_model, _tier_budget = self._apply_tier(model)
        if _real_model != model and isinstance(payload, dict):
            payload["model"] = _real_model
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            slog("tier: %s -> %s（预算 %s tokens）" % (model, _real_model, _tier_budget))
        try:
            self._route["X-Model-Served"] = _real_model or model
        except Exception:
            pass
        if isinstance(payload, dict):
            _prev = os.environ.get("CONTEXT_GUARD_LIMIT")
            if _tier_budget:
                os.environ["CONTEXT_GUARD_LIMIT"] = str(int(_tier_budget * 0.65))
            try:
                payload, _guard = self._context_guard(payload, _real_model)
            finally:
                if _tier_budget:
                    if _prev is None:
                        os.environ.pop("CONTEXT_GUARD_LIMIT", None)
                    else:
                        os.environ["CONTEXT_GUARD_LIMIT"] = _prev
            if _guard and _guard.get("mode") == "trim":
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        def do_upstream():
            headers = {"Content-Type": self.headers.get("Content-Type", "application/json")}
            auth = self.headers.get("Authorization")
            if auth:
                headers["Authorization"] = auth
            req = Request(base + self.path, data=raw if method == "POST" else None, headers=headers, method=method)
            # 2026-11-19 TSK-DEL-0364（超时波根因）：DSH 侧 timeoutMs=3600s，代理不应 600s 就切断上游。
            # 27B 单槽 + 5.3万 token prompt ⇒ 单请求 60-150s，叠加排队可超 600s；实测 7 会话同波
            # "Request timed out."（680-685s / 1348-1624s）。改为可配，默认 1800s。
            return urlopen(req, timeout=UPSTREAM_TIMEOUT_SEC)

        # 在途闸（TSK-DEL-0357 会话级公平）：每会话最多 1 在途；跨会话按到达顺序轮转；
        # 总额仍受 MAX_INFLIGHT 约束，超额排队，超时 429（等待上界 = INFLIGHT_WAIT_SEC）。
        gated = False
        # 记 session 键（27B 走 use_lane 做槽位切换；35B 目前只用于交替频率统计）。
        _session_key = session_key_of(self.headers, payload) if isinstance(payload, dict) else "anon"
        _early_sse = False
        _is_stream = isinstance(payload, dict) and bool(payload.get("stream"))
        if use_lane and _is_stream:
            # TSK-DEL-0379：排队前先回 SSE 头 + 心跳注释（标准 API 行为），
            # 避免客户端在排队期间因"无响应"被掐断。
            try:
                self.send_response(200)
                self._route_hdr()
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                sse_comment(self, "open proxy=llm-proxy stage=queued")
                _early_sse = True
            except Exception as e:
                slog("early_sse header failed: %s" % e)
                _early_sse = False
        if use_lane:
            _session_key = session_key_of(self.headers, payload)
            _hb_stop = None
            if _early_sse:
                _hb_stop = threading.Event()

                def _hb_loop():
                    _n = 0
                    while not _hb_stop.wait(SSE_HEARTBEAT_SEC):
                        _n += 1
                        try:
                            sse_comment(self, "queued waited=%ds inflight=%d/%d"
                                        % (int(_n * SSE_HEARTBEAT_SEC), INFLIGHT_STATE["inflight"], MAX_INFLIGHT))
                        except Exception:
                            return
                threading.Thread(target=_hb_loop, daemon=True).start()
            _ok, _waited = acquire_inflight(_session_key)
            if _hb_stop is not None:
                _hb_stop.set()
            if not _ok:
                if _early_sse:
                    try:
                        sse_event(self, "error", {"error": {
                            "message": "上游繁忙：在途 %d/%d，排队超时。稍后重试。" % (INFLIGHT_STATE["inflight"], MAX_INFLIGHT),
                            "type": "busy", "session": _session_key, "waited_sec": round(_waited, 1)}})
                        sse_end(self)
                    except Exception:
                        pass
                    note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": 429,
                          "ms": int((time.time() - t0) * 1000), "tok_s": "", "lane": "",
                          "lane_action": "early_sse_inflight_full"})
                    return
                self._json(429, {"error": {
                    "message": "上游繁忙：在途 %d/%d，排队超时。稍后重试。"
                               % (INFLIGHT_STATE["inflight"], MAX_INFLIGHT),
                    "type": "busy", "inflight": INFLIGHT_STATE["inflight"],
                    "max_inflight": MAX_INFLIGHT, "session": _session_key,
                    "waited_sec": round(_waited, 1)}})
                note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": 429,
                      "ms": int((time.time() - t0) * 1000), "tok_s": "", "lane": "",
                      "lane_action": "inflight_full"})
                return
            gated = True
            if _waited > 0.5:
                slog("fair_wait session=%s waited=%.1fs inflight=%d/%d waiting=%d"
                     % (_session_key, _waited, INFLIGHT_STATE["inflight"], MAX_INFLIGHT,
                        INFLIGHT_STATE["waiting"]))

        try:
            if use_lane:
                with LANE_LOCK:
                    lane, lane_src = lane_id_from_request(self.headers, payload)
                    # 35B 优先用 body.metadata.session_id 当槽位键：DSH 每次请求都带，
                    # 同一会话的槽位文件才不会被内容指纹漂移拆成多份（27B 那套指纹保留做兜底）。
                    if _lane_ctx is LANE_CTX["35b"]:
                        _sk = session_key_of(self.headers, payload)
                        if _sk[:2] in ("s:", "h:"):
                            lane, lane_src = sanitize_lane(_sk.replace(":", "-")), "session"
                    slog("request lane_id=%s src=%s model=%s" % (lane, lane_src, model))
                    try:
                        lane_action = switch_lane(lane, payload, ctx=_lane_ctx)
                    except Exception as e:
                        lane_action = "switch_err:%s" % e

                    # 2026-11-20 一次性对账日志（总裁批）：把「哪条请求 / 哪个 lane /
                    # 是否 cold」打成一行，带毫秒时间戳，方便和 DSH 的 usage 逐条对齐。
                    # 只打印，不参与任何判断。
                    try:
                        _act = "cold" if lane_action.startswith("cold") else (
                            "restore" if "restore" in lane_action else lane_action)
                        _code = ""
                        _m = re.search(r"restore:[^:]+:(\d+)", lane_action)
                        if _m:
                            _code = _m.group(1)
                        REQLOG_SEQ[0] += 1
                        # A 方案：逐条消息指纹 + 与上次的分叉点（只读，不影响判断）
                        _msgs = payload.get("messages") if isinstance(payload.get("messages"), list) else []
                        _sig = _msg_sig(_msgs)
                        _div = _msg_divergence(lane, _msgs, _sig)
                        LANE_SIG[lane] = _sig
                        print("REQLOG " + json.dumps({
                            "rid": REQLOG_SEQ[0],
                            "ts": int(time.time() * 1000),
                            "lane": lane,
                            "src": lane_src,
                            "act": _act,
                            "code": _code,
                            "model": model,
                            "est": estimate_prompt_tokens(payload),
                            "nmsg": len(payload.get("messages") or []) if isinstance(payload.get("messages"), list) else 0,
                            "ua": (self.headers.get("User-Agent") or "")[:40],
                            "sig_n": len(_sig),
                            "div": _div[0],
                            "div_role": _div[1],
                            "div_head": _div[2],
                            "sig_tail": _sig[-4:],
                        }, ensure_ascii=False), flush=True)
                    except Exception:
                        pass
                    try:
                        resp = do_upstream()
                    except HTTPError as e:
                        body = e.read()
                        ctype = e.headers.get("Content-Type", "application/json")
                        if _early_sse:
                            try:
                                sse_event(self, "error", {"error": {"message": "upstream HTTP %d" % e.code,
                                                                     "type": "upstream_http_error", "status": e.code}})
                                sse_end(self)
                            except Exception:
                                pass
                            note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": e.code, "ms": int((time.time() - t0) * 1000), "tok_s": "", "lane": lane, "lane_action": lane_action + "|early_sse_http_err"})
                            return
                        self.send_response(e.code)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": e.code, "ms": int((time.time() - t0) * 1000), "tok_s": "", "lane": lane, "lane_action": lane_action})
                        return
                    except URLError as e:
                        log_upstream_down(self, base, e, path, model, t0, lane=lane)
                        if _early_sse:
                            try:
                                sse_event(self, "error", {"error": {"message": "upstream down %s (%s)" % (base, e.reason),
                                                                     "type": "upstream_down"}})
                                sse_end(self)
                            except Exception:
                                pass
                            note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": 503, "ms": int((time.time() - t0) * 1000), "tok_s": "", "lane": lane, "lane_action": lane_action + "|early_sse_upstream_down"})
                            return
                        self._json(503, {"error": {"message": "upstream down %s (%s)" % (base, e.reason), "type": "upstream_down"}})
                        note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": 503, "ms": int((time.time() - t0) * 1000), "tok_s": "", "lane": lane, "lane_action": lane_action})
                        return
                    ctype = resp.headers.get("Content-Type", "application/json")
                    if not _early_sse:
                        self.send_response(resp.status)
                        self._route_hdr()
                        self.send_header("Content-Type", ctype)
                    if "text/event-stream" in ctype:
                        if not _early_sse:
                            self.send_header("Cache-Control", "no-cache")
                            self.send_header("Transfer-Encoding", "chunked")
                            self.end_headers()
                        gone = pipe_sse(self, resp, lane=lane, model=model, t0=t0, usage_out=_usage)
                        if gone:
                            lane_action = (lane_action + "|client_gone_upstream_closed") if lane_action else "client_gone_upstream_closed"
                            note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": 499, "ms": int((time.time() - t0) * 1000), "tok_s": "stream_cancel", "lane": lane, "lane_action": lane_action})
                            return
                        try:
                            save_info = save_lane(lane, ctx=_lane_ctx)
                            lane_action = (lane_action + "|" + save_info) if lane_action else save_info
                        except Exception as e:
                            lane_action = (lane_action + "|save_err:%s" % e)
                        note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": resp.status, "ms": int((time.time() - t0) * 1000), "tok_s": "stream", "lane": lane, "lane_action": lane_action})
                        return
                    body = resp.read()
                    if _early_sse:
                        try:
                            sse_event(self, "error", {"error": {"message": "upstream returned non-SSE for stream request",
                                                                 "type": "upstream_non_sse", "status": resp.status,
                                                                 "body_head": body[:200].decode("utf-8", "ignore")}})
                            sse_end(self)
                        except Exception:
                            pass
                        try:
                            save_info = save_lane(lane, ctx=_lane_ctx)
                        except Exception:
                            save_info = ""
                        note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": resp.status, "ms": int((time.time() - t0) * 1000), "tok_s": "non_sse", "lane": lane, "lane_action": lane_action + "|early_sse_non_sse"})
                        return
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    try:
                        _absorb_usage(_usage, _usage_from_obj(json.loads(body)))
                    except Exception:
                        pass
                    try:
                        save_info = save_lane(lane, ctx=_lane_ctx)
                        lane_action = (lane_action + "|" + save_info) if lane_action else save_info
                    except Exception as e:
                        lane_action = (lane_action + "|save_err:%s" % e)
                    note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": resp.status, "ms": int((time.time() - t0) * 1000), "tok_s": timings_of(body), "lane": lane, "lane_action": lane_action})
                    return

            # non-lane path
            try:
                resp = do_upstream()
            except HTTPError as e:
                body = e.read()
                ctype = e.headers.get("Content-Type", "application/json")
                self.send_response(e.code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": e.code, "ms": int((time.time() - t0) * 1000), "tok_s": ""})
                return
            except URLError as e:
                log_upstream_down(self, base, e, path, model, t0)
                self._json(503, {"error": {"message": "upstream down %s (%s)" % (base, e.reason), "type": "upstream_down"}})
                note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": 503, "ms": int((time.time() - t0) * 1000), "tok_s": ""})
                return
            ctype = resp.headers.get("Content-Type", "application/json")
            self.send_response(resp.status)
            self._route_hdr()
            self.send_header("Content-Type", ctype)
            if "text/event-stream" in ctype:
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                gone = pipe_sse(self, resp, lane=lane, model=model, t0=t0, usage_out=_usage)
                if gone:
                    note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": 499, "ms": int((time.time() - t0) * 1000), "tok_s": "stream_cancel"})
                    return
                note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": resp.status, "ms": int((time.time() - t0) * 1000), "tok_s": "stream"})
                return
            body = resp.read()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            try:
                _absorb_usage(_usage, _usage_from_obj(json.loads(body)))
            except Exception:
                pass
            note({"ts": time.strftime("%H:%M:%S"), "path": path, "model": model, "status": resp.status, "ms": int((time.time() - t0) * 1000), "tok_s": timings_of(body)})
        except Exception as e:
            if locals().get("_early_sse"):
                try:
                    sse_event(self, "error", {"error": {"message": str(e), "type": "proxy_error"}})
                    sse_end(self)
                except Exception:
                    pass
            else:
                self._json(500, {"error": {"message": str(e), "type": "proxy_error"}})
        finally:
            if gated:
                release_inflight(_session_key)
            # 2026-11-19 TSK-DEL-0364：慢请求可见化（>300s 打 WARN，含 model/在途/等待秒数）
            try:
                _ms = int((time.time() - t0) * 1000)
                if _ms > 300000:
                    slog("WARN slow_request model=%s path=%s ms=%d inflight=%d waiting=%d lane=%s"
                         % (model, path, _ms, INFLIGHT_STATE["inflight"],
                            INFLIGHT_STATE["waiting"], lane))
            except Exception:
                pass
            # 2026-12-06 TSK-GRV-0387：每请求一行选路台账（append-only，重启不丢）。
            # 覆盖所有出口：正常 200、429 排队、upstream down、代理异常、客户端断流。
            # 2026-12-08 陈正秋：补 session_id / 估算 prompt / 上游 usage，量交替频率用。
            try:
                _body = locals().get("body")
                _sid = None
                try:
                    _sid = ((payload or {}).get("metadata") or {}).get("session_id")
                except Exception:
                    _sid = None
                _row = {
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "model_req": model,
                    "model_served": _real_model or model,
                    "upstream": _upname,
                    "base": base,
                    "want": _want,
                    "failover": _fo,
                    "path": path,
                    "status": getattr(locals().get("resp"), "status", None),
                    "ms": int((time.time() - t0) * 1000),
                    "stream": bool(locals().get("_is_stream")),
                    "gated": bool(locals().get("gated")),
                    "lane": lane,
                    "lane_action": lane_action,
                    "content_len": len(_body) if isinstance(_body, (bytes, bytearray)) else None,
                    "guard_trim": (_guard or {}).get("mode") if isinstance(locals().get("_guard"), dict) else None,
                    "session_id": _sid,
                    "session_key": locals().get("_session_key") or None,
                    "est_prompt": estimate_prompt_tokens(payload) if isinstance(payload, dict) else None,
                }
                _u = locals().get("_usage") or {}
                if isinstance(_u, dict):
                    for _k in ("prompt_tokens", "completion_tokens", "total_tokens",
                               "cached_tokens", "prompt_tok_s", "completion_tok_s"):
                        if _u.get(_k) is not None:
                            _row[_k] = _u[_k]
                    # 估算实际新评估量：prompt - cached（有两侧才算）
                    if _u.get("prompt_tokens") is not None and _u.get("cached_tokens") is not None:
                        try:
                            _row["eval_tokens"] = max(0, int(_u["prompt_tokens"]) - int(_u["cached_tokens"]))
                        except Exception:
                            pass
                route_log(_row)
            except Exception:
                pass


def main():
    os.makedirs(LANE_DIR, exist_ok=True)
    # 2026-12-08：冷层目录按上游分开建（27B / 35B 槽位文件互不兼容，混放会 400 invalid slot save file）
    for _name, _c in LANE_CTX.items():
        try:
            os.makedirs(_c["dir"], exist_ok=True)
        except Exception as _e:
            slog("lane dir init failed %s: %s" % (_name, _e))
    # 上次崩在 slot_save 中途会留下 <lane>.bin.new 半截文件，启动清掉（正式文件没被动过）
    for _name, _c in LANE_CTX.items():
        try:
            for _f in os.listdir(_c["dir"]):
                if _f.endswith(".bin.new"):
                    os.remove(os.path.join(_c["dir"], _f))
                    slog("lane 清理半截快照 %s/%s" % (_name, _f))
        except Exception as _e:
            slog("lane dir clean failed %s: %s" % (_name, _e))
    slog("lane ctx: " + ", ".join("%s=%s(%s)" % (_k, _v["base"], _v["dir"]) for _k, _v in LANE_CTX.items()))
    try:
        _t = threading.Thread(target=lane_epoch_watch, name="lane-epoch-watch", daemon=True)
        _t.start()
        slog("lane epoch watch 已启动（%ss）" % os.environ.get("LANE_WATCH_SEC", "5"))
    except Exception as _e:
        slog("lane epoch watch 启动失败: %s" % _e)
    cfg = load()
    host, port = cfg.get("listen", "127.0.0.1:8310").rsplit(":", 1)
    ThreadingHTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
