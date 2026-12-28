#!/usr/bin/env python3
"""health-probe.py —— 小时级健康探针（零 token，纯机械）。

TSK-GRV-20261151。2026-11-11 事故产物：Main 连续 11 天每小时被假警报唤醒、86% 空转，
全程无人发现。本探针把「主会话是否在空转」「模型/网关是否健康」变成可机械计算的数字，
只在异常时唤醒 VP，全绿静默。

覆盖：
  A 活跃会话：空转率 / 重复消息 / 产出比 / 悬空 turn
  B QW27B    ：ollama 可响应 + llama-8093 存活
  C CS SDK   ：45202 / 45203 健康 + 近 1h 服务端错误数
  D 计数器   ：.last-pickup 是否卡死 + patrol delta 是否重复

用法：
  python3 tools/health-probe.py            # 人类可读
  python3 tools/health-probe.py --json     # 机器可读（写 reports/monitor/latest.json）
退出码：0 全绿 / 1 有异常 / 2 探针自身故障
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

HOME = pathlib.Path.home()
SESSIONS = HOME / ".dsh-02" / "sessions"
REPORTS = pathlib.Path("/home/cx/dptest/reports")
MONITOR = REPORTS / "monitor"
PICKUP = pathlib.Path("/home/cx/dptest/reviews-site/data/.last-pickup")
BOOKS = {
    "ann": "/home/cx/dptest/reviews-site/data/annotations.jsonl",
    "rep": "/home/cx/dptest/reviews-site/data/replies.jsonl",
    "cl": "/home/cx/dptest/reviews-site/data/closes.jsonl",
    "verd": "/home/cx/dptest/reviews-site/data/verdicts.log.jsonl",
}
PATROL_DELTA = REPORTS / "patrol-delta.jsonl"
# 2026-11-28 陈小九：这里原本写死 "f38ab9e2"（11-19 换代前的 VP，已归档）。
# 写死会话 ID 本身就违反「编制表是唯一真源」——换代一次就要改代码一次，
# 漏改就把已归档会话叫起来（112MB 日志整份读进内存 → DSH 堆 7GB → 整机 OOM）。
# 改为按 config/dispatch/roster.json 里 seat=vp 的 session_id 现算。
def _roster_seat_short(seat):
    """按编制表取某席位的会话短 ID（8 位）。编制表是唯一真源。"""
    try:
        _d = json.load(open("/home/cx/dptest/config/dispatch/roster.json", encoding="utf-8"))
        for _a in _d.get("ags", []):
            if (_a.get("seat") or "") == seat and _a.get("session_id"):
                return (_a.get("session_id") or "").replace("session-", "")[:8]
    except Exception:  # noqa: BLE001
        pass
    return None


VP_SESSION_SHORT = _roster_seat_short("vp") or ""   # 编制表缺失时为空，下方判定会跳过


def _roster_whitelist():
    """编制白名单：config/dispatch/roster.json 的 session_id 前缀。
    用于「陈旧但仍在编」的会话也要扫（见 probe_sessions 的 bug 修复）。"""
    try:
        d = json.load(open("/home/cx/dptest/config/dispatch/roster.json", encoding="utf-8"))
        return {(a.get("session_id") or "").replace("session-", "")[:8]
                for a in d.get("ags", []) if a.get("session_id")}
    except Exception:  # noqa: BLE001
        return {VP_SESSION_SHORT} if VP_SESSION_SHORT else set()


def wakes_dropped(minutes=15):
    """近 N 分钟小脑是否把 wake 丢进 PP 没发 Main（cerebellum.log 的 normal-mode 行）。
    出现「N wake_msgs 路由到 PP」= wake 产生了但没送达 = 饿死的直接证据。
    2026-11-12 教训：health-probe 只扫近 1h 改过的会话，Main 饿死时文件长期不写被排除，
    于是定时巡检看不到它。此处补「饿死」判定 + 扫描窗口修复。"""
    import re as _re
    p = REPORTS / "cerebellum.log"
    if not p.exists():
        return False
    cutoff = time.time() - minutes * 60
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 65536))
            tail = f.read()
    except Exception:  # noqa: BLE001
        return False
    for line in tail.decode("utf-8", "replace").replace("\x00", "").splitlines():
        m = _re.search(r"(\d+)\s+wake_msgs", line)
        if not m or int(m.group(1)) <= 0:
            continue
        tm = _re.search(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", line)
        if not tm:
            continue
        try:
            import datetime as _dt
            t = _dt.datetime.strptime(tm.group(1), "%Y-%m-%dT%H:%M:%S").timestamp()
        except Exception:  # noqa: BLE001
            continue
        if t >= cutoff:
            return True
    return False

# ---------- 阈值（异常线） ----------
TH = {
    "idle_ratio": 0.80,      # 空转率 > 80%
    "min_productive": 0.30,  # 有动作的 turn 里，产生交付物的比例 < 30% 视为"光查不干"
    "min_turns": 5,          # 样本不足不判
    "repeat_msg": 5,         # 同一句话出现 > 5 次
    "io_ratio": 100.0,       # input/output > 100:1
    "dangling_min": 30,      # turn/start 无 end 超过 30 分钟
    "sdk_error_rate": 0.10,  # CS SDK 近 1h 错误率 > 10%
    "pickup_stuck": 3,       # delta 连续 3 次相同 = 水位卡死
    "llm_stall_min": 30,     # 最后成功 LLM 调用距今 > 30 分钟 = 可能卡死
    "ctx_overflow_1h": 3,    # 近 1 小时 context overflow > 3 次 = 上下文撑爆
    "compact_1h": 3,         # 近 1 小时自动压缩（checkpoint）> 3 次：上下文在反复撑爆（TSK-DEC-0779=A）
}

WINDOW_SEC = 3600            # 会话统计窗口：最近 1 小时
# 「真干活」的工具：产生交付物。其余（read/grep/glob/mem_search/session_inbox）只是查证。
PRODUCTIVE_TOOLS = {"write", "edit", "session_send", "session_ack",
                    "memory_write", "task_register", "spawn_teammate",
                    "team_task_create", "team_task_update"}
# bash 里出现这些关键字才算生产性
PRODUCTIVE_BASH_HINTS = ("git commit", "task-register", "task-update", "mem-write",
                         "> reports/", "> data/", ">> reports/", ">> data/",
                         "tee reports/", "sed -i", "cp ", "mv ")
REPEAT_WINDOW_SEC = 900      # 重复消息只看最近 15 分钟（修复后立刻反映，不被历史残留误报）
TAIL_BYTES = 15 * 1024 * 1024  # 每个会话只解压尾部 15MB


def now_ms() -> int:
    return int(time.time() * 1000)


def http_json(url: str, timeout: float = 4.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.load(r), None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def http_ok(url: str, timeout: float = 4.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200, None
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


# ---------------- A. 会话 ----------------
# 自动压缩（context checkpoint）注入消息的横幅前缀。这不是「内容」：
#   DSH 每次压缩都会往会话里灌一条「This is an automatically generated checkpoint …」，
#   老指纹把它的首行当消息文本 ⇒ 会话压缩得越勤，「同一条消息重复 N 次」就越大。
# 2026-11-30 TSK-DEC-0779=A（总裁裁定）：剔除横幅前缀、改报「压缩次数」，不许关判据。
CHECKPOINT_BANNER_PREFIXES = (
    "This is an automatically generated checkpoint",
    "This is an automatically generated checkpoint.",
    "自动生成的检查点",
    "这是自动生成的检查点",
)


def is_checkpoint_banner(x):
    """是不是 DSH 自动压缩注入的 checkpoint 横幅消息（只看首行）。

    只认**首行**：正文里引用横幅（比如分析日志时贴了一段）不算压缩事件，
    否则会话越爱分析横幅，「压缩次数」就越大 —— 那又是同一个错（把内容当噪声）。
    """
    if not isinstance(x, str):
        return False
    for ln in x.splitlines():
        s = ln.strip()
        if not s:
            continue
        return any(s.startswith(p) for p in CHECKPOINT_BANNER_PREFIXES)
    return False


COMPACT_SUMMARY_HEADS = ("## Primary Request and Intent", "## 主要请求与意图")
COMPACT_TAGS = ("<compacted-summary>", "</compacted-summary>")


def is_compaction_summary(x, t, banner_ts):
    """整篇压缩摘要体：与横幅同一毫秒落盘的长文，或（横幅缺失时）带标准小标题的长文。

    实测（2026-11-30 20:3x，会话 81aa8cef）：一次压缩 = 1 条 321 字节横幅 + 1 条 2~3 万字节摘要，
    两条 user/message 的 `time` 完全相同（Δ=0ms）。只跳横幅 ⇒ 摘要体被当成普通消息，
    因为它的首行恒为「## Primary Request and Intent」，于是被判「同一消息重复 6 次」——
    同一个误报换了张脸回来。
    """
    if not isinstance(x, str):
        return False
    s = x.strip()
    if s in COMPACT_TAGS:             # ③ 闭合/开启标记独占一条
        return True
    if len(s) < 1000:                 # 短消息不可能是摘要正文
        return False
    if t and t in banner_ts:          # ② 与横幅同刻 ⇒ 同一次压缩
        return True
    first = next((ln.strip() for ln in s.splitlines() if ln.strip()), "")
    return any(first.startswith(h) for h in COMPACT_SUMMARY_HEADS)


def msg_fingerprint(x):
    """消息指纹 —— 用来判「同一条消息重复 N 次」。

    ★ 2026-11-28 18:2x（陈小九-VP 940）：
      上一版指纹取 `x.split("\n")[0][:60]`，而 ag-chat 投递的消息**第一行是自动抬头**：
        【发件人：陈正飞（dev）（chenzhengfei·开发席）｜ag=chenzhengfei｜ch…
      于是同一个发件人发的 N 条**不同**消息，第一行全同 ⇒ 被数成「同一条消息重复 N 次」。
      实测：f610f467 里不同正文 36 条，告警说「重复 6 次」；90069e51/4ba92647/cb095707 也各 4 条——
      **每一只活跃通信的会话都在「重复」**，这不是谁的问题，是指纹取错了位置。

    判据（VP 940）：指纹必须取「自动抬头之后的内容」。
    反例形状与 885 正好反向：885 是一个物多个名，940 是多个物共用一个名。

    ★ 2026-11-30（TSK-DEC-0779=A，总裁裁定）：
      同一形状的第二处 —— DSH 自动压缩横幅「This is an automatically generated checkpoint …
      condensing an earlier span of the conversation …」被当成消息首行 ⇒
      统计的其实是**压缩次数**，不是消息重复。处置同样分两刀：
        ① 指纹剔除横幅前缀（本函数）；
        ② 压缩次数单独计数、单独告警（scan_session 的 compact_1h，带阈值+本次值+分母），
           **不许**用「静音白名单」或「抬阈值」把这条判据关掉（B/C 方案已被否）。
    """
    if not isinstance(x, str):
        return ""
    lines = [ln.strip() for ln in x.splitlines()]
    keep = []
    for ln in lines:
        if not ln:
            continue
        # ag-chat 自动抬头（发件人行 + 回执行）：**不是内容**
        if ln.startswith("【发件人："):
            continue
        if ln.startswith("回执请用 tools/ag-chat.py") or "本行由 ag-chat 自动加" in ln:
            continue
        # DSH 自动压缩横幅：同样不是内容（内容在横幅之后的正文里）
        if any(ln.startswith(p) for p in CHECKPOINT_BANNER_PREFIXES):
            continue
        keep.append(ln)
    if not keep:
        return ""
    return keep[0][:60]


def scan_session(path: pathlib.Path, lo_ms: int):
    """解压尾部并统计最近 1 小时的事件。返回统计 dict。
    重复消息单独用 15 分钟窗口：避免"修好了但窗口里还有历史残留"导致误报。"""
    try:
        proc = subprocess.run(
            f"zstd -dc '{path}' | tail -c {TAIL_BYTES}",
            shell=True, capture_output=True, timeout=90,
        )
        text = proc.stdout.decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}

    turns = 0
    turns_with_tool = 0
    patrol_turns = set()     # 由小脑/巡检唤醒触发的 turn（这类查完没变化即结束，不算「光查不干」）
    open_turns = {}          # turn -> 起始 ms
    msg_count = {}           # 文本 -> 次数（仅最近 REPEAT_WINDOW_SEC）
    rep_lo_ms = lo_ms + (WINDOW_SEC - REPEAT_WINDOW_SEC) * 1000
    prod_kinds = {}
    last_llm_ok = 0        # 最后一次成功 assistant/message 的时间
    last_turn_start = 0    # 最后一次 turn/start（正在跑就不算卡死）
    last_turn_end_kind = None  # 最后一次 turn/end 的 kind（error=可能卡死；completed=干净空闲）
    last_llm_err = 0       # 最后一次 LLM 失败的时间
    ctx_overflow = 0       # 1h 内 context overflow 次数
    compact_1h = 0         # 1h 内自动压缩（checkpoint banner）次数（TSK-DEC-0779=A）
    compact_times = []     # 压缩发生的窗口内时刻（ms）
    compact_ts = set()     # 已计过数的压缩时刻（ms），用于识别同一批的摘要体
    llm_calls_1h = 0       # 1h 内 assistant/message 条数（overflow 的分母）
    msg_total_1h = 0       # 1h 内非压缩件 user/message 条数（压缩率的分母；横幅/摘要体/闭合标签三类均不计）
    err_samples = []
    inp = out = 0
    has_usage = False
    cur = None

    for line in text.splitlines():
        if not line.startswith("{"):
            continue
        _t = None
        _m = __import__("re").search(r'"time":(\d{13})', line)
        if _m:
            _t = int(_m.group(1))
        # 只认真正的溢出错误事件（turn/end reason=error + code/message 命中），
        # 不认推理/消息正文里随口提到「context overflow」这几个字（2026-11-12 误报修复）
        _low = line.lower()
        if ('"turn/end"' in line and _t and _t >= lo_ms
                and ("overflow" in _low or "pi-ai detected" in _low)):
            try:
                _o = json.loads(line)
                _r = ((_o.get("data") or {}).get("reason") or {})
                _err = _r.get("error") or {}
                _msg = str(_err.get("message") or "").lower()
                if _r.get("kind") == "error" and (
                        str(_err.get("code") or "") == "CONTEXT_WINDOW_EXCEEDED"
                        or "overflow" in _msg or "pi-ai detected" in _msg):
                    ctx_overflow += 1
                    if len(err_samples) < 3:
                        err_samples.append(str(_err.get("message") or "context overflow")[:90])
                    last_llm_err = max(last_llm_err, _t)
            except Exception:  # noqa: BLE001
                pass
        try:
            e = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        t = e.get("time") or 0
        ty = e.get("type")
        d = e.get("data") or {}
        if t and t < lo_ms and ty not in ("turn/end", "tool/call"):
            # 早于窗口的事件仍要用于推断悬空 turn 的起点，这里只跳过内容统计
            pass
        if ty == "turn/start":
            cur = d.get("turn")
            if t: last_turn_start = max(last_turn_start, t)
            if t and t >= lo_ms:
                turns += 1
                open_turns[cur] = t
        elif ty == "turn/end":
            open_turns.pop(d.get("turn"), None)
            _r = d.get("reason") or {}
            if _r.get("kind"):
                last_turn_end_kind = _r.get("kind")
            cur = None
        elif ty == "tool/call":
            # 只在窗口内、且属于当前 turn 时记账；否则会把 1h 前的 turn 计入，
            # 导致 turns_with_tool > turns、空转率变成负数。
            if cur is not None and t and t >= lo_ms:
                msg_count.setdefault(f"__tool_turn_{cur}", 0)
                msg_count[f"__tool_turn_{cur}"] += 1
                nm = d.get("name") or ""
                args = str(d.get("arguments") or "")
                prod = nm in PRODUCTIVE_TOOLS or (
                    nm == "bash" and any(h in args for h in PRODUCTIVE_BASH_HINTS))
                if prod:
                    msg_count.setdefault(f"__prod_turn_{cur}", 0)
                    msg_count[f"__prod_turn_{cur}"] += 1
                    prod_kinds[nm] = prod_kinds.get(nm, 0) + 1
        elif ty in ("user/message", "agent/inbox/spliced"):
            texts = []
            if ty == "user/message":
                # 2026-11-12 修：v4 会话里正文在 data.content（不是 data.message.content），
                # 原来只读 message.content ⇒ 永远取到空，重复统计/巡检识别全部失效。
                m = d.get("message") or {}
                content = d.get("content") or m.get("content") or []
                texts = [c.get("text", "") for c in content if c.get("type") == "text"]
            else:
                for ins in (d.get("inserted") or []):
                    texts += [c.get("text", "") for c in (ins.get("content") or []) if c.get("type") == "text"]
            for x in texts:
                x = x.strip()
                if not x:
                    continue
                # 标记「小脑/巡检」唤醒触发的 turn：这类 turn 只要核对完没变化就结束，
                # 是正常空巡检，不能算「光查不干」（2026-11-12 20:01 误报根因）
                # 只统计「窗口内」的 turn（open_turns 只装窗口内 turn），避免把历史巡检 turn 全算进来
                if cur is not None and cur in open_turns and ("小脑" in x or "巡检" in x or "delta=" in x):
                    patrol_turns.add(cur)
                # ★ TSK-DEC-0779=A：自动压缩横幅是「压缩事件」的计数凭证，不是消息内容。
                #   老代码拿它当消息首行做指纹 ⇒ 报出来的「同一消息重复 N 次」实为「压缩了 N 次」
                #   （2026-11-30 实测：告警称 fe5eeb94 重复 12 次，快照里只有 6 次 = 6 次压缩）。
                #   处置：单独计数（compact_1h，带阈值与分母），不进 msg_count。
                if is_checkpoint_banner(x):
                    if t and t >= lo_ms:
                        compact_1h += 1
                        if len(compact_times) < 50:
                            compact_times.append(t)
                        compact_ts.add(t)
                    continue
                if is_compaction_summary(x, t, compact_ts):
                    # 有横幅无摘要 / 有摘要无横幅，两种残缺形态都按「一次压缩」计，且不会重复计
                    if t and t >= lo_ms and t not in compact_ts:
                        compact_1h += 1
                        if len(compact_times) < 50:
                            compact_times.append(t)
                        compact_ts.add(t)
                    continue
                if t and t >= lo_ms:
                    msg_total_1h += 1
                if t and t < rep_lo_ms:      # 超出重复统计窗口，不计
                    continue
                head = msg_fingerprint(x)
                # 席位间正常通信（VP/AG 互发派单、回报）不算「告警重复」
                # ★ 2026-11-29T02:2x 实测误报：ag-chat 每封信的页脚「【回执命令：python3 tools/ag-chat.py send --to …」
                #   在指纹前 50 字内只差收件人名 ⇒ 6 个会话被判「同一消息重复 6/7 次」，
                #   而那正是**席位间正常通信**（同族被判噪音的第 N 次）。页脚不是"重复劳动"，是协议的一部分。
                #   ⇒ 与「【会话间消息/【派单/【回报」同类处理：跳过。判据件：改完 doctor 那 3 条告警应消失且别的不多不少。
                # ★ 2026-12-02T08:00 实测误报（同族第 3 次）：本会话 f610f467 被判「同一消息重复 8 次: 「<goal_round>」」。
                #   <goal_round> 与已过滤的 <system-reminder / <command- 同类，都是**宿主注入的包装标签**，
                #   不是真人消息内容。goal 循环每轮都会注入一次 ⇒ 高频轮次下必然越过阈值 5，
                #   但那条告警描述的是「我干活很勤」，不是「有人重复劳动」。
                #   ⇒ 与「压缩横幅」「ag-chat 页脚」同族：把**协议/注入的固定前缀**当消息内容。
                #   判据件：改完该会话的 repeat_msg 应消失，而 C7（真重复 ×7）仍须红。
                if head.startswith(("\u3010\u4f1a\u8bdd\u95f4\u6d88\u606f", "\u3010\u6d3e\u5355", "\u3010\u56de\u62a5",
                                     "\u3010\u56de\u6267\u547d\u4ee4", "\u3010\u53d1\u4ef6\u4eba",
                                     "<system-reminder", "<command-", "<goal_round")):
                    continue
                if len(head) < 3:   # 「？」这类单字符不当告警重复
                    continue
                msg_count[head] = msg_count.get(head, 0) + 1
        elif ty == "assistant/message":
            if t: last_llm_ok = max(last_llm_ok, t)
            if t and t >= lo_ms:
                llm_calls_1h += 1
            u = ((d.get("message") or {}).get("metadata") or {}).get("usage")
            if u:
                has_usage = True
                inp += (u.get("input") or u.get("inputTokens") or 0)
                out += (u.get("output") or u.get("outputTokens") or 0)

    tool_turns = sum(1 for k, v in msg_count.items() if k.startswith("__tool_turn_") and v > 0)
    patrol_tool_turns = sum(1 for t in patrol_turns if msg_count.get(f"__tool_turn_{t}", 0) > 0)
    patrol_prod_turns = sum(1 for t in patrol_turns if msg_count.get(f"__prod_turn_{t}", 0) > 0)
    real_msgs = {k: v for k, v in msg_count.items() if not k.startswith("__")}
    idle = max(0.0, min(1.0, 1 - tool_turns / turns)) if turns else 0.0
    top_repeat = max(real_msgs.items(), key=lambda kv: kv[1]) if real_msgs else ("", 0)
    dangling = now_ms() - min(open_turns.values()) if open_turns else 0

    return {
        "turns": turns,
        "turns_with_tool": tool_turns,
        "patrol_turns": len(patrol_turns),
        "patrol_tool_turns": patrol_tool_turns,
        "patrol_prod_turns": patrol_prod_turns,
        "idle_ratio": round(idle, 3),
        "productive_turns": sum(1 for k, v in msg_count.items() if k.startswith("__prod_turn_") and v > 0),
        "productive_kinds": dict(prod_kinds),
        "last_llm_ok_min_ago": round((now_ms() - last_llm_ok) / 60000.0, 1) if last_llm_ok else None,
        "last_turn_start_min_ago": round((now_ms() - last_turn_start) / 60000.0, 1) if last_turn_start else None,
        "ctx_overflow_1h": ctx_overflow,
        "compact_1h": compact_1h,
        "compact_min_ago": [round((now_ms() - x) / 60000.0, 1) for x in compact_times[-5:]],
        "llm_calls_1h": llm_calls_1h,
        "msg_total_1h": msg_total_1h,
        "msg_distinct_1h": len(real_msgs),
        "err_samples": err_samples,
        "top_repeat_text": top_repeat[0][:50],
        "top_repeat_count": top_repeat[1],
        "input_tokens": inp,
        "output_tokens": out,
        "io_ratio": round(inp / out, 1) if (has_usage and out) else None,
        "dangling_turn_min": round(dangling / 60000.0, 1) if dangling else 0.0,
        "last_turn_end_kind": last_turn_end_kind,
    }


def probe_sessions():
    lo = now_ms() - WINDOW_SEC * 1000
    out = {}
    cutoff_recent = time.time() - WINDOW_SEC          # 近 1h 活跃会话
    cutoff_max = time.time() - 7 * 86400             # 在编会话最长看 7 天
    wl = _roster_whitelist()
    try:
        files = []
        for p in SESSIONS.glob("*/*/session.v4.jsonl.zstd"):
            sid = p.parent.name.replace("session-", "")[:8]
            mt = p.stat().st_mtime
            # 近 1h 有写入 → 一定扫；在编但长期不写（= 可能饿死/停摆）→ 也要扫，否则永远看不见
            if mt > cutoff_recent or (sid in wl and mt > cutoff_max):
                files.append(p)
    except Exception as e:  # noqa: BLE001
        return {}, [f"扫描会话目录失败: {e}"]
    for p in sorted(files, key=lambda x: -x.stat().st_mtime):
        sid = p.parent.name.replace("session-", "")[:8]
        out[sid] = scan_session(p, lo)
    return out, []


# ---------------- B/C/D ----------------
def probe_qw27b():
    r = {}
    ok, err = http_ok("http://127.0.0.1:11434/api/tags")
    r["ollama_ok"] = ok
    if err:
        r["ollama_error"] = err
    ps, _ = http_json("http://127.0.0.1:11434/api/ps")
    r["loaded_models"] = [m.get("name") for m in (ps or {}).get("models", [])] if ps else []
    ok2, err2 = http_ok("http://127.0.0.1:8093/health")
    r["llama8093_ok"] = ok2
    if err2:
        r["llama8093_error"] = err2
    return r


def count_sdk_errors(txt):
    """从 cursor-sdk 的 journalctl 输出里数「失败请求数 / 请求总数 / 错误日志行数」。

    为什么不能直接数 '"level":50'：网关每个失败请求会打**两行**日志
    （"request failed" 记错误详情 + "request errored" 记响应阶段），一行算一次
    就会把 1 次失败算成 2 次。2026-11-13 12:00 的告警「40%(6/15)」实为 3 次失败(20%)，
    就是踩了这个坑。所以按「每失败请求恰好一行 "request failed"」计。

    抽成纯函数是为了可测（tests/test_mem0_pipeline.py 直接喂字符串，不依赖 journalctl）。
    """
    errors = txt.count('"msg":"request failed"')
    requests = txt.count('"msg":"request completed"')
    lines = txt.count('"level":50')
    return errors, requests, lines


def _unit_disabled(unit):
    """systemd user unit 是否被显式 disabled 且未运行 ⇒ 视为"按计划下线"，不是故障。

    2026-12-01：cursor-sdk-proxy.service(45203) 被 VP 主动 stop+disable，
    探针仍按"该在跑"判 ⇒ 误报 cs_sdk_45203。本函数用于把"预期下线"与"意外挂了"分开。
    """
    try:
        en = subprocess.run(["systemctl", "--user", "is-enabled", unit],
                            capture_output=True, text=True, timeout=10).stdout.strip()
        ac = subprocess.run(["systemctl", "--user", "is-active", unit],
                            capture_output=True, text=True, timeout=10).stdout.strip()
        return en == "disabled" and ac in ("inactive", "failed", "unknown", "")
    except Exception:
        return False


def probe_sdk():
    r = {}
    # 允许运维显式声明某端口"预期下线"：AUTO_EXPECT_DOWN=45203,45204
    expected_down = {
        int(x) for x in (os.environ.get("AUTO_EXPECT_DOWN") or "").replace(" ", "").split(",")
        if x.isdigit()
    }
    for port, name in ((45202, "cursor_sdk"), (45203, "cursor_sdk_proxy")):
        unit = "cursor-sdk.service" if port == 45202 else "cursor-sdk-proxy.service"
        planned_down = (port in expected_down) or _unit_disabled(unit)
        r[f"{name}_planned_down"] = planned_down
        d, err = http_json(f"http://127.0.0.1:{port}/health")
        # 预期下线的端口：连不上是正常的，不记为 ok
        r[f"{name}_ok"] = bool(d and d.get("status") == "ok")
        if d:
            r[f"{name}_cached_agents"] = d.get("sessions", {}).get("cachedAgents")
        if err:
            r[f"{name}_error"] = err
    # 近 1h 服务端错误
    try:
        proc = subprocess.run(
            ["journalctl", "--user", "-u", "cursor-sdk.service", "-S", "-60min",
             "--no-pager", "-o", "cat"],
            capture_output=True, timeout=30,
        )
        txt = proc.stdout.decode("utf-8", errors="replace")
        n, tot, lines = count_sdk_errors(txt)
        r["sdk_errors_1h"] = n
        r["sdk_error_lines_1h"] = lines   # 保留日志行数供排查
        r["sdk_requests_1h"] = tot
        r["sdk_error_rate"] = round(n / tot, 3) if tot else None
    except Exception as e:  # noqa: BLE001
        r["sdk_errors_1h"] = None
        r["sdk_errors_error"] = str(e)
    return r


def _unreplied_annotation_count():
    """未回复且未关闭的批注数：seq ∉ replies.target 且 seq ∉ closes(status=closed)。
    用于把「有未闭环项」与「仅水位未推进」区分开（TSK-DEL-0371）。"""
    try:
        targets = set()
        for line in open(BOOKS["rep"], encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                t = json.loads(line).get("target")
            except Exception:  # noqa: BLE001
                continue
            if t is not None:
                targets.add(t)
        closed = set()
        for line in open(BOOKS["cl"], encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if c.get("status") == "closed" and c.get("seq") is not None:
                closed.add(c.get("seq"))
        n = 0
        seen = set()
        for line in open(BOOKS["ann"], encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                a = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            seq = a.get("seq")
            if seq is None or seq in targets or seq in closed or seq in seen:
                continue
            seen.add(seq)
            n += 1
        return n
    except Exception:  # noqa: BLE001
        return 0


def probe_counter():
    r = {}
    try:
        cur = {k: sum(1 for _ in open(v, encoding="utf-8")) if os.path.exists(v) else 0
               for k, v in BOOKS.items()}
        r["current"] = cur
        r["unreplied_annotations"] = _unreplied_annotation_count()
        r["pickup_mtime"] = None
        if PICKUP.exists():
            r["pickup_mtime"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(PICKUP.stat().st_mtime))
            prev = {}
            for x in PICKUP.read_text(encoding="utf-8").strip().split(":"):
                if "=" in x:
                    k, v = x.split("=", 1)
                    prev[k] = int(v)
            r["pickup"] = prev
            r["delta"] = {k: cur[k] - prev.get(k, 0) for k in cur}
            r["stale_days"] = round((time.time() - PICKUP.stat().st_mtime) / 86400.0, 1)
        else:
            r["pickup"] = None
    except Exception as e:  # noqa: BLE001
        r["error"] = str(e)
    # delta 连续重复次数
    try:
        tail = subprocess.run(["tail", "-12", str(PATROL_DELTA)],
                              capture_output=True, timeout=15).stdout.decode("utf-8", "replace")
        ds = []
        for line in tail.splitlines():
            try:
                ds.append(json.dumps(json.loads(line).get("delta"), sort_keys=True))
            except Exception:  # noqa: BLE001
                pass
        if ds:
            last = ds[-1]
            r["delta_repeat_streak"] = sum(1 for x in reversed(ds) if x == last)
            r["delta_last"] = last
    except Exception:  # noqa: BLE001
        pass
    return r


# ---------------- 判定 ----------------
def counter_alerts(cnt):
    """水位类告警（纯函数，便于单测）。

    TSK-DEL-0371 ④：stale>24h 且 delta 恒定时，必须区分
      - 有未回复批注 → 「有未闭环项」（要处置）
      - 无未回复批注 → 「仅水位未推进」（建议自动 ack）
    """
    out = []
    if not isinstance(cnt, dict):
        return out
    streak = cnt.get("delta_repeat_streak", 0) or 0
    stuck = streak >= TH["pickup_stuck"] and cnt.get("delta_last") not in (None, "{}")
    stale = cnt.get("stale_days")
    unreplied = int(cnt.get("unreplied_annotations") or 0)
    if stuck:
        if stale is not None and stale > 1.0:
            if unreplied > 0:
                out.append(f"巡检水位 {stale} 天未推进 + delta 连续 {streak} 次相同，"
                           f"且有 {unreplied} 条未回复批注（有未闭环项，需处置后 --ack）")
            else:
                out.append(f"巡检水位 {stale} 天未推进（delta 连续 {streak} 次相同），"
                           f"但增量批注均已回复（仅水位未推进，建议自动 ack）")
        else:
            out.append(f"巡检水位卡死：delta 连续 {streak} 次相同 = {cnt.get('delta_last')}")
    elif stale is not None and stale > 7:
        if unreplied > 0:
            out.append(f".last-pickup 已 {stale} 天未更新，且有 {unreplied} 条未回复批注（有未闭环项）")
        else:
            out.append(f".last-pickup 已 {stale} 天未更新，但增量批注均已回复（仅水位未推进）")
    return out


# ---------------- C. 每条告警带快照时刻（TSK-DEC-0779=A 验收③） ----------------
# 反面样本（修前）：`alerts: ["会话 073f3c9b 有 turn 悬空 47.9 分钟未结束"]`
#   —— 只有「多久以前」，没有「哪一刻看到的」，事后无法判断这条是这次看到的还是上次残留的。

TS_MISSING_SENTINELS = ("missing", "none", "null", "0", "unproven")


def snapshot_ts(now=None):
    """本次快照（探测）时刻；取不到 → None（下游必须判 unproven，不许从报告里消失）。

    环境钩子 HEALTH_PROBE_TS 用于端到端自证「时刻缺失」：
      HEALTH_PROBE_TS=missing python3 tools/health-probe.py
    ⇒ 每条告警 state=unproven，且仍然出现在报告里、仍然使 ok=false。
    """
    env = (os.environ.get("HEALTH_PROBE_TS") or "").strip()
    if env.lower() in TS_MISSING_SENTINELS:
        return None
    if env:                       # 测试注入固定时刻
        return env
    try:
        t = time.time() if now is None else float(now)
        s = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t))
        return s or None
    except (ValueError, OverflowError, OSError):
        return None


def mk_alert(text, code, snap_ts):
    """一条告警 = 文本 + 类别码 + 快照时刻 + 证明状态；ts 空 ⇒ unproven。"""
    return {
        "text": text,
        "code": code,
        "ts": snap_ts or None,
        "state": "proven" if snap_ts else "unproven",
    }


def render_alert(a):
    """人读/告警正文渲染：proven 带快照时刻，unproven 显式标出（不静默、不当绿）。"""
    if isinstance(a, str):
        return a
    ts = a.get("ts")
    if a.get("state") == "proven" and ts:
        return f"[快照 {ts}] {a['text']}"
    return f"[时刻缺失·unproven] {a['text']}"


def alert_key(a):
    """去重指纹只认 code|text —— 时刻不进指纹，否则每轮快照都算新批次，6h 去重永远失效。"""
    if isinstance(a, str):
        return a
    return f"{a.get('code', '')}|{a.get('text', '')}"


def judge(sess, qw, sdk, cnt, snap_ts=None):
    if snap_ts is None:           # 直接调用（未传快照时刻）时自行取一次；取不到 ⇒ unproven
        snap_ts = snapshot_ts()
    bad = []
    wd = wakes_dropped()   # 小脑是否在丢 wake（全局一次）
    wl = _roster_whitelist()   # 编制白名单：编制外会话不判（总裁 2026-11-12）
    for sid, s in sess.items():
        if sid not in wl:
            continue
        if "error" in s:
            bad.append(mk_alert(f"会话 {sid} 读取失败: {s['error']}", "session_read", snap_ts))
            continue
        # 空转率同样剔除「小脑/巡检」唤醒触发的 turn（空巡检查完即结束，不算空转）
        patrol_n = s.get("patrol_turns", 0)
        task_turns = s["turns"] - patrol_n
        if task_turns >= TH["min_turns"]:
            task_tool_turns = max(0, s["turns_with_tool"] - s.get("patrol_tool_turns", 0))
            task_idle = max(0.0, min(1.0, 1 - task_tool_turns / task_turns))
            if task_idle > TH["idle_ratio"]:
                bad.append(mk_alert(f"会话 {sid} 空转率 {task_idle:.0%}（{task_tool_turns}/{task_turns} 个任务性 turn 有动作，已剔除 {patrol_n} 个巡检 turn，阈值 {TH['idle_ratio']:.0%}）", "idle", snap_ts))
        # 生产性动作率：剔除「小脑/巡检」唤醒触发的 turn —— 空巡检查完即结束是正常行为，
        # 不能算「光查不干」（2026-11-12 20:01 误报根因）。
        task_tool_turns = s["turns_with_tool"] - s.get("patrol_tool_turns", 0)
        task_prod_turns = s["productive_turns"] - s.get("patrol_prod_turns", 0)
        if task_tool_turns >= 3:
            pr = task_prod_turns / task_tool_turns
            if pr < TH["min_productive"]:
                bad.append(mk_alert(f"会话 {sid} 生产性动作率 {pr:.0%}（{task_prod_turns}/{task_tool_turns} 个任务性有动作 turn 产生了交付物，已剔除 {s.get('patrol_tool_turns',0)} 个巡检 turn，阈值 {TH['min_productive']:.0%}）← 光查不干", "low_productive", snap_ts))
        if s["top_repeat_count"] > TH["repeat_msg"]:
            bad.append(mk_alert(
                f"会话 {sid} 同一消息重复 {s['top_repeat_count']} 次: 「{s['top_repeat_text']}」"
                f"（阈值 >{TH['repeat_msg']} 次/{REPEAT_WINDOW_SEC // 60} 分钟，"
                f"分母：本窗口去重后 {s.get('msg_distinct_1h', 0)} 种消息 / {s.get('msg_total_1h', 0)} 条）",
                "repeat_msg", snap_ts))
        # ★ TSK-DEC-0779=A：压缩次数单独成项（老代码把横幅当消息重复，等于用重复判据报压缩）
        if s.get("compact_1h", 0) > TH["compact_1h"]:
            bad.append(mk_alert(
                f"会话 {sid} 近 1h 自动压缩 {s['compact_1h']} 次（阈值 {TH['compact_1h']} 次/1h，"
                f"分母：本窗口非压缩件 user/message {s.get('msg_total_1h', 0)} 条）"
                f"← 上下文在反复撑爆，每次压缩都会丢掉前文",
                "ctx_compact", snap_ts))
        if s["io_ratio"] and s["io_ratio"] > TH["io_ratio"]:
            bad.append(mk_alert(f"会话 {sid} 产出比 {s['io_ratio']}:1（input {s['input_tokens']:,} / output {s['output_tokens']:,}）", "io_ratio", snap_ts))
        if s.get("ctx_overflow_1h", 0) > TH["ctx_overflow_1h"]:
            bad.append(mk_alert(
                f"会话 {sid} 近 1h context overflow {s['ctx_overflow_1h']} 次"
                f"（阈值 {TH['ctx_overflow_1h']} 次/1h，分母：本窗口 LLM 调用 {s.get('llm_calls_1h', 0)} 次）"
                f"（上下文撑爆，LLM 拒绝处理）← 它干不了活",
                "ctx_overflow", snap_ts))
        lm = s.get("last_llm_ok_min_ago")
        ts_start = s.get("last_turn_start_min_ago")
        running = ts_start is not None and ts_start < 10   # 10 分钟内有新 turn = 正在跑
        # 判「疑似卡死」= 上次 LLM 久远 + 没在跑 + （turn 悬着 OR 最后一轮是 error）。
        # 干净空闲（最后一轮 completed）不算故障，避免误报；
        # 但最后一轮 error（如 TRANSPORT/terminated）必须报 —— 2026-11-13 陈方思 b4aab3f8
        # 18:09 error=terminated 后停摆 16 小时，因当时只认 dangling 而完全漏报。
        if lm is not None and lm > TH["llm_stall_min"] and s["turns"] > 0 and not running \
                and (s["dangling_turn_min"] > 0 or s.get("last_turn_end_kind") == "error"):
            _why = "turn 悬空" if s["dangling_turn_min"] > 0 else f"最后一轮 {s.get('last_turn_end_kind')} 结束"
            bad.append(mk_alert(f"会话 {sid} 最后成功 LLM 调用在 {lm:.0f} 分钟前且{_why}（阈值 {TH['llm_stall_min']} 分钟）← 疑似卡死/停摆", "llm_stall", snap_ts))
        # 饿死：VP/Main 空闲没在跑，而小脑仍在把 wake 丢进 PP 没送达 → 该收未收
        if VP_SESSION_SHORT and sid == VP_SESSION_SHORT and not running and wd:
            bad.append(mk_alert(f"会话 {sid}（VP/Main）空闲但小脑持续把 wake 丢进 PP 没送达 ← 该收未收（饿死）", "vp_starved", snap_ts))
        if s["dangling_turn_min"] > TH["dangling_min"]:
            # 「悬空（turn 没 end）」≠「卡死（LLM 不动了）」。必须同时看最后成功 LLM 调用有多久。
            # 2026-12-02 陈正飞 fe5eeb94 实证：dangling_turn_min=52.6、last_llm_ok_min_ago=4.5，
            # turn 一直在推进（27B 单槽 + 数万 tokens prompt，一轮几十分钟属正常）。
            # 只比 dangling_min 会把「慢」判成「死」，且与上面 llm_stall 判据（要求 lm>30）自相矛盾：
            # 同一份快照两条判据给出相反结论。故拆两类，都不放过：
            #   turn_dangling = 悬空 + LLM 也不动（或无成功记录）⇒ 真卡死
            #   turn_longrun  = 悬空但 LLM 仍在工作              ⇒ 慢；持续增长才需查死循环
            if lm is None or lm > TH["llm_stall_min"]:
                _detail = (f"且最后成功 LLM 调用在 {lm:.0f} 分钟前（阈值 {TH['llm_stall_min']}）"
                           if lm is not None else "且无成功 LLM 记录")
                bad.append(mk_alert(
                    f"会话 {sid} 有 turn 悬空 {s['dangling_turn_min']} 分钟未结束，{_detail} ← 真卡死",
                    "turn_dangling", snap_ts))
            else:
                bad.append(mk_alert(
                    f"会话 {sid} 有 turn 长跑 {s['dangling_turn_min']} 分钟未结束，"
                    f"但 LLM 仍在工作（最后成功 {lm:.0f} 分钟前）← 慢，不是死",
                    "turn_longrun", snap_ts))
    if not qw.get("ollama_ok"):
        bad.append(mk_alert(f"QW27B: ollama 不可用（{qw.get('ollama_error', '?')}）", "qw27b_ollama", snap_ts))
    if not qw.get("llama8093_ok"):
        bad.append(mk_alert(f"QW27B: llama-8093 不可用（{qw.get('llama8093_error', '?')}）", "qw27b_llama", snap_ts))
    if not sdk.get("cursor_sdk_ok") and not sdk.get("cursor_sdk_planned_down"):
        bad.append(mk_alert(f"CS SDK 45202 不健康（{sdk.get('cursor_sdk_error', '?')}）", "cs_sdk_45202", snap_ts))
    if not sdk.get("cursor_sdk_proxy_ok") and not sdk.get("cursor_sdk_proxy_planned_down"):
        bad.append(mk_alert(f"CS SDK 45203 不健康（{sdk.get('cursor_sdk_proxy_error', '?')}）", "cs_sdk_45203", snap_ts))
    rate = sdk.get("sdk_error_rate")
    if rate is not None and rate > TH["sdk_error_rate"]:
        bad.append(mk_alert(f"CS SDK 近 1h 错误率 {rate:.1%}（{sdk.get('sdk_errors_1h')}/{sdk.get('sdk_requests_1h')} 请求，阈值 {TH['sdk_error_rate']:.0%}）", "cs_sdk_rate", snap_ts))
    # delta 为空 {} = 没有增量，这是健康状态，不是卡死
    for _t in counter_alerts(cnt):
        bad.append(mk_alert(_t, "counter", snap_ts))
    return bad


NOTIFY_COOLDOWN_SEC = 6 * 3600   # 同一批异常 6 小时内只通知一次，防止"每 2 小时叫醒 VP"


def alert_fingerprint(alerts):
    """异常集合指纹：内容相同即视为同一批（顺序无关）。

    ★ 时刻**不得**进指纹：快照时刻每轮都变，进了指纹就等于每轮都是「新批次」，
      6h 去重立刻失效（每 2 小时叫醒 VP 的老毛病会原样复发）。
    """
    return hashlib.md5("\n".join(sorted(alert_key(a) for a in alerts)).encode("utf-8")).hexdigest()[:12]


def should_notify(alerts):
    fp = alert_fingerprint(alerts)
    f = MONITOR / "last-notify.json"
    if f.exists():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if d.get("fp") == fp and (time.time() - float(d.get("at", 0))) < NOTIFY_COOLDOWN_SEC:
                return False, fp, f"同一批异常 {int((time.time()-float(d.get('at',0)))/60)} 分钟前已通知过，抑制"
        except Exception:  # noqa: BLE001
            pass
    return True, fp, "new-or-expired"


def mark_notified(fp):
    try:
        (MONITOR / "last-notify.json").write_text(
            json.dumps({"fp": fp, "at": time.time(),
                        "at_human": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, ensure_ascii=False),
            encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def notify(alerts):
    """异常时把明细投递给 VP 会话（会触发它跑一轮）。全绿时绝不投递。"""
    tgt = MONITOR / "notify-target.json"
    if not tgt.exists():
        return "no notify-target.json"
    try:
        sid = json.loads(tgt.read_text(encoding="utf-8")).get("session")
    except Exception as e:  # noqa: BLE001
        return f"bad notify-target.json: {e}"
    if not sid:
        return "notify-target.json has no session"
    # 2026-11-28 陈小九：投递前两道闸门（编制表 = 唯一真源）。
    #  ① 目标必须出现在编制表 roster.json 的 session_id 里 —— 换代后旧会话不在表内；
    #  ② 目标不能落在 workspace.json 的 archivedSessionIds 里。
    # DSH 的 archived-session-gate 只拦 agent/pre-step（表现为 turn/end reason=blocked），
    # 拦不住投递本身——而投递就已经把整份会话日志读进内存了。
    try:
        _roster_sids = set()
        _rd = json.load(open("/home/cx/dptest/config/dispatch/roster.json", encoding="utf-8"))
        for _a in _rd.get("ags", []):
            if _a.get("session_id"):
                _roster_sids.add(_a["session_id"])
        if _roster_sids and sid not in _roster_sids:
            return f"skip: target {sid[:20]} not in roster (编制表无此会话，多半已换代)"
    except Exception:  # noqa: BLE001
        pass
    try:
        _ws = json.load(open(HOME / ".dsh-02" / "storages" / "workspace.json", encoding="utf-8"))
        _arch = set((_ws.get("global") or {}).get("archivedSessionIds") or [])
        if sid in _arch:
            return f"skip: target {sid[:20]} is archived (refusing to wake it)"
    except Exception:  # noqa: BLE001
        pass
    _unp = sum(1 for a in alerts if isinstance(a, dict) and a.get("state") != "proven")
    body = "【健康探针告警 %s】%d 项异常%s\n" % (
        time.strftime("%m-%d %H:%M"), len(alerts),
        ("（其中 %d 项缺快照时刻·unproven）" % _unp) if _unp else "")
    body += "\n".join("- " + render_alert(a) for a in alerts)
    body += ("\n\n明细见 reports/monitor/latest.json。"
             "\n按 TSK-GRV-20261151：VP 判断是否误报；连续 3 次同项才升级总裁。")
    try:
        r = subprocess.run(
            ["node", "tools/dsh-rpc.mjs", "prompt", "--session", sid, "--text", body],
            cwd="/home/cx/dptest", capture_output=True, timeout=45,
        )
        return "sent" if r.returncode == 0 else f"send failed rc={r.returncode}: {r.stderr.decode('utf-8','replace')[:200]}"
    except Exception as e:  # noqa: BLE001
        return f"send error: {e}"


def build_arg_parser():
    """严格参数解析（TSK-DEL-0371）：未知参数 rc=2，且在写盘前退出。"""
    ap = argparse.ArgumentParser(
        prog="health-probe.py",
        description="健康探针：会话/模型/SDK/水位巡检",
    )
    ap.add_argument("--notify", action="store_true", help="异常时按冷却窗口通知")
    ap.add_argument("--dry-run", action="store_true", help="配合 --notify：只判定不发送")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON")
    return ap


def main(argv=None):
    # 在探测/写盘之前完成参数校验：未知参数由 argparse 直接退出 rc=2
    args = build_arg_parser().parse_args(argv)
    lo_t = time.time()
    snap_ts = snapshot_ts()      # 本次快照时刻：每轮唯一；读不到 ⇒ 全部告警判 unproven
    sess, scan_err = probe_sessions()
    qw = probe_qw27b()
    sdk = probe_sdk()
    cnt = probe_counter()
    bad = [mk_alert(t, "scan", snap_ts) for t in scan_err] + judge(sess, qw, sdk, cnt, snap_ts)
    unproven = sum(1 for a in bad if a.get("state") != "proven")
    rec = {
        "generated_at": snap_ts or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "snapshot_ts": snap_ts,
        "window_sec": WINDOW_SEC,
        "thresholds": TH,
        "sessions": sess,
        "qw27b": qw,
        "cs_sdk": sdk,
        "counter": cnt,
        "alerts": [render_alert(a) for a in bad],   # 兼容：人读/旧消费者（已带快照时刻前缀）
        "alerts_v2": bad,                           # 结构化：text/code/ts/state
        "unproven_count": unproven,
        "ok": not bad,
        "duration_ms": int((time.time() - lo_t) * 1000),
    }
    MONITOR.mkdir(parents=True, exist_ok=True)
    if bad and args.notify:
        go, fp, why = should_notify(bad)
        rec["notify_fingerprint"] = fp
        rec["notify_gate"] = why
        if not go:
            rec["notify_result"] = "suppressed"
        elif args.dry_run:
            rec["notify_result"] = "dry-run (not sent)"
        else:
            rec["notify_result"] = notify(bad)
            if rec["notify_result"] == "sent":
                mark_notified(fp)

    # 写盘放在 notify 之后，否则 notify_* 字段进不了 latest.json
    (MONITOR / "latest.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(rec, ensure_ascii=False, indent=2))
    else:
        print(f"健康探针 {rec['generated_at']}  耗时 {rec['duration_ms']}ms")
        print(f"  活跃会话 {len(sess)} 个 | QW27B ollama={qw.get('ollama_ok')} llama={qw.get('llama8093_ok')} "
              f"| SDK 45202={sdk.get('cursor_sdk_ok')} 45203={sdk.get('cursor_sdk_proxy_ok')} 近1h错误={sdk.get('sdk_errors_1h')}")
        for sid, s in sess.items():
            if "error" in s:
                print(f"  [{sid}] 读取失败")
                continue
            pr = (s['productive_turns'] / s['turns_with_tool']) if s['turns_with_tool'] else 0
            print(f"  [{sid}] turns={s['turns']:3d} 有动作={s['turns_with_tool']:3d} "
                  f"生产性={s['productive_turns']:3d}({pr:.0%}) 空转={s['idle_ratio']:.0%} "
                  f"重复={s['top_repeat_count']:3d} 悬空={s['dangling_turn_min']}min "
                  f"LLM末次={s.get('last_llm_ok_min_ago')}min前 overflow={s.get('ctx_overflow_1h',0)} "
                  f"压缩={s.get('compact_1h',0)}/{s.get('msg_total_1h',0)}条")
        if bad:
            print(f"\n  异常 {len(bad)} 项（快照 {snap_ts or '缺失'}）：")
            for a in bad:
                print(f"    ✗ {render_alert(a)}")
            if unproven:
                print(f"    ⚠ 其中 {unproven} 项缺快照时刻 ⇒ 判 unproven（不算绿、也不从报告消失）")
        else:
            print("\n  ✓ 全绿")
    return 0 if not bad else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print(f"探针自身故障: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2)
