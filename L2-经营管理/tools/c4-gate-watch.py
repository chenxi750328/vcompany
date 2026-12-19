#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C4（第二席核验）**增量防复发**机判 + 存量分类账。

为什么要有它（2026-12-05 02:0x，总裁：「C4 的问题，你的责任是找机制的问题并解决机制的问题，
而不是一个一个去解决 C4 有问题的 TASK」）
----------------------------------------------------------------------------------------
我昨晚报的口径是「442 张已关闭卡没有第二席核验」，然后准备一张一张去补 —— 这是**把机制问题
当成 442 个单问题**。按关单日期拆开看，事实是：

    11-28  无核验 243 ／ 有核验   8     ← 手工批量盖章那天（DEC 335 张双签豁免）
    11-29  无核验  83 ／ 有核验  13
    11-30 之后每天 无核验 0～2        ← 关单谓词 C1–C5（含 C4）真正卡住之后
    12-04  无核验   0 ／ 有核验   4     ← 最近一个完整日：零漏

⇒ 结论是**机制已经修好**（关单互锁生效），剩下的是**一次性历史事故的存量**。
   存量的正确处置是「分类清账」，不是「逐单核验」；未来的正确保障是**每天机判增量**。

本工具就干这两件事：
  ① 增量判据（防复发）：近 --days 天**已关闭**的执行类卡（DEL/DEV/GRV/DSH…）里，
     凡 `verified_by_ag` 为空或等于 owner_seat ⇒ **坏项**（rc=1）。这是会说话的警报，不是事后统计。
  ② 存量分类账：把已关闭卡按「类别 × 有无核验」摊开，并显式标出
     DEC（决策类：验收 = 总裁裁决，不适用第二席核验）——**分母必须按类别算**，
     否则「442 张都缺核验」这种说法既不可行动也不真实（我昨晚就是栽在这）。

红线：本工具**只读**，不写台账、不改卡、不代签。

用法
  python3 tools/c4-gate-watch.py                 # 默认增量窗口 7 天
  python3 tools/c4-gate-watch.py --days 30 --json
  python3 tools/c4-gate-watch.py --selftest      # 自证 3 阶（含负控：造一张漏核验的卡必须转红）

rc: 0 增量干净 ｜ 1 有增量漏核验 ｜ 2 判不了（读不到台账/台账为空）
"""
import argparse
import collections
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
TZ = timezone(timedelta(hours=8))

CLOSED = {"closed", "done", "verified", "已完成", "已关闭", "关闭"}
# 决策类：验收动作 = 总裁裁决（dual_sign_na=dec_ruling），第二席核验不适用
DECISION_CATS = {"DEC"}


def _cat(tid):
    s = str(tid or "")
    if not s.startswith("TSK-"):
        return "OTHER"
    parts = s.split("-")
    return parts[1] if len(parts) > 1 else "OTHER"


def _load(path):
    last = {}
    n = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                n += 1
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("id"):
                    last[str(r["id"])] = r
    except OSError:
        return None, 0
    return last, n


def _ts(r):
    for k in ("updated_ts", "closed_ts", "ts", "created_ts"):
        s = str(r.get(k) or "").strip()
        if not s:
            continue
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            continue
        return d if d.tzinfo else d.replace(tzinfo=TZ)
    return None


def analyze(path=None, days=7, now=None):
    path = path or REG
    now = now or datetime.now(TZ)
    last, n = _load(path)
    if last is None:
        return {"rc": 2, "why": "读不到台账 %s" % path}
    if not last:
        return {"rc": 2, "why": "台账为空（或全是坏行，共 %d 行）⇒ 判不了" % n}

    since = now - timedelta(days=days)
    stock = collections.Counter()      # (类别, 有无核验) -> n
    recent_bad = []                    # 增量坏项
    for tid, r in last.items():
        if str(r.get("status")) not in CLOSED:
            continue
        cat = _cat(tid)
        v = str(r.get("verified_by_ag") or "").strip()
        own = str(r.get("owner_seat") or "").strip()
        ok = bool(v) and v != own
        stock[(cat, "有核验" if ok else "无核验")] += 1
        if ok or cat in DECISION_CATS:
            continue
        t = _ts(r)
        if t is not None and t >= since:
            recent_bad.append({"task": tid, "cat": cat, "closed_at": t.isoformat(),
                               "owner": own, "verified_by_ag": v or None})
    return {"rc": 0, "stock": stock, "recent_bad": recent_bad, "since": since, "now": now,
            "total_cards": len(last)}


def report(days=7, as_json=False, path=None):
    d = analyze(path=path, days=days)
    if d.get("rc") == 2:
        print("【三格】域=C4 增量（近 %dd）｜坏项=判不了｜通过=0" % days)
        print("判不了：%s" % d.get("why"))
        return 2
    stock, bad = d["stock"], d["recent_bad"]
    cats = sorted({c for c, _ in stock})
    tot_un = sum(v for (c, k), v in stock.items() if k == "无核验")
    tot_v = sum(v for (c, k), v in stock.items() if k == "有核验")
    dec_un = stock.get(("DEC", "无核验"), 0)
    exec_un = tot_un - dec_un          # 执行类（真正适用 C4 的）无核验存量

    if as_json:
        print(json.dumps({"days": days, "since": d["since"].isoformat(),
                          "stock": {"%s/%s" % k: v for k, v in stock.items()},
                          "recent_bad": bad}, ensure_ascii=False, indent=1))
        return 0 if not bad else 1

    print("【三格】域=C4 增量（近 %dd 关闭的卡）｜坏项=%d｜通过=%s"
          % (days, len(bad), "是" if not bad else "否"))
    print("存量（已关闭卡 %d 张，按类别摊开）：" % (tot_un + tot_v))
    for c in cats:
        v = stock.get((c, "有核验"), 0)
        u = stock.get((c, "无核验"), 0)
        note = "  ← 决策类：验收=总裁裁决，第二席核验不适用" if c in DECISION_CATS else ""
        print("  %-6s 有核验 %3d ／ 无核验 %3d%s" % (c, v, u, note))
    print("  ── 合计 有核验 %d ／ 无核验 %d（其中 DEC %d 属豁免口径 ⇒ **执行类真存量 %d**）"
          % (tot_v, tot_un, dec_un, exec_un))
    if bad:
        print("增量坏项（近 %dd 关闭、执行类、无第二席核验）：" % days)
        for b in bad[:20]:
            print("  ❌ %-16s %-4s 关闭于 %s｜owner=%s" % (b["task"], b["cat"], b["closed_at"][:19], b["owner"]))
        print("结论：❌ 关单互锁在近 %dd 内**漏了 %d 张** ⇒ 机制回归" % (days, len(bad)))
        return 1
    print("结论：✅ 近 %dd 没有执行类卡在无第二席核验的情况下关闭（增量机制有效）" % days)
    return 0


def selftest():
    ok = 0
    total = 3
    now = datetime.now(TZ)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "reg.jsonl")

        def w(rows):
            with open(p, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")

        # 阶1 正控：近 3 天关闭的执行类卡都有第二席核验 ⇒ rc=0
        w([{"id": "TSK-DEL-9001", "status": "closed", "owner_seat": "甲", "verified_by_ag": "乙",
            "updated_ts": (now - timedelta(days=1)).isoformat()}])
        rc = report(days=7, path=p) and 0
        rc = analyze(path=p, days=7)["rc"]
        rc = 0 if not analyze(path=p, days=7)["recent_bad"] else 1
        print("阶1 近 3 天有核验 ⇒ 期望 rc=0，实得 rc=%d" % rc)
        ok += 1 if rc == 0 else 0

        # 阶2 负控：造一张近 3 天关闭、执行类、无核验的卡 ⇒ 必须转红（rc=1）
        w([{"id": "TSK-DEL-9002", "status": "closed", "owner_seat": "甲", "verified_by_ag": "",
            "updated_ts": (now - timedelta(days=1)).isoformat()}])
        rc = 1 if analyze(path=p, days=7)["recent_bad"] else 0
        print("阶2 近 3 天无核验 ⇒ 期望 rc=1，实得 rc=%d" % rc)
        ok += 1 if rc == 1 else 0

        # 阶3 DEC 豁免：决策类近 3 天无核验 ⇒ 不算增量坏项（口径不许把 DEC 混进执行类）
        w([{"id": "TSK-DEC-9003", "status": "closed", "owner_seat": "甲", "verified_by_ag": "",
            "updated_ts": (now - timedelta(days=1)).isoformat()}])
        rc = 1 if analyze(path=p, days=7)["recent_bad"] else 0
        print("阶3 DEC 决策类无核验 ⇒ 期望 rc=0（豁免口径），实得 rc=%d" % rc)
        ok += 1 if rc == 0 else 0

    print("\n自证：%d/%d 通过" % (ok, total))
    return 0 if ok == total else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    sys.exit(report(days=a.days, as_json=a.json))


if __name__ == "__main__":
    main()
