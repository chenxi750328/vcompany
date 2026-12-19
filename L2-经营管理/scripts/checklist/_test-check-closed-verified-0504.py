#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0504 判据的负例/正例夹具回归（真 CLI，subprocess）。

每条夹具都写一份临时台账，用 --ledger 喂给判据，紧邻取 rc（不经管道）。
覆盖：三态不合并（缺键 vs 空值）、取末行、状态边界（done/open 不计红）、
      材料不可用(2) 与不达标(1) 不合并、坏行不把 1 拖成 2。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECK = HERE / "check-closed-verified-0504.py"
results: list[tuple[bool, str, str]] = []


def run_cases(name: str, rows: list, want_rc: int, must: tuple = ()):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "ledger.jsonl"
        p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                     encoding="utf-8")
        r = subprocess.run([sys.executable, str(CHECK), "--ledger", str(p), "--json"],
                           capture_output=True, text=True)
        rc = r.returncode
        out = r.stdout.strip()
    ok = rc == want_rc and all(s in out for s in must)
    results.append((ok, name, f"rc={rc} want={want_rc} {out[:110] if not ok else ''}"))


def run_raw(name: str, body: str | None, want_rc: int):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "ledger.jsonl"
        if body is not None:
            p.write_text(body, encoding="utf-8")
        r = subprocess.run([sys.executable, str(CHECK), "--ledger", str(p), "--json"],
                           capture_output=True, text=True)
        rc = r.returncode
    results.append((rc == want_rc, name, f"rc={rc} want={want_rc}"))


C = lambda i, **kw: {"id": i, "status": "closed", **kw}  # noqa: E731

# ---- 负例（必须红）----
run_cases("R1 closed 且 verified_by_ag 缺键 ⇒ 红 rc=1",
          [C("A-1", owner_seat="chenzhengfei")], 1, ('"closed_missing": 1', '"red": 1'))
run_cases("R2 closed 且 verified_by_ag 空串 ⇒ 红，且记空值不记缺键",
          [C("A-2", verified_by_ag="   ")], 1, ('"closed_missing": 0', '"closed_empty": 1'))
run_cases("R3 closed 且 verified_by_ag=null ⇒ 红（空值）",
          [C("A-3", verified_by_ag=None)], 1, ('"closed_empty": 1',))
run_cases("R4 closed 且 verified_by_ag=[] ⇒ 红（空容器）",
          [C("A-4", verified_by_ag=[])], 1, ('"closed_empty": 1',))
run_cases("R5 历史行有签名、末行缺 ⇒ 只按末行判红（历史行不算）",
          [C("A-5", verified_by_ag="chenzhengqi"), C("A-5", owner_seat="chenzhengfei")], 1,
          ('"closed_missing": 1',))

# ---- 正例（必须绿）----
run_cases("G1 closed 且 verified_by_ag 非空 ⇒ 绿 rc=0",
          [C("B-1", verified_by_ag="chenzhengqi", owner_seat="chenzhengfei")], 0,
          ('"closed_missing": 0', '"red": 0'))
run_cases("G2 历史行缺签名、末行有 ⇒ 按末行判绿",
          [C("B-2", owner_seat="chenzhengfei"), C("B-2", verified_by_ag="chenzhengqi")], 0,
          ('"closed_missing": 0',))

# ---- 状态边界（不得污染红值）----
run_cases("B1 done 缺签名 ⇒ 不计入 closed 红值（green，但 done_missing 要报数）",
          [{"id": "D-1", "status": "done"}], 0, ('"closed_missing": 0', '"done_missing": 1'))
run_cases("B2 open/blocked 缺签名 ⇒ 不进 closed 口径",
          [{"id": "O-1", "status": "open"}, {"id": "O-2", "status": "blocked"}], 0,
          ('"closed_total": 0',))

# ---- 材料不可用（rc=2，≠不达标）----
run_raw("M1 台账不存在 ⇒ rc=2", None, 2)
run_raw("M2 台账空文件 ⇒ rc=2", "", 2)
run_raw("M3 坏行被跳过，好行照判 ⇒ rc=1（不拖成 2）",
        '{"id":"X-1","status":"closed"}\n{不是JSON\n', 1)

bad = [r for r in results if not r[0]]
for ok, name, detail in results:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if not ok else ""))
print(f"{'✅ 全绿' if not bad else '❌ 有红'}（{len(results)} 条：负例必红 / 正例必绿 / 2 与 1 不合并）")
raise SystemExit(0 if not bad else 1)
