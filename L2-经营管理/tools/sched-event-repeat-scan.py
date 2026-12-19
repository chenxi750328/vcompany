#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""调度事件「重复投递」扫描器 —— 同一个 (任务, 收件席位) 在窗口内投了几次。

为什么要有它
------------
2026-12-05 01:1x–01:5x 我在收 `[调度事件] 任务=TSK-DEL-0441` / `TSK-FT-SCHED`，
一晚上 38 + 36 封。查下来的结果互相矛盾：
  · queue.jsonl 里 0441 只有 **1** 条 enqueue（2026-11-29），FT-SCHED **0** 条；
  · 幂等账 data/dispatch/sched-event-delivered.jsonl 只有 5 行，最近两轮只留了
    「名单与自报不符」，**没有「投达记账」** ⇒ 记账分支没执行；
  · TSK-FT-SCHED 在台账里根本不存在（只在 TSK-DEL-0557 的正文里被提到）⇒ 幽灵单。
说明：**重复投递的真实次数没有任何一件件在数**，只能靠我手扒 digest。这个扫描器就是那把尺子：
不从"某次运行怎么想"出发，直接从**落盘的投递行**数事实。

判据（三态，SKIP 不许当通过）
  · 同一 (任务, 收件席) 在窗口内投递 > --max（默认 3）⇒ 坏项
  · 任务不在台账里（含伪 id 白名单之外）⇒ 坏项（幽灵单）
  · 一行都没有 ⇒ rc=2「判不了」，不是"全绿"（域为空不许当成功）

用法
  python3 tools/sched-event-repeat-scan.py                 # 近 24h
  python3 tools/sched-event-repeat-scan.py --hours 72 --max 3
  python3 tools/sched-event-repeat-scan.py --json
  python3 tools/sched-event-repeat-scan.py --selftest      # 自证 3 阶（含负控）

rc: 0 通过 ｜ 1 有坏项 ｜ 2 判不了（读不到数据/没有事件）
"""
import argparse
import collections
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHATS = os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
PSEUDO = os.path.join(ROOT, "config", "dispatch", "sched-event-pseudo-ids.json")

TASK_RE = re.compile(r"\[调度事件\]\s*任务=([A-Za-z0-9\-_]+)")
TZ = timezone(timedelta(hours=8))


def _rows(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
    except OSError:
        return None
    return out


def _registry_ids(path):
    ids = set()
    rows = _rows(path) or []
    for r in rows:
        if isinstance(r, dict) and r.get("id"):
            ids.add(str(r["id"]))
    return ids


def _pseudo_ids(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return set((d.get("ids") or {}).keys())
    except (OSError, ValueError):
        return set()


def _parse_ts(s):
    s = str(s or "").strip()
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=TZ)
    return d


def scan(chats=None, registry=None, pseudo=None, hours=24, now=None):
    """返回 dict：events（[(task, to, ts)]）、by_key、坏项列表、判不了原因。"""
    chats = CHATS if chats is None else chats
    registry = REGISTRY if registry is None else registry
    pseudo = PSEUDO if pseudo is None else pseudo
    now = now or datetime.now(TZ)
    rows = _rows(chats)
    if rows is None:
        return {"rc": 2, "why": "读不到 %s" % chats, "counts": {}}

    ids = _registry_ids(registry)
    pids = _pseudo_ids(pseudo)
    since = now - timedelta(hours=hours)

    ev = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if str(r.get("type")) not in ("chat", "chat_intent"):
            continue
        m = TASK_RE.search(str(r.get("text") or ""))
        if not m:
            continue
        ts = _parse_ts(r.get("sent_at") or r.get("ts") or r.get("sent_ts"))
        if ts is None or ts < since:
            continue
        ev.append((m.group(1), str(r.get("to") or r.get("seat") or "?"), ts))

    # chat_intent + chat 是同一封的两行 ⇒ 按 (chat_id) 去重，数"封"不数"行"
    seen = set()
    uniq = []
    for r in rows:
        if not isinstance(r, dict) or str(r.get("type")) != "chat":
            continue
        m = TASK_RE.search(str(r.get("text") or ""))
        if not m:
            continue
        ts = _parse_ts(r.get("sent_at") or r.get("ts"))
        if ts is None or ts < since:
            continue
        cid = r.get("chat_id") or id(r)
        if cid in seen:
            continue
        seen.add(cid)
        uniq.append((m.group(1), str(r.get("to") or "?"), ts))

    by_key = collections.Counter((t, to) for t, to, _ in uniq)
    bad = []
    for (t, to), n in by_key.most_common():
        if n > MAX_DEFAULT and hours > 0:
            pass
    return {"rc": 0, "uniq": uniq, "by_key": by_key, "ids": ids, "pids": pids, "since": since, "now": now}


MAX_DEFAULT = 3


def report(hours=24, max_n=3, as_json=False, chats=None, registry=None, pseudo=None):
    d = scan(chats=chats, registry=registry, pseudo=pseudo, hours=hours)
    if d.get("rc") == 2:
        print("【三格】域=调度事件投递（近 %dh）｜坏项=判不了｜通过=0" % hours)
        print("判不了：%s" % d.get("why"))
        return 2
    uniq, by_key = d["uniq"], d["by_key"]
    ids, pids = d["ids"], d["pids"]
    if not uniq:
        print("【三格】域=调度事件投递（近 %dh）｜坏项=判不了｜通过=0" % hours)
        print("判不了：近 %dh 没有任何调度事件投递记录 ⇒ 域为空，不许当通过（rc=2）" % hours)
        return 2

    bad = []
    for (t, to), n in sorted(by_key.items(), key=lambda kv: -kv[1]):
        if n > max_n:
            bad.append(("重复投递", t, to, "近 %dh %d 封（>%d）" % (hours, n, max_n)))
        if t not in ids and t not in pids:
            bad.append(("幽灵单", t, to, "台账里没有这张单（伪 id 白名单外）"))

    # 同一单可能既重复又幽灵 ⇒ 按 (类型,任务,收件) 去重，不重复计坏项
    uniq_bad = list(dict.fromkeys(bad))
    if as_json:
        print(json.dumps({"hours": hours, "max": max_n, "events": len(uniq),
                          "by_key": {"%s→%s" % k: v for k, v in by_key.items()},
                          "bad": [{"kind": k, "task": t, "to": to, "why": w} for k, t, to, w in uniq_bad]},
                         ensure_ascii=False, indent=1))
        return 0 if not uniq_bad else 1

    print("【三格】域=调度事件投递（近 %dh，%d 封）｜坏项=%d｜通过=%d"
          % (hours, len(uniq), len(uniq_bad), max(0, len(by_key) - len(uniq_bad))))
    print("明细：")
    for (t, to), n in sorted(by_key.items(), key=lambda kv: -kv[1])[:10]:
        mark = "❌" if any(b[1] == t and b[2] == to for b in uniq_bad) else "✅"
        print("  %s %-16s → %-12s %d 封" % (mark, t, to, n))
    if uniq_bad:
        print("坏项：")
        for k, t, to, w in uniq_bad:
            print("  ❌ [%s] %s → %s ：%s" % (k, t, to, w))
        return 1
    print("结论：✅ 无重复、无幽灵单")
    return 0


def selftest():
    ok = 0
    total = 3
    with tempfile.TemporaryDirectory() as td:
        reg = os.path.join(td, "reg.jsonl")
        with open(reg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-OK-1"}, ensure_ascii=False) + "\n")
        chats = os.path.join(td, "chats.jsonl")
        now = datetime.now(TZ)
        with open(chats, "w", encoding="utf-8") as f:
            for i in range(5):
                f.write(json.dumps({"type": "chat", "chat_id": "c%d" % i, "to": "甲",
                                    "sent_at": (now - timedelta(minutes=i)).isoformat(),
                                    "text": "[调度事件] 任务=TSK-OK-1｜席位=乙"}, ensure_ascii=False) + "\n")
            f.write(json.dumps({"type": "chat", "chat_id": "p1", "to": "甲",
                                "sent_at": now.isoformat(),
                                "text": "[调度事件] 任务=TSK-GHOST-9｜席位=乙"}, ensure_ascii=False) + "\n")
        rc = report(hours=24, max_n=3, chats=chats, registry=reg,
                    pseudo=os.path.join(td, "none.json"))
        print("阶1 重复+幽灵单 ⇒ 期望 rc=1，实得 rc=%d" % rc)
        ok += 1 if rc == 1 else 0

        # 阶2：全部正常（1 封/单）⇒ 期望 rc=0
        with open(chats, "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "chat", "chat_id": "d1", "to": "甲",
                                "sent_at": now.isoformat(),
                                "text": "[调度事件] 任务=TSK-OK-1｜席位=乙"}, ensure_ascii=False) + "\n")
        rc = report(hours=24, max_n=3, chats=chats, registry=reg, pseudo=os.path.join(td, "none.json"))
        print("阶2 正常一封 ⇒ 期望 rc=0，实得 rc=%d" % rc)
        ok += 1 if rc == 0 else 0

        # 阶3：域为空 ⇒ 期望 rc=2（不许当通过）
        open(chats, "w").close()
        rc = report(hours=24, max_n=3, chats=chats, registry=reg, pseudo=os.path.join(td, "none.json"))
        print("阶3 域为空 ⇒ 期望 rc=2（不许当成功），实得 rc=%d" % rc)
        ok += 1 if rc == 2 else 0

    print("\n自证：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--max", type=int, default=MAX_DEFAULT)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    sys.exit(report(hours=a.hours, max_n=a.max, as_json=a.json))


if __name__ == "__main__":
    main()
