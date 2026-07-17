#!/usr/bin/env python3
"""多方会议室 — 总裁单窗口发言，可选健康 AG 入席（文件桥/OpenClaw 异步回帖）。"""
from __future__ import annotations

import json
import re
import sys
import threading
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
ROOM_LOG = VC / "data" / ".quad-sync-room.jsonl"
TEAM = VC / "data" / "team-members.json"
WO_ID = "WO-MGMT-TR1-QUAD-SYNC"

_DEFAULT_ATTENDEES = ("ag-chenfangsi", "ag-chenfangzhu")
_EXCLUDE_FROM_PICKER = frozenset({"human-vp", "ag-main"})
_PROBE_OUTBOX_RE = re.compile(r"^(quad-gate-|.*probe.*|.*gate-probe)", re.I)
_IDE_ROUTE_PREFIX = "cursor-ide"
_SENT_BY_LABELS: dict[str, str] = {
    "president-console": "",
    "cursor-agent": "Cursor Agent 代发",
    "quad-gate": "E2E 门禁代发",
    "vp-agent": "VP Agent 代发",
    "api": "API 代发",
}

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
        from operational_health_lib import check_meeting_seat_eligible  # noqa: E402

        seat = check_meeting_seat_eligible(mid)
        seat_ok = bool(seat.get("eligible"))
        channel_ok = bool(ready.get("ok"))
        can_join = channel_ok and seat_ok
        reason = ""
        if not channel_ok:
            reason = str(ready.get("reason") or "not_ready")
        elif not seat_ok:
            reason = str(seat.get("reason") or "health_fail_closed")
        out.append(
            {
                "memberId": mid,
                "label": label,
                "role": role,
                "orgRole": row.get("orgRole") or "",
                "channel": row.get("channel") or "",
                "ready": can_join,
                "reason": reason,
                "health": seat.get("health"),
                "defaultSelected": mid in _DEFAULT_ATTENDEES,
            }
        )
    out.sort(key=lambda r: (not r.get("defaultSelected"), r.get("label") or ""))
    return out


def resolve_sent_meta(
    sent_by: str | None = None,
    *,
    proxy_sent: bool | None = None,
) -> dict:
    """解析代发元数据（room log broadcast 行）。"""
    key = (sent_by or "").strip() or "api"
    if key == "president-console":
        return {"sentBy": key, "proxySent": False, "proxyLabel": ""}
    label = _SENT_BY_LABELS.get(key, "Agent 代发")
    is_proxy = proxy_sent if proxy_sent is not None else True
    return {"sentBy": key, "proxySent": bool(is_proxy), "proxyLabel": label if is_proxy else ""}


def resolve_sent_by_from_request(body: dict, headers: dict) -> str:
    """HTTP 层解析 sentBy：总裁台浏览器 vs Agent/API。"""
    sent_by = str(
        body.get("sentBy")
        or headers.get("X-VCompany-Sent-By")
        or headers.get("x-vcompany-sent-by")
        or ""
    ).strip()
    referer = str(headers.get("Referer") or headers.get("referer") or "")
    if sent_by == "president-console" or "president-console.html" in referer:
        return "president-console"
    if sent_by:
        return sent_by
    return "api"


def infer_proxy_broadcast(ev: dict) -> dict | None:
    """历史行缺 sentBy 时的展示层 heuristic（不改写 jsonl）。"""
    if ev.get("kind") != "broadcast":
        return None
    if ev.get("sentBy"):
        return None
    text = str(ev.get("text") or "")
    if re.search(r"(探针|测试·自动|响应探针|进度条探针|集成探针|【测试】|【探针】)", text):
        return {"proxySent": True, "proxyLabel": "疑似 Agent 代发（历史）", "sentBy": "inferred"}
    return None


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


def _meeting_meta_path() -> Path:
    from ag_moderator_lib import QUAD_MEETING_ID  # noqa: E402

    return VC / "data" / "meetings" / f"{QUAD_MEETING_ID}.json"


def _load_meeting_meta() -> dict:
    path = _meeting_meta_path()
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _room_turn_task_ids(*, limit: int = 120) -> set[str]:
    from ag_moderator_lib import QUAD_MEETING_ID  # noqa: E402

    prefix = f"turn-{QUAD_MEETING_ID}-"
    return {
        str(row.get("taskId") or "").strip()
        for row in _load_room(limit=limit)
        if str(row.get("taskId") or "").startswith(prefix)
    }


def _is_probe_outbox(task_id: str, fp: Path) -> bool:
    tid = (task_id or fp.stem).strip()
    if _PROBE_OUTBOX_RE.match(tid):
        return True
    if _PROBE_OUTBOX_RE.match(fp.stem):
        return True
    if "probe" in fp.name.lower() and not tid.startswith("turn-"):
        return True
    return False


def _is_real_ide_outbox(row: dict) -> bool:
    """总裁台四方会只认 IDE 桥 outbox；CLI/DS/headless 不得冒充 AG 发言。"""
    route = str(row.get("route") or "").strip()
    return route.startswith(_IDE_ROUTE_PREFIX)


def _is_quad_turn_outbox(row: dict, fp: Path, *, turn_task_ids: set[str]) -> bool:
    from ag_moderator_lib import QUAD_MEETING_ID  # noqa: E402

    task_id = str(row.get("id") or fp.stem).strip()
    if _is_probe_outbox(task_id, fp):
        return False
    if task_id.startswith(f"turn-{QUAD_MEETING_ID}-"):
        return True
    if task_id in turn_task_ids and row.get("meetingId") == QUAD_MEETING_ID:
        return True
    return False


def _outbox_replies(*, attendee_ids: tuple[str, ...] | None = None, limit: int = 30) -> list[dict]:
    """拾取当前四方会 turn 的 AG outbox 回复（排除 E2E 探针文件）。"""
    out: list[dict] = []
    ids = attendee_ids or _DEFAULT_ATTENDEES
    turn_task_ids = _room_turn_task_ids()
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
            if not _is_quad_turn_outbox(row, fp, turn_task_ids=turn_task_ids):
                continue
            if not _is_real_ide_outbox(row):
                continue
            prompt = str(row.get("prompt") or "")
            text = (row.get("output") or row.get("summary") or prompt[:1200]).strip()
            if not text:
                continue
            route = str(row.get("route") or "")
            out.append(
                {
                    "ts": row.get("finishedAt") or row.get("startedAt") or _now(),
                    "author": mid,
                    "authorLabel": label,
                    "role": role,
                    "kind": "outbox_reply",
                    "text": text[:3000],
                    "taskId": row.get("id") or fp.stem,
                    "route": route,
                    "source": str(fp.relative_to(VC)),
                }
            )
    out.sort(key=lambda r: r.get("ts") or "")
    return out[-limit:]


def get_thread(*, limit: int = 100) -> list[dict]:
    room = _load_room(limit=limit * 2)
    outbox = _outbox_replies(limit=20)
    seen_outbox: set[str] = set()
    rows = list(room)
    for row in outbox:
        tid = str(row.get("taskId") or "").strip()
        if tid and tid in seen_outbox:
            continue
        rows.append(row)
        if tid:
            seen_outbox.add(tid)
    rows.sort(key=lambda r: r.get("ts") or "")
    return rows[-limit:]


def _quad_dispatch_status() -> dict:
    """会议派发状态：后台 invoke 中，或本轮 turn 尚无 IDE outbox。"""
    from ag_moderator_lib import QUAD_MEETING_ID  # noqa: E402

    meta = _load_meeting_meta()
    round_num = int(meta.get("round") or 0)
    in_flight = bool(meta.get("dispatchInFlight"))
    attendees = list(meta.get("attendees") or _DEFAULT_ATTENDEES)
    respondents = list(meta.get("lastRespondents") or attendees)
    pending: list[dict] = []
    if round_num > 0:
        turn_ids = _room_turn_task_ids()
        for mid in respondents:
            slug = mid.split("-")[-1]
            matches = sorted(t for t in turn_ids if f"-r{round_num}-{slug}-" in t)
            if not matches:
                continue
            tid = matches[-1]
            odir = _outbox_dir(mid)
            has_ide = False
            if odir:
                fp = odir / f"{tid}.json"
                if fp.is_file():
                    try:
                        has_ide = _is_real_ide_outbox(json.loads(fp.read_text(encoding="utf-8")))
                    except json.JSONDecodeError:
                        has_ide = False
            if not has_ide:
                pending.append({"memberId": mid, "taskId": tid, "label": _participant_label(mid)[0]})
    awaiting = in_flight or bool(pending)
    return {
        "dispatchInFlight": in_flight,
        "dispatchRound": int(meta.get("dispatchRound") or round_num),
        "awaitingReplies": awaiting,
        "pendingReplies": pending,
        "lastRespondents": respondents,
    }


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


def _save_meeting_respondents(*, meeting_id: str, attendees: list[str], respondents: list[str]) -> None:
    from ag_moderator_lib import meeting_path  # noqa: E402

    path = meeting_path(meeting_id)
    row: dict = {}
    if path.is_file():
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            row = {}
    row["attendees"] = attendees
    row["lastRespondents"] = respondents
    row["updatedAt"] = _now()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def get_meeting_room(*, limit: int = 100, include_candidates: bool = True) -> dict:
    out = {
        "messages": get_thread(limit=limit),
        "defaultAttendees": list(_DEFAULT_ATTENDEES),
        "woId": WO_ID,
        **_quad_dispatch_status(),
    }
    if include_candidates:
        out["candidates"] = list_meeting_candidates()
    return out


def get_meeting_messages(*, limit: int = 100) -> dict:
    return get_meeting_room(limit=limit, include_candidates=False)


def _set_dispatch_in_flight(*, meeting_id: str, in_flight: bool, round_num: int = 0) -> None:
    from ag_moderator_lib import meeting_path  # noqa: E402

    path = meeting_path(meeting_id)
    row: dict = {}
    if path.is_file():
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            row = {}
    row["dispatchInFlight"] = in_flight
    if in_flight:
        row["dispatchRound"] = round_num
    else:
        row.pop("dispatchRound", None)
    row["updatedAt"] = _now()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_turn_dispatch_records(
    *,
    meeting_id: str,
    round_num: int,
    selected: list[str],
    turn_results: list[dict],
) -> tuple[list[dict], list[dict]]:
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
                    "meetingId": meeting_id,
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
                    "meetingId": meeting_id,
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
                    "meetingId": meeting_id,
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
                "meetingId": meeting_id,
                "round": round_num,
            }
        )
    return dispatches, fallbacks


def _run_broadcast_turns(
    *,
    meeting_id: str,
    round_num: int,
    header: str,
    selected: list[str],
) -> tuple[list[dict], list[dict]]:
    from ag_moderator_lib import president_broadcast_turns  # noqa: E402

    turn_results = president_broadcast_turns(
        meeting_id=meeting_id,
        round_num=round_num,
        header=header,
        attendees=selected,
    )
    return _append_turn_dispatch_records(
        meeting_id=meeting_id,
        round_num=round_num,
        selected=selected,
        turn_results=turn_results,
    )


def president_broadcast(
    text: str,
    attendees: list[str] | None = None,
    *,
    sync: bool = False,
    sent_by: str | None = None,
    proxy_sent: bool | None = None,
    respondents: list[str] | None = None,
) -> dict:
    """总裁发言 → L2 moderator 投影 turn → L5 invoke（UC-7 / OR-MEETING-001）。"""
    from quad_meeting_target_lib import format_meeting_header, resolve_respondents  # noqa: E402

    text = (text or "").strip()
    if not text:
        raise ValueError("empty message")

    selected, skipped = _resolve_attendees(attendees)
    if not selected:
        raise ValueError("no_ready_attendees")

    try:
        display_text, targets, target_labels = resolve_respondents(
            text,
            selected,
            label_for=lambda mid: _participant_label(mid)[0],
            explicit=respondents,
        )
    except ValueError as e:
        err = str(e)
        if err.startswith("respondent_not_seated:"):
            raise ValueError("respondent_not_seated") from e
        raise

    attendee_labels = [_participant_label(mid)[0] for mid in selected]
    sent_meta = resolve_sent_meta(sent_by, proxy_sent=proxy_sent)

    from ag_moderator_lib import (  # noqa: E402
        QUAD_MEETING_ID,
        ensure_meeting,
        open_session,
    )

    header = format_meeting_header(
        display_text=display_text,
        attendee_labels=attendee_labels,
        respondent_labels=target_labels,
        wo_id=WO_ID,
    )
    target_names = "、".join(target_labels)
    msg = _append(
        {
            "author": "human-ceo",
            "authorLabel": "总裁",
            "role": "president",
            "kind": "broadcast",
            "text": display_text,
            "woId": WO_ID,
            "attendees": selected,
            "respondents": targets,
            "respondentLabels": target_labels,
            "meetingId": QUAD_MEETING_ID,
            **sent_meta,
        }
    )

    meeting = ensure_meeting(
        meeting_id=QUAD_MEETING_ID,
        topic=display_text[:500],
        attendees=selected,
    )
    sess = open_session(QUAD_MEETING_ID)
    if not sess.get("ok"):
        raise ValueError(sess.get("error") or "open_session_failed")

    round_num = int(meeting.get("round") or 0) + 1
    _save_meeting_respondents(
        meeting_id=QUAD_MEETING_ID,
        attendees=selected,
        respondents=targets,
    )
    _set_dispatch_in_flight(meeting_id=QUAD_MEETING_ID, in_flight=True, round_num=round_num)
    _append(
        {
            "author": "human-vp",
            "authorLabel": "陈小五-VP",
            "role": "vp",
            "kind": "system",
            "text": f"第 {round_num} 轮已受理，需回答：{target_names} · 派发 turn…",
            "meetingId": QUAD_MEETING_ID,
            "round": round_num,
            "respondents": targets,
        }
    )

    def _worker() -> None:
        try:
            _run_broadcast_turns(
                meeting_id=QUAD_MEETING_ID,
                round_num=round_num,
                header=header,
                selected=targets,
            )
        finally:
            _set_dispatch_in_flight(meeting_id=QUAD_MEETING_ID, in_flight=False)

    if sync:
        dispatches, fallbacks = _run_broadcast_turns(
            meeting_id=QUAD_MEETING_ID,
            round_num=round_num,
            header=header,
            selected=targets,
        )
        _set_dispatch_in_flight(meeting_id=QUAD_MEETING_ID, in_flight=False)
        status = "completed"
    else:
        threading.Thread(target=_worker, name=f"quad-broadcast-r{round_num}", daemon=True).start()
        dispatches = []
        fallbacks = []
        status = "dispatching"

    return {
        "ok": True,
        "status": status,
        "message": msg,
        "meetingId": QUAD_MEETING_ID,
        "round": round_num,
        "attendees": selected,
        "respondents": targets,
        "respondentLabels": target_labels,
        "displayText": display_text,
        "skipped": skipped,
        "dispatches": dispatches,
        "fallbacks": fallbacks,
        **sent_meta,
        **(_quad_dispatch_status()),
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
