#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-LEDGER-EXACT-DUPLICATE-001：append-only 台账里不得有「整行完全重复」的记录。

来历（2026-12-04，四个同病实例）：
```
① filtered_at 每轮被刷成 now（OPS-BOARD-001-02，已修 setdefault）
② board-filtered.jsonl 每轮重复投递（CTO c5c715c3，存量 4052 条重复）
③ memory-dream 每天把全部事实再追加一遍（CTO 66eff213，22 倍、累计 2843 行）
④ data/task-registry.jsonl **同一 (id,status,updated_ts) 被反复追加**（本条新发现）
```
★ 为什么不能直接用「行数 ÷ 唯一对象数 == 1」当判据（CTO 的尺子，我补的那刀）：
```
append-only 台账里**状态流转是正常的**：open→in_progress→done→closed 会追加 4 行，
所以倍数天然 > 1。把"倍数==1"当判据 ⇒ 恒红 ⇒ 噪音发生器。
⇒ 正确判据：**同一 对象 + 同一 key 列 + 同一时间戳 完全相同的行，不得出现两次。**
   倍数只作报表。
★ 尺子的第二个坑（我自己先踩）：**必须先声明「对象是哪一列」**。
  我第一次用 task_id 量 task-registry：13131 行里 task_id 只有 26 行有值、唯一 5
  ⇒ 差点报出「13131 行的台账里只有 5 个任务」。换 id 才对（唯一 1857）。
```

用法：
  python3 tools/_sr-LEDGER-EXACT-DUPLICATE-001.py                 # 三张台账全量
  python3 tools/_sr-LEDGER-EXACT-DUPLICATE-001.py --selftest
rc：0 无整行重复 ｜1 有重复 ｜2 不可判（台账读不到/为空/键列不存在）
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 每张台账必须**显式声明**：对象键 + 状态列 + 时间列，以及为什么这么选。
LEDGERS = [
    {
        "path": "reports/board-filtered.jsonl",
        "key": "id", "state": "rule", "ts": "ts",
        "why": "过滤事件：同一 id 被同一条规则在同一时刻记两次 = 重复投递",
    },
    {
        "path": "data/task-registry.jsonl",
        "key": "id", "state": "status", "ts": "updated_ts",
        "why": "任务台账：id 是对象（**不是 task_id**，那列只有 26 行有值）；"
               "同 id 同 status 同 updated_ts 出现两次 = 重复追加（状态流转本身不重复）",
    },
    {
        "path": "reports/claims.jsonl",
        # ★ 这张表**有两套 schema**：3353 行里 `id` 只有 426 行有值，
        #   另外 2918 行走 `timestamp`/`payload`。用任何单一列当键都会漏掉大半。
        #   ⇒ 用 payload 的规范化哈希当对象键（跨两种格式都可用），时间戳两列都认。
        "key_from": "payload_hash",
        "key": "(payload 规范化哈希)", "state": "author", "ts": "timestamp|ts",
        "why": "claims：**两种行格式**，id 只有 426 行有值 ⇒ 用 payload 哈希当对象；"
               "同对象同时刻重复 = memory-dream 那类重放",
    },
]


def rows(path):
    if not os.path.exists(path):
        return None
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
    return out


def _ts_of(r, spec):
    """时间戳可能是多列候选（用 | 分隔）。"""
    for c in (spec["ts"] or "").split("|"):
        if c and r.get(c):
            return r.get(c)
    return None


def _payload_hash(r):
    import hashlib
    pl = r.get("payload")
    if isinstance(pl, dict):
        core = {k: pl.get(k) for k in ("claim_id", "subject", "body") if pl.get(k)}
        s = json.dumps(core or pl, sort_keys=True, ensure_ascii=False)
    else:
        s = json.dumps(pl, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def _key_of(r, spec):
    if spec.get("key_from") == "payload_hash":
        return _payload_hash(r)
    return r.get(spec["key"])


def dup_exact(rs, spec):
    """返回 (重复行数, 总行数, 三元组数量, 最坏的键)。键列不存在 ⇒ None。"""
    state = spec["state"]
    have = [r for r in rs if _key_of(r, spec)]
    if not have:
        return None
    tup = collections.Counter(
        (_key_of(r, spec), (r.get(state) if state else None), _ts_of(r, spec))
        for r in have
    )
    dup = sum(v - 1 for v in tup.values() if v > 1)
    worst = tup.most_common(1)[0]
    return dup, len(have), len(tup), worst


def report(only=None):
    print("=== 整行重复（append-only 台账不得把同一事件记两次）===")
    bad_total = 0
    checked = 0
    for spec in LEDGERS:
        if only and only not in spec["path"]:
            continue
        p = os.path.join(ROOT, spec["path"])
        rs = rows(p)
        name = spec["path"]
        if rs is None:
            print("  ⏸️ %-34s 不可判：文件不存在" % name)
            continue
        if not rs:
            print("  ⏸️ %-34s 不可判：0 行（空集不许绿）" % name)
            continue
        r = dup_exact(rs, spec)
        if r is None:
            print("  ⏸️ %-34s 不可判：键列 %r 无值（**先声明对象是哪一列**）"
                  % (name, spec["key"]))
            continue
        dup, n, uniq, worst = r
        checked += 1
        bad_total += dup
        flag = "❌" if dup else "✅"
        print("  %s %-34s 行 %-6d ｜键 %-12s ｜倍数 %5.2f ｜**整行重复 %d（%.1f%%）**"
              % (flag, name, n, spec["key"], n / uniq, dup, 100.0 * dup / n))
        if dup:
            print("       最坏：%r 出现 %d 次" % (worst[0], worst[1]))
            print("       为什么这么判：%s" % spec["why"])
    if not checked:
        print("  ⏸️ 不可判：一张台账都没量到 ⇒ 空集不许绿")
        return 2
    print()
    print("  ★ 倍数只是报表：状态流转会天然让倍数 > 1，**倍数不是判据**")
    print("  结论：整行重复合计 %d ⇒ rc=%d" % (bad_total, 0 if bad_total == 0 else 1))
    return 0 if bad_total == 0 else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    spec = {"key": "id", "state": "status", "ts": "ts", "why": ""}
    rep("阶1 无重复 ⇒ 0",
        dup_exact([{"id": "A", "status": "open", "ts": 1},
                   {"id": "A", "status": "done", "ts": 2}], spec)[0] == 0, "0")
    rep("阶2 ★完全相同的两行 ⇒ 必须报 1（重复投递）",
        dup_exact([{"id": "A", "status": "open", "ts": 1},
                   {"id": "A", "status": "open", "ts": 1}], spec)[0] == 1, "1")
    rep("阶3 ★★状态流转（同 id 同状态不同 ts / 同 id 不同状态）**不算重复**",
        dup_exact([{"id": "A", "status": "open", "ts": 1},
                   {"id": "A", "status": "open", "ts": 2},
                   {"id": "A", "status": "done", "ts": 2}], spec)[0] == 0, "0")
    rep("阶4 ★键列不存在 ⇒ 返回 None（上层判不可判），不判绿不判红",
        dup_exact([{"x": 1}], spec) is None, "None")
    rep("阶5 995 行全同 ⇒ 必须报 994（task-registry 那个真实形态）",
        dup_exact([{"id": "T", "status": "open", "ts": 9}] * 995, spec)[0] == 994, "994")
    rep("阶6 ★用错键（task_id 而非 id）会得到荒唐数 ⇒ 由「键无值即 None」拦住",
        dup_exact([{"id": "A"}, {"id": "B"}], {"key": "task_id", "state": None, "ts": None}) is None, "None")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args()
    return _st() if a.selftest else report(a.only)


if __name__ == "__main__":
    sys.exit(main())
