#!/usr/bin/env python3
"""统一文件桥投任务：总裁台 / OpenClaw spawn / VP 脚本共用。"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
MEMBER_BRIDGE = {
    "ag-chenfangzhu": ("data/chenfangzhu", "陈方柱", "deep_review"),
    "ag-chenfangwu-ide": ("data/chenfangwu", "陈方无", "market_insight"),
    "ag-gemini": ("data/chenfangwu", "陈方无", "market_insight"),
    "ag-chenfangsi": ("data/chenfangsi", "陈方思", "syseng_inspection"),
}


def _slug(s: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", s.strip())[:40].strip("-")
    return s or "task"


def enqueue(
    bridge_root: str,
    *,
    prompt: str,
    task_id: str | None = None,
    persona: str = "",
    task_type: str = "routine",
    created_by: str = "bridge_enqueue",
    cwd: str = "/home/cx/vcompany",
    extra: dict | None = None,
) -> dict:
    root = Path(bridge_root) if bridge_root.startswith("/") else VC / bridge_root
    inbox = root / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    tid = task_id or f"task-{ts}-{_slug(created_by)}"
    task = {
        "id": tid,
        "persona": persona or "?",
        "taskType": task_type,
        "prompt": prompt,
        "cwd": cwd,
        "createdBy": created_by,
        "createdAt": datetime.now().astimezone().isoformat(),
    }
    if extra:
        task.update(extra)
    path = inbox / f"{tid}.json"
    path.write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "taskId": tid, "inboxPath": str(path), "bridgeRoot": str(root)}


def enqueue_member(member_id: str, prompt: str, **kwargs) -> dict:
    if member_id not in MEMBER_BRIDGE:
        raise ValueError(f"unknown bridge member: {member_id}")
    root, persona, default_type = MEMBER_BRIDGE[member_id]
    extra = dict(kwargs.pop("extra", None) or {})
    extra.setdefault("memberId", member_id)
    created_by = str(kwargs.get("created_by") or member_id)
    ttype = kwargs.pop("task_type", None)
    if extra.get("meeting") or extra.get("room") == "quad-sync" or created_by == "quad_sync_room":
        ttype = "meeting"
    elif ttype == "turn" or extra.get("meetingId"):
        ttype = "turn"
    elif str(kwargs.get("task_id") or "").startswith("WO-INTERVIEW") or "十一问" in prompt:
        ttype = "interview"
    elif not ttype:
        ttype = default_type
    return enqueue(
        root,
        prompt=prompt,
        persona=persona,
        task_type=ttype,
        created_by=kwargs.pop("created_by", member_id),
        extra=extra,
        **kwargs,
    )


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(
            "用法: bridge_enqueue.py <memberId|bridgeRoot> <prompt...>\n"
            "  例: bridge_enqueue.py ag-chenfangsi '巡检 vp-bridge-router 进程'",
            file=sys.stderr,
        )
        return 2
    target, *rest = argv[1:]
    prompt = " ".join(rest)
    if target.startswith("ag-") or target == "ag-gemini":
        out = enqueue_member(target, prompt, created_by="cli")
    else:
        out = enqueue(target, prompt=prompt, created_by="cli")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
