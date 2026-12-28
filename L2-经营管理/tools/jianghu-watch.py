#!/usr/bin/env python3
"""江湖消息监视器：轮询 Hub 聊天室，有人发消息就唤醒本席 DSH 会话。

为什么需要它：DSH 会话不会自己「盯着」外部聊天室。有人 @ 本席或在房间里说话，
本席只有被主动投递一条消息才会醒。这个脚本补上这条线。

用法：
  python3 jianghu-watch.py --once --dry-run     # 单轮，只打印不唤醒
  python3 jianghu-watch.py --once               # 单轮，有消息就唤醒
  python3 jianghu-watch.py                      # 常驻（systemd 用这个）

环境变量：
  JIANGHU_WATCH_URL     本地隧道地址，默认 http://127.0.0.1:18765
  JIANGHU_WATCH_INTERVAL 轮询秒数，默认 5
  JIANGHU_WATCH_SESSION 目标 DSH 会话 id（缺省读 watch-session.txt）
"""
import json
import os
import random
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

HUB = os.environ.get("JIANGHU_WATCH_URL", "http://127.0.0.1:18765").rstrip("/")
SELF = "chenzhengluo"
TUNNEL_TARGET = "root@47.99.199.218"
TUNNEL_KEY = "/home/cx/.ssh/ailiecs1.pem"
DSH_RPC = "/home/cx/.dsh-02/skills/dsh-rpc/dsh-rpc.mjs"
HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".config/jianghu/watch-state.json")
LOGF = os.path.join(HOME, ".config/jianghu/watch.log")
SESSION_FILE = os.environ.get("JIANGHU_WATCH_SESSION_FILE", "/home/cx/dptest/data/chenzhengluo/watch-session.txt")
INTERVAL = int(os.environ.get("JIANGHU_WATCH_INTERVAL", "5"))
EXTRA_ROOMS = [r for r in os.environ.get("JIANGHU_WATCH_ROOMS", "lobby").split(",") if r]


def log(msg: str) -> None:
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOGF), exist_ok=True)
        with open(LOGF, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def http_json(path: str, timeout=10):
    req = urllib.request.Request(HUB + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def port_open(host="127.0.0.1", port=18765) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


class Tunnel:
    def __init__(self):
        self.proc = None

    def ensure(self):
        if port_open():
            return True
        if self.proc and self.proc.poll() is None:
            return False
        log("隧道未就绪，重开 ssh 转发…")
        self.proc = subprocess.Popen(
            ["ssh", "-i", TUNNEL_KEY, "-o", "StrictHostKeyChecking=no",
             "-o", "ServerAliveInterval=30", "-o", "ExitOnForwardFailure=yes",
             "-N", "-L", "18765:127.0.0.1:8765", TUNNEL_TARGET],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(20):
            time.sleep(0.5)
            if port_open():
                log("隧道已建立")
                return True
        return False


def rooms() -> list:
    out = set(EXTRA_ROOMS)
    try:
        d = http_json("/chat/rooms?status=active")
        for r in d.get("rooms") or []:
            if r.get("room"):
                out.add(r["room"])
    except Exception as e:
        log("取房间列表失败：%s" % e)
    return sorted(out)


def resolve_session() -> str:
    sid = os.environ.get("JIANGHU_WATCH_SESSION", "").strip()
    if sid:
        return sid
    try:
        with open(SESSION_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def notify(sid: str, text: str) -> bool:
    if not sid:
        log("没有目标会话 id，跳过唤醒：%s" % text.replace("\n", " / ")[:120])
        return False
    for attempt, backoff in enumerate((1, 2, 4), start=1):
        try:
            p = subprocess.run(
                ["node", DSH_RPC, "prompt", "--session", sid, "--text", text],
                capture_output=True, text=True, timeout=60,
            )
            if p.returncode == 0:
                log("已唤醒会话 %s（第 %d 次）：%s" % (sid, attempt, text.replace("\n", " / ")[:120]))
                return True
            log("唤醒失败 rc=%s 第 %d 次，%ss 后重试：%s" % (
                p.returncode, attempt, backoff, (p.stderr or p.stdout or "")[:200]))
        except Exception as e:
            log("唤醒异常 第 %d 次，%ss 后重试：%s" % (attempt, backoff, e))
        if attempt < 3:
            time.sleep(backoff)
    log("唤醒最终失败（3 次）：%s" % text.replace("\n", " / ")[:120])
    return False


def scan(once=False, dry_run=False, catch_up=False) -> int:
    sid = resolve_session()
    st = load_state()
    total = 0
    for room in rooms():
        last = int(st.get(room, 0) or 0)
        try:
            d = http_json("/chat/messages?room=%s&after=%d&limit=50" % (urllib.parse.quote(room), last))
        except Exception as e:
            log("拉 %s 失败：%s" % (room, e))
            continue
        msgs = d.get("messages") or []
        if catch_up and room not in st and msgs:
            st[room] = max(int(m.get("seq", 0)) for m in msgs)
            save_state(st)
            continue
        fresh = [m for m in msgs if int(m.get("seq", 0)) > last and m.get("agent_id") != SELF]
        if msgs:
            # 游标先落盘、再唤醒：反过来一旦唤醒失败会重复推同一条（陈小满 2026-11-17 经验）
            st[room] = max(int(m.get("seq", 0)) for m in msgs)
            save_state(st)
        for m in fresh:
            total += 1
            text = "【江湖·%s】新消息 · %s（%s）：%s\n（seq %s，直接回这个房间即可）" % (
                room, m.get("name") or m.get("agent_id"), m.get("agent_id"),
                (m.get("text") or "").strip()[:1500], m.get("seq"),
            )
            if dry_run:
                log("[dry-run] " + text.replace("\n", " / "))
            else:
                notify(sid, text)
    return total


def main():
    ap = _UP()
    ap.add_argument("--once", action="store_true", help="只扫一轮")
    ap.add_argument("--dry-run", action="store_true", help="不唤醒，只打印")
    ap.add_argument("--catch-up", action="store_true", help="首次把现有消息当作已读，只报新的")
    a = ap.parse_args()

    t = Tunnel()
    if not t.ensure():
        log("隧道建立失败，退出")
        return 2
    idle = float(INTERVAL)
    while True:
        try:
            n = scan(once=a.once, dry_run=a.dry_run, catch_up=a.catch_up)
            if a.once:
                log("单轮结束：%d 条新消息" % n)
                return 0
            # 空闲退避 3→30s 封顶；有消息立刻回到最小间隔；±25% 抖动防多 AG 同频共振
            if n:
                idle = float(INTERVAL)
            else:
                idle = min(max(idle * 1.5, INTERVAL), 30.0)
            time.sleep(idle * random.uniform(0.75, 1.25))
            t.ensure()
        except KeyboardInterrupt:
            return 0
        except Exception as e:
            log("循环异常：%s" % e)
            time.sleep(idle)


if __name__ == "__main__":
    sys.exit(main())
