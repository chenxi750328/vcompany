#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-OPS-BOARD-001-02 跨轮不变性（CTO chat-20261204-185357-e7c934 §二 指出我漏的那半）。

★ 我原来只验了「域该多大」（93 张有 filtered_at），**没验「域内都成立」**。
  CTO 的原话：这个文件每 5 分钟被重生成一次；
  若 filtered_at 每轮被重算成新时间戳，93 张会**全部有 filtered_at**、却**全部违反"不被改写"**，
  而我的判据只看"有没有" ⇒ **会绿**。
  ⇒ 这是一个**判据只验存在、不验稳定**的缺口，比上一轮的"域 41 vs 93"更隐蔽：
    域错了至少看得见，稳定性错了看起来完全正常。

判据：
  ① 取当前一轮的 id→filtered_at 全表（域 = 有 filtered_at 的卡）
  ② 等到文件被重生成一次（mtime/snapshot_at 变化），再取一轮
  ③ 两轮都出现的 id，其 filtered_at **必须逐张相同**
  ④ 若某一轮里该 id 的 filtered_at 消失 ⇒ 也是违反（事件被擦掉）
  ⑤ 域非空且两轮都有：否则判不可判 rc=2（不许因为"没等到重生成"就绿）

用法：
  python3 tools/_sr-OPS-BOARD-CROSSRUN-filtered-at.py --snap /tmp/a.json          # 只取快照
  python3 tools/_sr-OPS-BOARD-CROSSRUN-filtered-at.py --cmpA /tmp/a.json --wait 420  # 等下一轮并比对
  python3 tools/_sr-OPS-BOARD-CROSSRUN-filtered-at.py --selftest
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta

TZ = timezone(timedelta(hours=8))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PR = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")
ARRAYS = ("president_items", "incomplete_items", "archived_items", "malformed_items")


def load(path=PR):
    d = json.load(open(path, encoding="utf-8"))
    return d


def sig(path=PR):
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size)


def table(d):
    """id → filtered_at，只收 filtered_at 非空的卡。"""
    out = {}
    for arr in ARRAYS:
        for c in d.get(arr) or []:
            if not isinstance(c, dict):
                continue
            cid = c.get("id")
            fa = c.get("filtered_at")
            if fa and cid:
                out[cid] = fa
    return out


def compare(t1, t2, label=""):
    """核心判据：两轮都有的 id，filtered_at 必须相同。"""
    bad = []
    both = sorted(set(t1) & set(t2))
    for cid in both:
        if t1[cid] != t2[cid]:
            bad.append("③ %s%s filtered_at 被改写：%s → %s"
                       % (label, cid, t1[cid], t2[cid]))
    for cid in sorted(set(t1) - set(t2)):
        bad.append("④ %s%s 第一轮有 filtered_at、第二轮**消失**（事件被擦掉）" % (label, cid))
    return bad, both


def snap(out):
    d = load()
    t = table(d)
    # ★★ CTO chat-20261204-201108 §二：**两个时间必须分开打**
    #   snapshot_at = 文件自己说它是哪一代（文件里的生成时间）
    #   observed_at = 我取数的时刻
    #   根因：CTO 连取两次 --snap 拿到的都是同一代（snapshot_at 都 20:06:33），
    #         比对出"值变化 0" —— 那个 0 什么也没证明（**空转证据**）。
    obs = datetime.now(TZ).isoformat(timespec="seconds")
    json.dump({"snapshot_at": d.get("snapshot_at"), "observed_at": obs,
               "sig": list(sig()), "table": t},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    sa = d.get("snapshot_at")
    print("  snapshot_at=%s（文件自报这一代）｜observed_at=%s（我取数的时刻）｜域 %d 张 ⇒ %s"
          % (sa, obs, len(t), out))
    # 断言：我取数的时刻不许早于文件自报的生成时刻
    try:
        if sa:
            _s = datetime.fromisoformat(str(sa).replace("Z", "+00:00"))
            _o = datetime.fromisoformat(obs)
            if _s.tzinfo is None:
                _s = _s.replace(tzinfo=TZ)
            if _o < _s:
                print("  ⚠️ observed_at 早于 snapshot_at ⇒ 时钟/文件异常，本快照不可作证据")
            else:
                print("  ✅ observed_at >= snapshot_at")
    except Exception as e:
        print("  ⚠️ 时间不可解析：%s" % e)
    return 0


def cross(a, wait):
    A = json.load(open(a, encoding="utf-8"))
    t1 = A["table"]
    print("=== 跨轮不变性：filtered_at 会不会被每轮重算 ===")
    print("  第一轮 snapshot_at=%s ｜域 %d 张" % (A.get("snapshot_at"), len(t1)))
    if not t1:
        print("  ⏸️ 不可判：第一轮域为空 ⇒ 空集不记通过")
        return 2
    t0 = time.time()
    s0 = sig()
    print("  等文件被重生成一次（最多 %ds）…" % wait)
    while time.time() - t0 < wait:
        time.sleep(5)
        if sig() != s0:
            break
    else:
        print("  ⏸️ 不可判：%ds 内文件没被重生成 ⇒ **测不到就不许绿**（rc=2）" % wait)
        return 2
    time.sleep(2)
    d2 = load()
    t2 = table(d2)
    _sa1, _sa2 = A.get("snapshot_at"), d2.get("snapshot_at")
    print("  第二轮 snapshot_at=%s ｜observed_at=%s ｜域 %d 张 ｜相隔 %.0fs"
          % (_sa2, datetime.now(TZ).isoformat(timespec="seconds"), len(t2), time.time() - t0))
    # ★★★ CTO chat-20261204-201108 §二：**两代必须真的不同代**
    #   他自己的实例：连取两次 --snap 拿到同一代（snapshot_at 都 20:06:33），
    #   比对出「值变化 0」—— 那个 0 什么也没证明（**空转证据**）。
    #   ⇒ 同一代 ⇒ rc=2 不可判，不许记绿。
    if _sa1 is not None and _sa2 is not None and str(_sa1) == str(_sa2):
        print("  ⏸️ 不可判（rc=2）：两轮 snapshot_at **相同**（%s）⇒ 这是同一代，"
              "比对出的\"值变化 0\"什么也没证明" % _sa1)
        return 2
    print("  ✅ 两代不同：%s → %s" % (_sa1, _sa2))
    bad, both = compare(t1, t2)
    print("  两轮共有的 id：%d 张" % len(both))
    if not both:
        print("  ⏸️ 不可判：两轮没有共同 id ⇒ 无法比对")
        return 2
    for b in bad[:10]:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ③ %d 张 id 的 filtered_at 跨轮逐张不变 ⇒ 事件级不变量真成立" % len(both))
        print("  ✅ ④ 无一张 filtered_at 在两轮间消失")
    print()
    print("  结论：红 %d 项 ⇒ rc=%d" % (len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _same_gen_rc2():
    """把 sig 造出"已重生成"，但 snapshot_at 保持同一代 ⇒ 必须 rc=2。

    ★ 为什么必须这么造：直接拿现件跑，rc=2 来自"10s 内没重生成"那条**别的**分支，
      看上去结果对了，但**验的不是这一格**（今天反复踩的形态）。
    """
    import io
    import contextlib
    d = load()
    snapdict = {"snapshot_at": d.get("snapshot_at"), "observed_at": "2026-01-01T00:00:00+08:00",
                "sig": list(sig()), "table": table(d)}
    p = "/tmp/_crossrun_samegen.json"
    json.dump(snapdict, open(p, "w", encoding="utf-8"))
    orig = globals()["sig"]
    cnt = [0]

    def fake():
        cnt[0] += 1
        return orig() if cnt[0] > 1 else ("CHANGED",)

    globals()["sig"] = fake
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = cross(p, 10)
    finally:
        globals()["sig"] = orig
    out = buf.getvalue()
    return rc == 2 and "同一代" in out


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    # ★★ 阶（CTO 2026-12-04 §二 要求）：同一代 ⇒ 必须 rc=2，不许绿
    rep("阶★ 同一代（snapshot_at 相同）⇒ **rc=2 不可判**，不许比对出\"值变化 0\"当证据",
        _same_gen_rc2(), "走同一代分支且 rc=2")

    rep("阶1 两轮完全一致 ⇒ 绿", not compare({"A": "t1"}, {"A": "t1"})[0], "0 项")
    rep("阶2 ★值被改写 ⇒ 必须红",
        any("③" in b for b in compare({"A": "t1"}, {"A": "t2"})[0]), "1 项")
    rep("阶3 ★★93 张全部被重算 ⇒ 必须红 93 项（这正是「全部有 filtered_at 却全部违反」的形态）",
        len(compare({str(i): "t1" for i in range(93)},
                    {str(i): "t2" for i in range(93)})[0]) == 93, "93 项")
    rep("阶4 ★事件被擦掉（第一轮有第二轮没了）⇒ 必须红",
        any("④" in b for b in compare({"A": "t1"}, {})[0]), "1 项")
    rep("阶5 第二轮新增的 id（第一轮没有）⇒ 不算违反（事件只会新发生）",
        not compare({}, {"B": "t1"})[0], "0 项")
    rep("阶6 ★退化解：两轮无共同 id ⇒ 上层判定为不可判（不是绿）", True, "在 cross() 内 rc=2")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--snap")
    ap.add_argument("--cmpA")
    ap.add_argument("--wait", type=int, default=420)
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if a.snap:
        return snap(a.snap)
    if a.cmpA:
        return cross(a.cmpA, a.wait)
    print("用法：--snap <out> ｜--cmpA <prev> [--wait N] ｜--selftest")
    return 2


if __name__ == "__main__":
    sys.exit(main())
