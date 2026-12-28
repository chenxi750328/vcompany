#!/usr/bin/env python3
"""ledger-duplicate-report.py — 台账冗余行只读报告（不删不改任何行）

背景（2026-11-22 04:0x）：小脑报「4 条 GRV 复活」，实为读到重复/无自身时刻的行，不是真复活。
根因两类，必须分开量，否则会得出互相矛盾的数：

  A 类 · 字节完全相同（真重复）
     同一行被重复 append 多次。典型：TSK-DEC-0115~0119 各 3 份，ts 为 null 的种子行。
     ⇒ 这类是可以"幂等拦截"的：append 前比对该 id 最后一行即可。

  B 类 · 同 id 同 ts 但内容不同（事件行没有自己的时刻）
     task-update / task-amend 追加事件行时**沿用被修改行的 ts**，于是"改了字段的新事件"
     与"原状态行"共用同一个 ts。B 类不是重复，是**缺字段**：事件行缺自己的 ev_ts/ev 类型。
     ⇒ 这类不能用"去重"解决，去重会删掉真实事件；只能补字段 + 让读者按 ev_ts 判断新旧。

判据（写进报告，避免口径漂移）：
  A 类冗余 = Σ(组内行数 - 1)；B 类"涉及行"= 该 (id,ts) 组内的行数总和（含首行）。
  A 与 B 不可相加：同 (id,ts) 组内可能既有 A 又有 B。

用法：
  python3 tools/ledger-duplicate-report.py                 # 控制台摘要
  python3 tools/ledger-duplicate-report.py --json reports/ledger-duplicate-report.json
  python3 tools/ledger-duplicate-report.py --top 10        # 每类列出前 N 组
"""
import collections
import json
import os

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")


def load():
    raw = []
    for line in open(REGISTRY, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.strip():
            raw.append(line)
    rows = []
    bad = 0
    for line in raw:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            bad += 1
            rows.append({})
    return raw, rows, bad


def analyse(raw, rows):
    # A 类：字节完全相同
    counter = collections.Counter(raw)
    a_groups = []
    for line, cnt in counter.items():
        if cnt > 1:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                d = {}
            a_groups.append({
                "id": d.get("id"),
                "status": d.get("status"),
                "ts": d.get("ts"),
                "copies": cnt,
                "redundant": cnt - 1,
            })
    a_groups.sort(key=lambda g: (-g["copies"], str(g["id"])))

    # B 类：同 id 同 ts 多行，且组内内容不完全相同
    seg = collections.defaultdict(list)
    for idx, (r, line) in enumerate(zip(rows, raw), 1):
        seg[(r.get("id"), r.get("ts"))].append((idx, line, r))
    b_groups = []
    for (tid, ts), items in seg.items():
        if len(items) < 2:
            continue
        if len({ln for _, ln, _ in items}) == 1:
            continue  # 纯 A 类，已在上文统计
        statuses = [r.get("status") for _, _, r in items]
        b_groups.append({
            "id": tid,
            "ts": ts,
            "rows": len(items),
            "line_nos": [i for i, _, _ in items],
            "distinct_contents": len({ln for _, ln, _ in items}),
            "statuses": statuses,
        })
    b_groups.sort(key=lambda g: -g["rows"])

    return {
        "registry": REGISTRY,
        "total_rows": len(raw),
        "unparsable_rows": sum(1 for r in rows if not r),
        "class_A_byte_identical": {
            "desc": "字节完全相同的重复行（真重复，幂等可拦）",
            "groups": len(a_groups),
            "redundant_rows": sum(g["redundant"] for g in a_groups),
            "top": a_groups,
        },
        "class_B_same_id_same_ts": {
            "desc": "同 id 同 ts 但内容不同（真实事件，缺自身时刻；不可去重，只能补 ev_ts）",
            "groups": len(b_groups),
            "rows_involved": sum(g["rows"] for g in b_groups),
            "redundant_rows": 0,
            "note": "这不是重复：每行是一次真实状态变更，只是没写自己的时刻",
            "top": b_groups,
        },
        "口径": "A 的 redundant_rows 才可称『冗余』；B 的 rows_involved 含每组首行，不可与 A 相加",
    }


def main():
    ap = _UP()
    ap.add_argument("--json", default="")
    ap.add_argument("--top", type=int, default=5)
    a = ap.parse_args()
    raw, rows, bad = load()
    rep = analyse(raw, rows)
    A = rep["class_A_byte_identical"]
    B = rep["class_B_same_id_same_ts"]
    print(json.dumps({
        "total_rows": rep["total_rows"],
        "unparsable": rep["unparsable_rows"],
        "A_byte_identical": {"groups": A["groups"], "redundant_rows": A["redundant_rows"]},
        "B_same_id_same_ts": {"groups": B["groups"], "rows_involved": B["rows_involved"]},
        "口径": rep["口径"],
    }, ensure_ascii=False, indent=1))
    print("\nA 类 top%d（真重复）：" % a.top)
    for g in A["top"][: a.top]:
        print("  %s ×%d  status=%s ts=%s" % (g["id"], g["copies"], g["status"], g["ts"]))
    print("\nB 类 top%d（缺自身时刻的事件行）：" % a.top)
    for g in B["top"][: a.top]:
        print("  %s ts=%s 共 %d 行 内容 %d 种 状态 %s"
              % (g["id"], g["ts"], g["rows"], g["distinct_contents"], g["statuses"]))
    if a.json:
        rep["class_A_byte_identical"]["top"] = rep["class_A_byte_identical"]["top"][:50]
        rep["class_B_same_id_same_ts"]["top"] = rep["class_B_same_id_same_ts"]["top"][:50]
        os.makedirs(os.path.dirname(a.json) or ".", exist_ok=True)
        json.dump(rep, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\n已写 %s" % a.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
