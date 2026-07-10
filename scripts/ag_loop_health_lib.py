#!/usr/bin/env python3
"""IDE 内置 /loop 健康检测 — 全 AG 共用（registry 驱动，非 VP 专用）。

真源：data/ag-ide-loop-registry.json
arm：data/.vcloop-<role>-arm.json（VP 历史名保留）
health：data/.vcloop-<role>-loop-health.jsonl
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from vcompany_paths import VC as CODE_ROOT, data_root as deploy_data_root

REGISTRY = deploy_data_root() / "ag-ide-loop-registry.json"


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _parse_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def load_registry() -> dict:
    return _load_json(REGISTRY)


def list_roles() -> list[str]:
    reg = load_registry()
    return sorted((reg.get("roles") or {}).keys())


def role_config(role: str) -> dict:
    reg = load_registry()
    cfg = (reg.get("roles") or {}).get(role)
    if not cfg:
        raise KeyError(f"unknown loop role: {role!r} (registry: {REGISTRY})")
    return cfg


def _resolve(path_str: str) -> Path:
    p = Path(path_str)
    if p.is_absolute():
        return p
    norm = path_str.replace("\\", "/")
    if norm.startswith("data/"):
        return deploy_data_root() / norm[len("data/") :]
    return CODE_ROOT / p


def arm_path(role: str) -> Path:
    return _resolve(role_config(role)["armFile"])


def health_log_path(role: str) -> Path:
    return _resolve(role_config(role)["healthLog"])


def wake_path(role: str) -> Path:
    return _resolve(role_config(role)["wakeFile"])


def wake_unconsumed(role: str) -> bool:
    wp = wake_path(role)
    if not wp.is_file():
        return False
    data = _load_json(wp)
    return not (data.get("cursor") or {}).get("consumed")


def _vp_run_status() -> dict:
    return _load_json(deploy_data_root() / "cursor-agent-run-status.json")


def loop_notify_suppressed(role: str) -> bool:
    """True：有 wake 但属 idle 抑制（如 need_human + m0_roster_stall），勿 notify 聊天。"""
    if not wake_unconsumed(role):
        return False
    if role != "vp":
        return False
    data = _load_json(wake_path(role))
    reason = (data or {}).get("reason") or ""
    rs = _vp_run_status()
    if rs.get("status") == "need_human" and reason == "m0_roster_stall":
        return True
    return False


def loop_should_notify(role: str) -> bool:
    """仅在有未消费 wake 且非 idle 抑制时 notify。"""
    if not wake_unconsumed(role):
        return False
    return not loop_notify_suppressed(role)


def _interval_sec_from_arm(arm: dict, cfg: dict) -> int:
    layer = arm.get("layerB") or {}
    raw = layer.get("interval") or layer.get("intervalSec")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s.endswith("m"):
            return int(s[:-1]) * 60
        if s.endswith("s"):
            return int(s[:-1])
        if s.isdigit():
            return int(s)
    return int(cfg.get("defaultIntervalSec") or 1800)


def is_loop_running(role: str) -> bool:
    """进程探针：arm pid + registry pgrepHints。"""
    cfg = role_config(role)
    arm = _load_json(arm_path(role))
    pid = (arm.get("layerB") or {}).get("watcher_pid")
    if pid:
        try:
            os.kill(int(pid), 0)
            return True
        except (OSError, ValueError):
            pass
    hints = cfg.get("pgrepHints") or []
    if not hints:
        return False
    pattern = "|".join(h.replace("|", "\\|") for h in hints)
    try:
        r = subprocess.run(
            ["pgrep", "-f", pattern],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return r.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def record_health(role: str, *, kind: str, **fields) -> dict:
    """追加 loop 心跳行（B 层探针真源）。"""
    cfg = role_config(role)
    arm = _load_json(arm_path(role))
    row = {
        "ts": datetime.now().astimezone().isoformat(),
        "role": role,
        "kind": kind,
        "watcherPid": (arm.get("layerB") or {}).get("watcher_pid"),
        "wake": "present"
        if wake_path(role).is_file()
        else "absent",
        "wakeUnconsumed": wake_unconsumed(role),
        **fields,
    }
    path = health_log_path(role)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def last_health(role: str) -> dict | None:
    path = health_log_path(role)
    if not path.is_file():
        return None
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return None


def check_loop_health(role: str) -> dict:
    """机读健康快照：进程 + 心跳新鲜度 + 是否需 re-arm。"""
    cfg = role_config(role)
    arm = _load_json(arm_path(role))
    interval = _interval_sec_from_arm(arm, cfg)
    running = is_loop_running(role)
    last = last_health(role) or {}
    last_ts = _parse_ts(last.get("ts"))
    stale_sec = None
    heartbeat_ok = False
    if last_ts:
        stale_sec = (datetime.now().astimezone() - last_ts).total_seconds()
        heartbeat_ok = stale_sec <= interval * 2.5
    elif running:
        heartbeat_ok = False

    rearm = loop_rearm_needed(role)
    ok = running and (heartbeat_ok or wake_unconsumed(role) is False)
    if wake_unconsumed(role) and not running:
        ok = False

    severity = "OK"
    if not running:
        severity = "P1"
    elif wake_unconsumed(role) and not heartbeat_ok:
        severity = "P1"
    elif not heartbeat_ok:
        severity = "P2"

    return {
        "role": role,
        "memberId": cfg.get("memberId"),
        "displayName": cfg.get("displayName"),
        "ok": ok,
        "severity": severity,
        "loopRunning": running,
        "heartbeatOk": heartbeat_ok,
        "staleSec": round(stale_sec, 1) if stale_sec is not None else None,
        "intervalSec": interval,
        "wakeUnconsumed": wake_unconsumed(role),
        "rearmNeeded": rearm,
        "armMode": (arm.get("layerB") or {}).get("mode"),
        "watcherPid": (arm.get("layerB") or {}).get("watcher_pid"),
        "lastHealth": last,
        "notifyPattern": cfg.get("notifyPattern"),
    }


def loop_rearm_needed(role: str, *, cfg: dict | None = None) -> bool:
    """sessionStart / Recovery 用：wake 积压或 loop 进程缺失。"""
    if wake_unconsumed(role):
        return True
    arm = _load_json(arm_path(role))
    if (arm.get("layerB") or {}).get("mode") == "cursor_builtin_loop":
        return not is_loop_running(role)
    return False


def build_loop_rearm_followup(role: str, *, has_wake: bool = False) -> str:
    cfg = role_config(role)
    name = cfg.get("displayName") or role
    wake_line = (
        f"先读 `{cfg.get('wakeFile')}` 按 instruction 处理并 consume。\n"
        if has_wake
        else ""
    )
    prefix = cfg.get("sentinelPrefix") or "AGENT_LOOP_WAKE"
    return (
        f"【LOOP 自愈·sessionStart · {name}】内置 `/loop` 未武装或已断链。\n"
        f"{wake_line}"
        "本回合须按 `~/.cursor/skills-cursor/loop/SKILL.md` arm：\n"
        f"- 后台：`bash scripts/ag-ide-loop-dynamic.sh {role} <interval>`\n"
        f"- 或 bridge：`bash scripts/bridge-vcloop-loop.sh <sec> {role}`\n"
        f"- `notify_on_output` 匹配 `{cfg.get('notifyPattern')}`\n"
        "禁止 nohup 未绑 notify 的 `*-loop-bridge.py`（§4.8.0）。\n"
        f"收工：`[+] {name} LOOP=rearmed`"
    )


def loop_health_snapshot(role: str) -> dict:
    chk = check_loop_health(role)
    return {
        "loop_running": chk["loopRunning"],
        "heartbeat_ok": chk["heartbeatOk"],
        "wake_unconsumed": chk["wakeUnconsumed"],
        "rearm_needed": chk["rearmNeeded"],
        "arm": _load_json(arm_path(role)).get("layerB", {}).get("mode"),
    }


def write_arm(
    role: str,
    *,
    watcher_pid: int,
    terminal: str = "",
    interval_sec: int | None = None,
    note: str = "",
) -> dict:
    cfg = role_config(role)
    sec = interval_sec or int(cfg.get("defaultIntervalSec") or 1800)
    arm = {
        "armedAt": datetime.now().astimezone().isoformat(),
        "role": role,
        "memberId": cfg.get("memberId"),
        "layerB": {
            "mode": "cursor_builtin_loop",
            "instances": 1,
            "watcher_pid": watcher_pid,
            "terminal": terminal,
            "intervalSec": sec,
            "interval": f"{sec // 60}m" if sec % 60 == 0 else f"{sec}s",
            "notify_pattern": cfg.get("notifyPattern"),
            "schedule": "dynamic",
            "note": note or "ag-ide-loop-dynamic.sh",
        },
    }
    path = arm_path(role)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(arm, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return arm


def main() -> int:
    import argparse

    p = argparse.ArgumentParser(description="AG IDE loop health")
    sub = p.add_subparsers(dest="cmd", required=True)

    c1 = sub.add_parser("check", help="Health snapshot JSON")
    c1.add_argument("--role", required=True)
    c1.add_argument("--gate", action="store_true", help="Exit 1 if rearm needed")

    c2 = sub.add_parser("record", help="Append health log line")
    c2.add_argument("--role", required=True)
    c2.add_argument("--kind", default="tick")
    c2.add_argument("--field", action="append", default=[], help="key=value")

    c3 = sub.add_parser("list-roles")

    args = p.parse_args()
    if args.cmd == "list-roles":
        print(json.dumps(list_roles(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "check":
        out = check_loop_health(args.role)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        if args.gate and out.get("rearmNeeded"):
            return 1
        return 0 if out.get("ok") or not out.get("rearmNeeded") else 1
    if args.cmd == "record":
        extra = {}
        for item in args.field:
            if "=" in item:
                k, v = item.split("=", 1)
                extra[k] = v
        row = record_health(args.role, kind=args.kind, **extra)
        print(json.dumps(row, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
