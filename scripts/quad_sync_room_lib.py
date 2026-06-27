#!/usr/bin/env python3
"""多方会议室 — 总裁单窗口发言，可选健康 AG 入席（文件桥/OpenClaw 异步回帖）。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
ROOM_LOG = VC / "data" / ".quad-sync-room.jsonl"
TEAM = VC / "data" / "team-members.json"
WO_ID = "WO-MGMT-TR1-QUAD-SYNC"

_DEFAULT_ATTENDEES = ("ag-chenfangsi", "ag-chenfangzhu")
_EXCLUDE_FROM_PICKER = frozenset({"human-vp", "ag-main"})

_PARTICIPANTS = {
    "human-ceo": ("总裁", "president"),
    "human-vp": ("陈小五-VP", "vp"),
    "ag-chenfangsi": ("陈方思", "syseng"),
    "ag-chenfangzhu": ("陈方柱", "arch"),
    "ag-chenfangxian": ("陈方弦", "arch"),
    "ag-chenfangduan": ("陈方端", "syseng-peer"),
    "ag-claude-agent": ("陈正孤", "qa"),
}

_ROLE_BY_ORG = {
    "syseng": "syseng",
    "arch": "arch",
    "qa": "qa",
    "vp": "vp",
}

_SCRIPTS = VC / "scripts"
_TOOLS = VC / "tools" / "chenfangzhu"
for p in (_SCRIPTS, _TOOLS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_team_members() -> list[dict]:
    if not TEAM.is_file():
        return []
    try:
        return json.loads(TEAM.read_text(encoding="utf-8")).get("members") or []
    except json.JSONDecodeError:
        return []


def _participant_label(member_id: str, row: dict | None = None) -> tuple[str, str]:
    if member_id in _PARTICIPANTS:
        return _PARTICIPANTS[member_id]
    row = row or {}
    label = str(row.get("displayName") or member_id)
    role = _ROLE_BY_ORG.get(str(row.get("orgRole") or ""), "assistant")
    return label, role


def _outbox_dir(member_id: str) -> Path | None:
    from ag_readiness_lib import data_root  # noqa: E402

    root = data_root(member_id)
    if not root:
        slug = member_id.removeprefix("ag-")
        root = VC / "data" / slug
    odir = root / "outbox"
    return odir if odir.is_dir() else None


def list_meeting_candidates(*, refresh_registry: bool = False) -> list[dict]:
    """可入席 AG + readiness（仅 ok=True 可勾选派发）。"""
    from ag_readiness_lib import check_openclaw_member_ready  # noqa: E402
    from scheduler_lib import load_registered_openclaw_agents  # noqa: E402

    if refresh_registry:
        load_registered_openclaw_agents(refresh=True)

    out: list[dict] = []
    for row in _load_team_members():
        if row.get("memberType") != "ag":
            continue
        mid = str(row.get("memberId") or "").strip()
        if not mid or mid in _EXCLUDE_FROM_PICKER:
            continue
        label, role = _participant_label(mid, row)
        ready = check_openclaw_member_ready(mid)
        out.append(
            {
                "memberId": mid,
                "label": label,
                "role": role,
                "orgRole": row.get("orgRole") or "",
                "channel": row.get("channel") or "",
                "ready": bool(ready.get("ok")),
                "reason": "" if ready.get("ok") else str(ready.get("reason") or "not_ready"),
                "defaultSelected": mid in _DEFAULT_ATTENDEES,
            }
        )
    out.sort(key=lambda r: (not r.get("defaultSelected"), r.get("label") or ""))
    return out


def _resolve_attendees(attendees: list[str] | None) -> tuple[list[str], list[dict]]:
    """过滤为已就绪 AG；返回 (选中列表, 跳过列表)。"""
    by_id = {c["memberId"]: c for c in list_meeting_candidates()}
    requested = list(attendees) if attendees else list(_DEFAULT_ATTENDEES)
    selected: list[str] = []
    skipped: list[dict] = []
    seen: set[str] = set()
    for mid in requested:
        mid = str(mid or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        meta = by_id.get(mid)
        if not meta:
            skipped.append({"memberId": mid, "reason": "unknown_member"})
            continue
        if not meta.get("ready"):
            skipped.append({"memberId": mid, "reason": meta.get("reason") or "not_ready"})
            continue
        selected.append(mid)
    return selected, skipped


def _append(row: dict) -> dict:
    ROOM_LOG.parent.mkdir(parents=True, exist_ok=True)
    row.setdefault("ts", _now())
    with ROOM_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _load_room(limit: int = 200) -> list[dict]:
    if not ROOM_LOG.is_file():
        return []
    rows: list[dict] = []
    for line in ROOM_LOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows[-limit:]


def _outbox_replies(*, attendee_ids: tuple[str, ...] | None = None, limit: int = 30) -> list[dict]:
    """拾取参会 AG outbox 中带会议标记的回复。"""
    out: list[dict] = []
    markers = ("多方会", "四方会", "QUAD-SYNC", "quad-sync", WO_ID, "meeting-room")
    ids = attendee_ids or _DEFAULT_ATTENDEES
    team_by_id = {m.get("memberId"): m for m in _load_team_members()}
    for mid in ids:
        odir = _outbox_dir(mid)
        if not odir:
            continue
        label, role = _participant_label(mid, team_by_id.get(mid))
        for fp in sorted(odir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            try:
                row = json.loads(fp.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            blob = json.dumps(row, ensure_ascii=False)
            prompt = str(row.get("prompt") or row.get("output") or "")
            if not any(m in blob or m in prompt for m in markers):
                if row.get("woId") != WO_ID and "quad" not in fp.name and "meeting" not in fp.name:
                    continue
            text = (row.get("output") or row.get("summary") or prompt[:1200]).strip()
            if not text:
                continue
            out.append(
                {
                    "ts": row.get("finishedAt") or row.get("startedAt") or _now(),
                    "author": mid,
                    "authorLabel": label,
                    "role": role,
                    "kind": "outbox_reply",
                    "text": text[:3000],
                    "taskId": row.get("id") or fp.stem,
                    "source": str(fp.relative_to(VC)),
                }
            )
    out.sort(key=lambda r: r.get("ts") or "")
    return out[-limit:]


def get_thread(*, limit: int = 100) -> list[dict]:
    rows = _load_room(limit=limit * 2) + _outbox_replies(limit=20)
    rows.sort(key=lambda r: r.get("ts") or "")
    return rows[-limit:]


def get_meeting_room(*, limit: int = 100, include_candidates: bool = True) -> dict:
    out = {
        "messages": get_thread(limit=limit),
        "defaultAttendees": list(_DEFAULT_ATTENDEES),
        "woId": WO_ID,
    }
    if include_candidates:
        out["candidates"] = list_meeting_candidates()
    return out


def get_meeting_messages(*, limit: int = 100) -> dict:
    return get_meeting_room(limit=limit, include_candidates=False)


def president_broadcast(text: str, attendees: list[str] | None = None) -> dict:
    """总裁发言 → L2 moderator 投影 turn → L5 invoke（UC-7 / OR-MEETING-001）。"""
    text = (text or "").strip()
    if not text:
        raise ValueError("empty message")

    selected, skipped = _resolve_attendees(attendees)
    if not selected:
        raise ValueError("no_ready_attendees")

    from ag_moderator_lib import (  # noqa: E402
        QUAD_MEETING_ID,
        ensure_meeting,
        open_session,
        president_broadcast_turns,
    )

    names = "、".join(_participant_label(mid)[0] for mid in selected)
    header = (
        f"【多方会·总裁→{names}】{text}\n\n"
        f"请在本线程语境下直接回答总裁；可执行命令、互相对质。工单：{WO_ID}"
    )
    msg = _append(
        {
            "author": "human-ceo",
            "authorLabel": "总裁",
            "role": "president",
            "kind": "broadcast",
            "text": text,
            "woId": WO_ID,
            "attendees": selected,
            "meetingId": QUAD_MEETING_ID,
        }
    )

    meeting = ensure_meeting(
        meeting_id=QUAD_MEETING_ID,
        topic=text[:500],
        attendees=selected,
    )
    sess = open_session(QUAD_MEETING_ID)
    if not sess.get("ok"):
        raise ValueError(sess.get("error") or "open_session_failed")

    round_num = int(meeting.get("round") or 0) + 1
    turn_results = president_broadcast_turns(
        meeting_id=QUAD_MEETING_ID,
        round_num=round_num,
        header=header,
        attendees=selected,
    )

    dispatches: list[dict] = []
    fallbacks: list[dict] = []
    for mid, tr in zip(selected, turn_results):
        inv = tr.get("invoke") or {}
        tid = inv.get("taskId") or tr.get("turn", {}).get("taskId")
        label = _participant_label(mid)[0]
        entry = {"memberId": mid, "taskId": tid, "invoke": inv}
        chain = inv.get("chain") or ("done" if inv.get("ok") else "fail")

        if inv.get("usedFallback"):
            fallbacks.append({"memberId": mid, **inv})
            _append(
                {
                    "author": "human-vp",
                    "authorLabel": "陈小五-VP",
                    "role": "vp",
                    "kind": "fallback",
                    "text": f"{label} · IDE 未通，已 CLI Auto 兜底 · {tid}（{chain}）",
                    "taskId": tid,
                    "target": mid,
                    "meetingId": QUAD_MEETING_ID,
                }
            )
        elif inv.get("ok") and str(chain).startswith("ide"):
            _append(
                {
                    "author": "human-vp",
                    "authorLabel": "陈小五-VP",
                    "role": "vp",
                    "kind": "system",
                    "text": f"{label} · IDE 已回复 · {tid}（{chain} · {inv.get('route')}）",
                    "taskId": tid,
                    "target": mid,
                    "meetingId": QUAD_MEETING_ID,
                }
            )
        elif not inv.get("ok"):
            _append(
                {
                    "author": "human-vp",
                    "authorLabel": "陈小五-VP",
                    "role": "vp",
                    "kind": "system",
                    "text": f"{label} · turn 未收到有效 outbox：{(inv.get('execution') or {}).get('error')} · {tid}",
                    "taskId": tid,
                    "target": mid,
                    "meetingId": QUAD_MEETING_ID,
                }
            )

        dispatches.append(entry)
        _append(
            {
                "author": "human-vp",
                "authorLabel": "陈小五-VP",
                "role": "secretary",
                "kind": "dispatch",
                "text": f"moderator 已投影 turn → {label} · {tid}",
                "taskId": tid,
                "target": mid,
                "meetingId": QUAD_MEETING_ID,
                "round": round_num,
            }
        )

    return {
        "ok": True,
        "message": msg,
        "meetingId": QUAD_MEETING_ID,
        "round": round_num,
        "attendees": selected,
        "skipped": skipped,
        "dispatches": dispatches,
        "fallbacks": fallbacks,
    }


def vp_relay(text: str) -> dict:
    """VP 在多方会插话（不广播，只记线程）。"""
    text = (text or "").strip()
    if not text:
        raise ValueError("empty message")
    row = _append(
        {
            "author": "human-vp",
            "authorLabel": "陈小五-VP",
            "role": "vp",
            "kind": "vp_note",
            "text": text,
            "woId": WO_ID,
        }
    )
    return {"ok": True, "message": row}
