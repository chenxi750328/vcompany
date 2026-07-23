#!/usr/bin/env python3
"""L2 岗位契约真源门禁：Cursor skill/agent 所链真源 md 必须在盘。

真源在 docs/04-ops/roles/*.md；skill/agent 只是同步实现。
真源缺失 → --gate 时 exit 1。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if str(_SCRIPTS / "lib") not in sys.path:
    sys.path.insert(0, str(_SCRIPTS / "lib"))

from vcompany_paths import VC  # noqa: E402
from role_l2_truth_source import check  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--skill",
        action="append",
        default=[],
        help="只检查该 skill 链到的真源（可重复）；默认全部登记项",
    )
    ap.add_argument("--gate", action="store_true")
    ap.add_argument(
        "--ipd-core",
        action="store_true",
        help="检查 IPD 主链全部岗位契约 + 总索引",
    )
    args = ap.parse_args()
    report = check(VC, args.skill or None, ipd_core=args.ipd_core or not args.skill)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
