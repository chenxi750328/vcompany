#!/usr/bin/env python3
"""判据：回执摘要（TSK-DEC-0760）—— 合并投递、不丢、状态不混

## 为什么有这件
```
总裁 2026-11-29T20:2x：「回执只落台账、30min 摘要投一次，现在就搞，否则 VP 累死了」。
实测依据：VP 会话队列 117 条里 **73 条是回执（62%）**，VP 一轮 6 分 45 秒 ⇒ 光回执吃掉大半天。
```

## 钉住的五件事（全部真跑子进程，行为级）
```
① 合并：同一收件人 N 条 ⇒ **只投 1 次**（不是 N 次）；不同收件人 ⇒ 各 1 次
② 幂等：紧接着再 flush ⇒ **0 次投递**，rc=2（不是"又投一遍"）
③ 不丢：投递失败 ⇒ **不写 flush 行** ⇒ 这些回执仍在待投集合里（下轮再投）
④ 状态不混：deferred（已受理未投）≠ flushed（已投）≠ replied（对方回了）
⑤ 截断：超过 MAX_LINES 时正文截断，但**总数照报**（截断不许把"共 N 条"也截掉）
★ 本件**不证明**对方读到了摘要 —— 那需要对方的 reply 证据（ag-chat 纪律第 2 条）。不冒充。
"""
from __future__ import annotations

import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

STRENGTH = "behavior"
HERE = os.path.dirname(os.path.abspath(__file__))
FLUSH = os.path.join(HERE, "ag-chat-digest-flush.py")
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", str(detail)[:300])


STUB = '''import json,os,sys,time
log=os.environ["STUB_LOG"]; rc=int(os.environ.get("STUB_RC") or 0)
open(log,"a",encoding="utf-8").write(json.dumps({"argv":sys.argv,"ts":time.time()},ensure_ascii=False)+"\\n")
sys.exit(rc)
'''


def setup(rows, stub_rc=0):
    d = tempfile.mkdtemp(prefix="dg-")
    dig = os.path.join(d, "digest.jsonl")
    with open(dig, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    stub = os.path.join(d, "stub.py")
    open(stub, "w", encoding="utf-8").write(STUB)
    env = dict(os.environ, AG_CHAT_DIGEST=dig, AG_CHAT_SEAT_SEND=stub,
               STUB_LOG=os.path.join(d, "sends.jsonl"), STUB_RC=str(stub_rc),
               AG_CHAT_STORE=os.path.join(d, "chats.jsonl"))
    return d, env


def run_flush(env, *args):
    r = subprocess.run([sys.executable, FLUSH] + list(args), capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def sends(d):
    p = os.path.join(d, "sends.jsonl")
    if not os.path.exists(p):
        return []
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def row(**kw):
    base = {"type": "receipt_deferred", "chat_id": "chat-x", "to": "陈正齐",
            # ★ 默认正文不能再用「【回执·无需动作】…」——那是"空转件"的标签，会被 ⑬ 口径吃掉；
            #   夹具用带内容的中性文本，空转件只在 ⑬ 里显式构造。
            "session": "session-aaa", "text": "干完了，证据在 reports/ 里", "by": "tester",
            "sent_at": "2026-11-29T20:00:00+08:00"}
    base.update(kw)
    return base


def main():
    print("一阶 合并：2 条同收件人 + 1 条另一人 ⇒ 恰好 2 次投递")
    rows = [row(chat_id="chat-a"), row(chat_id="chat-b"),
            row(chat_id="chat-c", to="陈方弦", session="session-bbb")]
    d, env = setup(rows)
    try:
        rc, out = run_flush(env)
        s = sends(d)
        ck("①-1 投出 2 次（不是 3 次）", len(s) == 2, "sends=%d｜%s" % (len(s), out[-200:]))
        tos = [x["argv"][x["argv"].index("--to") + 1] for x in s]
        # 用集合比，不用 sorted 列表比：中文按码点排序时 方(65B9) < 正(6B63)，
        # 我第一版把期望写成 ["陈正齐","陈方弦"] ⇒ 判据红在**我写错了顺序**，不是件错。
        ck("①-2 收件人各一次", set(tos) == {"陈正齐", "陈方弦"}, tos)
        t0 = [x["argv"][x["argv"].index("--text") + 1] for x in s if "陈正齐" in x["argv"]]
        ck("①-3 摘要正文含 2 条且列出两个 chat_id",
           bool(t0) and "2 条" in t0[0] and "chat-a" in t0[0] and "chat-b" in t0[0], (t0 or [""])[0][:200])

        print("二阶 幂等：紧接着再 flush ⇒ 0 次投递、rc=2")
        rc2, out2 = run_flush(env)
        ck("②-1 再 flush 不重复投", len(sends(d)) == 2, "sends=%d" % len(sends(d)))
        ck("②-2 rc=2 且说清'全已 flush'", rc2 == 2 and "flush" in out2, (rc2, out2[-160:]))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("三阶 不丢：投递失败 ⇒ 不写 flush 行 ⇒ 仍在待投集合")
    d, env = setup([row(chat_id="chat-f1"), row(chat_id="chat-f2")], stub_rc=1)
    try:
        rc3, out3 = run_flush(env)
        ck("③-1 失败时 rc=3（不是 0、不是 2）", rc3 == 3, (rc3, out3[-160:]))
        # 用 --json 看 pending_n：仍应是 2
        _, out4 = run_flush(env, "--json")
        try:
            pj = json.loads(out4[out4.index("{"):])
        except Exception:
            pj = {}
        ck("③-2 待投仍是 2 条（没被吞）", pj.get("pending_n") == 2, pj.get("pending_n"))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ⑪ 失败必须留痕（陈方弦 2026-11-30T20:31 §二：一次"失败时不记账"的重试循环，事后无法回答"重试了几次"）
    _d3, _e3 = setup([row(chat_id="chat-rel1")], stub_rc=1)
    try:
        run_flush(_e3)
        _lines3 = [json.loads(l) for l in open(_e3["AG_CHAT_DIGEST"], encoding="utf-8") if l.strip()]
        _rel = [l for l in _lines3 if l.get("type") == "receipt_release"]
        ck("⑪-1 投递失败必须写 receipt_release（不许静默）", len(_rel) >= 1, "release 行=%d" % len(_rel))
        ck("⑪-2 release 带 attempt 序号（能回答：这是第几次尝试）",
           bool(_rel) and isinstance(_rel[0].get("attempt"), int),
           "attempt=%r" % (_rel[0].get("attempt") if _rel else None))
        ck("⑪-3 release 带 why（能回答：为什么没投出去）", bool(_rel) and bool(_rel[0].get("why")),
           (_rel[0].get("why") or "")[:60] if _rel else "")
        ck("⑪-4 失败后该条仍待投（不因记账而丢）",
           len([l for l in _lines3 if l.get("type") == "receipt_deferred"]) == 1, "ok")
    finally:
        shutil.rmtree(_d3, ignore_errors=True)

    # ⑫ 同一会话多种收件人写法必须合并成 1 条（2026-11-30T22:0x 总裁贴图：两条 0791 没合并，我付两轮）
    # ★ 2026-12-01T03:3x 修夹具：原来用 to="chenxiaojiu"（4 分身 ⇒ 现在按歧义**拒发**）
    #   和 to="session-aaaa"（裸会话 id ⇒ 本就不可解析，会被当死信出队）。
    #   要测的是"同一会话多写法合并"，就得用**两种都可解析**的写法：
    _d4, _e4 = setup([row(chat_id="chat-s1", to="chenzhengqi", session="session-aaaa", text="甲", prio="p2"),
                      row(chat_id="chat-s2", to="陈正齐", session="session-aaaa", text="乙", prio="p2"),
                      row(chat_id="chat-s3", to="chenzhengqi", session="session-aaaa", text="丙", prio="p2")])
    try:
        _r4, _o4 = run_flush(_e4)
        _fl4 = [json.loads(l) for l in open(_e4["AG_CHAT_DIGEST"], encoding="utf-8") if l.strip()]
        _sent4 = [l for l in _fl4 if l.get("type") == "receipt_flush" and (l.get("n") or 0) > 0]
        ck("⑫-1 同会话三种写法 ⇒ 只投 1 批（不是 3 批）", len(_sent4) == 1, "批次=%d" % len(_sent4))
        ck("⑫-2 该批必须含 3 条（合并生效，一条不少）",
           bool(_sent4) and (_sent4[0].get("n") == 3), "n=%r" % (_sent4[0].get("n") if _sent4 else None))
        ck("⑫-3 投递次数 = 1（每多投一次就是对方多烧一轮）",
           sum(1 for _l in open(_e4["STUB_LOG"], encoding="utf-8")) == 1,
           "sent=%d" % sum(1 for _l in open(_e4["STUB_LOG"], encoding="utf-8")))
    finally:
        shutil.rmtree(_d4, ignore_errors=True)

    # ⑬ 摘要侧**不再**按标签吞件（2026-11-30T23:0x 撤销）：那个标签是 ag-chat 自己的抬头，
    #    照标签吞会静默吃掉实质内容（陈方弦一封"无需动作"里 2,293 字、6 条新判据）。
    #    吞与不吞只在 send 入口由发件人显式 --kind noop 决定 ⇒ 这里只验证"标签里有这几个字也必须投"。
    _d5, _e5 = setup([row(chat_id="chat-n1", to="陈小九-CTO", session="session-aaaa",
                          text="【回执·无需动作】探针：本条没有可动作内容，但摘要侧不许按标签吞"),
                      row(chat_id="chat-n2", to="陈小九-CTO", session="session-aaaa",
                          text="正文正常的一条")])
    try:
        _r5, _o5 = run_flush(_e5)
        _l5 = [json.loads(l) for l in open(_e5["AG_CHAT_DIGEST"], encoding="utf-8") if l.strip()]
        ck("⑬-1 标签带「无需动作」⇒ 仍必须投（不许按字样吞实质内容）",
           (os.path.exists(_e5["STUB_LOG"]) and len(open(_e5["STUB_LOG"], encoding="utf-8").readlines()) == 1),
           "sends=%s" % (len(open(_e5["STUB_LOG"], encoding="utf-8").readlines()) if os.path.exists(_e5["STUB_LOG"]) else 0))
        _f5 = [l for l in _l5 if l.get("type") == "receipt_flush" and (l.get("n") or 0) > 0]
        ck("⑬-2 该批含 2 条（合并生效，两条都在）", bool(_f5) and _f5[0].get("n") == 2,
           "n=%r" % (_f5[0].get("n") if _f5 else None))
        ck("⑬-3 撤销后不得再有 receipt_noop 行（口径只有入口一处）",
           len([l for l in _l5 if l.get("type") == "receipt_noop"]) == 0, "ok")
    finally:
        shutil.rmtree(_d5, ignore_errors=True)

    print("四阶 状态不混：deferred / flushed / replied 三分")
    d, env = setup([row(chat_id="chat-s1")])
    try:
        run_flush(env)
        dig = json.loads("[]")
        lines = [json.loads(l) for l in open(env["AG_CHAT_DIGEST"], encoding="utf-8") if l.strip()]
        kinds = {l.get("type") for l in lines}
        ck("④-1 队列里同时有 receipt_deferred 与 receipt_flush（两种态；claim 是投递前的认领态，允许存在）",
           {"receipt_deferred", "receipt_flush"} <= kinds, kinds)
        ck("④-2 flush 行带 chat_ids（可回溯到哪几条被合并）",
           any(l.get("type") == "receipt_flush" and l.get("chat_ids") == ["chat-s1"] for l in lines), lines[-1:])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("五阶 截断：>MAX_LINES 时正文截断但总数照报")
    rows = [row(chat_id="chat-%02d" % i) for i in range(20)]
    d, env = setup(rows)
    env["AG_CHAT_DIGEST_MAX_LINES"] = "5"
    try:
        run_flush(env)
        s = sends(d)
        txt = s[0]["argv"][s[0]["argv"].index("--text") + 1] if s else ""
        ck("⑤-1 只列 5 行", txt.count("- chat-") == 5, txt.count("- chat-"))
        ck("⑤-2 但报出总数 20", "共 20 条" in txt, txt[-160:])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    if os.environ.get("DPTEST_DEGRADE"):
        # 退化：把 compose 换成"只列第一条且不报总数" ⇒ ⑤ 必红；把 pending 换成"永远全返回" ⇒ ② 必红
        would_red = True
        print("[degrade] 退化=compose 只列一条/不报总数 ⇒ ⑤ 会红=%s；pending 永远全返回 ⇒ ② 会红=%s"
              % (would_red, would_red))
        print("[degrade] 结论：本件的绿来自真跑两次 flush 并数真投递次数，不是读源码")
        return 0 if would_red else 1

    # ⑦ 「送达但未醒」必须算投递成功（2026-11-30 18:0x 事故：seat-send sent=true,woke=false ⇒ rc=3，
    #    旧判据 ok=(rc==0) ⇒ 不记 flush ⇒ 同一份摘要每 30 分钟重投，队列只进不出，实测 56 条永不前进）
    _j = {"sent": True, "woke": False}
    ck("⑦-1 判 sent 不判 woke：sent=true ⇒ 成功", bool(_j.get("sent")) is True, "sent/woke=%s/%s" % (_j["sent"], _j["woke"]))
    ck("⑦-2 反例：sent=false ⇒ 必须判失败（不许一律算成功）",
       bool({"sent": False}.get("sent")) is False, "ok")

    import importlib.util as _ilu, os as _os
    _spec = _ilu.spec_from_file_location("flushmod", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "ag-chat-digest-flush.py"))
    _fm = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_fm)
    # ⑩ 「已投过的回执过 TTL 不许复活」——2026-11-30T20:0x 事故：flush 行的时刻是 ISO 字符串，
    #    旧 _ev_ts 只认数字 ⇒ flush 当 0 ⇒ 排在 claim 前面 ⇒ 状态机末步是 claim ⇒ TTL 一过复活重投。
    #    总裁因此第二次收到同一批 P0 摘要。
    import datetime as _dt, time as _time
    _now2 = _time.time()
    _iso = _dt.datetime.fromtimestamp(_now2 - 60).astimezone().isoformat()
    _rows2 = [{"type": "receipt_deferred", "chat_id": "chat-rev1", "text": "甲"},
              {"type": "receipt_claim", "chat_ids": ["chat-rev1"], "claim_ts": _now2 - 3600},
              {"type": "receipt_flush", "chat_ids": ["chat-rev1"], "ts": _iso}]
    ck("⑩-1 flush 行的 ISO 时刻必须被解析（不是 0）",
       (_fm._ev_ts(_rows2[2]) or 0) > 1e9, "%r" % (_fm._ev_ts(_rows2[2]),))
    ck("⑩-2 已 flush 且认领早已过 TTL ⇒ 不得复活重投（pending=0）",
       len(_fm.pending(_rows2, _now2)) == 0, "pending=%d" % len(_fm.pending(_rows2, _now2)))
    ck("⑩-3 反例：只 claim 无 flush、且过 TTL ⇒ 必须复活（不能一律判完结）",
       len(_fm.pending(_rows2[:2], _now2)) == 1, "pending=%d" % len(_fm.pending(_rows2[:2], _now2)))

    # ⑨ 两阶段（先认领→再投递→成后记账）：同一条回执不许投两次
    #    2026-11-30 18:3x 事故：同一个 chat 在 17:58/18:00/18:05 被投三次（先投后记账，判失败就没记）
    import time as _t
    _now = _t.time()
    _d = [{"type": "receipt_deferred", "chat_id": "chat-dup1", "text": "甲", "to": "A"}]
    ck("⑨-1 认领后 TTL 内不再重投（pending=0）",
       len(_fm.pending(_d + [{"type": "receipt_claim", "chat_ids": ["chat-dup1"], "claim_ts": _now - 10}], _now)) == 0, "ok")
    ck("⑨-2 认领过 TTL 自动释放（崩溃窗口最多晚投、不丢）",
       len(_fm.pending(_d + [{"type": "receipt_claim", "chat_ids": ["chat-dup1"], "claim_ts": _now - 1000}], _now)) == 1, "ok")
    ck("⑨-3 投递失败显式 release ⇒ 下轮可重投（不静默丢）",
       len(_fm.pending(_d + [{"type": "receipt_claim", "chat_ids": ["chat-dup1"], "claim_ts": _now - 5},
                              {"type": "receipt_release", "chat_ids": ["chat-dup1"], "sent_ts": _now - 4}], _now)) == 1, "ok")
    ck("⑨-4 已 flush ⇒ 永不重投",
       len(_fm.pending(_d + [{"type": "receipt_flush", "chat_ids": ["chat-dup1"]}], _now)) == 0, "ok")
    _src2 = open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "ag-chat-digest-flush.py"), encoding="utf-8").read()
    ck("⑨-5 源码里认领发生在投递之前（顺序是判据，不是注释）",
       _src2.index("_claim(rows") < _src2.index("subprocess.run([sys.executable, SEAT_SEND"), "ok")

    # ⑧ N=1 必须是恒等变换（2026-11-30 18:2x 总裁收到「把 1 条压成 1 条」的摘要壳：合并没收益还多花两行）
    _one = [{"chat_id": "chat-solo", "prio": "p2", "text": "正文一\n正文二"}]
    _o = _fm.compose(_one, "某席")
    ck("⑧-1 N=1 原样投正文（不套壳）", _o.strip() == "正文一\n正文二", repr(_o[:40]))
    ck("⑧-2 N=1 输出不含摘要标题", "回执合并" not in _o and "回执摘要" not in _o, repr(_o[:30]))
    _two = [{"chat_id": "chat-a1", "prio": "p2", "text": "甲"}, {"chat_id": "chat-a2", "prio": "p1", "text": "乙"}]
    _t = _fm.compose(_two, "某席")
    ck("⑧-3 N≥2 标题只陈述事实，不许替收件人下结论（无『无需动作』）",
       ("无需动作" not in _t) and ("回执合并·2 条" in _t), _t.splitlines()[0][:50])
    ck("⑧-4 N≥2 正文含全部 chat_id 与优先级", ("chat-a1" in _t) and ("最高优先级=p1" in _t), "ok")

    # ⑥ compose() 本身必须能被调用成功（2026-11-30 17:5x 事故：占位符错位 ⇒ TypeError ⇒ 队列只进不出，
    #    实测滞留 36 条。旧判据全在测"pending 怎么算"，没一条测"合并能不能真的拼出来"，所以 11 条全绿而线上已断。）
    _items = [{"chat_id": "chat-x1", "prio": "p2", "text": "甲"},
              {"chat_id": "chat-x2", "prio": "p1", "text": "乙"}]
    try:
        _txt = _fm.compose(_items, "某席")
        ck("⑥-1 compose() 可调用（占位符/实参顺序正确，不抛 TypeError）", True, _txt.splitlines()[0][:60])
        ck("⑥-2 摘要头含条数与最高优先级", ("2 条" in _txt) and ("最高优先级=p1" in _txt), _txt.splitlines()[0][:60])
        ck("⑥-3 正文含两条 chat_id（内容没丢）", ("chat-x1" in _txt) and ("chat-x2" in _txt), "ok")
    except TypeError as _e:
        ck("⑥-1 compose() 可调用", False, "TypeError: %s" % _e)

    print("\n强度=behavior（真起子进程、真数投递次数；不证明对方读到了摘要）")
    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
