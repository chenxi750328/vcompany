#!/usr/bin/env python3
"""task-time.py — created_ts 的「显式策略」读取层（TSK-DEC-0402 配套）。

背景（VP 2026-11-21 提的执行细则）：
  台账现有 110 条单只有 `created_ts_bound`（上界），没有 `created_ts`：
    109 条 bounded_import（同一次批量导入写库时间）
      1 条 bounded_completed（只有完工时间）
  「把 bound 当 created_ts 用在静默时长 / SLA 计算里」= 写假生辰的第二步。
  光在文档里写纪律不够，得有地方会拦 —— 本模块就是那个地方。

用法（消费者必须显式给 policy，否则抛异常）：

    from task_time import created_ts
    ts = created_ts(row, policy="bound_as_lower_bound")   # 用 bound，返回值同时标 is_lower_bound
    ts = created_ts(row, policy="exact_only")             # 只有精确值，否则 None
    ts = created_ts(row, policy="skip")                    # 明确跳过

policy 语义：
  exact_only              只用 created_ts（精确）；没有就 None —— 调用方必须自己处理 None
  bound_as_lower_bound    没有精确值时用 bound，返回 is_lower_bound=True ⇒ **算出来的是「≥ 时长」**
  skip                   显式跳过该单（用于统计分母另算）

审计：
  python3 tools/task-time.py --audit      # 扫 tools/ 下把 created_ts 用于时间差计算的脚本，列出未见 policy 的
  python3 tools/task-time.py --coverage   # 报全库 created_ts / bound 覆盖
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import sys

REGISTRY = "/home/cx/dptest/data/task-registry.jsonl"
POLICIES = {"exact_only", "bound_as_lower_bound", "skip"}


class PolicyRequired(RuntimeError):
    """调用方没显式选 policy —— 不许默认。"""


def _parse(s):
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone(dt.timedelta(hours=8)))


def created_ts(row: dict, *, policy: str | None = None) -> dict:
    """按显式 policy 取建单时间。**policy 缺省即报错，不给默认值。**
    返回 {ts, is_lower_bound, state, policy}。
    """
    if policy is None or policy not in POLICIES:
        raise PolicyRequired(
            f"必须显式指定 policy ∈ {sorted(POLICIES)}："
            "bound 单（created_ts_bound）不能默认当精确建单时间用")
    exact = row.get("created_ts")
    bound = row.get("created_ts_bound")
    state = row.get("created_ts_state") or (row.get("created_ts_source") or "")
    if policy == "skip":
        return {"ts": None, "is_lower_bound": False, "state": state, "policy": policy, "skipped": True}
    if exact:
        return {"ts": exact, "is_lower_bound": False, "state": state, "policy": policy, "skipped": False}
    if policy == "bound_as_lower_bound" and bound:
        return {"ts": bound, "is_lower_bound": True, "state": state or "bounded", "policy": policy,
                "skipped": False,
                "note": "这是上界：该单「不晚于」此刻已存在 ⇒ 算出的时长是下界（≥）"}
    return {"ts": None, "is_lower_bound": False, "state": state, "policy": policy, "skipped": False}


def load():
    rows = {}
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id"):
                rows[r["id"]] = r
    return rows


def audit(path="/home/cx/dptest/tools"):
    """行级审计：找出「created_ts 与 now()/time.time() 出现在同一处代码窗口」的位置。

    只报能落到行的嫌疑（file:line），不按文件笼统报警 —— 到处报警的门等于没有门。
    """
    hits = []
    for name in sorted(os.listdir(path)):
        if not name.endswith(".py") or name == "task-time.py":
            continue
        p = os.path.join(path, name)
        try:
            lines = open(p, encoding="utf-8").read().splitlines()
        except Exception:
            continue
        for i, ln in enumerate(lines):
            if "created_ts" not in ln:
                continue
            window = "\n".join(lines[max(0, i - 3):i + 4])
            if not re.search(r"(datetime\.now|time\.time\(\)|utcnow|now\()", window):
                continue
            if not re.search(r"([-+]\s*(now|dt\.now|datetime\.now|time\.time)|now\(\).*[-+]|[-+].*now\(\))",
                             window):
                continue
            has_policy = "policy=" in window or "bound_as_lower_bound" in window
            hits.append({"file": name, "line": i + 1, "explicit_policy": has_policy,
                         "code": ln.strip()[:120]})
    return hits


def coverage():
    rows = load()
    stat = collections.Counter()
    for r in rows.values():
        if r.get("created_ts"):
            stat["有 created_ts"] += 1
        elif r.get("created_ts_bound"):
            stat["仅有 bound（不得当精确值用）"] += 1
        else:
            stat["两者都无"] += 1
    return len(rows), dict(stat)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--coverage", action="store_true")
    a = ap.parse_args()
    if a.audit:
        risk = audit()
        bad = [r for r in risk if not r["explicit_policy"]]
        print(f"created_ts 参与时间差的嫌疑点 {len(risk)} 处，其中未见显式 policy {len(bad)} 处")
        for r in risk:
            print(f"  {'✅' if r['explicit_policy'] else '⚠ '} {r['file']}:{r['line']}  {r['code']}")
        print("\n⚠ 项必须在脚本里显式选 policy（exact_only / bound_as_lower_bound / skip），"
              "否则 bound 会被当精确值用。")
        return 0 if not bad else 1
    if a.coverage:
        n, stat = coverage()
        print(f"唯一任务 {n}")
        for k, v in stat.items():
            print(f"  {k}: {v}")
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
