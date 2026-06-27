#!/usr/bin/env python3
"""四方会探针 — 显式代发，禁止裸 curl 冒充总裁真发。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from quad_sync_room_lib import president_broadcast  # noqa: E402

SENT_BY_CHOICES = ("cursor-agent", "quad-gate", "vp-agent", "api")


def main() -> int:
    p = argparse.ArgumentParser(description="四方会 E2E/调试探针（带代发标注）")
    p.add_argument("text", nargs="?", default="【探针】四方会通道确认")
    p.add_argument("--member", action="append", dest="members", help="ag-chenfangsi 等，可重复")
    p.add_argument(
        "--sent-by",
        default="cursor-agent",
        choices=SENT_BY_CHOICES,
        help="代发来源标识",
    )
    p.add_argument("--sync", action="store_true", help="同步等待 turn 完成")
    p.add_argument("--dry-run", action="store_true", help="只打印不发送")
    args = p.parse_args()

    attendees = args.members or ["ag-chenfangzhu"]
    payload = {
        "text": args.text,
        "attendees": attendees,
        "sentBy": args.sent_by,
    }
    if args.dry_run:
        print(json.dumps({"dryRun": True, **payload}, ensure_ascii=False, indent=2))
        return 0

    result = president_broadcast(
        args.text,
        attendees=attendees,
        sent_by=args.sent_by,
        sync=args.sync,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
