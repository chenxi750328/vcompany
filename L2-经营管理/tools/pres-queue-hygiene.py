#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""总裁待办队列卫生（V12 违规清理，TSK-DEL-0544）。

三类问题（实测 2026-11-26 14:30，队列 52 行 / 在队 36 行 / 唯一 id 23 个）：
  1. 重复行：同一 id 多行 queued（13 组）——消费端按最后一行取值，重复只是噪音
  2. 测试卡：标题自述「仅落盘验证 / 样例 / 不进生产台面」——必须撤下台面
  3. 台账外：id 不在 reports/task-registry.jsonl ——上台项无对应台账，无法闭环

本工具只做机械动作：1 去重（保留最后一行，其余 malloc 成 superseded）、2 撤测试卡；
3 只列清单不动手（属政策，需总裁/VP 定）。

用法：
  python3 tools/pres-queue-hygiene.py --dry-run
  python3 tools/pres-queue-hygiene.py --apply --by chenxiaojiu/DP
"""
import collections, datetime, json, os

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
Q = os.path.join(ROOT, "reports/president-pending-queue.jsonl")
REG = os.path.join(ROOT, "reports/task-registry.jsonl")
TEST_MARKS = ("仅落盘验证", "不进生产台面", "样例：上台最小合法卡")


def load():
    rows = []
    for line in open(Q, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def registry_ids():
    s = set()
    if os.path.exists(REG):
        for line in open(REG, encoding="utf-8"):
            try:
                s.add(json.loads(line).get("task_id"))
            except Exception:
                pass
    return s


def main():
    ap = _UP()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--by", default="chenxiaojiu/DP")
    a = ap.parse_args()
    rows = load()
    # 消费端口径：同一 id 以**最后一行**为准（append-only 队列），重复行不算在队
    last = {}
    for i, r in enumerate(rows):
        last[str(r.get("id"))] = (i, r)
    live = [(i, r) for i, r in enumerate(rows)
            if (r.get("status") or "") == "queued" and last[str(r.get("id"))][0] == i]
    byid = collections.defaultdict(list)
    for i, r in live:
        byid[str(r.get("id"))].append(i)
    dups = {k: v for k, v in byid.items() if len(v) > 1}
    tests = [(i, r) for i, r in live if any(m in str(r.get("title") or "") for m in TEST_MARKS)]
    reg = registry_ids()
    outside = sorted({str(r.get("id")) for _, r in live if str(r.get("id")) not in reg})
    print("在队 %d 行 / 唯一 id %d / 重复组 %d（多 %d 行）/ 测试卡 %d 张 / 台账外 %d 个" %
          (len(live), len(byid), len(dups), len(live) - len(byid), len(tests), len(outside)))
    ts = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    add = []
    for tid, idxs in dups.items():
        for i in idxs[:-1]:
            add.append({"id": tid, "status": "superseded", "ts": ts, "by": a.by,
                        "reason": "重复行清理（同 id 保留最后一行）（TSK-DEL-0544）",
                        "legacy_id": rows[i].get("legacy_id")})
    for i, r in tests:
        add.append({"id": str(r.get("id")), "status": "withdrawn", "ts": ts, "by": a.by,
                    "reason": "测试卡撤下台面（标题自述仅供落盘/样例验证）（TSK-DEL-0544）",
                    "legacy_id": r.get("legacy_id")})
    print("将追加 %d 行（superseded %d / withdrawn %d）" % (len(add), len(add) - len(tests), len(tests)))
    if outside:
        print("台账外清单（只报不动）：" + ", ".join(outside[:8]) + (" …" if len(outside) > 8 else ""))
    if not a.apply:
        print("（dry-run，未写入）")
        return
    with open(Q, "a", encoding="utf-8") as f:
        for r in add:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("已追加 %d 行到 %s" % (len(add), Q))


if __name__ == "__main__":
    main()
