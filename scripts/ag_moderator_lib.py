#!/usr/bin/env python3
"""L2 moderator — OR-MEETING-001 会议主持编排器（M0 四方会投影）。

职责：建会 · 控轮次 turn · 经 dispatcher 投影 → L5 invoke。
禁止：AG 横向互发；绕过 moderator 直写 bridge（INV-1）。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
MEETINGS = VC / "data" / "meetings"
QUAD_MEETING_ID = "quad-sync-room"
WO_ID = "WO-MGMT-TR1-QUAD-SYNC"
MODERATOR = "human-vp"
SECRETARY = "human-vp"

_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def meeting_path(meeting_id: str) -> Path:
    return MEETINGS / f"{meeting_id}.json"


def turns_path(meeting_id: str) -> Path:
    return MEETINGS / meeting_id / "turns.jsonl"


def ensure_meeting(
    *,
    meeting_id: str,
    topic: str,
    attendees: list[str],
    moderator: str = MODERATOR,
    secretary: str = SECRETARY,
    wo_id: str = WO_ID,
) -> dict:
    """创建或刷新会议真源 data/meetings/<id>.json。"""
    MEETINGS.mkdir(parents=True, exist_ok=True)
    path = meeting_path(meeting_id)
    row = _load_json(path)
    if not row:
        row = {
            "meetingId": meeting_id,
            "topic": topic,
            "attendees": attendees,
            "moderator": moderator,
            "secretary": secretary,
            "woId": wo_id,
            "state": "open",
            "round": 0,
            "createdAt": _now(),
        }
    else:
        row["topic"] = topic
        row["attendees"] = attendees
        row.setdefault("moderator", moderator)
        row.setdefault("secretary", secretary)
    row["updatedAt"] = _now()
    path.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return row


def open_session(meeting_id: str) -> dict:
    path = meeting_path(meeting_id)
    row = _load_json(path)
    if not row:
        return {"ok": False, "error": "meeting_not_found"}
    if not row.get("moderator") or not row.get("secretary"):
        return {"ok": False, "error": "missing_moderator_or_secretary"}
    row["state"] = "in_session"
    row["openedAt"] = _now()
    path.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "meeting": row}


def _append_turn(meeting_id: str, turn: dict) -> None:
    tdir = MEETINGS / meeting_id
    tdir.mkdir(parents=True, exist_ok=True)
    with turns_path(meeting_id).open("a", encoding="utf-8") as f:
        f.write(json.dumps({**turn, "ts": _now()}, ensure_ascii=False) + "\n")


def project_turn(
    *,
    meeting_id: str,
    round_num: int,
    speaker_id: str,
    prompt: str,
    task_id: str,
    wo_id: str = WO_ID,
) -> dict:
    """moderator 投影单轮 turn → L5 invoke（唯一派发出口）。"""
    from l5_runtime_adapter import invoke  # noqa: E402

    turn_row = {
        "meetingId": meeting_id,
        "round": round_num,
        "speakerRef": speaker_id,
        "taskId": task_id,
        "promptHead": prompt[:200],
    }
    _append_turn(meeting_id, turn_row)

    task = {
        "id": task_id,
        "taskType": "turn",
        "requires": {"profile": "meeting"},
        "prompt": prompt,
        "meetingId": meeting_id,
        "round": round_num,
        "speakerRef": speaker_id,
        "woId": wo_id,
        "moderator": MODERATOR,
        "secretary": SECRETARY,
        "createdBy": "moderator",
    }
    result = invoke(member_id=speaker_id, task=task, profile="meeting")
    return {"turn": turn_row, "invoke": result}


def president_broadcast_turns(
    *,
    meeting_id: str,
    round_num: int,
    header: str,
    attendees: list[str],
) -> list[dict]:
    """总裁发言 → moderator 向各参会者投影 turn。"""
    results: list[dict] = []
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    for mid in attendees:
        tid = f"turn-{meeting_id}-r{round_num}-{mid.split('-')[-1]}-{ts}"
        results.append(
            project_turn(
                meeting_id=meeting_id,
                round_num=round_num,
                speaker_id=mid,
                prompt=header,
                task_id=tid,
            )
        )
    path = meeting_path(meeting_id)
    row = _load_json(path)
    row["round"] = round_num
    row["lastBroadcastAt"] = _now()
    path.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return results
