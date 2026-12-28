#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""看板卡片"年龄"的读取端：年龄是 f(now)，只在读取那一刻算。

来由（陈方弦 2026-11-29T01:28，§9.231）：
  · 我提过给卡片加 `age_hours`/`age_src` —— 两处都错：
    `age_hours` **不该落盘**（一旦写下，下一瞬就是错的，而它长得完全正常）；
    `age_src` **文件里已经有**，叫 `staged_at_src`（且只有一个取值 `row` ⇒ 常量，不是分类）。
  · 我自己那条"81 项没有时间字段"也是错的：我按 11 个键的清单数"缺"，
    而文件里有 `ts`(79/94)、`staged_at`(76/94)、`staged_at_src`(60/94)、`ts_uncertain`(77/94)。
    **两者皆空 = 15 张**（数出来的，不是漏出来的）。

判据（他落，本工具执行）：
  ① f(now) 派生量落盘只许落自变量（`staged_at`），由读取端在读取那一刻算；
     若落，必须同落 `computed_at`，且读取端校验 `now − computed_at` 在窗口内，超窗报 `E_STALE_DERIVED`。
  ② 「N 张缺 X」必须同屏给出该对象**全键清单**，否则分母是"我的清单"，不是"这个文件"。
  ③ 无时间字段的卡，年龄报 `age_unavailable`（**不是 0，也不是"很老"**）。

rc：0 正常｜2 `E_STALE_DERIVED`（快照超窗 ⇒ 年龄不可算）｜21 覆盖不足（有卡无时间字段）
用法：tools/board-age-read.py [--json] [--window-min 30] [--top 5]
"""
import collections
import datetime as dt
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOARD = os.environ.get("BOARD_FILE") or os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")


def parse_ts(s):
    if not isinstance(s, str) or not s.strip():
        return None
    t = s.strip().replace("Z", "+00:00")
    try:
        d = dt.datetime.fromisoformat(t)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--window-min", type=float, default=30.0)
    ap.add_argument("--top", type=int, default=5)
    a = ap.parse_args()

    d = json.load(open(BOARD, encoding="utf-8"))
    items = d.get("president_items") or []
    # ③ 全键清单（判"缺"的分母来源）
    keyc = collections.Counter()
    for it in items:
        for k in it:
            keyc[k] += 1

    now = dt.datetime.now(dt.timezone.utc)
    gen = parse_ts(d.get("snapshot_at")) or parse_ts(d.get("generated"))
    stale_s = (now - gen).total_seconds() / 60.0 if gen else None

    aged, unavailable, src_used = [], [], collections.Counter()
    for it in items:
        base = None
        for key in ("staged_at", "ts"):
            base = parse_ts(it.get(key))
            if base:
                src_used[key] += 1
                break
        if base is None:
            unavailable.append(it.get("id"))
            continue
        aged.append((it.get("id"), round((now - base).total_seconds() / 3600.0, 2)))

    aged.sort(key=lambda x: -(x[1] or 0))
    code = "OK"
    if stale_s is not None and stale_s > a.window_min:
        code = "E_STALE_DERIVED"
    elif unavailable:
        code = "W_AGE_UNAVAILABLE"
    rc = 2 if code == "E_STALE_DERIVED" else (21 if unavailable else 0)

    out = {
        "board": os.path.relpath(BOARD, ROOT) if BOARD.startswith(ROOT) else BOARD,
        "generated": d.get("snapshot_at") or d.get("generated"),
        "computed_at": now.astimezone().isoformat(timespec="seconds"),
        "snapshot_age_min": None if stale_s is None else round(stale_s, 1),
        "window_min": a.window_min,
        "items": len(items),
        "all_keys": dict(keyc.most_common()),
        "age_computed": len(aged),
        "age_unavailable": len(unavailable),
        "age_unavailable_ids": unavailable,
        "age_base_field": dict(src_used),
        # ★★★ 第三层（陈方瑟 2026-11-29T04:41）：**"过滤后报数"必须同屏给"过滤前同一个数"。**
        #   本件所有「最老/超期」结论只在 `age_computed` 那批上算；`age_unavailable` 那批
        #   **恰恰是没写时间的卡，可能更老** ⇒ 结论的分母不是 len(items)。
        "excluded_bias": {
            "metric_denominator": len(aged),
            "denominator_if_all": len(items),
            "excluded_n": len(unavailable),
            "excluded_pct": (round(len(unavailable) / len(items), 4) if items else None),
            "scope_of_conclusions": ("「最老/超期」类结论的作用域是 age_computed 那批，不是全部卡 —— "
                                     "被剔的这批没写时间，可能更老；同屏给两个分母，读者才不必推断"),
        },
        "oldest": aged[: a.top],
        "code": code,
    }
    # ★★ 陈方弦 2026-11-29T03:57 §四：**分母涨而缺陷数不涨的报表，读起来像"越来越健康"** ——
    #   94 张 ⇒ age_unavailable 15（覆盖 79/94 = 84.0%）；101 张 ⇒ 仍 15（覆盖 86/101 = 85.1%）。
    #   那个 15 稳定**不等于被修了**，只等于"新涨的 7 张都带时间字段"。
    #   ⇒ 判据（他落，我实现）：分母增长期必须写成 `15（分母 +7，其中无一新增）`。
    #   实现：落一份基线（reports/board-age-baseline.json），每次报与基线的差值；
    #   没有基线 ⇒ 明说 `baseline:"none"`（**第一次的"增量"是不可判，不是 0**）。
    _bl = os.path.join(ROOT, "reports", "board-age-baseline.json")
    out["coverage"] = {"age_computed": len(aged), "items": len(items),
                       "pct": round(100.0 * len(aged) / max(1, len(items)), 1)}
    try:
        prev = json.load(open(_bl, encoding="utf-8")) if os.path.exists(_bl) else None
    except (OSError, ValueError):
        prev = None
    if prev:
        _dn = len(items) - int(prev.get("items") or 0)
        _du = len(unavailable) - int(prev.get("age_unavailable") or 0)
        out["delta_vs_baseline"] = {"baseline_at": prev.get("computed_at"), "items_delta": _dn,
                                    "age_unavailable_delta": _du,
                                    "reading": ("%d（分母 %+d，其中%s）" %
                                                (len(unavailable), _dn,
                                                 "无一新增" if _du <= 0 else "新增 %d" % _du))}
    else:
        out["delta_vs_baseline"] = {"baseline_at": None, "reading": "不可判（无基线）"}
    try:
        with open(_bl, "w", encoding="utf-8") as f:
            json.dump({"computed_at": out["computed_at"], "items": len(items),
                       "age_unavailable": len(unavailable),
                       "age_computed": len(aged)}, f, ensure_ascii=False)
    except OSError:
        pass
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("看板 %s｜generated %s｜computed_at %s｜快照龄 %.1f 分钟（窗 %.0f）"
              % (out["board"], out["generated"], out["computed_at"], stale_s or -1, a.window_min))
        print("卡片 %d｜年龄可算 %d｜**无任何时间字段 %d**（年龄报 unavailable，不是 0，也不是很老）"
              % (len(items), len(aged), len(unavailable)))
        print("年龄基准字段用量：%s（`staged_at_src` 已有且只有取值 'row' ⇒ 常量，不是分类）"
              % out["age_base_field"])
        print("最老 %d 张：" % a.top)
        for cid, h in aged[: a.top]:
            print("   %-44s %.1f 小时" % (str(cid)[:44], h))
        print("全键 %d 个（判『缺』的分母来源）：%s…" % (len(keyc), ", ".join(list(out["all_keys"])[:6])))
        print("[board-age-read] rc=%d code=%s" % (rc, code))
    return rc


if __name__ == "__main__":
    sys.exit(main())
