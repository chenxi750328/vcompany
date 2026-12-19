#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闭环质量轴判据 · TSK-DEL-0504：status=closed 但 verified_by_ag 缺键。

口径（唯一真源 = data/task-registry.jsonl，append-only）：
  * 每 id 只取**末行**（历史行不算：同一单可被多次更新，末尾行才是当前真值）
  * 三态分列，禁止合并：缺键 / 值为空（空串·null·空容器）/ 非空
    ★「缺键」与「值为空」必须分开报 —— 合并会把覆盖率从 13% 虚报到 99%

退出码（三态，禁止合并）：
  0 = 无缺口（红值 0）
  1 = 有缺口（红值 = closed_missing）
  2 = 材料不可用（台账缺失/不可解析）≠ 不达标

本判据**不判**什么（自报，AC 硬要求）：
  N1 不判核验人是否真有资格/是否真的核验过（只看字段非空；资格面在 task-update.py C4）
  N2 不判核验人是否 == 执行者（自签面同理在 C4/RR-05，且需席位解析）
  N3 不判签名时间是否晚于关单时间（时间线一致性不在本判据）
  N4 不判 category 语义（DEC 类是否本就该免第二席核验 = 待总裁裁的口径，本判据只管数）
  N5 不判 outbox 回执/交付物是否存在或真伪
  N6 不判 status=closed 本身是否该关（关单谓词在 task-update.py C1–C5）
  N7 不判 done/其它状态的签名缺口（只报 closed；done 另计但不算红值）

用法：
  python3 scripts/checklist/check-closed-verified-0504.py
  python3 scripts/checklist/check-closed-verified-0504.py --json
  python3 scripts/checklist/check-closed-verified-0504.py --csv reports/evidence/TSK-DEL-0504/xxx.csv
  python3 scripts/checklist/check-closed-verified-0504.py --ledger /tmp/fixture.jsonl   # 仅供测试夹具
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LEDGER = ROOT / "data" / "task-registry.jsonl"
FIELD = "verified_by_ag"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S%z") or datetime.now().isoformat()


def _head() -> str:
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short=8", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def verdict_of(row: dict) -> str:
    """三态：缺键 / 空值 / 非空。合并即虚报。"""
    if FIELD not in row:
        return "缺键"
    v = row[FIELD]
    if v is None:
        return "空值"
    if isinstance(v, str) and v.strip() == "":
        return "空值"
    if isinstance(v, (list, dict, tuple, set)) and len(v) == 0:
        return "空值"
    return "非空"


def load_last(path: Path) -> tuple[dict, int, int]:
    """返回 (每 id 末行, 物理行数, 坏行数)。坏行跳过但计数，不算材料不可用。"""
    last, lines, bad = {}, 0, 0
    with path.open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            lines += 1
            try:
                d = json.loads(line)
            except Exception:  # noqa: BLE001
                bad += 1
                continue
            if isinstance(d, dict) and d.get("id"):
                last[str(d["id"])] = d
    return last, lines, bad


def compute(last: dict) -> dict:
    def rows(st: str) -> list[dict]:
        return [d for d in last.values() if d.get("status") == st]

    out = {"tasks": len(last)}
    for st, key in (("closed", "closed"), ("done", "done")):
        sel = rows(st)
        cnt = {"缺键": 0, "空值": 0, "非空": 0}
        for d in sel:
            cnt[verdict_of(d)] += 1
        out[f"{key}_total"] = len(sel)
        out[f"{key}_missing"] = cnt["缺键"]
        out[f"{key}_empty"] = cnt["空值"]
        out[f"{key}_verified"] = cnt["非空"]
    out["all_verified"] = sum(1 for d in last.values() if verdict_of(d) == "非空")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=os.environ.get("TSK0504_LEDGER") or str(DEFAULT_LEDGER),
                    help="台账路径（默认 data/task-registry.jsonl；--ledger/TSK0504_LEDGER 仅供测试夹具）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--csv", help="导出只读清单 CSV（不含处置判定）")
    ap.add_argument("--quiet-declare", action="store_true", help="不打印「本判据不判什么」")
    args = ap.parse_args()

    path = Path(args.ledger)
    if not path.is_file():
        print(f"材料不可用 台账不存在: {path}", file=sys.stderr)
        return 2

    last, lines, bad = load_last(path)
    if not last:
        print(f"材料不可用 台账无可用记录（物理行={lines} 坏行={bad}）", file=sys.stderr)
        return 2

    m = compute(last)
    stamp, head = _now(), _head()
    where = f"{path}@{stamp}@{head}"
    # ★ 红值 = 缺键 ∪ 值为空。两者**分开报**（缺键/空值两列不合并，防 13%→99% 虚报），
    #   但**都要算红**：空串/null/[] 同样是没有第二席核验，放行即 fail-open。
    #   （本条由夹具 R2/R3/R4 抓出：首版只把缺键算红，空值 rc=0 放行。）
    red = m["closed_missing"] + m["closed_empty"]

    if args.csv:
        cp = Path(args.csv)
        cp.parent.mkdir(parents=True, exist_ok=True)
        outbox_ids = {p.stem for p in ROOT.glob("data/*/outbox/*.json")}
        with cp.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["task_id", "代际(close时刻)", "category", "有无outbox回执",
                        "有无deliverables", "owner_seat", "verified_by_ag状态"])
            for tid, d in sorted(last.items()):
                if d.get("status") != "closed" or verdict_of(d) == "非空":
                    continue
                ts = str(d.get("updated_ts") or d.get("created_ts") or "")
                gen = "2026-11-01前" if ts and ts < "2026-11-01" else ("2026-11-01后" if ts else "时刻缺")
                dv = "NA(字段缺失)" if "deliverables" not in d else ("有" if d.get("deliverables") else "空")
                w.writerow([tid, gen, d.get("category") or "(缺)",
                            "有" if tid in outbox_ids else "无", dv,
                            d.get("owner_seat") or "(缺)", verdict_of(d)])

    if args.json:
        print(json.dumps({**m, "ledger": str(path), "ts": stamp, "head": head,
                          "lines": lines, "bad_lines": bad, "red": red}, ensure_ascii=False))
    else:
        print(f"closed_missing={red}@{where}")  # 红值=缺键+空值
        print(f"  closed: total={m['closed_total']} 缺键={m['closed_missing']} "
              f"空值={m['closed_empty']} 已验证={m['closed_verified']}")
        print(f"  done  : total={m['done_total']} 缺键={m['done_missing']} "
              f"空值={m['done_empty']} 已验证={m['done_verified']}（不计入红值）")
        print(f"  全表 verified_by_ag 非空={m['all_verified']}/{m['tasks']} "
              f"= {m['all_verified']/max(1,m['tasks']):.1%}")
        print(f"  台账物理行={lines} 坏行={bad}")

    if not args.quiet_declare:
        print("本判据不判：N1 核验人资格 / N2 是否自签（叫 task-update.py C4） / "
              "N3 签名与关单时间线 / N4 category 语义（DEC 是否免核验待裁） / "
              "N5 回执与交付物真伪 / N6 closed 是否该关 / N7 非 closed 状态缺口", file=sys.stderr)
    return 0 if red == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
