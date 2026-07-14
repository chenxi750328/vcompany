#!/usr/bin/env python3
"""兼容入口：vp-acceptance-gate → role_gate.py --gate vp-acceptance-gate-v1。

真源规格：data/role-standards/gates/vp-acceptance-gate-v1.json · roles/副总裁.md。
历史口试/契约写 vp-acceptance-gate，实现一直是 role_gate 参数化，本脚本禁止「缺文件还能口头验收」。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


def main() -> int:
    role_gate = SCRIPTS / "role_gate.py"
    if not role_gate.is_file():
        print("FAIL: scripts/role_gate.py missing", file=sys.stderr)
        return 2
    argv = [sys.executable, str(role_gate), "--gate", "vp-acceptance-gate-v1"]
    # pass through remaining args (e.g. --wo / --evidence)
    rest = sys.argv[1:]
    if "--gate" in rest:
        # already using --gate flag style from callers; keep as-is after inserting id if needed
        pass
    argv.extend(rest)
    return subprocess.call(argv)


if __name__ == "__main__":
    raise SystemExit(main())
