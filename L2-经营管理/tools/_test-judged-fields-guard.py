#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-judged-fields-guard.py — 判据字段扩容前的护栏（陈方瑟 2026-11-28 09:0x 建议 ②）。

她要的机制：**「JUDGED_FIELDS 一旦扩容，历史里 action-less 的留痕会立刻变成假红源」**，
所以别靠人记得，做成机械约束 —— 判据覆盖的每个字段，台账里不得存在「改了但没 action」的留痕。

现在为什么是绿的（她算的、我独立重算了一遍，两种口径同答案）：
  她按全量行数：change_history 条目 6345 带 ts｜523 只带 at｜其中 intent_changed 190、无 action 333；
  我按 id 去重（台账真值是"同 id 最后一行胜"）：ts 无 action 918｜ts+action 632｜at 无 action 88｜at+action 33。
  两套数不同，但**落在 JUDGED_FIELDS 范围内的 = 0 条** —— 那 327+ 条无 action 记录几乎全是 field=ruling，
  而 ruling 不在 JUDGED_FIELDS 里 ⇒ 当前零功能影响，是**潜在债**不是现行缺陷。
  ★ 这一步正是今晚那条纪律：**先证明"这个结论在现有证据下可不可得"**。她原本猜 333 条会假红，实测不可得，自己推翻了。

三条断言（含她要的内部对照）：
  A 真台账：JUDGED_FIELDS 内不得有 action-less 留痕（现在 0）
  B 内部对照：JUDGED_FIELDS 必须非空且能读到（否则"扫了个空集合"会恒绿 —— 0 ≠ 绿）
  C 注入：往内存里造一条 {"at","field":"test_cases"} 无 action 的记录 ⇒ 必须被抓出来（判据不是恒绿）

用法：python3 tools/_test-judged-fields-guard.py
退出码：0 全过 / 1 有断言失败
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dedup_rows(path):
    cur = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id"):
                cur[r["id"]] = r
    return cur


def actionless_in_judged(rows, judged, stats=None):
    """返回 [(task_id, field, 时间)] —— 判据范围内「改了但没 action」的留痕。

    ★ 陈方瑟 2026-11-28 09:41 指出：原来只报「卡数」与「命中数」，
      ⇒ 「扫了 1673 条、命中 0」与「扫了 0 条、命中 0」在输出上**完全同形**。
      「没被计数的取数等于没发生」—— 与「打不出来的分支等于不存在」同一族。
      所以这里把**遍历到的 change_history 条目数**也统计出来（stats["entries"]），
      供断言 B 使用：真正的内部对照是"取数活着"，不是"常量还写着"。
    """
    out = []
    entries = 0
    for tid, r in rows.items():
        for h in (r.get("change_history") or []):
            entries += 1
            if not isinstance(h, dict) or h.get("action"):
                continue
            f = str(h.get("field") or "")
            if f in judged:
                out.append((tid, f, h.get("ts") or h.get("at") or ""))
    if stats is not None:
        stats["entries"] = entries
        stats["rows"] = len(rows)
    return out


def main():
    print("=== 判据字段护栏（JUDGED_FIELDS × action-less 留痕）")
    mm = load_module(os.path.join(ROOT, "tools", "ledger-merge-check.py"), "lmc")
    judged = set(getattr(mm, "JUDGED_FIELDS", []) or [])
    print("JUDGED_FIELDS =", sorted(judged))

    rows = dedup_rows(REGISTRY)
    stats = {}
    hits = actionless_in_judged(rows, judged, stats)
    entries = stats.get("entries", 0)

    # B 内部对照：★ 陈方瑟 2026-11-28 09:41 更正——
    #   原来 B 只断言 JUDGED_FIELDS 这个**常量**非空且 ≥5 项。常量永远不会自己变空，
    #   所以它证明不了取数路径是活的：字段改名、解析吞异常、路径写错时，
    #   A 会"扫了 0 条也 PASS"。内部对照必须落在**本次实际遍历到的条目数**上。
    #   两个条件都要：常量在（判据没被清空）+ 真扫到了量级够的条目（取数活着）。
    ok_b_const = len(judged) >= 5
    ok_b_scan = entries >= 1000
    ok_b = ok_b_const and ok_b_scan
    print(f"二阶 内部对照：JUDGED_FIELDS {len(judged)} 项（≥5 {'✓' if ok_b_const else '✗'}）｜"
          f"本次实际扫到 change_history 条目 {entries} 条（≥1000 {'✓' if ok_b_scan else '✗'}）"
          f"⇒ {'PASS' if ok_b else 'FAIL（取数没活着或判据被清空，后面的绿是假的）'}")
    ok_a = len(hits) == 0
    import datetime as _dt
    print(f"一阶 真台账 {len(rows)} 张卡｜扫到 change_history {entries} 条｜"
          f"判据范围内 action-less 留痕 {len(hits)} 条 "
          f"⇒ {'PASS（潜在债未到期）' if ok_a else 'FAIL（扩容后会变假红源，先归一）'}"
          f"｜时刻={_dt.datetime.now().astimezone().isoformat(timespec='seconds')}"
          f"｜去重规则=同 id 末行胜")
    for h in hits[:5]:
        print("     ", h)

    # C 注入：造一条无 action 的 test_cases 留痕 ⇒ 必须抓到
    injected = {"TSK-SELFTEST-INJECT": {"id": "TSK-SELFTEST-INJECT",
                                        "change_history": [{"at": "2026-11-28T00:00:00+08:00",
                                                            "by": "selftest", "field": "test_cases"}]}}
    caught = actionless_in_judged(injected, judged)
    ok_c = len(caught) == 1
    print(f"三阶 注入一条 {{at,field:'test_cases'}} 无 action 记录 ⇒ 抓出 {len(caught)} 条 "
          f"⇒ {'PASS（判据不是恒绿）' if ok_c else 'FAIL（恒绿）'}")

    print("合计", "三阶全过" if (ok_a and ok_b and ok_c) else "有断言失败")
    return 0 if (ok_a and ok_b and ok_c) else 1


if __name__ == "__main__":
    sys.exit(main())
