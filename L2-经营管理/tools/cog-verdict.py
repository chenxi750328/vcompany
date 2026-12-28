#!/usr/bin/env python3
"""
Verdict 管道（2026-10-04）
==========================
路由策略好坏的唯一依据是「任务结果判定」。没有 verdict，任何分档策略只能优化成本，
而成本优化本身没有意义。本工具建立 verdict 记录。

记录 schema（reviews-site/data/verdicts.log.jsonl）：
  wo_id      任务编号（必填，用于成本归因）
  task       任务描述摘要
  tier       分档器判定：trivial|standard|complex
  route      {provider, model}
  by_ag      判定者 AG（必须是独立质检/校验 AG，不能是执行者自己）
  verdict    pass | fail | rework
  evidence   判定依据（引用验收原文或测试输出）
  cost       {tokens_in, tokens_out, latency_s, backend}
  ts         ISO 时间

用法：
  python3 tools/cog-verdict.py --wo R-COG-19 --verdict pass --by vc-qa --evidence "验收原文 §3 全部满足"
  python3 tools/cog-verdict.py --list
  python3 tools/cog-verdict.py --stats
"""
import json
import os
import sys
from datetime import datetime, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

OUT = "/home/cx/dptest/reviews-site/data/verdicts.log.jsonl"
VALID = ("pass", "fail", "rework")


def append(rec):
    if not rec.get("wo_id"):
        sys.exit("wo_id 必填")
    if rec.get("verdict") not in VALID:
        sys.exit(f"verdict 必须是 {VALID}")
    if not rec.get("by_ag"):
        sys.exit("by_ag 必填（判定者必须是独立 AG）")
    rec["ts"] = datetime.now(timezone.utc).isoformat()
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("verdict 已记录:", json.dumps(rec, ensure_ascii=False))


def stats():
    rows = []
    if os.path.exists(OUT):
        for line in open(OUT, encoding="utf-8"):
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    if not rows:
        print("无 verdict —— 这是当前最大的缺口：无法判断任何路由策略的好坏")
        return
    by_verdict = {}
    by_tier = {}
    by_backend = {}
    for r in rows:
        by_verdict[r["verdict"]] = by_verdict.get(r["verdict"], 0) + 1
        by_tier[r.get("tier") or "unknown"] = by_tier.get(r.get("tier") or "unknown", 0) + 1
        b = (r.get("cost") or {}).get("backend") or (r.get("route") or {}).get("provider") or "unknown"
        by_backend[b] = by_backend.get(b, 0) + 1
    total = len(rows)
    accepted = by_verdict.get("pass", 0)
    print(f"verdict 总数 {total}，通过 {accepted}，返工 {by_verdict.get('rework',0)}，失败 {by_verdict.get('fail',0)}")
    print("按档位:", by_tier)
    print("按后端:", by_backend)
    print("每通过任务成本需要 cost 字段（tokens_in/out）——当前缺失比例:",
          sum(1 for r in rows if not (r.get("cost") or {}).get("tokens_in")), "/", total)


def main():
    ap = _UP()
    ap.add_argument("--wo")
    ap.add_argument("--task")
    ap.add_argument("--tier")
    ap.add_argument("--provider")
    ap.add_argument("--model")
    ap.add_argument("--verdict")
    ap.add_argument("--by")
    ap.add_argument("--evidence")
    ap.add_argument("--tokens-in", type=int)
    ap.add_argument("--tokens-out", type=int)
    ap.add_argument("--latency", type=float)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    if a.stats:
        stats()
        return
    if a.list:
        if os.path.exists(OUT):
            for line in open(OUT, encoding="utf-8"):
                print(line.strip())
        else:
            print("(空)")
        return
    append({
        "wo_id": a.wo,
        "task": a.task,
        "tier": a.tier,
        "route": {"provider": a.provider, "model": a.model},
        "by_ag": a.by,
        "verdict": a.verdict,
        "evidence": a.evidence,
        "cost": {"tokens_in": a.tokens_in, "tokens_out": a.tokens_out, "latency_s": a.latency},
    })


if __name__ == "__main__":
    main()
