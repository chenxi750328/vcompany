#!/usr/bin/env python3
"""_test-ag-interface-metrics.py —— 接口面度量的自证（总裁 2026-11-30 16:5x 令）

每个用例都带**反例**：判据若退化成"永远绿"或"永远红"，这里必须先红。
"""
import importlib.util
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("aim", os.path.join(ROOT, "tools", "ag-interface-metrics.py"))
aim = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aim)

ok = bad = 0
FAIL = []


def chk(name, cond, detail=""):
    global ok, bad
    if cond:
        ok += 1
        print("  ✅ %s｜%s" % (name, detail))
    else:
        bad += 1
        FAIL.append(name)
        print("  ❌ %s｜%s" % (name, detail))


NOW = 1800000000.0


def chat(cid, to, h, state="replied", sess="s1", sent=NOW - 600):
    return {"chat_id": cid, "to": to, "from": "chenxiaojiu", "hash": h, "state": state,
            "session": sess, "sent_ts": sent, "sent_at": ""}


print("== ① 冗余：同 收件人+会话+hash 的两条算 1 条重复")
rows = [chat("c1", "A", "h1"), chat("c2", "A", "h1"), chat("c3", "A", "h2")]
m = aim.chat_metrics(rows, NOW - 86400, NOW)
chk("①-1 重复计 1 条（不是 2 条）", m["dup_messages"] == 1, "dup=%d" % m["dup_messages"])
chk("①-2 冗余率 = 1/3（保留 4 位）", abs(m["dup_rate"] - 1 / 3) < 1e-3, "rate=%s" % m["dup_rate"])

print("== ② 不同收件人同内容 ⇒ **不算重复**（同一份内容发给两个人是两件事）")
rows2 = [chat("c1", "A", "h1"), chat("c2", "B", "h1")]
m2 = aim.chat_metrics(rows2, NOW - 86400, NOW)
chk("② 收件人不同 ⇒ dup=0", m2["dup_messages"] == 0, "dup=%d" % m2["dup_messages"])

print("== ③ 未收口：acked_no_reply **不算**（回执不需要回复）")
rows3 = [chat("c1", "A", "h1", state="acked_no_reply"),
         chat("c2", "A", "h2", state="not_acked"),
         chat("c3", "A", "h3", state="replied")]
m3 = aim.chat_metrics(rows3, NOW - 86400, NOW)
chk("③ unclosed 只数 not_acked", m3["unclosed"] == 1 and abs(m3["unclosed_rate"] - 1 / 3) < 1e-3,
    "unclosed=%d rate=%s" % (m3["unclosed"], m3["unclosed_rate"]))

print("== ④ 窗口外的不计（否则「近 24h」变成「历史总量」）")
rows4 = [chat("c1", "A", "h1", sent=NOW - 200000)]
m4 = aim.chat_metrics(rows4, NOW - 86400, NOW)
chk("④ 窗口外 ⇒ messages=0", m4["messages"] == 0, "messages=%d" % m4["messages"])

print("== ⑤ 末态胜：同 chat_id 两行取最后一行（台账是 append-only）")
rows5 = [chat("c1", "A", "h1", state="not_acked"), chat("c1", "A", "h1", state="replied")]
m5 = aim.chat_metrics(rows5, NOW - 86400, NOW)
chk("⑤ 末行 replied ⇒ unclosed=0", m5["unclosed"] == 0, "unclosed=%d states=%s" % (m5["unclosed"], m5["states"]))

print("== ⑥ 合并队列：已 flush 的不算待投；滞留才记排队空转")
dig = [{"type": "receipt_deferred", "chat_id": "x1", "sent_ts": NOW - 3600},
       {"type": "receipt_deferred", "chat_id": "x2", "sent_ts": NOW - 60},
       {"type": "receipt_flush", "chat_ids": ["x1"]}]
dm = aim.digest_metrics(dig, NOW)
chk("⑥-1 已 flush 的不计待投", dm["pending"] == 1, "pending=%d" % dm["pending"])
chk("⑥-2 滞留条数只数超阈值的", dm["stale_over_%dmin" % aim.STALE_MIN] == 0, "stale=%s" % dm)

print("== ⑦ TASK 时间解析：ISO 串/秒/毫秒三种都认（只认一种会静默给 0）")
import datetime as _dt
_exp = _dt.datetime.fromisoformat("2026-11-30T16:00:00+08:00").timestamp()
chk("⑦-1 ISO 串（与 fromisoformat 独立算的值对齐）", abs(aim._epoch("2026-11-30T16:00:00+08:00") - _exp) < 2,
    "%s vs %s" % (aim._epoch("2026-11-30T16:00:00+08:00"), _exp))
chk("⑦-2 秒", aim._epoch(1796035200) == 1796035200.0, "%s" % aim._epoch(1796035200))
chk("⑦-3 毫秒", abs(aim._epoch(1796035200000) - 1796035200.0) < 1e-3, "%s" % aim._epoch(1796035200000))
chk("⑦-4 空值 ⇒ 0（不猜成现在）", aim._epoch(None) == 0.0 and aim._epoch("") == 0.0, "0")

print("== ⑧ TASK：新建按 created_ts、关闭按 updated_ts（拿建单时刻数关闭永远是 0）")
reg = [{"id": "T1", "owner_seat": "A", "status": "open", "created_ts": "2026-11-30T10:00:00+08:00"},
       {"id": "T2", "owner_seat": "A", "status": "closed", "created_ts": "2026-11-01T10:00:00+08:00",
        "updated_ts": "2026-11-30T11:00:00+08:00"}]
tm = aim.task_metrics(reg, 1796000000.0, 1796100000.0)
chk("⑧-1 窗口内新建=1", tm["created_in_window"] == 1, "created=%d" % tm["created_in_window"])
chk("⑧-2 窗口内关闭=1（按 updated_ts 判）", tm["closed_in_window"] == 1, "closed=%d" % tm["closed_in_window"])

print("== ⑨ 空窗口 ⇒ rc=22（未测到 ≠ 达标），不是 rc=0")
_t = tempfile.mkdtemp()
os.environ["AG_CHAT_STORE"] = os.path.join(_t, "none.jsonl")
os.environ["AG_CHAT_DIGEST"] = os.path.join(_t, "none2.jsonl")
os.environ["TASK_REGISTRY"] = os.path.join(_t, "none3.jsonl")
p = aim.build(hours=24)
chk("⑨ 空窗口 ⇒ rc=22", p["code"] == 22, "code=%s why=%s" % (p["code"], p["why"]))

print("== ⑩ 坏项判据真的会红：冗余率 7% > 5% ⇒ REDUNDANT_SEND")
os.environ["AG_CHAT_STORE"] = os.path.join(_t, "c.jsonl")
with open(os.environ["AG_CHAT_STORE"], "w", encoding="utf-8") as f:
    import time as _tt
    base = _tt.time() - 600
    for i, (cid, h) in enumerate([("c1", "h1"), ("c2", "h1"), ("c3", "h1"), ("c4", "h9")]):
        f.write(json.dumps(chat(cid, "A", h, sent=base)) + "\n")
p2 = aim.build(hours=24)
chk("⑩ 冗余 50% ⇒ 判红且 rc=3",
    any(x["kind"] == "REDUNDANT_SEND" for x in p2["findings"]) and p2["code"] == 3,
    "findings=%s code=%s" % ([x["kind"] for x in p2["findings"]], p2["code"]))

print("== ⑪ 不许有第二支会话扫描器（必须复用 usage-attrib.scan_turns）")
src = open(os.path.join(ROOT, "tools", "ag-interface-metrics.py"), encoding="utf-8").read()
chk("⑪ 无 zstd 解压/无 sessions 通配", "zstd -dc" not in src and "sessions/**" not in src, "ok")
chk("⑫ 复用 usage-attrib.scan_turns", "scan_turns" in src and "usage-attrib.py" in src, "ok")

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(0 if bad == 0 else 1)
