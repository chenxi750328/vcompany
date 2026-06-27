#!/usr/bin/env python3
"""健康管家 — 派发前预检、周期自愈、委托运维 AG。

真源：data/health-steward-config.json · data/team-channel-health.json
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
CONFIG_PATH = VC / "data" / "health-steward-config.json"
HEALTH_PATH = VC / "data" / "team-channel-health.json"
STATE_PATH = VC / "data" / ".health-steward.state"
SCRIPTS = VC / "scripts"


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def load_config() -> dict:
    return _load_json(CONFIG_PATH)


def load_state() -> dict:
    return _load_json(STATE_PATH)


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_team_health_module():
    import importlib.util

    path = SCRIPTS / "team-channel-health.py"
    spec = importlib.util.spec_from_file_location("team_channel_health", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def refresh_team_health() -> dict:
    mod = _load_team_health_module()
    report = mod.run_all()
    HEALTH_PATH.parent.mkdir(parents=True, exist_ok=True)
    HEALTH_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        from scheduling_input_lib import refresh_scheduling_input  # noqa: E402

        refresh_scheduling_input()
    except Exception:
        pass
    return report


def auto_remediate(cfg: dict | None = None) -> dict:
    """Shell 可做的自愈：拉起 router/loop/pm-loop，再刷新健康。"""
    cfg = cfg or load_config()
    actions = []
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    remediate = cfg.get("autoRemediate") or []
    if "boot_stack" in remediate:
        from bridge_daemon_lib import ensure_boot_stack  # noqa: E402

        boot = ensure_boot_stack()
        actions.append({"action": "boot_stack", "result": boot})
    if "team_health_refresh" in remediate:
        actions.append({"action": "team_health_refresh", "pending": True})
    report = refresh_team_health()
    for a in actions:
        if a.get("action") == "team_health_refresh":
            a["pending"] = False
            a["readyForFlow"] = report.get("readyForFlow")
    return {"ts": _now(), "actions": actions, "health": report}


def _check_by_id(health: dict, check_id: str) -> dict:
    for c in health.get("checks") or []:
        if c.get("id") == check_id:
            return c
    return {}


def _route_requirements(route: str, cfg: dict) -> list[str]:
    reqs = (cfg.get("routeRequirements") or {}).get(route)
    if reqs is not None:
        return list(reqs)
    return list(cfg.get("gateChecks") or [])


def preflight_for_route(route: str, *, cfg: dict | None = None, auto_fix: bool = True) -> dict:
    """派发前预检：按通道检查必需项，可选自愈一次。"""
    cfg = cfg or load_config()
    health = _load_json(HEALTH_PATH)
    if not health.get("checks"):
        health = refresh_team_health()

    required = _route_requirements(route, cfg)
    missing = []
    for cid in required:
        c = _check_by_id(health, cid)
        if not c.get("ok"):
            missing.append({"id": cid, "severity": c.get("severity"), "detail": c.get("detail")})

    remediated = None
    if missing and auto_fix and cfg.get("autoRemediate"):
        remediated = auto_remediate(cfg)
        health = remediated.get("health") or health
        missing = []
        for cid in required:
            c = _check_by_id(health, cid)
            if not c.get("ok"):
                missing.append({"id": cid, "severity": c.get("severity"), "detail": c.get("detail")})

    ok = len(missing) == 0
    return {
        "ok": ok,
        "route": route,
        "required": required,
        "missing": missing,
        "readyForFlow": bool(health.get("readyForFlow")),
        "remediated": remediated is not None,
        "healthTs": health.get("ts"),
    }


def preflight_before_dispatch(member_id: str, route: str, *, cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    if not cfg.get("preflightGate", True):
        return {"ok": True, "skipped": True, "route": route}
    return preflight_for_route(route, cfg=cfg, auto_fix=True)


def should_run_cycle(cfg: dict | None = None) -> bool:
    cfg = cfg or load_config()
    interval = int(cfg.get("cycleIntervalSec") or 300)
    st = load_state()
    last = st.get("lastCycleTs")
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(last)
        now = datetime.now().astimezone()
        return (now - last_dt).total_seconds() >= interval
    except ValueError:
        return True


def build_steward_prompt(health: dict, remediate: dict) -> str:
    cfg = load_config()
    failed = health.get("failed") or []
    p0 = health.get("p0") or []
    lines = [
        cfg.get("stewardPromptHeader", "【健康管家】"),
        f"时间：{_now()}",
        f"readyForFlow={health.get('readyForFlow')} failed={failed} p0={p0}",
        "",
        "请逐项：",
        "1. 读 data/team-channel-health.json 各 check detail",
        "2. 对 P0：cursor_cli 仅 advisory（调度走 WebChat 时可降级）；scheduler 历史 spawn_fail 若已恢复则写说明",
        "3. 不可自动修：写 ISSUE 或 outbox 给 VP",
        "4. 完成后写 data/chenzhengqiu/outbox/health-steward-<ts>.json status=done",
    ]
    if remediate.get("actions"):
        lines.append(f"本轮已自愈：{json.dumps(remediate['actions'], ensure_ascii=False)[:400]}")
    return "\n".join(lines)


def enqueue_steward_task(health: dict, remediate: dict, *, cfg: dict | None = None) -> dict | None:
    """P0 仍失败时委托陈正秋 — 默认 shell 路由，禁止 OpenClaw A2A spawn 污染 dispatch log。"""
    cfg = cfg or load_config()
    if health.get("readyForFlow"):
        return None
    mid = cfg.get("stewardMemberId", "ag-chenzhengqiu")
    st = load_state()
    if st.get("lastStewardTaskTs"):
        try:
            last = datetime.fromisoformat(st["lastStewardTaskTs"])
            if (datetime.now().astimezone() - last).total_seconds() < 600:
                return {"skipped": True, "reason": "steward_cooldown_10m"}
        except ValueError:
            pass

    task_id = f"health-steward-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    prompt = build_steward_prompt(health, remediate)
    delivery = (cfg.get("deliveryRoute") or "shell").strip().lower()
    out_rel = cfg.get("outboxDir") or "data/chenzhengqiu/outbox"
    out_dir = VC / out_rel
    out_dir.mkdir(parents=True, exist_ok=True)
    artifact = {
        "taskId": task_id,
        "memberId": mid,
        "source": "health_steward",
        "deliveryRoute": delivery,
        "status": "shell_dispatched",
        "ts": _now(),
        "readyForFlow": health.get("readyForFlow"),
        "failed": [c.get("id") for c in (health.get("checks") or []) if not c.get("ok")],
        "promptHead": prompt[:500],
        "remediate": remediate.get("actions"),
    }
    out_path = out_dir / f"{task_id}.json"
    out_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result: dict
    if delivery == "openclaw":
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        from ag_dispatch import dispatch_task  # noqa: E402

        result = dispatch_task(
            member_id=mid,
            prompt=prompt,
            task_id=task_id,
            source="health_steward",
            task_type="infra_probe",
            extra={"severity": "P0", "title": "团队通道健康管家"},
            cfg=None,
            skip_preflight=True,
        )
    else:
        result = {
            "ok": True,
            "route": "shell",
            "memberId": mid,
            "taskId": task_id,
            "artifact": str(out_path.relative_to(VC)),
            "note": "health-steward shell route; no openclaw A2A",
        }
    st["lastStewardTaskTs"] = _now()
    st["lastCycleTs"] = _now()
    save_state(st)
    return result


def _maybe_daily_health_wo(st: dict) -> dict | None:
    """每日团队健康检查工单 WO-OPS-TEAM-HEARTBEAT — 只开单+同步+唤醒调度器，不代投 AG。"""
    hb_cfg = _load_json(VC / "data" / "ag-heartbeat-config.json")
    ci = hb_cfg.get("clockIn") or {}
    if not ci.get("enabled"):
        return None
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    if st.get("lastHealthWoDate") == today:
        try:
            from health_work_order_lib import _today_clock_in_done  # noqa: E402

            if _today_clock_in_done():
                return {"skipped": True, "reason": "already_today"}
        except Exception:
            return {"skipped": True, "reason": "already_today"}
    hour = datetime.now().astimezone().hour
    target = int(ci.get("localHour") or 9)
    if hour < target:
        return {"skipped": True, "reason": f"before_hour_{target}"}
    try:
        from health_work_order_lib import tick_health_work_order  # noqa: E402

        return tick_health_work_order(wake_scheduler=True, execute=True)
    except Exception as e:
        return {"ok": False, "error": str(e)}


def run_cycle(*, force: bool = False) -> dict:
    cfg = load_config()
    if not force and not should_run_cycle(cfg):
        return {"skipped": True, "reason": "interval", "health": _load_json(HEALTH_PATH)}

    st = load_state()
    health_wo = _maybe_daily_health_wo(st)
    if health_wo and not health_wo.get("skipped"):
        executed = (health_wo.get("executed") or {})
        clock_done = health_wo.get("clockInDone") or (
            executed.get("exitCode") == 0 and ((executed.get("result") or {}).get("woStatus") == "done")
        )
        if clock_done:
            st["lastHealthWoDate"] = datetime.now().astimezone().strftime("%Y-%m-%d")
            save_state(st)

    remediate = auto_remediate(cfg)
    health = remediate.get("health") or _load_json(HEALTH_PATH)
    steward = None
    if not health.get("readyForFlow"):
        steward = enqueue_steward_task(health, remediate, cfg=cfg)

    st = load_state()
    st["lastCycleTs"] = _now()
    st["lastReadyForFlow"] = health.get("readyForFlow")
    st["lastFailed"] = health.get("failed")
    save_state(st)

    return {
        "ts": _now(),
        "readyForFlow": health.get("readyForFlow"),
        "failed": health.get("failed"),
        "remediate": remediate,
        "steward": steward,
        "healthWo": health_wo,
    }
