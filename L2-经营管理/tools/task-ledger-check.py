#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-ledger-check.py —— 台账坏行体检（陈方瑟 2026-11-27 15:50 建议：单独一个工具扫全量报行号，纳入每日巡检）

为什么要独立工具：坏行的处置散在各读侧会各有各的做法（实测同一半行：一个崩、一个跳过、一个照常写）。
体检工具只做一件事——把坏行**点名到行号**，让人能修，也让巡检有判据。

用法：
  python3 tools/task-ledger-check.py                 # 只读体检：坏行 + 形状分布，**默认 rc=0**
  python3 tools/task-ledger-check.py --strict        # 形状问题也判红（rc=1），给门禁用
  python3 tools/task-ledger-check.py --json          # 机读
  python3 tools/task-ledger-check.py --registry <p>  # 指定台账（自测用）
退出码：0 无问题（或非 strict 下的形状提示）／1 有坏行（或 strict 下形状不达标 / 出现异常形状）／2 台账不存在

★ 口径（陈方瑟 2026-11-27 16:18 定，务必别改）：
  本工具**只读、只告警、默认 rc=0**。理由：structured_cases / list_typed_ac 这两类"历史形状不齐"
  若默认就判红，门禁会立刻红，接着一定有人去"洗掉那 12 张卡"——洗会改 AC/TC ⇒ intent_hash 变 ⇒
  双签作废。红不红这件事必须等 TSK-DEL-0617 裁决，本工具不做裁决者。
  唯一默认判红的是 other_shapes（AC/TC 既非 str 也非 list）：那不是历史遗留，是真异常。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from _ledger_io import read_rows  # noqa: E402

DEFAULT = os.path.join(ROOT, "data", "task-registry.jsonl")


def main():
    ap = argparse.ArgumentParser(description="台账坏行体检")
    ap.add_argument("--registry", default=os.environ.get("TASK_REGISTRY") or DEFAULT)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="形状问题也判红（给门禁用；默认只告警）")
    a = ap.parse_args()
    if not os.path.exists(a.registry):
        print(f"✗ 台账不存在：{a.registry}")
        return 2
    rows, bad = read_rows(a.registry, who="task-ledger-check")
    total_lines = sum(1 for _ in open(a.registry, encoding="utf-8"))

    # ── 形状体检（只读，按 id 取末行；口径见文件头） ──
    latest = {}
    for r in rows:
        tid = r.get("id") or r.get("task_id")
        if tid:
            latest[str(tid)] = r
    struct_cards, struct_cases = [], 0
    list_ac_cards, other_cards = [], []
    status_mix = {"open": 0, "in_progress": 0, "closed": 0}
    for tid, r in latest.items():
        tc = r.get("test_cases")
        if isinstance(tc, (list, tuple)) and any(not isinstance(x, str) for x in tc):
            struct_cards.append(tid)
            struct_cases += sum(1 for x in tc if not isinstance(x, str))
            st = str(r.get("status") or "?")
            status_mix[st] = status_mix.get(st, 0) + 1
        if isinstance(r.get("acceptance_criteria"), (list, tuple)):
            list_ac_cards.append(tid)
        for f in ("acceptance_criteria", "test_cases"):
            v = r.get(f)
            if v is not None and not isinstance(v, (str, list, tuple)):
                other_cards.append({"id": tid, "field": f, "type": type(v).__name__})
    # ── by_session 形状体检（TSK-DEL-0628 A3，**只告警不判红**） ──
    # 口径同文件头：默认红会逼人「洗数据」，洗 by_session 就要改历史行 ⇒ 与只追加冲突。
    # 判据：by_session 非空但不匹配 ^session-[0-9a-f-]{8,}$ 的条目，点名到 id。
    import re as _re
    _sess_pat = _re.compile(r"^session-[0-9a-f-]{8,}")
    bad_sess = []
    for tid, r in latest.items():
        for h in (r.get("change_history") or []):
            if not isinstance(h, dict):
                continue
            bs = h.get("by_session")
            if bs and not _sess_pat.match(str(bs)):
                bad_sess.append({"id": tid, "by_session": str(bs)[:40],
                                 "action": h.get("action") or "?"})
    shapes = {
        "structured_cases": {"cards": len(struct_cards), "cases": struct_cases,
                             "list": sorted(struct_cards), "status_mix": status_mix},
        "list_typed_ac": {"cards": len(list_ac_cards), "list": sorted(list_ac_cards)},
        "other_shapes": {"cards": len(other_cards), "list": other_cards},
    }
    shape_red = bool(shapes["other_shapes"]["cards"]) or (a.strict and (
        shapes["structured_cases"]["cards"] or shapes["list_typed_ac"]["cards"]))

    shapes["by_session_placeholder"] = {"count": len(bad_sess),
                                        "cards": len({x["id"] for x in bad_sess}),
                                        "list": bad_sess[:20]}
    if a.json:
        print(json.dumps({"registry": a.registry, "rows": len(rows), "lines": total_lines,
                          "bad": bad, "shapes": shapes,
                          "ok": not bad and not shape_red}, ensure_ascii=False, indent=1))
    else:
        print(f"台账：{a.registry}")
        print(f"  行数 {total_lines}｜可解析 {len(rows)}｜按 id 去重 {len(latest)}｜坏行 {len(bad)}")
        for b in bad:
            print(f"  ✗ 第 {b['line']} 行：{b['err']}｜{b['head']}")
        print("  ✓ 无坏行" if not bad else "  → 有坏行：先修台账再跑写操作（写入口会因此拒写或告警）")
        sc, la, os_ = shapes["structured_cases"], shapes["list_typed_ac"], shapes["other_shapes"]
        print(f"  形状：结构化用例卡 {sc['cards']} 张 / {sc['cases']} 条"
              f"（状态 {sc['status_mix']}）｜list 型 AC {la['cards']} 张｜其它异常形状 {os_['cards']} 张")
        if sc["cards"]:
            print("  ⚠ 结构化用例卡（历史形状，追加需 --allow-structured；清洗会改 hash ⇒ 双签作废，等 0617 裁决）")
            print("    " + ", ".join(sc["list"][:12]) + (f" …（共 {sc['cards']} 张）" if sc["cards"] > 12 else ""))
        if la["cards"]:
            print("  ⚠ list 型 AC（同上：只告警不洗）" + "：" + ", ".join(la["list"][:12])
                  + (f" …（共 {la['cards']} 张）" if la["cards"] > 12 else ""))
        for oc in os_["list"][:10]:
            print(f"  ✗ 异常形状：{oc['id']} 的 {oc['field']} 是 {oc['type']}（既非 str 也非 list）")
        if bad_sess:
            _cards = len({x["id"] for x in bad_sess})
            print(f"  ⚠ by_session 占位/非法值 {len(bad_sess)} 条 / {_cards} 张卡（只告警，不判红；口径见 0628 A3）")
            for x in bad_sess[:5]:
                print(f"    {x['id']}｜action={x['action']}｜by_session={x['by_session']}")
        if not bad and not shape_red:
            print("  ✓ 无阻断问题" if not (sc["cards"] or la["cards"])
                  else "  ✓ 无阻断问题（形状提示按 0617 口径只告警）")
    return 1 if (bad or shape_red) else 0


if __name__ == "__main__":
    sys.exit(main())
