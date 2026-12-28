#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-filtered-at.py — `filtered_at` 必须是**事件级**字段（写一次，不许每轮刷）

背景（CTO chat-20261204-165053-7f5edd 实测）：
  `RUL-SUMMARY-ANNOTATIONS` / `TSK-DEC-RUL-EQWO③-WO` 两张早就在 archived_items
  （archived_reason=board_filtered），时间戳 16:34:10 → 16:36:45 → 16:47:04，
  期间**没有发生新的过滤动作** ⇒ 历史时间戳被刷成 now，等于改写既有值。
  根因是 0899 的「ledger_terminal 误判复活」每轮把这两张放回台面，同一条规则又立刻把它们过滤归档，
  ⇒「新建归档副本」每轮都发生一次，`fc["filtered_at"] = now_str()` 无条件覆盖。

本判据（两向，缺一不可）：
  ① 同一 id 连续跑两次 ⇒ 第二次 `filtered_at` **必须不变**（既有值不许改写）
  ② 首次被过滤的新卡 ⇒ 第一次写入**必须有值**（不许为了"稳定"干脆不写）

退出码：0 全过 / 3 有红 / 2 无法判定（缺真源件）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "reviews-site/data/pending-rulings.json")
TOOL = os.path.join(BASE, "tools/auto-president-todo.py")
ID = "TSK-DEC-RUL-EQWO③-WO"
ID2 = "RUL-SUMMARY-ANNOTATIONS"


def _env(tmp, pr):
    e = dict(os.environ)
    e.update({"AUTO_PENDING": pr,
              "BOARD_FILTERED": os.path.join(tmp, "bf.jsonl"),
              "BOARD_FILTER_LOG": os.path.join(tmp, "bfl.jsonl"),
              "AUTO_WRITE_AUDIT": os.path.join(tmp, "wa.jsonl"),
              "AUTO_ALERT_LOG": os.path.join(tmp, "al.jsonl"),
              "AUTO_BACKUP_DIR": os.path.join(tmp, "bak")})
    return e


def _run(tmp, pr, tag):
    r = subprocess.run([sys.executable, TOOL], env=_env(tmp, pr),
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        print(f"  [warn] run {tag} rc={r.returncode}: {(r.stderr or r.stdout)[-300:]}")
    return r.returncode


def _get(pr, cid):
    d = json.load(open(pr, encoding="utf-8"))
    for a in d.get("archived_items") or []:
        if isinstance(a, dict) and a.get("id") == cid:
            return a
    return None


def main():
    if not os.path.isfile(SRC):
        print(f"UNJUDGEABLE: 真源件不存在 {SRC}", file=sys.stderr)
        return 2
    tmp = tempfile.mkdtemp(prefix="fat-")
    pr = os.path.join(tmp, "pr.json")
    shutil.copy(SRC, pr)
    ok = True

    before = {cid: (_get(pr, cid) or {}).get("filtered_at") for cid in (ID, ID2)}
    _run(tmp, pr, 1)
    mid = {cid: (_get(pr, cid) or {}).get("filtered_at") for cid in (ID, ID2)}
    _run(tmp, pr, 2)
    after = {cid: (_get(pr, cid) or {}).get("filtered_at") for cid in (ID, ID2)}

    for cid in (ID, ID2):
        stable = bool(mid[cid]) and mid[cid] == after[cid]
        ok = ok and stable
        print(f"  {'✅' if stable else '❌'} ①{cid}：两轮之间 filtered_at 必须不变"
              f"｜轮1={mid[cid]}｜轮2={after[cid]}")
    kept = all(before[c] == after[c] for c in (ID, ID2) if before[c])
    ok = ok and kept
    print(f"  {'✅' if kept else '❌'} ①-补：既有历史值**不许被改写**（原值 {before} → 现 {after}）")

    # ② 首次被过滤：把一张卡放回台面并剥掉 filtered_at ⇒ 必须重新写上有值的时刻
    d = json.load(open(pr, encoding="utf-8"))
    card = None
    for a in d.get("archived_items") or []:
        if isinstance(a, dict) and a.get("id") == ID:
            card = dict(a)
    if card is None:
        print(f"  ❌ ②夹具失败：{ID} 不在 archived 里（上一轮被复活？）")
        return 3
    d["archived_items"] = [a for a in d["archived_items"]
                           if not (isinstance(a, dict) and a.get("id") == ID)]
    card.pop("filtered_at", None)
    card.pop("readmitted_at", None)
    d["president_items"].append(card)
    json.dump(d, open(pr, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    _run(tmp, pr, 3)
    again = _get(pr, ID) or {}
    fresh_ok = bool(str(again.get("filtered_at") or "").strip())
    ok = ok and fresh_ok
    print(f"  {'✅' if fresh_ok else '❌'} ②首次被过滤的新卡 ⇒ filtered_at 必须有值"
          f"｜实得 {again.get('filtered_at')}｜rule={again.get('filtered_rule')}")

    print(f"\n结果：{'全过' if ok else '有红'}（夹具目录 {tmp}）")
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
