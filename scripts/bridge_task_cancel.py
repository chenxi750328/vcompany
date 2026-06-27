#!/usr/bin/env python3
"""Bridge 任务取消 — processing/inbox → done/cancelled（仅 VP/调度器维护）。"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
CONFIG = VC / "data" / "issue-dispatch-config.json"


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def bridge_dir(member_id: str) -> Path | None:
    cfg = load_json(CONFIG) or {}
    rel = (cfg.get("bridge_members") or {}).get(member_id)
    if not rel:
        return None
    return Path(rel) if str(rel).startswith("/") else VC / rel


def cancel_bridge_task(
    member_id: str,
    task_id: str,
    *,
    reason: str,
    wo_ref: str | None = None,
    by: str = "vp-scheduler",
) -> dict:
    root = bridge_dir(member_id)
    if not root:
        return {"ok": False, "error": f"no_bridge:{member_id}"}
    moved = []
    for folder in ("processing", "inbox"):
        src = root / folder / f"{task_id}.json"
        if not src.is_file():
            continue
        data = load_json(src) or {"id": task_id}
        data["status"] = "cancelled"
        data["cancelledAt"] = _now()
        data["cancelledBy"] = by
        data["cancelReason"] = reason
        if wo_ref:
            data["woRef"] = wo_ref
        dst_dir = root / "done"
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / f"{task_id}.json"
        tmp = dst.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, dst)
        src.unlink()
        moved.append(str(src.relative_to(VC)))
    return {"ok": bool(moved), "memberId": member_id, "taskId": task_id, "moved": moved}


def main() -> int:
    import argparse

    p = argparse.ArgumentParser(description="Cancel bridge inbox/processing task")
    p.add_argument("member_id")
    p.add_argument("task_id")
    p.add_argument("--reason", required=True)
    p.add_argument("--wo", default=None)
    args = p.parse_args()
    r = cancel_bridge_task(args.member_id, args.task_id, reason=args.reason, wo_ref=args.wo)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
