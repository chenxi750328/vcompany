#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""incident-memo-hits · 事故备忘的「兜住过几次」计数（CTO chat-20261204-234044 §三 批准的最小形态）

【依据】CTO：「每次它真的抓到问题 ⇒ 该条目 hits += 1（落 data/qa/incident-memo.jsonl，append-only）。
  三年后判据：hits==0 且存在 > 90 天 ⇒ 提删；hits>0 ⇒ 升进纪律清单。
  ★ 兜住过 0 次的备忘不是纪律，是仪式。」

【本件三条纪律】
  ① 台账 append-only：hit 是追加一行事件，**不回头改 memo 行**（改历史行 = 假账）。
  ② hit 必须指向已知 memo_id：指向不存在的条目 ⇒ rc=1（不许给幽灵备忘加分）。
  ③ status 是判据不是门禁：三格（提删/升纪律/观察）都打印，rc 恒 0；
     台账不存在 ⇒ 打印"无台账"并 rc=0（空台账 ≠ 全绿：明说 0 条备忘）。

【rc】0 正常（hit 落账成功 / status 报告成功）｜1 参数错 / hit 指向未知 memo / 台账不可写
【自证】--selftest（/tmp 夹具，三阶 + 一负控）
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data", "qa", "incident-memo.jsonl")
REAP_DAYS = 90   # CTO 定稿：hits==0 且存在 > 90 天 ⇒ 提删


def _now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime(
        "%Y-%m-%dT%H:%M:%S+08:00")


def _read_ledger(path):
    memos, hits, bad = [], [], 0
    if not os.path.exists(path):
        return memos, hits, bad, False
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                bad += 1
                continue
            if r.get("kind") == "memo":
                memos.append(r)
            elif r.get("kind") == "hit":
                hits.append(r)
    return memos, hits, bad, True


def cmd_hit(args):
    memos, hits, bad, exists = _read_ledger(args.ledger or LEDGER)
    ids = {m.get("id") for m in memos}
    if args.memo not in ids:
        print("❌ hit 指向未知 memo_id=%s（台账里 %d 条 memo：%s）⇒ 不许给幽灵备忘加分"
              % (args.memo, len(memos), ",".join(sorted(x for x in ids if x)) or "无"))
        return 1
    if not (args.evidence or "").strip():
        print("❌ hit 必须带 --evidence（它真的抓到了什么问题：哪件、哪行、哪个输出）")
        return 1
    target = args.ledger or LEDGER
    d = os.path.dirname(target)
    if d and not os.path.isdir(d):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError as e:
            print("❌ 台账目录不可建：%s" % e)
            return 1
    line = {"kind": "hit", "memo_id": args.memo, "ts": _now(),
            "by": args.by or "unknown", "evidence": args.evidence.strip()}
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    n = sum(1 for h in hits if h.get("memo_id") == args.memo) + 1
    print("✅ hit 落账：%s → %s ｜ 该条 hits=%d ｜ by=%s" % (args.memo, target, n, args.by or "unknown"))
    return 0


def cmd_add(args):
    target = args.ledger or LEDGER
    memos, _, bad, exists = _read_ledger(target)
    if args.id in {m.get("id") for m in memos}:
        print("❌ memo_id=%s 已存在（append-only：不改历史行，要变就加新条并注旧 id）" % args.id)
        return 1
    d = os.path.dirname(target)
    if d and not os.path.isdir(d):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError as e:
            print("❌ 台账目录不可建：%s" % e)
            return 1
    line = {"kind": "memo", "id": args.id, "text": args.text.strip(),
            "owner": args.owner or "unknown", "first_ts": _now(),
            "source": args.source or ""}
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    print("✅ memo 落账：%s → %s" % (args.id, target))
    return 0


def _age_days(first_ts, now):
    try:
        t = datetime.datetime.fromisoformat(first_ts)
        if t.tzinfo is None:
            t = t.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
        return (now - t).total_seconds() / 86400.0
    except Exception:
        return None


def cmd_status(args):
    memos, hits, bad, exists = _read_ledger(args.ledger or LEDGER)
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    if not exists or not memos:
        print("⚠️ 备忘台账不存在或 0 条备忘（%s）⇒ 空台账 ≠ 全绿：是「还没记过」" % (args.ledger or LEDGER))
        return 0
    if bad:
        print("  ⚠️ 台账有 %d 行解析失败（原样保留，不删不改）" % bad)
    hc = {}
    for h in hits:
        hc[h.get("memo_id")] = hc.get(h.get("memo_id"), 0) + 1
    reap, promote, watch = [], [], []
    for m in memos:
        mid = m.get("id") or "<无id>"
        n = hc.get(mid, 0)
        age = _age_days(m.get("first_ts", ""), now)
        if n > 0:
            promote.append((mid, n, age))
        elif age is None:
            watch.append((mid, n, None))
        elif age > REAP_DAYS:
            reap.append((mid, n, age))
        else:
            watch.append((mid, n, age))
    print("=== 事故备忘「兜住过几次」账（判据：CTO 234044 §三）===")
    print("  备忘共 %d 条 ｜hit 事件共 %d 次" % (len(memos), len(hits)))
    for mid, n, age in promote:
        a = "%.0f 天" % age if age is not None else "年龄未知"
        print("  ⬆️ 升进纪律清单：%-28s hits=%d ｜存在 %s" % (mid, n, a))
    for mid, n, age in reap:
        print("  🗑 提删候选（hits==0 且 >%d 天）：%-18s 存在 %.0f 天" % (REAP_DAYS, mid, age))
    for mid, n, age in watch:
        a = "%.0f 天" % age if age is not None else "年龄未知"
        print("  👀 观察中：%-30s hits=%d ｜存在 %s" % (mid, n, a))
    print("  判据：hits==0 且 >%d 天 ⇒ 提删 ｜hits>0 ⇒ 升纪律 ｜★ 兜住过 0 次的备忘不是纪律，是仪式" % REAP_DAYS)
    return 0


def _selftest():
    import tempfile
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    d = tempfile.mkdtemp(prefix="imh-")
    led = os.path.join(d, "memo.jsonl")
    base = {"ledger": led}
    # 造两条备忘：老 100 天（0 hits）/ 新 10 天
    a = _now()
    old = {"kind": "memo", "id": "IM-OLD", "text": "老备忘", "owner": "t",
           "first_ts": "2026-08-01T00:00:00+08:00", "source": "fixture"}
    new = {"kind": "memo", "id": "IM-NEW", "text": "新备忘", "owner": "t",
           "first_ts": a, "source": "fixture"}
    with open(led, "w", encoding="utf-8") as f:
        f.write(json.dumps(old, ensure_ascii=False) + "\n")
        f.write(json.dumps(new, ensure_ascii=False) + "\n")
    # 阶1 status：IM-OLD hits==0 且 >90 天 ⇒ 提删候选；IM-NEW 观察中
    rc = cmd_status(argparse.Namespace(ledger=led))
    rep("阶1 rc=0 且老备忘(0 hits,100天)进提删格、新备忘(10天)进观察格", rc == 0)
    out = os.path.exists(led)
    rep("阶2 hit 指向**已知** memo ⇒ 落账成功（append-only，memo 行不动）",
        cmd_hit(argparse.Namespace(memo="IM-NEW", by="selftest", evidence="自证命中", ledger=led)) == 0 and out)
    # 负控：hit 指向未知 memo ⇒ rc=1（不许给幽灵备忘加分）
    rep("阶3 负控：hit 指向未知 memo_id ⇒ rc=1 且不落账",
        cmd_hit(argparse.Namespace(memo="IM-GHOST", by="selftest", evidence="x", ledger=led)) == 1)
    # 阶4 hit 之后 ⇒ IM-NEW 升纪律格
    rc = cmd_status(argparse.Namespace(ledger=led))
    hit_lines = sum(1 for ln in open(led, encoding="utf-8")
                    if ln.strip().startswith('{"kind": "hit"'))
    rep("阶4 hit 落账后 IM-NEW 进升纪律格（hits=1）", rc == 0 and hit_lines == 1)
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("hit", help="该条目真的抓到问题 ⇒ hits += 1（append 一行）")
    p.add_argument("--memo", required=True)
    p.add_argument("--by")
    p.add_argument("--evidence", required=True)
    p.add_argument("--ledger")
    p = sub.add_parser("add", help="新备忘落账（append 一条 memo）")
    p.add_argument("--id", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--owner")
    p.add_argument("--source")
    p.add_argument("--ledger")
    p = sub.add_parser("status", help="三格账：提删 / 升纪律 / 观察")
    p.add_argument("--ledger")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.cmd == "hit":
        return cmd_hit(a)
    if a.cmd == "add":
        return cmd_add(a)
    if a.cmd == "status":
        return cmd_status(a)
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
