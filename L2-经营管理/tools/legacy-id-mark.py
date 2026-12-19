#!/usr/bin/env python3
"""legacy-id-mark.py — 给存量非规范 task id 追加 grandfather 标记（TSK-DEL-0450）

口径（2026-11-22 裁定 + 总裁 2026-11-23 TSK-DEL-0450）：
  - 存量 id 不改名、不删除；只在台账追加一行 legacy_nonstandard_id=true；
  - 历史行（正文/ruling/note）一行不动；
  - 只对非规范 id 生效；已标记的行跳过（幂等）；
  - 默认 dry-run，必须显式 --apply 才写。

用法：
  python3 tools/legacy-id-mark.py                 # 预演默认 3 张
  python3 tools/legacy-id-mark.py --apply         # 落标
  python3 tools/legacy-id-mark.py --all --apply   # 所有非规范 id（含 2026-11-22 旧标 2 条）
  python3 tools/legacy-id-mark.py --registry /tmp/task-registry.jsonl --apply
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taskid_rules import is_nonstandard, bad_chars  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
DEFAULT_TARGETS = [
    "TSK-DEC-RUL-data/che",
    "TSK-DEC-RUL-config/d",
    "TSK-DEC-RUL-EQWO③-WO",
]
TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def load_latest(path: str) -> dict:
    latest = {}
    if not os.path.exists(path):
        return latest
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            tid = row.get("id") or row.get("task_id")
            if tid:
                latest[str(tid)] = row
    return latest


def append_rows(path: str, rows: list[dict]) -> None:
    if not rows:
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    lock = os.path.join(os.path.dirname(os.path.abspath(path)), ".task-registry.lock")
    with open(lock, "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            with open(path, "a", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def main() -> int:
    ap = _UP()
    ap.add_argument("--registry", default=os.path.join(ROOT, "data", "task-registry.jsonl"))
    ap.add_argument("--targets", help="逗号分隔的 id；默认 3 张 DEC 非规范 id")
    ap.add_argument("--all", action="store_true", help="所有最新行中非规范 id（含旧标）")
    ap.add_argument("--apply", action="store_true", help="真正追加；缺省只预演")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    latest = load_latest(a.registry)
    targets = list(latest) if a.all else (a.targets.split(",") if a.targets else DEFAULT_TARGETS)
    targets = [t.strip() for t in targets if t and t.strip()]
    by = "chenfangsi/SE"
    ts = now_iso()
    would, skipped, missing = [], [], []

    for tid in targets:
        row = latest.get(tid)
        if not row:
            missing.append(tid)
            continue
        if not is_nonstandard(tid):
            # --all 时规范 id 不逐条记 skipped，否则输出会被 800+ 条噪音淹没。
            if not a.all:
                skipped.append({"id": tid, "reason": "规范 id，无需标记"})
            continue
        # 注意：旧标 id_legacy_malformed=true 不算本单已落新标；
        # TSK-DEL-0450 要的是 legacy_nonstandard_id 字段，必须补上。
        if row.get("legacy_nonstandard_id") is True:
            skipped.append({"id": tid, "reason": "已标记 legacy_nonstandard_id"})
            continue
        marked = dict(row)
        marked.pop("ev", None)
        marked.update({
            "id": tid,
            "legacy_nonstandard_id": True,
            "legacy_id": tid,
            "legacy_nonstandard_reason": "含非法字符 %s；按 2026-11-22 grandfather 裁定保留原 id，仅追加标记" % bad_chars(tid),
            "legacy_marked_at": ts,
            "legacy_marked_by": by,
            "updated_ts": ts,
            "by": by,
            "ev": "legacy-id-mark",
        })
        would.append(marked)

    result = {
        "registry": a.registry,
        "dry_run": not a.apply,
        "targets": targets,
        "would_mark": [r["id"] for r in would],
        "marked": [] if not a.apply else [r["id"] for r in would],
        "skipped": skipped,
        "missing": missing,
    }
    if a.apply:
        append_rows(a.registry, would)
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print("%s: would_mark=%d skipped=%d missing=%d" % (
            "DRY-RUN" if not a.apply else "APPLIED", len(would), len(skipped), len(missing)))
        for r in would:
            print("  + %s" % r["id"])
        for r in skipped:
            print("  = %s (%s)" % (r["id"], r["reason"]))
        for tid in missing:
            print("  ! missing %s" % tid)
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
