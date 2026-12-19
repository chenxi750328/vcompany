#!/usr/bin/env python3
"""选择子对照：**同一个问题，"行内含"与"某字段等于"必须两个数并排报**（VP 2026-11-29T01:18 §三）。

★ 起因：我报 76（`created 2026-11-28 ∧ 行内含 chenxiaojiu`），VP 报 28（`created_ts==… ∧ dispatcher_ag=='chenxiaojiu'`）。
  差 48 张 = **「提到过」与「派过」之间的全部距离**。两个数都对，错的是"只报一个"。
  > 一个选择子不写清"比的是整行还是某个字段"，读者就只能拿自己的猜测去补那个空格。

判据：
  A 两个数一起出：`contains_n`（整行含）× `field_n`（某字段等于），并给 set(field) ⊆ set(contains) 的包含关系
  B 差集逐 id：`diff_ids`（contains − field），**报前 N 个 id**，否则"差 48"无法复核
  C selector 原文照写（含 created_ts / 字段名 / 值 / 末行视图口径），并带 measured_at + blob + ts
  D 反事实：若 field_n == contains_n 而两者语义不同 ⇒ 说明值恰好是唯一写法（要显式说明，不许当成"一致"）
用法：
  python3 tools/card-selector-contrast.py --date 2026-11-28 --field dispatcher_ag --value chenxiaojiu
  python3 tools/card-selector-contrast.py --selftest
退出码：0 成功｜3 出现"两数相同但语义不同"的待解释状态｜64 用法错
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = timezone(timedelta(hours=8))
CARDS = os.path.join(ROOT, "data", "task-registry.jsonl")


def last_row(rows):
    """末行视图（同 id 取最后一行）—— 台账 append-only，同 id 最后一行才是真值。"""
    out = {}
    for r in rows:
        out[r.get("id")] = r
    return out


def contrast(rows, date, field, value):
    last = last_row(rows)
    cards = [c for c in last.values() if str(c.get("created_ts", "")).startswith(date)]
    contains = [c for c in cards if value in json.dumps(c, ensure_ascii=False)]
    fielded = [c for c in cards if c.get(field) == value]
    cids, fids = {c["id"] for c in contains}, {c["id"] for c in fielded}
    diff = sorted(cids - fids)
    return {
        "measured_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "selector_contains": "末行视图 ∧ created_ts startswith '%s' ∧ 整行 JSON 含 '%s'" % (date, value),
        "selector_field": "末行视图 ∧ created_ts startswith '%s' ∧ %s == '%s'" % (date, field, value),
        "cards_on_date": len(cards),
        "contains_n": len(cids),
        "field_n": len(fids),
        "containment_holds": fids <= cids,
        "diff_n": len(diff),
        "diff_ids": diff[:20],
        "same_note": ("两数相同（%d）但语义不同 ⇒ 必须显式说明为什么值恰好只出现在该字段" % len(cids))
                     if len(cids) == len(fids) else "",
        "rc": 3 if (len(cids) == len(fids) and len(cids) > 0) else 0,
    }


def selftest():
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    rows = [
        {"id": "A", "created_ts": "2026-11-28T01:00:00+08:00", "dispatcher_ag": "x", "note": "nothing"},
        {"id": "B", "created_ts": "2026-11-28T02:00:00+08:00", "dispatcher_ag": "y", "note": "x 提到过"},
        {"id": "C", "created_ts": "2026-11-29T03:00:00+08:00", "dispatcher_ag": "x", "note": "other day"},
        {"id": "A", "created_ts": "2026-11-28T01:00:00+08:00", "dispatcher_ag": "x", "note": "nothing"},  # 末行视图去重
    ]
    r = contrast(rows, "2026-11-28", "dispatcher_ag", "x")
    chk("① 末行视图：同 id 多行只算一次（3 行数据 ⇒ 2 张卡在 2026-11-28）",
        r["cards_on_date"] == 2, "cards_on_date=%d" % r["cards_on_date"])
    chk("② 两数并排：整行含 x = 2（A、B），字段等于 x = 1（A）",
        r["contains_n"] == 2 and r["field_n"] == 1, "contains=%d field=%d" % (r["contains_n"], r["field_n"]))
    chk("③ 差集可复核：diff_ids == ['B']（提到过但没派过）",
        r["diff_ids"] == ["B"], str(r["diff_ids"]))
    chk("④ 包含关系必须成立：field 集合 ⊆ contains 集合（否则说明字段值没写进行）",
        r["containment_holds"] is True)
    r2 = contrast(rows, "2026-11-28", "dispatcher_ag", "zzz")
    chk("⑤ 反事实：字段值不存在 ⇒ field_n=0 而 contains_n 仍可能是 0，**两个 0 也要并排报**",
        r2["field_n"] == 0 and r2["contains_n"] == 0)
    r3 = contrast(rows, "2026-11-28", "dispatcher_ag", "y")
    chk("⑥ 反事实：两数相等时不得报「一致」，必须给出要解释的提示",
        r3["rc"] == 3 and "语义不同" in r3["same_note"], r3["same_note"][:40])
    print("##CONTRAST_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--date", default="2026-11-28")
    ap.add_argument("--field", default="dispatcher_ag")
    ap.add_argument("--value", default="chenxiaojiu")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    rows = [json.loads(l) for l in open(CARDS, encoding="utf-8", errors="ignore") if l.strip()]
    r = contrast(rows, a.date, a.field, a.value)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
