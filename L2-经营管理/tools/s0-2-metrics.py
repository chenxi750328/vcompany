#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""s0-2-metrics.py — STEP0 判据 S0-2「终态口径」的机读实现。

为什么需要（S0-2 一直是 ⚠️）：台账里 completed 24 / timeout 20 / cannot_start 51 /
cancelled 2 / unknown 2 / ended_no_output 1，一共 100 条。
把这六个数摆在一起问「成功率多少」，答案取决于口径 —— 而口径没写死时，
**同一批数据可以算出 24/100、24/44、24/26 三个都"有道理"的数**。

口径（本文件写死，改动须记在 CHANGELOG 注释里）：

  1. **cannot_start 不是失败**。它是「没派出去」，不是「派了没成」。
     把两者混进同一个分母，等于把「我不会派单」算成「派单不可靠」。
     ⇒ 单独统计为「未受理率」，并且必须按 reason 细分（session_busy 是排队问题、
        duplicate_task 是重复派单、seat_unresolved 是编制表问题、deliver_failed 是网关问题）。

  2. **timeout 不是死，是慢**。run-layer 在 SLA 到点时会记 target_still_running_at_deadline：
     true=目标席还在跑（慢）、false=真没跑完、null=取不到。三者不许合成一个「超时」。
     ⇒ timeout 单列，并给出「到点时仍在跑」的比例。

  3. **真正可比的交付率**只有一种：
         delivered_rate = completed / (completed + failed + ended_no_output + timeout)
     分母 = 真的开始执行过、并且已经收口了的 run。cannot_start / cancelled / unknown 不在内
     （cancelled 是人工中止，unknown 是收不了口，两者都不属于"派单质量"）。

  4. **unknown 必须单独列**。它是「无法判定」，不是 0、也不是失败。把它算进任何一边都是粉饰。

用法：
  python3 tools/s0-2-metrics.py            # 人读表格
  python3 tools/s0-2-metrics.py --json     # 机器读
退出码：0=口径成立且有数据 1=台账为空/字段缺失（口径没法落地就是红的）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.environ.get("RUNS_LEDGER") or os.path.join(ROOT, "data/dispatch/runs.jsonl")

SUCCESS = ("completed",)
DELIVERED_DENOM = ("completed", "failed", "ended_no_output", "timeout")
NOT_DELIVERED = ("cannot_start",)
NEUTRAL = ("cancelled", "unknown")


def load_latest(path):
    cur = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if row.get("run_id"):
                cur[row["run_id"]] = row
    return cur


def metrics(cur):
    states = Counter(str(r.get("state")) for r in cur.values())
    total = sum(states.values())
    denom = sum(states[s] for s in DELIVERED_DENOM)
    out = {
        "runs": total,
        "states": dict(states),
        "delivered_denom": denom,
        "delivered": states["completed"],
        "delivered_rate": (round(states["completed"] / denom, 4) if denom else None),
        "not_accepted": states["cannot_start"],
        "not_accepted_reasons": dict(Counter(
            str(r.get("reason") or "MISSING") for r in cur.values()
            if r.get("state") == "cannot_start")),
        "neutral": {s: states[s] for s in NEUTRAL},
        "timeout_detail": {},
        "missing_reason_rows": [rid for rid, r in cur.items()
                                if r.get("state") == "cannot_start"
                                and not str(r.get("reason") or "").strip()],
    }
    to = [r for r in cur.values() if r.get("state") == "timeout"]
    out["timeout_detail"] = {
        "total": len(to),
        "still_running_at_deadline_true": sum(1 for r in to if r.get("target_still_running_at_deadline") is True),
        "still_running_at_deadline_false": sum(1 for r in to if r.get("target_still_running_at_deadline") is False),
        "unknown_alive": sum(1 for r in to if r.get("target_still_running_at_deadline") is None),
    }
    return out


def main():
    ap = argparse.ArgumentParser(description="S0-2 终态口径机读实现")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(RUNS):
        print(f"[s0-2] run 台账不存在: {RUNS}", file=sys.stderr)
        return 1
    cur = load_latest(RUNS)
    if not cur:
        print("[s0-2] run 台账为空：口径无法落地 ⇒ 红", file=sys.stderr)
        return 1
    m = metrics(cur)
    if a.json:
        print(json.dumps(m, ensure_ascii=False, indent=1))
    else:
        st = m["states"]
        print(f"[S0-2] runs={m['runs']}")
        print(f"  执行并收口（分母）={m['delivered_denom']}  ⇒ 其中 completed={m['delivered']}"
              f"  交付率={m['delivered_rate']}")
        print(f"  未受理 cannot_start={m['not_accepted']}（**不计入失败**）")
        for k, v in sorted(m["not_accepted_reasons"].items(), key=lambda x: -x[1]):
            print(f"      {k:24s} {v}")
        td = m["timeout_detail"]
        print(f"  超时 timeout={td['total']}（不是死，是慢）"
              f"  到点仍跑={td['still_running_at_deadline_true']}"
              f" 真没跑完={td['still_running_at_deadline_false']}"
              f" 取不到={td['unknown_alive']}")
        print(f"  中性（不判好坏）: " + "、".join(f"{k}={v}" for k, v in m["neutral"].items()))
        if m["missing_reason_rows"]:
            print(f"  🔴 cannot_start 缺 reason: {len(m['missing_reason_rows'])} 条 ⇒ {m['missing_reason_rows'][:5]}")
        else:
            print("  ✅ cannot_start 全部带 reason")
    return 0


if __name__ == "__main__":
    sys.exit(main())
