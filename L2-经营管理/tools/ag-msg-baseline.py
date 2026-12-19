#!/usr/bin/env python3
"""ag-msg-baseline.py — AG 间消息的可复算基线（TSK-DEC-0397 验收判据 ①）。

为什么需要它：
  0397 的卡片里写着「今日 AG→AG 消息 95 条：Q1 28 / Q0 11 / 无诉求 56，浪费 ¥19.22」，
  但这三个数**没有任何可复算的脚本 + 时间窗口 + 数据源**，做完也就无法证明「降到 <¥5」。
  VP 2026-11-21 提的验收判据 ① 正是这一条。本工具就是那个「可复算脚本」。

数据源（DSH 会话日志里的一等事实，不靠猜）：
  ~/.dsh-02/sessions/<workspace>/session-*/session.v4.jsonl.zstd
  里的 `agent/inbox/spliced` 事件，其 inserted[].source.kind 区分投递来源：
    session-mail        AG 间消息（session_send / 邮箱）  ← 本工具统计对象
    schedule            定时器唤醒（小脑/SCH）
    user                人类输入
    tool-jobs           工具任务回执
    agent-instructions  系统注入指令

用法：
  python3 tools/ag-msg-baseline.py --window-hours 24
  python3 tools/ag-msg-baseline.py --window-hours 24 --by-qos
  python3 tools/ag-msg-baseline.py --window-hours 24 --sample 5
  python3 tools/ag-msg-baseline.py --window-hours 24 --json
"""
from __future__ import annotations

import collections
import json
import os
import subprocess
import sys
import time

SESS_ROOT = os.path.expanduser("~/.dsh-02/sessions")
TARGET_KIND = "session-mail"

# 复用 dispatch-qos.py 的分级判据（文件名带连字符，用 spec 加载）
import importlib.util as _iu

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402
_spec = _iu.spec_from_file_location("dispatch_qos", os.path.join(os.path.dirname(os.path.abspath(__file__)), "dispatch-qos.py"))
dispatch_qos = _iu.module_from_spec(_spec)
_spec.loader.exec_module(dispatch_qos)


def iter_session_dirs(root: str):
    if not os.path.isdir(root):
        return
    for ws in sorted(os.listdir(root)):
        p = os.path.join(root, ws)
        if not os.path.isdir(p) or not ws.startswith("--"):
            continue
        for d in sorted(os.listdir(p)):
            if d.startswith("session-"):
                yield os.path.join(p, d)


def read_entries(path: str):
    fz = os.path.join(path, "session.v4.jsonl.zstd")
    fp = os.path.join(path, "session.v4.jsonl")
    try:
        if os.path.exists(fz):
            raw = subprocess.run(["zstd", "-dc", fz], capture_output=True, timeout=180).stdout
            text = raw.decode("utf-8", "replace")
        elif os.path.exists(fp):
            text = open(fp, encoding="utf-8", errors="replace").read()
        else:
            return
    except Exception:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


def collect(window_hours: float) -> dict:
    cutoff_ms = (time.time() - window_hours * 3600) * 1000
    msgs, kinds = [], collections.Counter()
    files, seen_ids = 0, set()
    for d in iter_session_dirs(SESS_ROOT):
        # 粗筛：目录里最新文件超过窗口 +1h 的直接跳过（省 zstd 解码开销）
        try:
            newest = max(os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d)
                         if f.startswith("session.v4"))
        except Exception:
            continue
        if newest * 1000 < cutoff_ms - 3600 * 1000:
            continue
        files += 1
        for e in read_entries(d):
            if e.get("type") != "agent/inbox/spliced":
                continue
            t = float(e.get("time") or 0)
            if t < cutoff_ms:
                continue
            for it in (e.get("data") or {}).get("inserted") or []:
                src = it.get("source") or {}
                kind = str(src.get("kind"))
                mid = str(it.get("id") or f"{d}:{e.get('seq')}:{hash(str(it)[:200])}")
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)
                kinds[kind] += 1
                if kind != TARGET_KIND:
                    continue
                text = ""
                for c in (it.get("content") or []):
                    if isinstance(c, dict) and c.get("type") == "text":
                        text += c.get("text") or ""
                    elif isinstance(c, str):
                        text += c
                if not text:
                    text = str(it.get("text") or "")
                cls = dispatch_qos.classify(text)
                msgs.append({"session": os.path.basename(d), "seq": e.get("seq"), "time_ms": int(t),
                             "qos": cls["qos"], "why": cls["why"],
                             "fp": dispatch_qos.fingerprint(text), "text": text[:400]})
    return {"files_scanned": files, "all_kinds": dict(kinds), "msgs": msgs}


def summarize(res: dict, window_hours: float) -> dict:
    msgs = res["msgs"]
    by_qos = collections.Counter(m["qos"] for m in msgs)
    fp = collections.Counter(m["fp"] for m in msgs)
    dup_msgs = sum(v - 1 for v in fp.values() if v > 1)
    return {
        "window_hours": window_hours,
        "data_source": "~/.dsh-02/sessions/*/session-*/session.v4.jsonl.zstd :: agent/inbox/spliced[source.kind=session-mail]",
        "files_scanned": res["files_scanned"],
        "all_kinds": res["all_kinds"],
        "ag_to_ag_total": len(msgs),
        "by_qos": dict(by_qos),
        "unlabeled": by_qos.get("UNLABELED", 0),
        "auto_internal": by_qos.get("AUTO", 0),
        "unique_fingerprints": len(fp),
        "duplicate_messages": dup_msgs,
        "dup_ratio": round(dup_msgs / len(msgs), 4) if msgs else 0.0,
        "unlabeled_ratio": round(by_qos.get("UNLABELED", 0) / len(msgs), 4) if msgs else 0.0,
        "caveat": "UNLABELED=标题未写类型，不等于「无诉求」；判定无诉求需收件方证据（该 turn 是否产生状态变更）",
    }


def main() -> int:
    ap = _UP()
    ap.add_argument("--window-hours", type=float, default=24.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sample", type=int, default=0, help="打印 N 条原文样本")
    ap.add_argument("--by-qos", action="store_true", help="按分级给 NODEMAND 样本")
    a = ap.parse_args()
    res = collect(a.window_hours)
    s = summarize(res, a.window_hours)
    if a.json:
        print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0
    print(json.dumps(s, ensure_ascii=False, indent=1))
    if a.by_qos:
        for q in ("Q0", "Q1", "Q2", "AUTO", "UNLABELED"):
            hits = [m for m in res["msgs"] if m["qos"] == q][:3]
            for m in hits:
                print(f"  [{q}] {m['session'][-12:]} {m['text'][:110].replace(chr(10), ' ')}")
    for m in res["msgs"][:a.sample]:
        print(f"  sample [{m['qos']}] {m['text'][:120].replace(chr(10), ' ')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
