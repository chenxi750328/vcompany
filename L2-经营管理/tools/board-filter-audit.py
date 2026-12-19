#!/usr/bin/env python3
"""board-filter-audit.py — TSK-DEL-0453 台面过滤复算（只读）。

一条命令复算：board_count = candidate_count - filtered_count
并核对 pending-rulings.json 里本轮 board_filter 摘要与 filtered 日志的 run_id 对得上。

用法：
  python3 tools/board-filter-audit.py --json
  python3 tools/board-filter-audit.py --pending <json> --filtered <jsonl>
退出码：0 等式成立；1 不成立/缺摘要；2 文件读不了。
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = Path("/home/cx/dptest")


def _load_json(path: Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _load_jsonl(path: Path):
    rows = []
    if not path.exists():
        return rows
    with path.open(encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
    return rows


def main(argv=None):
    ap = _UP(description="复算台面条数 = 候选数 - 过滤数")
    ap.add_argument("--pending", default=os.environ.get("AUTO_PENDING") or str(BASE / "reviews-site/data/pending-rulings.json"))
    ap.add_argument("--filtered", default=os.environ.get("BOARD_FILTERED") or str(BASE / "reports/board-filtered.jsonl"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    try:
        data = _load_json(Path(a.pending))
    except (OSError, json.JSONDecodeError) as e:
        print(f"FAIL: 读不到 pending-rulings: {e}", file=sys.stderr)
        return 2
    bf = data.get("board_filter") if isinstance(data, dict) else None
    if not isinstance(bf, dict):
        print("FAIL: pending-rulings.json 无 board_filter 摘要（先跑一次 auto-president-todo）", file=sys.stderr)
        return 1

    candidates = int(bf.get("candidate_count") or 0)
    filtered = int(bf.get("filtered_count") or 0)
    board = int(bf.get("board_count") or 0)
    equation = (board == candidates - filtered)
    run_id = str(bf.get("run_id") or "")
    rows = _load_jsonl(Path(a.filtered))
    run_rows = [r for r in rows if str(r.get("run_id") or "") == run_id]
    log_ids = [str(r.get("id") or "") for r in run_rows]
    log_rules = Counter(str(r.get("rule") or "") for r in run_rows)
    logged = len(log_ids)
    unique_logged = len(set(log_ids))
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    president = data.get("president_items") or []
    out = {
        "run_id": run_id,
        "candidate_count": candidates,
        "filtered_count": filtered,
        "board_count": board,
        "equation_ok": equation,
        "president_items_count": len(president),
        "display_visible_count": len(data.get("display_visible") or []),
        "filtered_log_rows": logged,
        "filtered_log_unique_ids": unique_logged,
        "filtered_log_rules": dict(log_rules),
        "summary_president_count": summary.get("president_count"),
        "ts": bf.get("ts"),
        "log": a.filtered,
    }
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"run_id={run_id}")
        print(f"候选={candidates}  过滤={filtered}  台账外上台={board}  "
              f"等式 {'PASS' if equation else 'FAIL'}（{board} = {candidates} - {filtered}）")
        print(f"president_items={len(president)}  display_visible={out['display_visible_count']}")
        print(f"filtered 日志：本轮 {logged} 行 / 唯一 id {unique_logged}  规则 {dict(log_rules)}")
    return 0 if equation else 1


if __name__ == "__main__":
    sys.exit(main())
