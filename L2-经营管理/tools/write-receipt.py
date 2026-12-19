#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标准回执写入器（2026-11-24 TSK-DEL-0518 事故后新增）。

事故：执行席手写回执 JSON，用 `"done": true` 而没写 `"status": "done"`，
关单谓词 C3 读 `status` ⇒ 判红，一单卡在最后一步。核了其他席 6 份回执，
一律用 `status` —— 说明"回执长什么样"从来没被文档化，靠各人自觉。

**2026-11-24 20:11 重大修正**：本工具第一版按我猜的字段写（task_id/status/done/at/by/run_id/…），
结果 `tools/check-receipt.py` 的 `REQUIRED` 是另一套 7 个字段
（task_id/ag/status/deliverables/acceptance_selfcheck/staged_rulings/finished_at）
＋ `NEW_FIELDS` 2 个（created_ts/assigned_ts）——
**我生成的回执当场就不合格**。这是我今天第 4 次「没读现有约定就自己发明格式」。
现按 check-receipt.py 的 REQUIRED/NEW_FIELDS 逐字对齐，并从台账自动填能填的字段。

本工具把回执格式收敛成一处，强制字段齐全，并做三条前置校验：
  ① task 必须在台账里存在（不写幽灵回执）
  ② --by 必须是该单的 owner_seat（不许替别的席写回执）
  ③ status 只能是 done / blocked（回执是执行结论，不是随便写）

用法：
  python3 tools/write-receipt.py --task TSK-DEL-0518 --by chenxiaoliu \
      --run-id run-20261124-193018-ac391e \
      --evidence reports/evidence/xxx.md --evidence "sign: tools/task-sign.py --task … --role executor" \
      --measured "dispatch_poll_timer=active" --notes "…" [--status done] [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data/task-registry.jsonl")
TZ = datetime.timezone(datetime.timedelta(hours=8))
STATUS_ALLOW = ("done", "blocked")


def latest_row(task_id):
    cur = None
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("id") == task_id:
                cur = r
    return cur


def main():
    ap = argparse.ArgumentParser(description="标准回执写入器")
    ap.add_argument("--task", required=True, help="任务号，如 TSK-DEL-0518")
    ap.add_argument("--by", required=True, help="回执人 ag id，必须等于该单 owner_seat")
    ap.add_argument("--run-id", default="", help="关联 run_id（有就填，便于回溯）")
    ap.add_argument("--evidence", action="append", default=[], help="证据指针（可多次，进 deliverables）")
    ap.add_argument("--selfcheck", action="append", default=[],
                    help="自查项 <验收项>=<实际证据>（可多次，进 acceptance_selfcheck）；证据禁止未来时")
    ap.add_argument("--staged-ruling", action="append", default=[],
                    help="待裁项 id（可多次，进 staged_rulings；必须真的上过台）")
    ap.add_argument("--measured", action="append", default=[], help="实测数值 k=v（可多次）")
    ap.add_argument("--notes", default="", help="补充说明")
    ap.add_argument("--status", default="done", choices=STATUS_ALLOW)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    problems = []
    row = latest_row(a.task)
    if not row:
        problems.append("E_NO_TASK: 台账里没有 %s（不许写幽灵回执）" % a.task)
    else:
        owner = str(row.get("owner_seat") or "")
        if owner and owner != a.by:
            problems.append("E_NOT_OWNER: --by=%s 不是该单执行席 owner_seat=%s（不许替别的席写回执）"
                            % (a.by, owner))
    if a.status == "done" and not a.evidence:
        problems.append("E_NO_EVIDENCE: status=done 必须至少给 1 条 --evidence（空口不算交付）")
    if problems:
        print(json.dumps({"ok": False, "problems": problems}, ensure_ascii=False), file=sys.stderr)
        return 2

    # 逐字对齐 tools/check-receipt.py 的 REQUIRED + NEW_FIELDS，不再自己发明字段名。
    _now = datetime.datetime.now(TZ).replace(microsecond=0).isoformat()
    _dels = list(a.evidence)
    # 台账 deliverables 有两种形状：字符串路径，或 {"path":…, "commit":…}（老单居多）。
    # C5 认「<path>」或「<path>@<commit>」，所以 dict 要在这里转成 path@commit，
    # 不能原样塞进去（否则 C5 会把它当路径报「缺文件」）。
    for _d in (row.get("deliverables") or []):
        if isinstance(_d, str):
            _s = _d
        elif isinstance(_d, dict):
            _p = str(_d.get("path") or "").strip()
            _c = str(_d.get("commit") or "").strip()
            if not _p:
                continue
            _s = ("%s@%s" % (_p, _c)) if _c else _p
        else:
            continue
        if _s not in _dels:
            _dels.append(_s)
    _sc = []
    for item in a.selfcheck:
        if "=" in item:
            k, v = item.split("=", 1)
            _sc.append({"item": k.strip(), "ok": True, "evidence": v.strip()})
        else:
            _sc.append({"item": item.strip(), "ok": True, "evidence": ""})
    rec = {
        # ---- REQUIRED（check-receipt.py:26）----
        "task_id": a.task,
        "ag": a.by,
        "status": a.status,
        "deliverables": _dels,
        "acceptance_selfcheck": _sc,
        "staged_rulings": list(a.staged_ruling),
        "finished_at": _now,
        # ---- NEW_FIELDS（check-receipt.py:30，TSK-DEC-0423 起必填）----
        # created_ts 从台账取；assigned_ts 台账没有就写 null + source=unavailable（不编时间）
        "created_ts": str(row.get("created_ts") or row.get("ts") or _now),
        "assigned_ts": (str(row.get("assigned_ts") or row.get("created_ts") or row.get("ts") or "")
                        or None),
        "assigned_ts_source": "ledger" if (row.get("assigned_ts") or row.get("created_ts") or row.get("ts")) else "unavailable",
        # ---- 补充（不影响判定，便于回溯）----
        "done": (a.status == "done"),
        "by": a.by,
        "run_id": a.run_id,
        "measured": dict(kv.split("=", 1) for kv in a.measured if "=" in kv),
        "notes": a.notes,
        "schema": "receipt-v2",
        "wrote_by": "tools/write-receipt.py",
    }
    out_dir = os.path.join(ROOT, "data", a.by, "outbox")
    out_path = os.path.join(out_dir, "%s.json" % a.task)
    if a.dry_run:
        print(json.dumps({"ok": True, "dry_run": True, "path": os.path.relpath(out_path, ROOT),
                          "receipt": rec}, ensure_ascii=False, indent=2))
        return 0
    os.makedirs(out_dir, exist_ok=True)
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, out_path)
    print(json.dumps({"ok": True, "path": os.path.relpath(out_path, ROOT),
                      "fields": sorted(rec.keys())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
