#!/usr/bin/env python3
"""为 closes.jsonl 的 correction-test 行就地补 `test: true`（TSK-DEL-0454）。

append-only 边界（任务 AC4）：
  * 只改 `source` 含 `correction-test` 的行；其余行逐字节不动；
  * 目标行仅在行尾追加一个字段 `"test": true`，原有字段/值/字段顺序/正文全部保留；
  * 每行写前做 object 等价比对：去掉 test 后必须与原文完全相等，否则硬失败；
  * 幂等：已有 test=true 跳过；已有 test=false 或重复 test 键报错，不静默改写。

用法：
  python3 tools/annotate-closes-test.py --check
  python3 tools/annotate-closes-test.py --dry-run
  python3 tools/annotate-closes-test.py --apply
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DEFAULT_CLOSES = Path(__file__).resolve().parents[1] / "reviews-site" / "data" / "closes.jsonl"
MARKER = "correction-test"


class Conflict(Exception):
    pass


def _pairs_hook(pairs):
    """保留重复键；同一行 test 同时 true/false ⇒ 冲突，不能静默取一个。"""
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise Conflict(f"duplicate key {k!r} in one row")
        seen[k] = v
    return seen


def load_line(line: str):
    return json.loads(line, object_pairs_hook=_pairs_hook)


def is_target(row: dict) -> bool:
    return MARKER in str(row.get("source") or "")


def annotate_line(line: str, lineno: int) -> tuple[str, str]:
    """返回 (new_line, action)；action ∈ keep/annotated。"""
    raw = line.rstrip("\n")
    row = load_line(raw)
    if not is_target(row):
        return line, "keep"
    if "test" in row:
        if row["test"] is True:
            return line, "keep"
        raise Conflict(f"line {lineno}: correction-test 行已有非 true 的 test={row['test']!r}")
    if not raw.endswith("}"):
        raise Conflict(f"line {lineno}: 目标行不是单行 JSON 对象，拒绝改写")
    new_raw = raw[:-1] + ', "test": true}'
    new_row = load_line(new_raw)
    expect = dict(row)
    expect["test"] = True
    if new_row != expect:
        raise Conflict(f"line {lineno}: 追加 test 后与原值不等价")
    return new_raw + "\n", "annotated"


def run(path: Path, apply: bool) -> dict:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    out = []
    annotated = kept = targets = 0
    for i, line in enumerate(lines, 1):
        new, action = annotate_line(line, i)
        if is_target(load_line(line.rstrip("\n"))):
            targets += 1
        if action == "annotated":
            annotated += 1
        else:
            kept += 1
        out.append(new)
    if not apply:
        return {"targets": targets, "annotated": annotated, "kept": kept, "dry_run": True}
    fd, tmp = tempfile.mkstemp(prefix=".closes.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write("".join(out))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"targets": targets, "annotated": annotated, "kept": kept, "dry_run": False}


def check(path: Path) -> dict:
    rows = 0
    targets = 0
    missing = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        rows += 1
        row = load_line(line)
        if not is_target(row):
            continue
        targets += 1
        if row.get("test") is not True:
            missing.append(i)
    return {"rows": rows, "targets": targets, "missing_test_true": missing}


def main() -> int:
    ap = _UP(description="为 correction-test 行就地补 test:true")
    ap.add_argument("--closes", default=os.environ.get("CLOSES_FILE", str(DEFAULT_CLOSES)))
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    path = Path(args.closes)
    try:
        if args.check:
            r = check(path)
            ok = r["targets"] == 47 and not r["missing_test_true"]
            print(json.dumps(r, ensure_ascii=False, sort_keys=True))
            print(("PASS" if ok else "FAIL") + " annotate-check")
            return 0 if ok else 1
        r = run(path, apply=args.apply)
        print(json.dumps(r, ensure_ascii=False, sort_keys=True))
        print(("PASS" if r["targets"] == 47 else "FAIL") + " annotate-run")
        return 0 if r["targets"] == 47 else 1
    except Conflict as e:
        print(f"FAIL test flag conflict: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
