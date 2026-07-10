#!/usr/bin/env python3
"""四方会 turn 执行链 · 由 L5 runtime-adapter 调用（非 router 业务分支）。

降级顺序（总裁裁定 · capabilities.profiles.meeting.chain）：
  1. IDE 订阅主模型（思=Sonnet · 柱=Opus）
  2. IDE Auto（wake + 等 outbox）
  3. CLI Auto（cursor-agent headless --model auto）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from vcompany_paths import VC
CA = Path(os.path.expanduser("~/.local/bin/cursor-agent"))
PROFILES = VC / "data" / "agent-runtime-profiles.json"


def _bridge_cfg() -> dict:
    from ag_bridge_config_lib import load_bridge_config  # noqa: E402

    return load_bridge_config()

_MEMBER_CHANNEL = {
    "ag-chenfangsi": "chenfangsi",
    "ag-chenfangzhu": "chenfangzhu",
}

_HEADLESS_FAIL_MARKERS = (
    "usage limit",
    "actionrequirederror",
    "cannot use this model",
    "timeout after",
    "missing cursor-agent",
    "unauthorized",
    "403",
    "rate limit",
    "unavailable",
)


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def headless_failed(output: str, status: str = "") -> bool:
    if (status or "").lower() not in ("", "done", "ok"):
        return True
    t = (output or "").lower()
    return any(m in t for m in _HEADLESS_FAIL_MARKERS)


def bridge_root_for_member(member_id: str) -> Path | None:
    from ag_readiness_lib import data_root  # noqa: E402

    root = data_root(member_id)
    return root if root and root.is_dir() else None


def channel_for_member(member_id: str) -> str | None:
    return _MEMBER_CHANNEL.get(member_id)


def channel_cfg(channel: str) -> dict:
    return (_bridge_cfg().get("channels") or {}).get(channel) or {}


def primary_ide_model(member_id: str) -> str:
    ch = channel_for_member(member_id)
    if ch:
        m = channel_cfg(ch).get("meetingIdePrimaryModel")
        if m:
            return str(m)
    prof = _load_json(PROFILES)
    by = prof.get("byMember") or {}
    row = by.get(member_id) or {}
    pid = row.get("vcompanyPreferredProfile") or ""
    p = (prof.get("profiles") or {}).get(pid) or {}
    if p.get("cursorModel"):
        return str(p["cursorModel"])
    if member_id == "ag-chenfangzhu":
        return "opus"
    return "claude-4.6-sonnet-medium-thinking"


def _read_outbox(root: Path, task_id: str) -> dict | None:
    ob = root / "outbox" / f"{task_id}.json"
    if not ob.is_file():
        return None
    try:
        return json.loads(ob.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _outbox_ok(row: dict | None, *, require_ide_route: bool = False) -> bool:
    if not row:
        return False
    if row.get("status") != "done":
        return False
    out = str(row.get("output") or "")
    if headless_failed(out, "done"):
        return False
    route = str(row.get("route") or "")
    if require_ide_route:
        return route.startswith("cursor-ide")
    return bool(out.strip())


def outbox_is_ide_e2e(row: dict | None) -> bool:
    """E2E 验收：outbox route 须 cursor-ide-*，禁止 headless/ds-fallback 冒充 PASS。"""
    return _outbox_ok(row, require_ide_route=True)


def assert_e2e_meeting_probe(
    invoke_result: dict,
    *,
    member_id: str,
    task_id: str,
) -> tuple[bool, str]:
    """四方会 E2E 门禁：invoke 成功且 outbox 为 IDE 真回帖。"""
    if not invoke_result.get("ok"):
        return False, f"invoke not ok: {invoke_result.get('error') or invoke_result}"
    if invoke_result.get("usedFallback"):
        chain = invoke_result.get("chain") or "?"
        return False, f"CLI fallback used (chain={chain!r}); not E2E PASS"
    route = str(invoke_result.get("route") or "")
    if not route.startswith("cursor-ide"):
        return False, f"probeRoute {route!r} not cursor-ide-* (headless/ds not E2E PASS)"
    root = bridge_root_for_member(member_id)
    if not root:
        return False, f"no bridge root for {member_id}"
    row = _read_outbox(root, task_id)
    if not outbox_is_ide_e2e(row):
        ob_route = (row or {}).get("route", "missing")
        return False, f"outbox on disk route={ob_route!r} failed IDE E2E validation"
    return True, ""


def _claim_task(root: Path, task_id: str) -> Path | None:
    proc = root / "processing" / f"{task_id}.json"
    if proc.is_file():
        return proc
    inbox = root / "inbox" / f"{task_id}.json"
    if inbox.is_file():
        proc.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(inbox, proc)
            return proc
        except OSError:
            return None
    return None


def _clear_bad_outbox(root: Path, task_id: str) -> None:
    ob = root / "outbox" / f"{task_id}.json"
    if not ob.is_file():
        return
    row = _read_outbox(root, task_id)
    if row and not _outbox_ok(row):
        try:
            ob.unlink()
        except OSError:
            pass


def _chain_lock_path(root: Path, task_id: str) -> Path:
    return root / "processing" / f".{task_id}.meeting-chain.lock"


def _acquire_chain_lock(root: Path, task_id: str) -> bool:
    lock = _chain_lock_path(root, task_id)
    if lock.is_file():
        try:
            if time.time() - lock.stat().st_mtime < 600:
                return False
        except OSError:
            pass
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({"pid": os.getpid(), "ts": _now()}, ensure_ascii=False), encoding="utf-8")
    return True


def _release_chain_lock(root: Path, task_id: str) -> None:
    lock = _chain_lock_path(root, task_id)
    if lock.is_file():
        try:
            lock.unlink()
        except OSError:
            pass


def _emit_ide_wake(channel: str, task: dict, task_file: str, *, model: str) -> None:
    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from bridge_wake_store import emit_loop_sentinel, write_wake  # noqa: E402

    task = dict(task)
    task["model_hint"] = model
    task["meetingRoute"] = "ide_wake"
    Path(task_file).write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
    write_wake(channel, task, task_file, reason="quad_meeting")
    row = {
        "reason": "quad_meeting",
        "taskId": task.get("id"),
        "taskType": task.get("taskType"),
        "model_hint": model,
        "taskfile": task_file,
    }
    emit_loop_sentinel(channel, row)
    ch_cfg = channel_cfg(channel)
    sentinel = ch_cfg.get("wakeSentinel") or f"AGENT_LOOP_WAKE_{channel}"
    print(f"{sentinel} " + json.dumps(row, ensure_ascii=False), flush=True)


def _wait_ide_outbox(root: Path, task_id: str, *, wait_sec: int) -> dict | None:
    deadline = time.time() + wait_sec
    while time.time() < deadline:
        row = _read_outbox(root, task_id)
        if _outbox_ok(row, require_ide_route=True):
            return row
        if row and row.get("status") == "error":
            break
        time.sleep(2)
    return None


def _run_cli_auto(task_file: Path, root: Path, task: dict) -> dict:
    tid = task.get("id") or task_file.stem
    prompt = task.get("prompt") or ""
    cwd = task.get("cwd") or str(VC)
    started = _now()
    if not CA.is_file():
        return {"ok": False, "error": f"missing {CA}"}
    try:
        p = subprocess.run(
            [str(CA), "-p", "--trust", "--output-format", "text", "--model", "auto", prompt],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=180,
        )
        output = (p.stdout or "").strip() or (p.stderr or "").strip()
        status = "done" if p.returncode == 0 and output and not headless_failed(output, "done") else "error"
    except subprocess.TimeoutExpired:
        output = "TIMEOUT after 180s"
        status = "error"

    res = {
        "id": tid,
        "persona": task.get("persona", "?"),
        "status": status,
        "route": "headless:auto",
        "model": "auto",
        "output": output[:8000],
        "startedAt": started,
        "finishedAt": _now(),
        "tokenNote": "quad meeting fallback: cursor-agent CLI auto",
        "prompt": prompt[:500],
    }
    if task.get("woId"):
        res["woId"] = task["woId"]
    out_path = root / "outbox" / f"{tid}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    done_dir = root / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    if task_file.is_file():
        try:
            os.replace(task_file, done_dir / task_file.name)
        except OSError:
            pass
    try:
        outbox_rel = str(out_path.relative_to(VC))
    except ValueError:
        outbox_rel = str(out_path)
    return {
        "ok": status == "done",
        "route": res["route"],
        "outbox": outbox_rel,
        "outputHead": output[:200],
    }


def run_turn_chain(member_id: str, task_id: str) -> dict:
    """L5 meeting profile 执行链。"""
    return run_meeting_chain(member_id, task_id)


def run_meeting_chain(member_id: str, task_id: str) -> dict:
    """执行 IDE Sonnet/Opus → IDE Auto → CLI Auto。"""
    root = bridge_root_for_member(member_id)
    channel = channel_for_member(member_id)
    if not root or not channel:
        return {"ok": False, "error": f"not_bridge_member:{member_id}"}

    existing = _read_outbox(root, task_id)
    if _outbox_ok(existing):
        return {
            "ok": True,
            "memberId": member_id,
            "taskId": task_id,
            "route": existing.get("route"),
            "alreadyDone": True,
        }

    if not _acquire_chain_lock(root, task_id):
        return {
            "ok": False,
            "error": "chain_in_progress",
            "memberId": member_id,
            "taskId": task_id,
        }

    try:
        proc = _claim_task(root, task_id)
        if not proc:
            return {"ok": False, "error": "no_taskfile", "memberId": member_id, "taskId": task_id}

        try:
            task = json.loads(proc.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {"ok": False, "error": "bad_task_json"}

        steps: list[str] = []
        primary = primary_ide_model(member_id)

        for step_name, model, wait_sec in (
            ("ide-primary", primary, 90),
            ("ide-auto", "auto", 60),
        ):
            _clear_bad_outbox(root, task_id)
            _emit_ide_wake(channel, task, str(proc), model=model)
            row = _wait_ide_outbox(root, task_id, wait_sec=wait_sec)
            steps.append(step_name)
            if row:
                done_dir = root / "done"
                done_dir.mkdir(parents=True, exist_ok=True)
                if proc.is_file():
                    try:
                        os.replace(proc, done_dir / proc.name)
                    except OSError:
                        pass
                return {
                    "ok": True,
                    "memberId": member_id,
                    "taskId": task_id,
                    "route": row.get("route"),
                    "model": row.get("model"),
                    "chain": step_name,
                    "stepsTried": steps,
                }

        _clear_bad_outbox(root, task_id)
        cli = _run_cli_auto(proc, root, task)
        steps.append("cli-auto")
        cli.update(
            {
                "memberId": member_id,
                "taskId": task_id,
                "chain": "cli-auto",
                "stepsTried": steps,
                "usedFallback": True,
            }
        )
        return cli
    finally:
        _release_chain_lock(root, task_id)


def ensure_meeting_outbox(member_id: str, task_id: str, **kwargs) -> dict:
    """已废弃：请用 l5_runtime_adapter.invoke。"""
    return run_turn_chain(member_id, task_id)


def route_meeting_task(task_file: Path, channel: str) -> dict:
    """已废弃：L5 invoke 拥有 turn 生命周期；file-bridge router 不得处理 turn。"""
    return {"ok": True, "skipped": True, "reason": "use_l5_invoke", "taskId": task_file.stem}
