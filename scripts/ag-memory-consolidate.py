#!/usr/bin/env python3
"""全 AG · IDE 记忆整理 CLI（免工单）。

用法:
  python3 scripts/ag-memory-consolidate.py
  python3 scripts/ag-memory-consolidate.py --member ag-chenfangzhu
  python3 scripts/ag-memory-consolidate.py --if-stale
  python3 scripts/ag-memory-consolidate.py --identity 陈方柱
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_memory_consolidate_lib import (  # noqa: E402
    read_current_identity,
    resolve_member_id,
    tick_memory_consolidate,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="AG transcript → memory consolidate")
    ap.add_argument("--member", help="memberId e.g. human-vp, ag-chenfangzhu")
    ap.add_argument("--identity", help="displayName or 恢复记忆 hint")
    ap.add_argument("--if-stale", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reset-state", action="store_true")
    ap.add_argument("--trigger", default="cli")
    ap.add_argument("--show-identity", action="store_true")
    args = ap.parse_args()

    hint = args.member or args.identity
    if args.show_identity:
        mid, prof = resolve_member_id(hint)
        print(json.dumps({"identity": read_current_identity(), "memberId": mid, "profile": prof}, ensure_ascii=False, indent=2))
        return 0

    if args.reset_state:
        from ag_memory_consolidate_lib import build_member_cfg

        mid, prof = resolve_member_id(hint)
        cfg = build_member_cfg(mid, prof)
        p = Path(cfg["state_path"])
        st = {}
        if p.is_file():
            try:
                st = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        st["files"] = {}
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "memberId": mid, "reset": str(p)}, ensure_ascii=False))
        return 0

    out = tick_memory_consolidate(
        member_id=hint,
        if_stale=args.if_stale,
        force=args.force,
        dry_run=args.dry_run,
        trigger=args.trigger,
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
