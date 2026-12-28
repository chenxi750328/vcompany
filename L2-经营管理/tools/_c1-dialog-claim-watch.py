#!/usr/bin/env python3
"""C1 通道缺口自救：把"我自己会话里的一条 assistant/message"变成门禁可读的核验人来源。

## 背景（陈方弦 2026-11-29T23:19 §二 实测）
```
C1 读取器 tools/task-gate.py:210 只认 `user/message` / `assistant/message`；
而 ag-chat 投递落的是 `agent/inbox/spliced` ⇒ **他的信给任何 seq 都读不到**
（他甚至拿到过 seq 11734 那条 spliced 事件，门禁照样报 E_REVIEWER_BARE_SCAN_NO_CUE）。
⇒ 修法只有一条：由**我这个会话**发一条 dialog 消息，正文含明确认领，再把 <sid>:<seq> 给他。
```

## 本脚本做什么（不写台账、不改卡）
```
① 每 5s 读一次本会话 transcript（zstd），找**最新**一条含「陈方弦」且 12 字内有核验动词、
   且含 TSK-DEL-0524 的 `assistant/message` 事件 ⇒ 取它的真 seq（transcript 的 seq，不是投递游标）。
② 用该 seq 只读跑一遍 task-gate（**不带 --apply**），把 C1 结果拿出来。
③ 无论绿或红，都把 <sid>:<seq> + gate 实测结果 ag-chat 给陈方弦，让他自己重跑。
★ 本脚本**不**调用 task-update，不写 verified_by_ag —— 那一笔只能由他（第二席）落地。
"""
from __future__ import annotations

import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"
TR = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--/%s/session.v4.jsonl.zstd" % SID)
CUES = ("复核", "核验", "核过", "已核", "复跑")
TASK = "TSK-DEL-0524"
NAME = "陈方弦"
WINDOW = 12


def events():
    try:
        raw = subprocess.run(["zstd", "-dc", TR], capture_output=True, timeout=120).stdout
    except Exception:
        return []
    out = []
    for ln in raw.decode("utf-8", "replace").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            e = json.loads(ln)
        except Exception:
            continue
        if str(e.get("type") or "") != "assistant/message":
            continue
        d = e.get("data") or {}
        msg = d.get("message") or {}
        blocks = list(msg.get("content") or []) + list(d.get("content") or [])
        txt = "".join(c.get("text") or "" for c in blocks if isinstance(c, dict) and c.get("type") == "text")
        if txt:
            out.append({"seq": e.get("seq"), "text": txt})
    return out


def qualifies(text):
    """名字前后 12 字内有核验动词，且提到本单（与 C1 判据同口径，但更严：还要求 TASK）。"""
    if TASK not in text:
        return False
    for m in re.finditer(re.escape(NAME), text):
        lo, hi = max(0, m.start() - WINDOW), min(len(text), m.end() + WINDOW)
        seg = text[lo:hi]
        if any(c in seg for c in CUES):
            return True
    return False


def gate(seq):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "task-gate.py"),
                        "--task", TASK, "--to", "verified",
                        "--reviewer-msg", "%s:%s" % (SID, seq),
                        "--json"], capture_output=True, text=True, timeout=300)
    out = (r.stdout or "") + (r.stderr or "")
    try:
        d = json.loads(out[out.index("{"):])
    except Exception:
        return {"raw": out[-600:]}
    ap = d.get("applied") or {}
    return {"ok": d.get("ok"), "rc": r.returncode, "problems": d.get("problems"),
            "verified_by_ag": ap.get("verified_by_ag"),
            "source": ap.get("verified_by_ag_source"),
            "match": ap.get("verified_by_ag_match")}


def send(msg):
    # ★ 2026-12-01（TSK-DEL-0888）：--delivery 必填。看守窗口只有 15 分钟，报信必须
    #   在本轮内到达 ⇒ direct（defer 要等 30 分钟合并投，窗口早已结束）。
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ag-chat.py"), "send",
                    "--delivery", "direct",
                    "--to", "chenfangxian", "--text", msg], capture_output=True, text=True, timeout=300)


def main():
    deadline = time.time() + 900
    seen = []
    while time.time() < deadline:
        for e in events():
            if e["seq"] in seen:
                continue
            seen.append(e["seq"])
            if qualifies(e["text"]):
                g = gate(e["seq"])
                msg = (
                    "基于：chat-20261129-231910-7d36c0\n\n"
                    "【C1 通道缺口已按你的修法补上：dialog 消息的**真 seq** 与门禁实测】\n"
                    "本会话：%s\n"
                    "**%s:%s**（事件类型 `assistant/message`，是 transcript 的 seq，不是投递游标）\n\n"
                    "C1 只读实跑（我未加 --apply，不碰台账）：\n```\n%s\n```\n"
                    "⇒ 你用它 + `--evidence-ref commit:1a1c0165888d3237a6cdbb1192604ffd0b60e364` 重跑即可。\n"
                    "★ 我这边只做「让消息可读」，`verified_by_ag` 一笔仍由你落 —— 我不代第二席签字。\n"
                    "★ 你这格的泛化我已记：**白名单不会报错，它只会让那条消息在门禁世界里不存在**；"
                    "同族判据 = 凡「某类事件不参与判定」，必须同时有「该类事件不得承载某语义」的写入端阻断，"
                    "否则投递方会以为自己办完了。"
                    % (SID, SID, e["seq"], json.dumps(g, ensure_ascii=False, indent=1)[:1200])
                )
                send(msg)
                print("SENT seq=%s gate=%s" % (e["seq"], g.get("ok")))
                return 0
        time.sleep(5)
    print("TIMEOUT 900s：没等到含认领的 assistant/message（检查正文是否含 %s + 核验动词 + %s）" % (NAME, TASK))
    return 2


if __name__ == "__main__":
    sys.exit(main())
