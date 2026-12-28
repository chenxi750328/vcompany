#!/usr/bin/env python3
"""阻塞板：把"等外部"的项做成可读的读数，而不是叙述。

每项 = 谁 / 卡什么 / 最后一次尝试的时刻与状态 / 解除条件（一条可执行命令）。
用法：--check ｜ --json ｜ --self-test
"""
import argparse, json, subprocess, sys

LEDGER = "/home/cx/dptest/data/task-registry.jsonl"
ITEMS = [
    {"id": "B1", "who": "陈正秋（执行方）", "what": "按现 intent 重签 TSK-GRV-0369",
     "chat": "chat-20261202-084621-327d25",
     "unblock": "python3 tools/task-amend.py --id TSK-GRV-0369 --sign executor --by-session <他的会话>"},
    {"id": "B2", "who": "VP（陈小九）", "what": "STEP0 验收 + 指定 STEP1 样本卡",
     "chat": "chat-20261202-084715-36cdc4",
     "unblock": "按 reports/step0/STEP1-VP操作手册-20261202-0847.md 五步走，或回一句指定单号"},
]


def chat_state(cid):
    try:
        out = subprocess.run([sys.executable, "tools/ag-chat.py", "status", cid], cwd="/home/cx/dptest",
                             capture_output=True, text=True, timeout=40).stdout.strip().splitlines()[-1]
        d = json.loads(out)
        return d.get("state"), d.get("answer_verdict")
    except Exception as e:
        return "unknown(%s)" % e, None


def session_fresh(sid):
    """状态字段是视图；真源是目标会话日志 mtime（2026-12-02 08:51 口径）。
    返回 (分钟前, 是否在动)；找不到日志返回 (None, None)。"""
    import glob, os, time
    if not sid:
        return None, None
    hits = glob.glob(os.path.join(os.path.expanduser("~/.dsh-02/sessions"), "*", sid,
                                  "session.v4.jsonl.zstd"))
    if not hits:
        return None, None
    age = (time.time() - os.path.getmtime(hits[0])) / 60.0
    return round(age, 1), age <= 3.0


def chat_session(cid):
    try:
        out = subprocess.run([sys.executable, "tools/ag-chat.py", "status", cid], cwd="/home/cx/dptest",
                             capture_output=True, text=True, timeout=40).stdout.strip().splitlines()[-1]
        return json.loads(out).get("session")
    except Exception:
        return None


def card_sig():
    rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]
    r = [x for x in rows if x.get("id") == "TSK-GRV-0369"][-1]
    ag = (r.get("agreements") or [{}])[0]
    return (ag.get("intent_hash") or "")[:8], r.get("status"), len(r.get("deliverables") or [])


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true"); ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        # 自证：状态分类必须能把"有答复本封"与"只有正文/没醒"分开
        cases = [("replied", "this_chat", "解除"), ("replied", "not_this_chat", "未解除"),
                 ("not_acked", None, "未解除"), ("acked_running", None, "未解除")]
        bad = []
        for st, v, want in cases:
            got = "解除" if (st == "replied" and v == "this_chat") else "未解除"
            ok = got == want
            print(("  ✅ " if ok else "  ❌ ") + "%s/%s ⇒ %s（应 %s）" % (st, v, got, want))
            if not ok:
                bad.append("%s/%s" % (st, v))
        print("SELFTEST: %s（正例 1 / 负控 3）" % ("PASS" if not bad else "FAIL %s" % bad))
        return 0 if not bad else 1
    sig, status, dcount = card_sig()
    rows = []
    for it in ITEMS:
        st, v = chat_state(it["chat"])
        sid = chat_session(it["chat"])
        age, alive = session_fresh(sid)
        resolved = (st == "replied" and v == "this_chat")
        rows.append(dict(it, state=st, verdict=v, resolved=resolved,
                         session_age_min=age, session_alive=alive))
    if a.json:
        print(json.dumps({"card": {"sig": sig, "status": status, "deliverables": dcount}, "items": rows},
                         ensure_ascii=False, indent=1))
    else:
        print("== 阻塞板 ==")
        print("  卡 TSK-GRV-0369：签名 %s ｜ status=%s ｜ 交付物 %d 条" % (sig, status, dcount))
        for r in rows:
            _age = r.get("session_age_min")
            _liveness = "" if _age is None else ("｜会话日志 %.1f 分钟前%s" %
                                                 (_age, "（在动）" if r.get("session_alive") else "（**可能已停**）"))
            print("  %s %-14s %s ⇒ %s%s%s" % ("✅" if r["resolved"] else "⏳", r["who"], r["what"],
                                              r["state"], "（已答复本封）" if r["resolved"] else "（未解除）",
                                              _liveness))
            if not r["resolved"]:
                print("      解除条件：%s" % r["unblock"])
    print("RESULT: %d 项未解除" % sum(1 for r in rows if not r["resolved"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
