#!/usr/bin/env python3
"""agent-executor-president-queue → president-todos-manifest 主待办同步。"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from vcompany_paths import VC

QUEUE = VC / "data/agent-executor-president-queue.json"
MANIFEST = VC / "data/president-todos-manifest.json"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def sync(*, close_ids: set[str] | None = None) -> dict:
    close_ids = close_ids or set()
    q = _load(QUEUE)
    manifest = _load(MANIFEST)
    primary = list(manifest.get("primary") or [])
    by_id = {x.get("todoId"): x for x in primary if x.get("todoId")}
    upserted = []
    closed = []

    for item in q.get("items") or []:
        if item.get("status") != "open":
            continue
        key = item.get("id") or ""
        todo_id = f"executor:{key}"
        if key in close_ids:
            if todo_id in by_id:
                by_id[todo_id]["status"] = "已完成"
                by_id[todo_id]["updated"] = _now()
                closed.append(todo_id)
            continue
        row = {
            "todoId": todo_id,
            "tier": "primary",
            "kind": "executor_queue",
            "title": item.get("reason") or key,
            "department": "M0 工单执行",
            "project": item.get("woId") or "—",
            "status": "待总裁",
            "priority": "P0",
            "assigneeVPs": ["陈小五-VP"],
            "docLinks": [{"label": "总裁台", "path": item.get("dashboard") or "/dashboard/president-console.html"}],
            "updated": item.get("updatedAt") or _now(),
            "executorRef": key,
        }
        by_id[todo_id] = row
        upserted.append(todo_id)

    manifest["primary"] = list(by_id.values())
    manifest["updated"] = _now()
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "upserted": upserted, "closed": closed}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--close", action="append", default=[], help="queue item id to mark manifest done")
    args = ap.parse_args()
    out = sync(close_ids=set(args.close))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
