#!/usr/bin/env python3
import json
import subprocess

ZSTD = "/home/cx/.dsh-02/sessions/--home-cx-dptest--/session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6/session.v4.jsonl.zstd"
proc = subprocess.run(["zstd", "-dc", ZSTD], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)

want = {5386, 5387, 5391}
for raw in proc.stdout.splitlines():
    ev = json.loads(raw)
    data = ev.get("data") or {}
    t = data.get("turn") if isinstance(data, dict) else None
    typ = ev.get("type")
    if typ == "user/message":
        content = data.get("content") or []
        text = "".join(c.get("text", "") for c in content if isinstance(c, dict))
        src = data.get("source")
        if t in want or "schedule" in text or "会话间" in text or "总裁" in text[:40]:
            if ev.get("time", 0) >= 1792488288000:
                print("USER", ev.get("seq"), "turn", t, "src", src, text[:320].replace("\n", " | "))
                print("----")
    if t != 5386:
        continue
    if typ == "tool/call":
        name = data.get("name")
        args = data.get("arguments") or ""
        if any(k in args for k in ("reply-im", "create_goal", "subagent", "编制", "session_send")):
            print("CALL5386", name, args[:400].replace("\n", " "))
    if typ == "assistant/message" and data.get("step") == 59:
        msg = data.get("message") or {}
        content = msg.get("content") or []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                print("\n==== 5386 FINAL ====\n")
                print(c.get("text", "")[:2500])
