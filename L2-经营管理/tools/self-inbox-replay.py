#!/usr/bin/env python3
"""self-inbox-replay.py —— 把被 self_addressed 守卫**误吞**的跨席消息补投回去

事故（2026-11-30T19:1x，P0）：ag-chat 的 self_addressed 守卫用 `_SELF_ALIASES.get(a) == get(b)` 判身份，
两个都不在别名表的席位双双取到 None ⇒ `None == None` 成立 ⇒ **任何跨席消息静默吞进 self-inbox**，
且返回 rc=10（看起来像"幂等已存在"）。实测 19:07~19:13 吞掉 6 条真实跨席消息。

本工具只做一件事：把 self-inbox 里 `by != to` 的条目**按原文补投**给原收件人：
- **不冒充**原发件人：正文前面明确写「补投｜原发件人=X｜原时刻=Y｜原因=守卫误吞」
- 幂等：补投记录落 data/dispatch/self-inbox-replay.jsonl，同一条不补两次
- 默认 --dry-run，必须显式 --apply 才真投

rc：0 已补投/无需补投｜2 只做了 dry-run｜3 有补投失败
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INBOX = os.path.join(ROOT, "data", "dispatch", "self-inbox.jsonl")
LEDGER = os.path.join(ROOT, "data", "dispatch", "self-inbox-replay.jsonl")
TOOL = os.path.join(ROOT, "tools", "ag-chat.py")


def load(p):
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except FileNotFoundError:
        pass
    return out


def swallowed():
    """该补投的：by != to，且 to 不是裸 session-id 或占位符，且正文非空。"""
    done = {r.get("key") for r in load(LEDGER)}
    out = []
    for r in load(INBOX):
        by, to = (r.get("by") or "").strip(), (r.get("to") or "").strip()
        text = r.get("text") or ""
        if not by or not to or not text.strip():
            continue
        if by.lower() == to.lower():
            continue                       # 真·自投递，本来就该拦
        if to.startswith("session-") or to in ("任何席", "all", "全部"):
            continue                       # 收件人不可解析：补投也没用
        key = "%s|%s|%s" % (r.get("ts"), by, to)
        if key in done:
            continue
        out.append((key, r))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真补投（默认 dry-run）")
    a = ap.parse_args()
    todo = swallowed()
    if not todo:
        print("无需补投：self-inbox 里没有被误吞的跨席消息（或已补过）")
        return 0
    failed = 0
    for key, r in todo:
        head = ("【补投·守卫误吞】原发件人=%s｜原时刻=%s｜原因=self_addressed 守卫 None==None 假阳性（已修）\n"
                "——以下为原文，未经改动 ——\n" % (r.get("by"), r.get("ts")))
        text = head + (r.get("text") or "")
        if not a.apply:
            print("  [dry-run] → %-10s %d 字（原 %s）" % (r.get("to"), len(text), r.get("by")))
            continue
        # ★ 2026-12-01（TSK-DEL-0888）：--delivery 必填。补投的是被守卫误吞的 P0 告警
        #   ⇒ direct（P0 不能进 30 分钟摘要队列）。
        p = subprocess.run([sys.executable, TOOL, "send", "--delivery", "direct",
                            "--to", r.get("to"), "--text", text,
                            "--by", "chenxiaojiu", "--kind", "alert", "--prio", "p0",
                            "--wait", "0"], capture_output=True, text=True, timeout=180)
        ok = b'"sent": true' in (p.stdout or "").encode() or '"state"' in (p.stdout or "")
        print("  %s %-10s rc=%d" % ("✅" if ok else "❌", r.get("to"), p.returncode))
        if not ok:
            failed += 1
            continue
        with open(LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "replayed_at": r.get("ts"), "orig_by": r.get("by"),
                                "to": r.get("to"), "rc": p.returncode}, ensure_ascii=False) + "\n")
    return 3 if failed else (0 if a.apply else 2)


if __name__ == "__main__":
    sys.exit(main())
