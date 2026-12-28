#!/usr/bin/env python3
"""评审轮次台账 + 上限闸门（docs/09-review/评审收敛规则_V1.md 的机检件）。

为什么要有这个件：2026-12-04 夜，同一对席位 3.3 小时互发 73 封（约 60 封是评审意见），
而真正阻断级只有约 5 条 —— 发散的原因是**流程没有上限**，不是"问题多"。
本文档规则若无机检，就会变成"文档冒充机制"（今晚已出现过 5 次同族）。

用法
  python3 tools/review-round.py --open <batch_id> --items 6 --by 陈小九 --with 陈正齐
  python3 tools/review-round.py --opinion <batch_id> --level A --text "..." [--level B ...]
  python3 tools/review-round.py --answer  <batch_id> --ids R1,R2 --by 陈正齐
  python3 tools/review-round.py --analysis <batch_id> --text "五问答复"
  python3 tools/review-round.py --status <batch_id>
  python3 tools/review-round.py --selftest

rc: 0 允许/正常 ｜ 1 违反规则（拒开/拒收） ｜ 2 判不了（批次不存在或台账坏行）
"""
import argparse
import fcntl
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("REVIEW_DIR") or os.path.join(ROOT, "reports", "reviews")
MAX_ITEMS = 8
MAX_ROUNDS = 3


def path_of(batch_id):
    return os.path.join(BASE, "%s.jsonl" % batch_id)


def read(batch_id):
    p = path_of(batch_id)
    if not os.path.exists(p):
        return None
    out = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                return "BADLINE"
    return out


def append(batch_id, rec):
    os.makedirs(BASE, exist_ok=True)
    rec.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    with open(path_of(batch_id), "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def state(rows):
    """把 append-only 台账折成状态。"""
    st = {"items": 0, "rounds": 0, "opinions": {}, "answered": set(), "analysis": None, "closed": False}
    for r in rows:
        ev = r.get("ev")
        if ev == "open":
            st["items"] = int(r.get("items_n") or 0)
            st["rounds"] = 0
        elif ev == "opinion":
            # ★ 一轮 = **一次意见书**（不是意见条数，也不是意见里自报的 round 字段）。
            #   2026-12-05 01:3x 自查：原实现按自报 round 取 max ⇒ 连发 4 份意见却只算 1 轮，
            #   上限形同虚设（阶6 当场红）。计数必须由**事件个数**决定，不许由被计数的东西自报。
            st["rounds"] += 1
            for o in r.get("opinions") or []:
                st["opinions"][o["id"]] = o.get("level")
        elif ev == "answer":
            for i in r.get("ids") or []:
                st["answered"].add(i)
        elif ev == "analysis":
            st["analysis"] = r.get("text") or ""
        elif ev == "close":
            st["closed"] = True
    st["A"] = sorted(k for k, v in st["opinions"].items() if v == "A")
    st["B"] = sorted(k for k, v in st["opinions"].items() if v == "B")
    st["C"] = sorted(k for k, v in st["opinions"].items() if v == "C")
    st["A_open"] = [i for i in st["A"] if i not in st["answered"]]
    st["closable"] = bool(st["A"]) is False or (not st["A_open"] and st["A"] and all(i in st["answered"] for i in st["A"]))
    if not st["opinions"]:
        st["closable"] = False
    return st


def cmd_open(a):
    if a.items > MAX_ITEMS:
        print("拒开：一批 ≤ %d 件（R1）。你要开 %d 件 ⇒ 拆批" % (MAX_ITEMS, a.items))
        return 1
    rows = read(a.open)
    if rows not in (None, "BADLINE"):
        print("拒开：批次 %s 已存在（%d 行）" % (a.open, len(rows)))
        return 1
    append(a.open, {"ev": "open", "batch": a.open, "items_n": a.items, "by": a.by, "with": a.w_fair,
                    "rule": "评审收敛规则_V1 §2 R1~R4"})
    print("已建批 %s ｜ 件数 %d ｜ 轮次上限 %d ｜ 评审人 %s → 作者 %s" % (a.open, a.items, MAX_ROUNDS, a.by, a.w_fair))
    return 0


def cmd_opinion(a):
    rows = read(a.batch)
    if rows is None:
        print("判不了：批次不存在")
        return 2
    if rows == "BADLINE":
        print("判不了：台账有坏行")
        return 2
    st = state(rows)
    if st["closed"]:
        print("拒收：批次已关，新发现进下一批（R3 封版）")
        return 1
    rnd = st["rounds"] + 1
    if rnd > MAX_ROUNDS and not st["analysis"]:
        print("拒开第 %d 轮：上限 %d 轮（R3）。先在 --analysis 回答 5 问你为什么没收敛" % (rnd, MAX_ROUNDS))
        return 1
    ops = []
    for i, spec in enumerate(a.level or [], start=1):
        lv, _, txt = spec.partition(":")
        if lv not in ("A", "B", "C"):
            print("拒收：意见级别只允许 A/B/C，收到 %r" % lv)
            return 1
        ops.append({"id": "R%d" % (len(st["opinions"]) + i), "level": lv, "text": txt})
    if not ops:
        print("拒收：没有意见（--level A:... 至少一条）")
        return 1
    authoring = [o["id"] for o in ops if any(k in o["text"] for k in ("应该改成", "建议改为", "照抄", "改成这样"))]
    append(a.batch, {"ev": "opinion", "round": rnd, "opinions": ops,
                     "authoring": authoring})
    print("记入第 %d 轮：A %d ｜B %d ｜C %d%s"
          % (rnd, sum(1 for o in ops if o["level"] == "A"), sum(1 for o in ops if o["level"] == "B"),
             sum(1 for o in ops if o["level"] == "C"),
             (" ｜ ⚠ AUTHORING=yes（R4：评审人给了改法，你变成共同作者）：" + ",".join(authoring)) if authoring else ""))
    return 0


def cmd_answer(a):
    rows = read(a.batch)
    if rows in (None, "BADLINE"):
        print("判不了：批次不存在或台账坏行")
        return 2
    st = state(rows)
    ids = [x.strip() for x in (a.ids or "").split(",") if x.strip()]
    append(a.batch, {"ev": "answer", "round": st["rounds"], "ids": ids, "by": a.by, "note": a.note})
    st2 = state(read(a.batch))
    print("作者答复 %d 条 ｜ A 剩余未答复 %d ｜ 可关=%s" % (len(ids), len(st2["A_open"]), "yes" if st2["closable"] else "no"))
    return 0


def cmd_analysis(a):
    rows = read(a.batch)
    if rows in (None, "BADLINE"):
        print("判不了：批次不存在或台账坏行")
        return 2
    txt = a.text or ""
    need = ["①", "②", "③", "④", "⑤"]
    miss = [m for m in need if m not in txt]
    if miss:
        print("拒收：不收敛分析必须回答 5 问，缺 %s（§4）" % "".join(miss))
        return 1
    append(a.batch, {"ev": "analysis", "text": txt})
    print("已记不收敛分析（5 问齐）⇒ 允许开第 %d 轮之后的新轮次" % MAX_ROUNDS)
    return 0


def cmd_status(a):
    rows = read(a.batch)
    if rows is None:
        print("判不了：批次不存在")
        return 2
    if rows == "BADLINE":
        print("判不了：台账有坏行")
        return 2
    st = state(rows)
    print("批次 %s ｜件数 %d ｜已到第 %d 轮（上限 %d）" % (a.batch, st["items"], st["rounds"], MAX_ROUNDS))
    print("意见：A %d ｜B %d ｜C %d ｜A 未答复 %d" % (len(st["A"]), len(st["B"]), len(st["C"]), len(st["A_open"])))
    print("可关=%s（A 全答复且剩余 0；B/C 不阻塞）｜已关=%s｜不收敛分析=%s"
          % ("yes" if st["closable"] else "no", "yes" if st["closed"] else "no",
             "已记" if st["analysis"] else "未记"))
    return 0


# ---------------- 自证 ----------------
def selftest():
    fails = []

    def rep(name, cond, extra=""):
        print(("  ✅ " if cond else "  ❌ ") + name + (("  " + extra) if extra else ""))
        if not cond:
            fails.append(name)

    global BASE
    old = BASE
    BASE = tempfile.mkdtemp(prefix="rv-")
    try:
        # 阶1 建批
        ns = argparse.Namespace(open="B1", items=6, by="评审人", w_fair="作者")
        rep("阶1 建批 rc=0 且台账 1 行", cmd_open(ns) == 0 and len(read("B1")) == 1)
        # 阶2 超 8 件拒收（负控）
        ns2 = argparse.Namespace(open="B2", items=9, by="x", w_fair="y")
        rep("阶2 一批 9 件 ⇒ 拒开（R1 上限 8）", cmd_open(ns2) == 1 and read("B2") is None)
        # 阶3 无合法级别拒收（负控）
        ns3 = argparse.Namespace(batch="B1", level=["X:乱写"], by=None)
        rep("阶3 级别 X ⇒ 拒收（R2）", cmd_opinion(ns3) == 1)
        # 阶4 A=0（只有 B）⇒ 可关
        ns4 = argparse.Namespace(batch="B1", level=["B:改进项一条"], by=None)
        cmd_opinion(ns4)
        rep("阶4 只有 B ⇒ 可关=yes（B/C 不阻塞）", state(read("B1"))["closable"] is True)
        # 阶5 A>0 未答复 ⇒ 不可关；答复后 ⇒ 可关（两端）
        ns5 = argparse.Namespace(batch="B1", level=["A:阻断一条"], by=None)
        cmd_opinion(ns5)
        st5 = state(read("B1"))
        rep("阶5 A 未答复 ⇒ 不可关", st5["closable"] is False, "A_open=%d" % len(st5["A_open"]))
        cmd_answer(argparse.Namespace(batch="B1", ids=",".join(st5["A_open"]), by="作者", note="已改"))
        rep("阶5b A 全答复 ⇒ 可关（两端鉴别力）", state(read("B1"))["closable"] is True)
        # 阶6 第 4 轮无分析 ⇒ 拒开；有分析 ⇒ 放行
        r = read("B1")
        for _ in range(4):
            append("B1", {"ev": "opinion", "round": 2, "opinions": [{"id": "RX%d" % _, "level": "B", "text": "b"}]})
            append("B1", {"ev": "answer", "round": 2, "ids": ["RX%d" % _], "by": "作者"})
        ns6 = argparse.Namespace(batch="B1", level=["B:再来一条"], by=None)
        blocked = cmd_opinion(ns6) == 1
        rep("阶6 超上限且无分析 ⇒ 拒开（R3）", blocked)
        ns7 = argparse.Namespace(batch="B1", text="①同类出现2次 ②根因实现不达标 ③无重分类 ④批次不大 ⑤下批拆件", by=None)
        cmd_analysis(ns7)
        rep("阶6b 分析 5 问齐 ⇒ 放行下一轮", cmd_opinion(ns6) == 0)
        # 阶6c 分析缺问 ⇒ 拒收（负控）
        ns8 = argparse.Namespace(batch="B1", text="①只有一问", by=None)
        rep("阶6c 分析缺 ②~⑤ ⇒ 拒收", cmd_analysis(ns8) == 1)
        # 阶7 AUTHORING 标记（R4：评审人给改法）
        ns9 = argparse.Namespace(batch="B1", level=["A:这里应该改成 X"], by=None)
        cmd_opinion(ns9)
        rep("阶7 意见含改法 ⇒ 记 AUTHORING=yes（不判红）",
            any(r.get("authoring") for r in read("B1") if r.get("ev") == "opinion"))
        # 阶8 自指：本件必须有 __main__（否则 --selftest 静默 exit0）
        src = open(os.path.abspath(__file__), encoding="utf-8").read()
        rep("阶8 本件有 __main__（自证可自跑）", "__main__" in src)
    finally:
        BASE = old
    print("\n自证：%d/%d 通过" % (9 - len(fails), 9))
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--open", metavar="BATCH")
    ap.add_argument("--items", type=int, default=0)
    ap.add_argument("--by")
    ap.add_argument("--with", dest="w_fair")
    ap.add_argument("--opinion", metavar="BATCH")
    ap.add_argument("--level", action="append", help="A:文本 / B:文本 / C:文本，可重复")
    ap.add_argument("--answer", metavar="BATCH")
    ap.add_argument("--ids")
    ap.add_argument("--note")
    ap.add_argument("--analysis", metavar="BATCH")
    ap.add_argument("--text")
    ap.add_argument("--status", metavar="BATCH")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.open:
        return cmd_open(a)
    if a.opinion:
        a.batch = a.opinion
        return cmd_opinion(a)
    if a.answer:
        a.batch = a.answer
        return cmd_answer(a)
    if a.analysis:
        a.batch = a.analysis
        return cmd_analysis(a)
    if a.status:
        a.batch = a.status
        return cmd_status(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
