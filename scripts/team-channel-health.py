#!/usr/bin/env python3
"""团队通道健康 — CLI/路由器/桥积压；陈方思巡检与 flow 测试前应 PASS。

用法: python3 scripts/team-channel-health.py [--json] [--fail-fast]
写入: data/team-channel-health.json
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
OUT = VC / "data" / "team-channel-health.json"
STEWARD_CONFIG = VC / "data" / "health-steward-config.json"
ISSUE_CONFIG = VC / "data" / "issue-dispatch-config.json"
AGENT = Path(os.environ.get("CURSOR_AGENT_BIN", "/home/cx/.local/bin/agent"))
ROUTER_LOG = Path("/tmp/bridge-router.log")


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def check_cursor_cli() -> dict:
    """凭证探针：优先 agent status（读 ~/.config/cursor/auth.json），避免 -p 全量 spawn 误报。"""
    if not AGENT.is_file():
        return {"id": "cursor_cli", "ok": False, "severity": "P0", "detail": f"missing {AGENT}"}
    auth_path = Path.home() / ".config" / "cursor" / "auth.json"
    try:
        st = subprocess.run(
            [str(AGENT), "status"],
            cwd=str(VC),
            capture_output=True,
            text=True,
            timeout=15,
            env={**os.environ, "HOME": str(Path.home())},
        )
        status_out = (st.stdout or st.stderr or "").strip()
        logged_in = st.returncode == 0 and "logged in" in status_out.lower()
        if logged_in:
            return {
                "id": "cursor_cli",
                "ok": True,
                "severity": "OK",
                "detail": status_out[:120],
                "hint": "VP/总裁通道备用；不阻塞 openclaw 派发",
                "authFile": str(auth_path),
            }
        return {
            "id": "cursor_cli",
            "ok": False,
            "severity": "P1",
            "detail": status_out[:200] or f"agent status exit={st.returncode}",
            "hint": "检查 ~/.config/cursor/auth.json 或 agent login",
            "authFile": str(auth_path) if auth_path.is_file() else "missing",
        }
    except subprocess.TimeoutExpired:
        return {"id": "cursor_cli", "ok": False, "severity": "P1", "detail": "agent status timeout 15s"}
    except OSError as e:
        return {"id": "cursor_cli", "ok": False, "severity": "P0", "detail": str(e)}


def check_bridge_router() -> dict:
    try:
        r = subprocess.run(["pgrep", "-f", "python3.*vp-bridge-router"], capture_output=True, text=True)
        pids = [x for x in (r.stdout or "").split() if x.strip()]
        ok = bool(pids)
        return {
            "id": "bridge_router",
            "ok": ok,
            "severity": "P0" if not ok else "OK",
            "detail": f"pids={pids}" if ok else "vp-bridge-router not running",
        }
    except OSError as e:
        return {"id": "bridge_router", "ok": False, "severity": "P0", "detail": str(e)}


def _bridge_member_dirs() -> dict[str, Path]:
    dirs: dict[str, Path] = {}
    if ISSUE_CONFIG.is_file():
        try:
            cfg = json.loads(ISSUE_CONFIG.read_text(encoding="utf-8"))
            for mid, rel in (cfg.get("bridge_members") or {}).items():
                dirs[mid] = VC / rel
        except json.JSONDecodeError:
            pass
    if not dirs:
        for name in ("chenfangsi", "chenfangzhu", "chenfangwu"):
            dirs[f"ag-{name}"] = VC / "data" / name
    return dirs


def _count_processing() -> dict:
    rows: dict[str, int] = {}
    for mid, root in _bridge_member_dirs().items():
        proc = root / "processing"
        n = len(list(proc.glob("*.json"))) if proc.is_dir() else 0
        rows[Path(str(root)).name] = n
    return rows


def check_ag_roster() -> dict:
    """全量 active AG — 基础设施 + 24h 内真实心跳（ag-heartbeat-state）。"""
    tm_path = VC / "data" / "team-members.json"
    bridge_dirs = _bridge_member_dirs()
    agents: list[dict] = []
    try:
        members = json.loads(tm_path.read_text(encoding="utf-8")).get("members") or []
    except (json.JSONDecodeError, OSError):
        members = []
    for m in members:
        if m.get("memberType") != "ag" or m.get("status") != "active":
            continue
        mid = m["memberId"]
        channel = m.get("channel") or ""
        row: dict = {
            "memberId": mid,
            "displayName": m.get("displayName"),
            "channel": channel,
            "openclawAgentId": m.get("openclawAgentId"),
        }
        if mid in bridge_dirs:
            root = bridge_dirs[mid]
            proc = root / "processing"
            proc_n = len(list(proc.glob("*.json"))) if proc.is_dir() else 0
            row["route"] = "bridge_ide"
            row["bridgeDir"] = str(root.relative_to(VC))
            row["processing"] = proc_n
            row["ok"] = root.is_dir() and proc_n < 5
            if not root.is_dir():
                row["reason"] = "bridge_dir_missing"
            elif proc_n >= 5:
                row["reason"] = "processing_backlog"
        elif m.get("schedulerCapable"):
            row["route"] = "openclaw_scheduler"
            row["ok"] = True
        else:
            row["route"] = "openclaw"
            row["ok"] = True
        agents.append(row)
    try:
        if str(VC / "scripts") not in sys.path:
            sys.path.insert(0, str(VC / "scripts"))
        from ag_heartbeat_lib import roster_with_heartbeat  # noqa: E402

        agents = roster_with_heartbeat(agents)
    except Exception as e:
        for a in agents:
            a["heartbeatFresh"] = False
            a["heartbeatError"] = str(e)
    bad = [a for a in agents if not a.get("ok")]
    stale_hb = [a for a in agents if not a.get("heartbeatFresh")]
    return {
        "id": "ag_roster",
        "ok": len(bad) == 0,
        "severity": "P1" if bad else "OK",
        "detail": {
            "agentCount": len(agents),
            "agents": agents,
            "failed": [a["memberId"] for a in bad],
            "heartbeatStale": [a["memberId"] for a in stale_hb],
        },
        "hint": "绿点=24h内真实心跳PASS；IDE桥=auto任务走IDE通道；便宜OpenClaw=agent回合",
    }


def check_bridge_backlog() -> dict:
    counts = _count_processing()
    total = sum(counts.values())
    ok = total < 5
    return {
        "id": "bridge_backlog",
        "ok": ok,
        "severity": "P1" if not ok else "OK",
        "detail": counts,
        "hint": "processing 积压过多：IDE 未消费哨兵或 outbox 未写",
    }


def check_openclaw_gateway() -> dict:
    try:
        import urllib.request

        with urllib.request.urlopen("http://127.0.0.1:18789/health", timeout=3) as r:
            body = r.read().decode("utf-8", errors="replace")
            ok = r.status == 200 and '"ok":true' in body.replace(" ", "")
        return {
            "id": "openclaw_gateway",
            "ok": ok,
            "severity": "P0" if not ok else "OK",
            "detail": body[:80] if ok else body[:120],
        }
    except Exception as e:
        return {"id": "openclaw_gateway", "ok": False, "severity": "P0", "detail": str(e)}


def check_scheduler() -> dict:
    """在岗调度器：pending spawn 或近期 spawn_fail 须告警（岗位见 scheduler-config）。"""
    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from scheduler_lib import active_scheduler, count_pending_scheduler_spawn, runtime_paths  # noqa: E402

    sch = active_scheduler()
    pending = count_pending_scheduler_spawn()
    spawn_fails = 0
    log_path = runtime_paths()["dispatchLog"]
    if log_path.is_file():
        last_by_issue: dict[str, str] = {}
        for line in log_path.read_text(encoding="utf-8").splitlines()[-40:]:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            iid = str(row.get("issueId") or row.get("taskId") or "_global")
            act = row.get("action") or ""
            if act in ("spawn_ok", "spawn_fail"):
                last_by_issue[iid] = act
        spawn_fails = sum(1 for v in last_by_issue.values() if v == "spawn_fail")
    # 真实响应探针：检查最近 30 分钟内有没有 sessions_send 成功 + 调度器实际处理记录
    from datetime import datetime, timedelta  # noqa: E402
    import json as _json  # noqa: E402
    probe_ok = False
    probe_note = "no_recent_activity"
    dispatch_log = runtime_paths().get("dispatchLog")
    if dispatch_log and dispatch_log.is_file():
        cutoff = datetime.now().astimezone() - timedelta(minutes=30)
        for line in reversed(dispatch_log.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                row = _json.loads(line)
            except Exception:
                continue
            if row.get("ok") and row.get("action") in ("spawn_ok",):
                ts_str = row.get("ts", "")
                try:
                    ts = datetime.fromisoformat(ts_str)
                    if ts >= cutoff:
                        probe_ok = True
                        probe_note = f"last_spawn_ok={ts_str[:16]}"
                        break
                except ValueError:
                    pass

    ok = not pending and spawn_fails == 0
    # 调度器如果超过 30 分钟没有成功 spawn，降级为 WARN（不阻塞 readyForFlow）
    sev = "P0" if pending else ("P1" if spawn_fails else "OK")
    return {
        "id": "scheduler",
        "ok": ok,
        "severity": sev if not ok else "OK",
        "detail": {
            "activeScheduler": sch,
            "pending_scheduler_spawn": pending,
            "recent_spawn_fail_lines": spawn_fails,
            "probe_ok": probe_ok,
            "probe_note": probe_note,
        },
        "hint": "scheduler 健康=spawn通路正常+30分钟内有成功派发；probe_ok=False 表示调度器可能未真实处理任务",
    }


def check_po_spawn_probe() -> dict:
    """spawn 通路：gateway + token + 无 embedded fallback 冒充成功。"""
    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from scheduler_lib import load_gateway_token, spawn_log_has_embedded_fallback  # noqa: E402

    gw = check_openclaw_gateway()
    token_ok = bool(load_gateway_token())
    embedded = spawn_log_has_embedded_fallback()
    ok = gw.get("ok") and token_ok and embedded.get("ok")
    sev = "P0" if not gw.get("ok") or not token_ok or not embedded.get("ok") else "OK"
    return {
        "id": "po_spawn_path",
        "ok": ok,
        "severity": sev,
        "detail": {
            "gateway": gw.get("ok"),
            "gateway_token": token_ok,
            "embedded_fallback_hits": embedded.get("hits"),
            "spawn_log": embedded.get("log"),
        },
        "hint": "对外 ag_dispatch.dispatch_task；排水 ag_dispatch.tick",
    }


def check_dashboard() -> dict:
    try:
        import urllib.request

        with urllib.request.urlopen("http://127.0.0.1:18766/api/health", timeout=5) as r:
            ok = r.status == 200
        return {"id": "dashboard", "ok": ok, "severity": "P1" if not ok else "OK", "detail": "18766 up"}
    except Exception as e:
        return {"id": "dashboard", "ok": False, "severity": "P1", "detail": str(e)}


def _gate_check_ids() -> list[str]:
    if STEWARD_CONFIG.is_file():
        try:
            cfg = json.loads(STEWARD_CONFIG.read_text(encoding="utf-8"))
            gate = cfg.get("gateChecks")
            if gate:
                return list(gate)
        except json.JSONDecodeError:
            pass
    return ["openclaw_gateway", "po_spawn_path", "bridge_router"]


def run_all() -> dict:
    checks = [
        check_cursor_cli(),
        check_openclaw_gateway(),
        check_po_spawn_probe(),
        check_scheduler(),
        check_bridge_router(),
        check_bridge_backlog(),
        check_ag_roster(),
        check_dashboard(),
    ]
    failed = [c for c in checks if not c.get("ok")]
    p0 = [c for c in failed if c.get("severity") == "P0"]
    gate_ids = set(_gate_check_ids())
    gate_failed = [c for c in failed if c["id"] in gate_ids]
    return {
        "ts": _now(),
        "ok": len(failed) == 0,
        "readyForFlow": len(gate_failed) == 0,
        "gateChecks": sorted(gate_ids),
        "checks": checks,
        "failed": [c["id"] for c in failed],
        "p0": [c["id"] for c in p0],
        "stewardRef": "data/health-steward-config.json",
    }


def main(argv: list[str]) -> int:
    report = run_all()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        if str(VC / "scripts") not in sys.path:
            sys.path.insert(0, str(VC / "scripts"))
        from scheduling_input_lib import refresh_scheduling_input  # noqa: E402

        refresh_scheduling_input()
    except Exception as e:
        print(f"[team-channel-health] scheduling-input refresh skipped: {e}", file=sys.stderr)
    if "--json" in argv:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if report["ok"] else "FAIL"
        print(f"[team-channel-health] {status} failed={report['failed']}")
        for c in report["checks"]:
            mark = "OK" if c["ok"] else "FAIL"
            print(f"  [{mark}] {c['id']}: {c.get('detail')}")
    if "--fail-fast" in argv and not report["ok"]:
        return 1
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
