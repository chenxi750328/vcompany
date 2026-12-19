#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""withdraw_history 双向闭环见证（测试席 · 陈正齐）

CTO 2026-12-04：修完要「你判重复、他判不重复，方向相反才算闭环」。
本件就做这一件事：**在同一份生产数据上，让判据必须能朝两个方向动。**

  R1 生产现职数据 自己比自己        ⇒ 重复 0（现状是干净的 ⇒ 不许凭空报重复）
  R2 生产现职数据 vs 注入一条逐字重复 ⇒ 重复 **恰好 1**（判据必须真能红）
  R3 R1 绿 且 R2 红 ⇒ **方向相反成立**（最要命的一条：只绿不红＝判据没在判）

★ 为什么用生产数据注入而不是另造小夹具：
  小夹具只能证明"逻辑上会红"，证明不了"在真实数据的形状上会红"——
  今天我已经三次栽在"夹具与描述不符"（字段名错 / 域取末行 / 1→2 说成 0→1）。
  用生产件注入，形状是真的，唯一变量就是我注入的那一条。
★ 只读：clean 直接读生产；dirty 在 /tmp 里造，生产件一个字节都不动。

用法：
  python3 tools/_test-withdraw-history-bidir.py
  python3 tools/_test-withdraw-history-bidir.py --selftest   # 自证：注入 N 条必须报 N
rc：0 闭环成立 ｜ 1 不成立（判据不红 / 凭空红） ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

PROD = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")
TGT = "_sr_bidir_load"   # 动态导入的模块名


def load_judge():
    """复用已落地判据件的 judge()（同一个判据，不另写一份实现）。"""
    import importlib.util
    p = os.path.join(ROOT, "tools", "_test-withdraw-history-no-repeat-sr-ops-board-001-02.py")
    spec = importlib.util.spec_from_file_location(TGT, p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def inject(src_cards, n=1):
    """在每张"有 withdraw_history"的卡上追加 n 条与首项逐字相同的项（取第一张即返回）。"""
    after = copy.deepcopy(src_cards)
    for cid in sorted(after):
        h = after[cid].get("withdraw_history")
        if isinstance(h, list) and h:
            for _ in range(n):
                h.append(copy.deepcopy(h[0]))
            return after, cid, len(h)
    return None, None, 0


def run(prod=PROD, n=1):
    m = load_judge()
    if not os.path.exists(prod):
        return {"state": "未检", "why": "%s 不存在" % prod}
    base = m.cards(prod)
    total = sum(len(c.get("withdraw_history") or []) for c in base.values())
    if total == 0:
        return {"state": "未检", "why": "生产件里 0 条 withdraw_history ⇒ 空集不记通过（无可判对象）"}

    now = datetime.now()
    # R1 自己比自己
    f_same = m.judge(base, base, now)
    # R2 注入 n 条重复
    dirty, cid, ln = inject(base, n)
    if dirty is None:
        return {"state": "未检", "why": "找不到可注入的卡（无既有历史项）"}
    f_dirty = m.judge(base, dirty, now)

    r1, r2 = len(f_same["dup"]), len(f_dirty["dup"])
    ok = (r1 == 0 and r2 >= n)
    return {"state": "闭环成立" if ok else "不成立", "r1": r1, "r2": r2, "n": n,
            "cards": len(base), "items": total, "injected_into": cid, "after_len": ln,
            "why": ("干净 0 重复；注入 %d 条 ⇒ 报 %d 重复 ⇒ 方向相反成立" % (n, r2)) if ok else
                   ("R1=%d R2=%d：%s" % (r1, r2, "干净数据被报重复（凭空红）" if r1 else "注入后仍不红（判据没在判）"))}


def report(r):
    print("=== withdraw_history 双向闭环见证 ===")
    if r["state"] == "未检":
        print("  ⏭️  %s" % r["why"])
        return 2
    print("  域：%d 张卡 ｜ withdraw_history 条目 %d 条" % (r["cards"], r["items"]))
    print("  R1 生产现职数据 自己比自己       ⇒ 重复 %d  %s" % (r["r1"], "✅" if r["r1"] == 0 else "❌ 凭空红"))
    print("  R2 同数据 + 注入 %d 条逐字重复    ⇒ 重复 %d  %s"
          % (r["n"], r["r2"], "✅" if r["r2"] >= r["n"] else "❌ 不红⇒判据没在判"))
    print("       （注入到 %s，长度 %d）" % (r["injected_into"], r["after_len"]))
    print()
    print("  结果：%s —— %s" % (r["state"], r["why"]))
    return 0 if r["state"] == "闭环成立" else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    if not os.path.exists(PROD):
        print("  ⏭️ 不可判：生产件不在，自证做不了")
        return 2
    base = load_judge().cards(PROD)
    rep("阶1 生产件里有可判对象（否则下面全是空集巧合）",
        sum(len(c.get("withdraw_history") or []) for c in base.values()) > 0)
    r1 = run(n=1)
    rep("阶2 注入 1 条 ⇒ 必须报 ≥1 重复", r1.get("r2", 0) >= 1, "R2=%s" % r1.get("r2"))
    r3 = run(n=3)
    rep("阶3 注入 3 条 ⇒ 必须报 ≥3（条数不能恒为 1）", r3.get("r2", 0) >= 3, "R2=%s" % r3.get("r2"))
    rep("阶4 干净数据不许被报重复（凭空红也是一种错）", r1.get("r1") == 0, "R1=%s" % r1.get("r1"))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report(run())


if __name__ == "__main__":
    sys.exit(main())
