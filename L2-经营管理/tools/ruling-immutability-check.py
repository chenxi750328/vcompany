#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ruling-immutability-check.py — 签名纪律机械门（签后禁改）

总裁 TODO P1#9：task-registry 里 ruling.status=decided 的 task，其 ruling
字段（decision/by/at/note）不得被后续修改。本脚本做机械校验：

  ① 字段完整性：每条 ruling.status=decided 的记录，ruling 必须完整合法：
       - decision ∈ {A, B, C, 驳回}
       - by 非空
       - at 是合法 ISO 8601 时间戳
       - note 是字符串且 ≤ 500 字
  ② 签后禁改：同一 task_id 的多条记录中，最后一条（最新）decided 记录的
     ruling 不得与之前已 decided 的记录矛盾（如 decision 从 A 变成 B、
     或裁决人 by 被换）。

退出码：0 = 全部 PASS；1 = 有 FAIL（输出哪条哪字段不对）。

用法：
  python3 tools/ruling-immutability-check.py                 # 人读输出
  python3 tools/ruling-immutability-check.py --json          # 机器可读
  python3 tools/ruling-immutability-check.py --path <file>   # 指定 registry
  python3 tools/ruling-immutability-check.py --help          # 帮助
"""

import argparse
import json
import sys
from datetime import datetime

REGISTRY_DEFAULT = "data/task-registry.jsonl"
ALLOWED_DECISIONS = {"A", "B", "C", "驳回"}
NOTE_MAX_LEN = 500
# 签后禁改：这些字段在 decided 之后不得改变（裁决的核心身份）
IMMUTABLE_FIELDS = ("decision", "by")


def is_valid_iso(ts):
    """校验是否为合法 ISO 8601 时间戳（兼容 Z 后缀 / 带时区偏移 / 空格分隔）。"""
    if not isinstance(ts, str) or not ts.strip():
        return False
    s = ts.strip()
    py = s[:-1] + "+00:00" if s.endswith("Z") else s
    try:
        datetime.fromisoformat(py)
        return True
    except (ValueError, TypeError):
        return False


def check_ruling_fields(rec, task_id, line_no):
    """① 字段完整性：校验单条 decided 记录的 ruling 字段。返回 failure 列表。"""
    fails = []
    ruling = rec.get("ruling")
    if not isinstance(ruling, dict):
        fails.append({
            "task_id": task_id, "line": line_no, "field": "ruling",
            "issue": "ruling 缺失或不是对象",
        })
        return fails

    decision = ruling.get("decision")
    if decision not in ALLOWED_DECISIONS:
        fails.append({
            "task_id": task_id, "line": line_no, "field": "ruling.decision",
            "issue": "decision 必须是 {A,B,C,驳回} 之一，实际=%r" % (decision,),
        })

    by = ruling.get("by")
    if not isinstance(by, str) or not by.strip():
        fails.append({
            "task_id": task_id, "line": line_no, "field": "ruling.by",
            "issue": "by 必须非空，实际=%r" % (by,),
        })

    at = ruling.get("at")
    if not is_valid_iso(at):
        fails.append({
            "task_id": task_id, "line": line_no, "field": "ruling.at",
            "issue": "at 必须是合法 ISO 8601 时间戳，实际=%r" % (at,),
        })

    note = ruling.get("note")
    if note is None:
        fails.append({
            "task_id": task_id, "line": line_no, "field": "ruling.note",
            "issue": "note 缺失",
        })
    elif not isinstance(note, str):
        fails.append({
            "task_id": task_id, "line": line_no, "field": "ruling.note",
            "issue": "note 必须是字符串，实际类型=%s" % type(note).__name__,
        })
    elif len(note) > NOTE_MAX_LEN:
        fails.append({
            "task_id": task_id, "line": line_no, "field": "ruling.note",
            "issue": "note 过长：%d > %d 字" % (len(note), NOTE_MAX_LEN),
        })

    return fails


def check_immutability(per_task):
    """② 签后禁改：同一 task_id 的最新 decided 记录不得与之前 decided 矛盾。

    per_task: task_id -> [(line_no, ruling), ...]（按行序，最后一条为最新）
    返回 failure 列表。
    """
    fails = []
    for task_id, recs in per_task.items():
        if len(recs) < 2:
            continue
        latest_line, latest = recs[-1]
        for prev_line, prev in recs[:-1]:
            for field in IMMUTABLE_FIELDS:
                if latest.get(field) != prev.get(field):
                    fails.append({
                        "task_id": task_id,
                        "line": latest_line,
                        "field": "ruling.%s" % field,
                        "issue": (
                            "签后禁改被破坏：最新 decided(行%d) %s=%r 与 "
                            "之前 decided(行%d) %s=%r 矛盾"
                            % (latest_line, field, latest.get(field),
                               prev_line, field, prev.get(field))
                        ),
                    })
    return fails


def run(path):
    failures = []
    stats = {"total_lines": 0, "decided_tasks": 0, "decided_records": 0}
    per_task = {}  # task_id -> [(line_no, ruling)]

    with open(path, "r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            stats["total_lines"] += 1
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                failures.append({
                    "task_id": None, "line": line_no, "field": "-",
                    "issue": "JSON 解析失败: %s" % e,
                })
                continue

            ruling = rec.get("ruling")
            if not isinstance(ruling, dict) or ruling.get("status") != "decided":
                continue

            task_id = rec.get("id")
            stats["decided_records"] += 1
            failures.extend(check_ruling_fields(rec, task_id, line_no))
            per_task.setdefault(task_id, []).append((line_no, ruling))

    stats["decided_tasks"] = len(per_task)
    failures.extend(check_immutability(per_task))
    return {"ok": not failures, "path": path, "stats": stats, "failures": failures}


def main():
    ap = argparse.ArgumentParser(
        description="签名纪律机械门（签后禁改）：校验 task-registry 中 decided 裁决的完整性与不可改。",
    )
    ap.add_argument("--path", default=REGISTRY_DEFAULT,
                    help="task-registry.jsonl 路径（默认 %(default)s）")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = ap.parse_args()

    result = run(args.path)
    ok = result["ok"]
    stats = result["stats"]
    failures = result["failures"]

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("=== 签名纪律机械门（签后禁改）===")
        print("registry: %s" % result["path"])
        print("总行数=%(total_lines)d  被裁task=%(decided_tasks)d  裁决记录=%(decided_records)d"
              % stats)
        if ok:
            print("结果: PASS（所有 decided 裁决完整、签后未改）")
        else:
            print("结果: FAIL（%d 处问题）" % len(failures))
            for fl in failures:
                print("  [FAIL] line=%s task=%s field=%s: %s"
                      % (fl["line"], fl["task_id"], fl["field"], fl["issue"]))

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
