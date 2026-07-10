#!/usr/bin/env python3
"""桥接 IDE 唤醒存储 — 双轨：data/<channel>/.bridge-wake.json + 路由器 stdout 哨兵。"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from vcompany_paths import data_root as deploy_data_root

BRIDGE_CHANNELS = ("chenfangsi", "chenfangzhu")
LOOP_SENTINEL_LOG = deploy_data_root() / ".bridge-loop-sentinel.jsonl"


def _channel_root(channel: str) -> Path:
    return deploy_data_root() / channel


def wake_path(channel: str) -> Path:
    return _channel_root(channel) / ".bridge-wake.json"


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def save_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_wake(channel: str) -> dict | None:
    p = wake_path(channel)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def write_wake(channel: str, task: dict, task_file: str, *, reason: str = "bridge_deep") -> None:
    """路由器 emit 哨兵时写入；IDE hook 读此文件注入 SOP。"""
    if channel not in BRIDGE_CHANNELS:
        return
    tid = task.get("id") or Path(task_file).stem
    payload = {
        "channel": channel,
        "reason": reason,
        "ts": _now(),
        "taskId": tid,
        "taskType": task.get("taskType"),
        "taskfile": task_file,
        "prompt": (task.get("prompt") or "")[:2000],
        "persona": task.get("persona"),
        "model_hint": task.get("model_hint"),
        "meetingRoute": task.get("meetingRoute"),
        "cursor": {"consumed": False, "source": "bridge_wake_store"},
    }
    save_json_atomic(wake_path(channel), payload)


def mark_consumed(channel: str, *, note: str = "hook_done") -> None:
    wake = load_wake(channel)
    if not wake:
        return
    wake.setdefault("cursor", {})
    wake["cursor"]["consumed"] = True
    wake["cursor"]["consumed_at"] = _now()
    wake["cursor"]["consumed_note"] = note
    save_json_atomic(wake_path(channel), wake)


def emit_loop_sentinel(channel: str, row: dict) -> None:
    """Loop 轨：追加 jsonl，供 bridge-loop-bridge stdout 与 hook 读 backlog。"""
    if channel not in BRIDGE_CHANNELS:
        return
    entry = {**row, "channel": channel, "ts": row.get("ts") or _now()}
    LOOP_SENTINEL_LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOOP_SENTINEL_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def archive_consumed(channel: str) -> None:
    src = wake_path(channel)
    if not src.is_file():
        return
    wake = load_wake(channel)
    if not wake or not (wake.get("cursor") or {}).get("consumed"):
        return
    done = _channel_root(channel) / "done"
    done.mkdir(parents=True, exist_ok=True)
    tid = wake.get("taskId") or "wake"
    dest = done / f".bridge-wake-{tid}.json"
    try:
        os.replace(src, dest)
    except OSError:
        pass
