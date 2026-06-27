#!/usr/bin/env python3
"""VP IDE → 总裁台回灌（总裁台单聊陈小五的后端出口）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from president_console_lib import president_vp_post_reply  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="VP 回复回灌总裁台")
    ap.add_argument("order_id", help="order-YYYYMMDD-HHMMSS")
    ap.add_argument("reply", help="回复正文")
    ap.add_argument("--source", default="ide")
    args = ap.parse_args()
    oid = str(args.order_id).strip()
    if not oid.startswith("order-"):
        oid = f"order-{oid}"
    try:
        out = president_vp_post_reply(oid, args.reply, source=args.source)
    except ValueError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
