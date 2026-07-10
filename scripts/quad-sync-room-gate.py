#!/usr/bin/env python3
"""四方会 · E2E 门禁（moderator + L5 invoke + IDE outbox route）。

--gate：全链探针；outbox route 须 cursor-ide-*；CLI fallback 报 FAIL。
--structural：仅配置/就绪性检查，不 invoke；**不得**当四方会 E2E 验收。
--member：ag-chenfangsi（默认）| ag-chenfangzhu
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import bootstrap_deploy_env, vcompany_root  # noqa: E402

bootstrap_deploy_env()
VC = vcompany_root()

from ag_bridge_config_lib import bridge_config_path  # noqa: E402
from ag_loop_health_lib import check_loop_health  # noqa: E402
from ag_moderator_lib import QUAD_MEETING_ID, ensure_meeting, meeting_path  # noqa: E402
from ag_readiness_lib import data_root  # noqa: E402
from bridge_meeting_lib import assert_e2e_meeting_probe  # noqa: E402
from bridge_wake_store import load_wake, mark_consumed  # noqa: E402
from l5_route_selector import select_profile  # noqa: E402
from l5_runtime_adapter import capabilities, health, invoke  # noqa: E402
from quad_sync_room_lib import list_meeting_candidates  # noqa: E402

MEMBER_TO_ROLE = {
    "ag-chenfangsi": "chenfangsi",
    "ag-chenfangzhu": "chenfangzhu",
}
MEMBER_TO_CHANNEL = {
    "ag-chenfangsi": "chenfangsi",
    "ag-chenfangzhu": "chenfangzhu",
}


def probe_id_for(member_id: str) -> str:
    ch = MEMBER_TO_CHANNEL.get(member_id, "unknown")
    return f"quad-gate-turn-invoke-{ch}"


def _structural_checks(*, member_id: str) -> list[str]:
    failed: list[str] = []

    if bridge_config_path().name != "ag-bridge-config.json":
        failed.append("ag-bridge-config.json missing as canonical bridge config")

    sel = select_profile(
        {"taskType": "turn", "requires": {"profile": "meeting"}},
        member_id=member_id,
    )
    if sel.get("profileId") != "meeting":
        failed.append(f"route-selector meeting profile: {sel}")

    caps = capabilities()
    if "meeting" not in (caps.get("profiles") or {}):
        failed.append("runtime-capabilities missing profiles.meeting")

    if not health().get("ok"):
        failed.append("l5 health failed")

    for mid in ("ag-chenfangsi", "ag-chenfangzhu"):
        cands = {c["memberId"]: c for c in list_meeting_candidates(refresh_registry=True)}
        c = cands.get(mid)
        if not c or not c.get("ready"):
            failed.append(f"{mid} not ready: {(c or {}).get('reason')}")

    return failed


def _archive_stale_meeting_inbox(member_id: str, *, max_age_hours: float = 24) -> int:
    """Gate 前归档过期 turn-quad 积压，避免历史 meeting 任务误挡 live 探针。"""
    root = data_root(member_id)
    if not root:
        return 0
    inbox = root / "inbox"
    if not inbox.is_dir():
        return 0
    done = root / "done"
    done.mkdir(parents=True, exist_ok=True)
    cutoff = datetime.now().astimezone() - timedelta(hours=max_age_hours)
    moved = 0
    for f in inbox.glob("*.json"):
        stem = f.stem
        if "turn-quad" not in stem and "quad-sync-room" not in stem:
            continue
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=cutoff.tzinfo)
        except OSError:
            continue
        if mtime >= cutoff:
            continue
        try:
            os.replace(f, done / f.name)
            moved += 1
        except OSError:
            pass
    return moved


def _is_gate_blocking_pending(path: Path) -> bool:
    """Gate preflight：PO/巡检积压不阻塞四方会 live 探针；仅 meeting 链与 processing 算阻塞。"""
    if path.parent.name == "processing":
        return True
    stem = path.stem
    if stem.startswith("quad-gate-"):
        return True
    if "turn-quad" in stem or "quad-sync-room" in stem:
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=datetime.now().astimezone().tzinfo)
            if datetime.now(mtime.tzinfo).astimezone() - mtime > timedelta(hours=24):
                return False
        except OSError:
            pass
        return True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    if data.get("meetingId") == "quad-sync-room":
        return True
    return data.get("taskType") in ("turn", "meeting", "quad-sync")


def _count_pending(member_id: str) -> int:
    root = data_root(member_id)
    if not root:
        return 0
    n = 0
    for sub in ("inbox", "processing"):
        d = root / sub
        if d.is_dir():
            for f in d.glob("*.json"):
                if _is_gate_blocking_pending(f):
                    n += 1
    return n


def _clear_po_wake_if_blocking(member_id: str) -> None:
    """PO routine wake 未消费时 gate 探针前清掉，避免 Wave dispatch 误挡 MT-TST-05。"""
    ch = MEMBER_TO_CHANNEL.get(member_id)
    if not ch:
        return
    wake = load_wake(ch)
    if not wake or (wake.get("cursor") or {}).get("consumed"):
        return
    tid = str(wake.get("taskId") or "")
    if tid.startswith("PO-") or tid.startswith("fix-from-reporter-") or tid.startswith("quad-gate-"):
        mark_consumed(ch, note="quad_gate_clear_po_wake")


def _loop_preflight(member_id: str) -> tuple[dict, str | None]:
    role = MEMBER_TO_ROLE.get(member_id)
    if not role:
        return {}, f"unknown member: {member_id}"
    _clear_po_wake_if_blocking(member_id)
    lh = check_loop_health(role)
    if not lh.get("loopRunning"):
        return lh, (
            f"{role} loop not running; arm /loop or bridge-vcloop-loop.sh "
            f"(notify {lh.get('notifyPattern')})"
        )
    if lh.get("rearmNeeded") and lh.get("wakeUnconsumed"):
        pending = _count_pending(member_id)
        if pending == 0:
            ch = MEMBER_TO_CHANNEL[member_id]
            mark_consumed(ch, note="quad_gate_clear_stale_wake")
            lh = check_loop_health(role)
            if not lh.get("rearmNeeded"):
                return lh, None
        return lh, (
            f"{role} rearmNeeded wakeUnconsumed={lh.get('wakeUnconsumed')} "
            f"pending={pending}; IDE Composer must consume wake"
        )
    return lh, None


def _clear_probe_artifacts(member_id: str, probe_id: str) -> None:
    root = data_root(member_id)
    if not root:
        return
    for sub in ("inbox", "outbox", "processing", "done"):
        p = root / sub / f"{probe_id}.json"
        if p.is_file():
            p.unlink()
    lock = root / "processing" / f".{probe_id}.meeting-chain.lock"
    if lock.is_file():
        lock.unlink()
    ch = MEMBER_TO_CHANNEL.get(member_id)
    if ch:
        wake = load_wake(ch)
        tid = (wake or {}).get("taskId") or ""
        if wake and not (wake.get("cursor") or {}).get("consumed"):
            if tid == probe_id or tid.startswith("quad-gate-"):
                mark_consumed(ch, note="quad_gate_probe_reset")


def run_structural(*, member_id: str) -> int:
    failed = _structural_checks(member_id=member_id)
    if failed:
        for f in failed:
            print(f"FAIL: {f}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "ok": True,
                "gate": "quad-sync-room-gate",
                "mode": "structural",
                "memberId": member_id,
                "checks": 5,
                "note": "NOT E2E; use --gate for IDE outbox route validation",
            },
            ensure_ascii=False,
        )
    )
    return 0


def run_e2e_gate(*, member_id: str) -> int:
    probe_id = probe_id_for(member_id)
    failed = _structural_checks(member_id=member_id)
    if failed:
        for f in failed:
            print(f"FAIL: {f}", file=sys.stderr)
        return 1

    _clear_probe_artifacts(member_id, probe_id)
    _archive_stale_meeting_inbox(member_id)

    loop_health, loop_err = _loop_preflight(member_id)
    if loop_err:
        print(f"FAIL: {loop_err}", file=sys.stderr)
        print(
            json.dumps(
                {
                    "ok": False,
                    "gate": "quad-sync-room-gate",
                    "mode": "e2e",
                    "memberId": member_id,
                    "loopHealth": loop_health,
                    "failReason": loop_err,
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1

    ensure_meeting(
        meeting_id=QUAD_MEETING_ID,
        topic="gate-probe",
        attendees=[member_id],
    )

    result = invoke(
        member_id=member_id,
        task={
            "id": probe_id,
            "taskType": "turn",
            "requires": {"profile": "meeting"},
            "prompt": "【架构探针】回复一行：turn-invoke-probe-OK",
            "meetingId": QUAD_MEETING_ID,
            "round": 0,
            "speakerRef": member_id,
            "woId": "WO-MGMT-TR1-QUAD-SYNC",
        },
        profile="meeting",
    )

    if result.get("profileId") != "meeting":
        print(f"FAIL: unexpected profile: {result.get('profileId')}", file=sys.stderr)
        return 1

    if not meeting_path(QUAD_MEETING_ID).is_file():
        print("FAIL: meetings/quad-sync-room.json missing after ensure_meeting", file=sys.stderr)
        return 1

    ok, reason = assert_e2e_meeting_probe(result, member_id=member_id, task_id=probe_id)
    wake = load_wake(MEMBER_TO_CHANNEL[member_id]) if member_id in MEMBER_TO_CHANNEL else None
    wake_consumed = not wake or bool((wake.get("cursor") or {}).get("consumed"))

    if not ok:
        print(f"FAIL: {reason}", file=sys.stderr)
        print(
            json.dumps(
                {
                    "ok": False,
                    "gate": "quad-sync-room-gate",
                    "mode": "e2e",
                    "memberId": member_id,
                    "probeId": probe_id,
                    "ideRouteRequired": True,
                    "loopHealth": loop_health,
                    "wakeConsumed": wake_consumed,
                    "probeChain": result.get("chain"),
                    "probeRoute": result.get("route"),
                    "probeOutboxRoute": result.get("route"),
                    "usedFallback": result.get("usedFallback"),
                    "failReason": reason,
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1

    print(
        json.dumps(
            {
                "ok": True,
                "gate": "quad-sync-room-gate",
                "mode": "e2e",
                "memberId": member_id,
                "probeId": probe_id,
                "checks": 9,
                "ideRouteRequired": True,
                "loopHealth": loop_health,
                "wakeConsumed": wake_consumed,
                "probeChain": result.get("chain"),
                "probeRoute": result.get("route"),
                "probeOutboxRoute": result.get("route"),
                "usedFallback": False,
                "outboxRef": result.get("outboxRef"),
                "bridgeConfig": str(bridge_config_path().relative_to(VC)),
            },
            ensure_ascii=False,
        )
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="四方会 E2E 门禁")
    ap.add_argument(
        "--structural",
        action="store_true",
        help="仅结构/就绪检查，不 invoke（非 E2E 验收）",
    )
    ap.add_argument("--gate", action="store_true", help="E2E：须 cursor-ide-* outbox")
    ap.add_argument(
        "--member",
        default="ag-chenfangsi",
        choices=list(MEMBER_TO_ROLE.keys()),
        help="探针成员（默认思）",
    )
    args = ap.parse_args()

    if args.structural:
        return run_structural(member_id=args.member)
    return run_e2e_gate(member_id=args.member)


if __name__ == "__main__":
    raise SystemExit(main())
