#!/usr/bin/env python3
"""给出一个**可直接用于关单 C1** 的引用：`<session_id>:<seq>`。

为什么需要它：C1 要求 --confirm-msg / --reviewer-msg / --reason-msg 指向**带正文的 user/assistant 消息**。
手搓 `zstd -dc … | grep seq` 很容易挑到空正文的 step/tool 事件（实测踩过：挑到的 seq 全是 empty_text），
然后被拒成 `C1 = empty_text`，误以为门禁坏了。本工具用 task-gate 的**同一个读法**（_event_text）筛。

用法：
  python3 tools/closure-ref.py --session <session_id>            # 该会话最新的带正文消息
  python3 tools/closure-ref.py --session <sid> --role user        # 只要 user/message
  python3 tools/closure-ref.py --session <sid> --min-len 40 --all # 打印多个候选
"""
import argparse, importlib.util, json, os, subprocess, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESS_ROOT = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")


def _gate():
    sp = importlib.util.spec_from_file_location("tg", os.path.join(BASE, "tools/task-gate.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def events(session_id):
    base = os.path.join(SESS_ROOT, session_id)
    if not os.path.isdir(base):
        sys.exit("E_NO_SESSION: %s 下没有 %s" % (SESS_ROOT, session_id))
    z = os.path.join(base, "session.v4.jsonl.zstd")
    p = os.path.join(base, "session.v4.jsonl")
    if os.path.exists(z):
        raw = subprocess.run(["zstd", "-dc", z], capture_output=True, timeout=180).stdout.decode("utf-8", "replace")
    elif os.path.exists(p):
        raw = open(p, encoding="utf-8", errors="replace").read()
    else:
        sys.exit("E_NO_LOG: %s 下没有会话日志" % base)
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except ValueError:
            continue


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--role", default="any", choices=["any", "user", "assistant"])
    ap.add_argument("--min-len", type=int, default=40)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    m = _gate()
    want = {"any": ("user/message", "assistant/message"),
            "user": ("user/message",),
            "assistant": ("assistant/message",)}[a.role]
    hits = []
    for e in events(a.session):
        if e.get("type") not in want:
            continue
        t = (m._event_text(e) or "").strip()
        if len(t) >= a.min_len:
            hits.append({"ref": "%s:%s" % (a.session, e.get("seq")),
                         "type": e.get("type"), "len": len(t), "head": t[:60].replace("\n", " ")})
    if not hits:
        print(json.dumps({"ok": False, "code": "E_NO_TEXT_MESSAGE",
                          "note": "该会话没有满足 min_len 的带正文消息（调小 --min-len 或换会话）"},
                         ensure_ascii=False))
        return 1
    out = hits if a.all else [hits[-1]]
    print(json.dumps({"ok": True, "ref": out[-1]["ref"], "candidates": out if a.all else None},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
