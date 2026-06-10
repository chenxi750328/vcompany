#!/usr/bin/env python3
"""VP 例行工作 — 小脑日历驱动的周期巡检。

巡检范围：
  1. 团队通道健康（AG 在岗、打卡、假绿检测）
  2. 规范执行情况（工单流程、评审规范）
  3. 关键项目进展（活跃工单、阻塞、超期）
  4. 调度器状态（在线、派发正常）

输出：
  - data/ops/vp-daily-report-<date>.json  每日报告
  - 有 CEO 级问题 → 写 vp-escalation-queue.jsonl
  - 有异常 → 返回 needs_vp=True，cerebellum 唤醒 VP
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
REPORT_DIR = VC / "data" / "ops"
ESCALATION_LOG = VC / "data" / "vp-escalation-queue.jsonl"
ROUTINE_STATE = VC / "data" / ".vp-routine-state.json"

import sys
if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _today() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d")


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _save(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ─── 1. 团队健康 ──────────────────────────────────────────────────────────


def check_team_health() -> dict:
    """AG 在岗 + 打卡 + 假绿检测。"""
    issues = []
    health = _load(VC / "data" / "team-channel-health.json")
    roster_check = next((c for c in health.get("checks", []) if c.get("id") == "ag_roster"), {})
    stale = (roster_check.get("detail") or {}).get("heartbeatStale") or []
    failed = (roster_check.get("detail") or {}).get("failed") or []

    heartbeat = _load(VC / "data" / "ops" / "team-heartbeat-daily.json")
    hb_date = (heartbeat.get("date") or "")
    hb_fail = (heartbeat.get("clockIn") or {}).get("fail", 1)

    if hb_date != _today():
        issues.append({"type": "heartbeat_not_run_today", "severity": "WARN", "detail": f"最近打卡日期={hb_date}"})
    elif hb_fail > 0:
        issues.append({"type": "heartbeat_fail", "severity": "WARN", "detail": f"fail={hb_fail}, stale={stale}"})

    if failed:
        issues.append({"type": "ag_roster_fail", "severity": "WARN", "detail": failed})

    return {"ok": not issues, "issues": issues, "stale": stale, "failed": failed}


# ─── 2. 规范执行 ──────────────────────────────────────────────────────────


def check_process_compliance() -> dict:
    """工单走流程了么？评审有没有缺席？"""
    issues = []
    wo_dir = VC / "data" / "work-orders"
    today = _today()

    for wf in wo_dir.glob("WO-*.json"):
        try:
            wo = json.loads(wf.read_text(encoding="utf-8"))
        except Exception:
            continue
        status = wo.get("status", "")
        kind = wo.get("kind", "")
        if status in ("done", "closed", "blocked", "bench"):
            continue

        # dev 工单必须有 contractRef
        if kind == "dev" and not (wo.get("links") or {}).get("contractRef"):
            issues.append({"type": "dev_wo_no_contract", "severity": "WARN",
                           "woId": wo["id"], "detail": "dev 工单缺 contractRef"})

        # 设计工单 srOutbox/arOutbox 为空超过 2 天
        if kind == "design":
            created = (wo.get("createdAt") or "")[:10]
            if created and created < today and not (wo.get("links") or {}).get("srOutbox"):
                issues.append({"type": "design_wo_no_review", "severity": "WARN",
                               "woId": wo["id"], "detail": "设计工单评审 outbox 为空"})

    return {"ok": not issues, "issues": issues}


# ─── 3. 关键项目进展 ──────────────────────────────────────────────────────


def check_project_progress() -> dict:
    """活跃工单、阻塞、超期。"""
    issues = []
    wo_dir = VC / "data" / "work-orders"
    today = _today()
    active_wos = []
    blocked_wos = []
    overdue_wos = []

    for wf in sorted(wo_dir.glob("WO-*.json")):
        try:
            wo = json.loads(wf.read_text(encoding="utf-8"))
        except Exception:
            continue
        status = wo.get("status", "")
        if status in ("done", "closed"):
            continue
        wid = wo["id"]
        due = (wo.get("plan") or {}).get("dueAt") or ""
        active_wos.append({"id": wid, "status": status, "due": due})

        if status == "blocked":
            blocked_wos.append(wid)
        if due and due < today and status not in ("done", "closed", "blocked"):
            overdue_wos.append({"id": wid, "due": due, "status": status})
            issues.append({"type": "overdue_wo", "severity": "WARN", "woId": wid, "due": due})

    if len(blocked_wos) > 3:
        issues.append({"type": "too_many_blocked", "severity": "WARN",
                       "detail": f"{len(blocked_wos)} 个工单阻塞"})

    return {
        "ok": not issues,
        "issues": issues,
        "active": len(active_wos),
        "blocked": blocked_wos,
        "overdue": overdue_wos,
        "wos": active_wos,
    }


# ─── 4. 调度器状态 ────────────────────────────────────────────────────────


def check_scheduler_health() -> dict:
    """调度器在线 + 最近派发正常。"""
    issues = []
    try:
        import importlib.util as _ilu
        _tch_path = VC / "scripts" / "team-channel-health.py"
        _spec = _ilu.spec_from_file_location("team_channel_health", _tch_path)
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        check_scheduler = _mod.check_scheduler
        check_openclaw_gateway = _mod.check_openclaw_gateway
        sch = check_scheduler()
        gw = check_openclaw_gateway()
        if not sch.get("ok"):
            issues.append({"type": "scheduler_down", "severity": "P0",
                           "detail": str(sch.get("detail"))[:200]})
        if not gw.get("ok"):
            issues.append({"type": "gateway_down", "severity": "P0",
                           "detail": str(gw.get("detail"))[:200]})
    except Exception as e:
        issues.append({"type": "scheduler_check_error", "severity": "WARN", "detail": str(e)})

    # 最近 dispatch 是否有 fail
    dispatch_log = VC / "data" / "scheduler-dispatch-log.jsonl"
    recent_fails = 0
    if dispatch_log.is_file():
        for line in dispatch_log.read_text(encoding="utf-8").splitlines()[-30:]:
            try:
                row = json.loads(line)
                if row.get("action") == "spawn_fail" or row.get("ok") is False:
                    recent_fails += 1
            except Exception:
                pass
    if recent_fails > 2:
        issues.append({"type": "scheduler_spawn_fails", "severity": "WARN",
                       "detail": f"最近 30 条中 {recent_fails} 次失败"})

    return {"ok": not issues, "issues": issues, "recent_fails": recent_fails}


# ─── CEO 上报判断 ─────────────────────────────────────────────────────────


def _needs_ceo_escalation(report: dict) -> list[str]:
    """哪些问题需要上报总裁（P0 级或影响公司流程）。"""
    items = []
    for section in ("scheduler", "team"):
        for issue in (report.get(section) or {}).get("issues") or []:
            if issue.get("severity") == "P0":
                items.append(f"{section}:{issue['type']}:{issue.get('detail','')[:80]}")
    return items


# ─── 主入口 ───────────────────────────────────────────────────────────────


def run_vp_daily_routine() -> dict:
    """每日例行巡检——09:30+ 打卡完成后运行。"""
    report = {
        "ts": _now(),
        "date": _today(),
        "team": check_team_health(),
        "compliance": check_process_compliance(),
        "projects": check_project_progress(),
        "scheduler": check_scheduler_health(),
    }

    all_ok = all(report[k].get("ok") for k in ("team", "compliance", "projects", "scheduler"))
    report["ok"] = all_ok

    # 写每日报告
    report_path = REPORT_DIR / f"vp-daily-report-{_today()}.json"
    _save(report_path, report)

    # CEO 上报
    ceo_items = _needs_ceo_escalation(report)
    if ceo_items:
        with ESCALATION_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": _now(),
                "items": ceo_items,
                "reportRef": str(report_path.relative_to(VC)),
            }, ensure_ascii=False) + "\n")

    return {
        "ok": all_ok,
        "report": str(report_path.relative_to(VC)),
        "needs_vp": not all_ok,
        "ceo_escalation": ceo_items,
        "summary": {k: {"ok": report[k]["ok"], "issues": len(report[k].get("issues") or [])}
                    for k in ("team", "compliance", "projects", "scheduler")},
    }


def run_vp_periodic_check() -> dict:
    """每 2 小时：项目进展 + 调度器状态（轻量，不写全量报告）。"""
    projects = check_project_progress()
    scheduler = check_scheduler_health()
    try:
        from wo_advance_lib import tick_all_active_wos  # noqa: E402
        wo_results = tick_all_active_wos()
    except Exception:
        wo_results = []

    issues = (projects.get("issues") or []) + (scheduler.get("issues") or [])
    return {
        "ok": not issues,
        "needs_vp": bool(issues),
        "issues": issues,
        "wo_advance": wo_results,
        "overdue": projects.get("overdue"),
        "blocked": projects.get("blocked"),
    }


def should_run_daily(state: dict) -> bool:
    today = _today()
    hour = datetime.now().astimezone().hour
    return state.get("lastDailyDate") != today and hour >= 9


def should_run_periodic(state: dict) -> bool:
    last = state.get("lastPeriodicTs") or ""
    if not last:
        return True
    try:
        age = (datetime.now().astimezone() - datetime.fromisoformat(last)).total_seconds()
        return age >= 7200  # 2 小时
    except ValueError:
        return True


def tick(state: dict | None = None) -> dict:
    """cerebellum 周期入口。"""
    st = state or _load(ROUTINE_STATE)
    results: dict = {}

    if should_run_daily(st):
        r = run_vp_daily_routine()
        st["lastDailyDate"] = _today()
        results["daily"] = r

    elif should_run_periodic(st):
        r = run_vp_periodic_check()
        st["lastPeriodicTs"] = _now()
        results["periodic"] = r

    _save(ROUTINE_STATE, st)
    needs_vp = any(v.get("needs_vp") for v in results.values())
    return {"needs_vp": needs_vp, "results": results}
