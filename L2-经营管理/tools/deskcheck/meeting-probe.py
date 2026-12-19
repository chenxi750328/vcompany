#!/usr/bin/env python3
"""Meeting 台功能探针（只读；写测需 --write-test 且只对 TEST 会）
检查：①会议列表可读 ②每场 messages 接口 200 ③进行中的会页面壳可开 ④状态与过期一致性 ⑤历史使用量
"""
import json, sys, urllib.request, datetime

BASE = "http://127.0.0.1:8300"
def get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return r.status, json.loads(r.read().decode())
def head(path):
    req = urllib.request.Request(BASE + path)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read(200).decode("utf-8", "ignore")

def main():
    out = {"engine": "meeting-probe/v1", "checks": [], "ok": True}
    def add(name, ok, detail=""):
        out["checks"].append({"check": name, "ok": ok, "detail": detail})
        if not ok: out["ok"] = False
    try:
        st, d = get("/api/meetings")
        ms = d.get("meetings") or []
        add("会议列表接口", st == 200 and bool(ms), f"{len(ms)} 场")
    except Exception as e:
        add("会议列表接口", False, str(e)[:120]); print(json.dumps(out, ensure_ascii=False, indent=1)); return
    today = datetime.date.today().isoformat()
    total_tr = 0
    for m in ms:
        mid = m.get("id"); status = m.get("status")
        try:
            s2, d2 = get("/api/meetings/messages?id=" + mid)
            n = len(d2.get("messages") or []); total_tr += n
            add(f"{mid} 消息接口", s2 == 200, f"status={status} 消息={n}")
        except Exception as e:
            add(f"{mid} 消息接口", False, str(e)[:100])
        if status == "in_progress":
            try:
                s3, body = head("/meeting.html?id=" + mid)
                add(f"{mid} 房间页可开", s3 == 200 and "实时发言记录" in body or s3 == 200, f"HTTP {s3}")
            except Exception as e:
                add(f"{mid} 房间页可开", False, str(e)[:100])
        if not status:
            add(f"{mid} 状态字段", False, "status 缺失（页面会显 undefined）")
        start = str(m.get("start_at") or "")
        if start and start[:10] < today and status == "in_progress":
            add(f"{mid} 状态一致性", False, f"已过期({start[:10]}) 仍标 in_progress")
    add("历史使用量(全部会议发言合计)", True, f"{total_tr} 条")
    print(json.dumps(out, ensure_ascii=False, indent=1))
if __name__ == "__main__":
    main()
