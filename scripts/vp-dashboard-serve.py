#!/usr/bin/env python3
"""静态总裁看板 HTTP 服务 + 团队成员 API。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import bootstrap_deploy_env, data_root, load_deploy_profile, vcompany_root  # noqa: E402

_BOOT = bootstrap_deploy_env()
VC = vcompany_root()
DATA = data_root()
DEFAULT_PORT = 18766

from president_console_commands_lib import list_president_commands  # noqa: E402
from president_channel_dispatch import list_routable_agents  # noqa: E402
from president_console_lib import (  # noqa: E402
    get_president_dispatch_prompt,
    get_president_dispatch_status,
    get_president_dispatch_trace,
    list_events,
    list_orders,
    president_submit,
    president_vp_post_reply,
)
from president_todos_lib import approve_todo, list_todos, president_mark_m0_ok, reply_todo  # noqa: E402
from quad_sync_room_lib import (  # noqa: E402
    get_meeting_messages,
    get_meeting_room,
    list_meeting_candidates,
    president_broadcast,
    resolve_sent_by_from_request,
)
from flow_runner import list_flows, load_json as flow_load_json, run_path, tick_flow, init_run, flow_path, save_json_atomic as flow_save  # noqa: E402
from work_order_lib import (  # noqa: E402
    list_work_orders,
    load_work_order,
    load_project,
    parse_dag_converge_query,
    project_dag_view,
    project_health_overview,
    project_rollup,
    requirements_view,
)
from scheduling_input_lib import (  # noqa: E402
    build_scheduling_input,
    load_scheduling_input,
    refresh_scheduling_input,
)
from contract_lib import (  # noqa: E402
    add_review_note,
    contract_summary,
    list_contracts,
    load_contract,
    run_gate as contract_run_gate,
    signoff_review,
    transition_phase,
)
from issue_flow import list_issues, load_state as issue_load_state, tick as issue_tick  # noqa: E402
from review_lib import (  # noqa: E402
    _ensure_round_workflow,
    add_comment as review_add_comment,
    baseline_deliver,
    close_review,
    compute_ag_contribution_stats,
    create_review,
    defect_analysis,
    delete_comment,
    list_reviews,
    load_review,
    process_audit_checklist,
    quality_assessment,
    resolve_comment,
    sync_all_reviews,
    update_comment,
    sync_code_review,
    sync_contract_review,
    sync_document_review,
    sync_issue_review,
    reopen_review_round,
    refresh_review_doc_binding,
    register_document_review,
    submit_review_round,
)
from vcompany_team_lib import (  # noqa: E402
    add_member,
    find_member,
    load_roles,
    load_team,
    remove_member,
    update_member,
)


import os as _os
import time as _time
from datetime import datetime as _datetime


def _handle_heartbeat_ping(body: dict) -> dict:
    """AG 打卡接口 — 只有 IDE 会话主动调此接口才算绿。

    POST /api/heartbeat/ping
    { "memberId": "ag-chenfangsi", "taskId": "heartbeat-20260610-chenfangsi",
      "output": "HEARTBEAT_OK", "channel": "chenfangsi" }
    """
    member_id = (body.get("memberId") or "").strip()
    task_id = (body.get("taskId") or "").strip()
    channel = (body.get("channel") or "").strip()
    output = (body.get("output") or "").strip()

    if not member_id or not task_id:
        return {"ok": False, "error": "memberId and taskId required"}
    if "HEARTBEAT_OK" not in output.upper():
        return {"ok": False, "error": "output must contain HEARTBEAT_OK"}

    _CHANNEL_MAP = {
        "ag-chenfangsi": "chenfangsi",
        "ag-chenfangzhu": "chenfangzhu",
    }
    ch = channel or _CHANNEL_MAP.get(member_id)
    if not ch:
        return {"ok": False, "error": f"unknown channel for {member_id}"}

    root = DATA / ch
    outbox_path = root / "outbox" / f"{task_id}.json"
    proc_path = root / "processing" / f"{task_id}.json"

    started_at = body.get("startedAt") or _datetime.now().astimezone().isoformat()
    finished_at = _datetime.now().astimezone().isoformat()

    payload = {
        "id": task_id,
        "persona": body.get("persona") or ch,
        "status": "done",
        "route": "cursor-ide-auto",
        "model": body.get("model") or "auto",
        "output": output,
        "startedAt": started_at,
        "finishedAt": finished_at,
        "tokenNote": f"IDE heartbeat ping · {member_id} · {ch}",
        "pingSource": "POST /api/heartbeat/ping",
    }
    outbox_path.parent.mkdir(parents=True, exist_ok=True)
    outbox_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    done_dir = root / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    if proc_path.is_file():
        try:
            _os.replace(proc_path, done_dir / proc_path.name)
        except OSError:
            pass

    # 更新心跳状态
    state_path = DATA / "ag-heartbeat-state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        by_member = state.get("byMember") or {}
        by_member[member_id] = {
            "ts": finished_at,
            "ok": True,
            "method": "heartbeat_ping",
            "taskId": task_id,
            "route": "cursor-ide-auto",
            "source": "api_ping",
        }
        state["byMember"] = by_member
        state["lastPing"] = finished_at
        state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except Exception:
        pass

    return {
        "ok": True,
        "memberId": member_id,
        "taskId": task_id,
        "outbox": str(outbox_path.relative_to(VC)),
        "route": "cursor-ide-auto",
        "ts": finished_at,
    }


class DashboardHandler(SimpleHTTPRequestHandler):
    # 浏览器按 Content-Type 猜编码；缺 charset 时 Windows 常按 GBK 解 UTF-8 → 中文乱码
    extensions_map = {
        **getattr(SimpleHTTPRequestHandler, "extensions_map", {}),
        ".md": "text/markdown; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
    }

    def __init__(self, *args, directory: str | None = None, **kwargs):
        super().__init__(*args, directory=directory or str(VC), **kwargs)

    def guess_type(self, path: str) -> str:
        ctype = super().guess_type(path)
        if ctype.startswith("text/") and "charset=" not in ctype:
            ctype = f"{ctype}; charset=utf-8"
        return ctype

    def log_message(self, fmt: str, *args) -> None:
        pass

    def end_headers(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/docs/") or path.startswith("/dashboard/"):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
        super().end_headers()

    def _json_response(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def _resolve_static_path(self, path: str) -> str | None:
        """看板页常省略 .html；/dashboard/foo → dashboard/foo.html。"""
        aliases = {
            "/president-console.html": "/dashboard/president-console.html",
            "/president-console": "/dashboard/president-console.html",
        }
        if path in aliases:
            return aliases[path]
        if not path.startswith("/dashboard/"):
            return None
        base = path.rstrip("/")
        if base == "/dashboard":
            html = VC / "dashboard" / "index.html"
            return "/dashboard/index.html" if html.is_file() else None
        if base.endswith(".html"):
            if (VC / base.lstrip("/")).is_file():
                return base
            return None
        html_rel = base.lstrip("/") + ".html"
        if (VC / html_rel).is_file():
            return "/" + html_rel
        return None

    def _handle_reviews_post(self, path: str) -> bool:
        """集成评审 API 的 POST 路由（须在 do_POST 中调用）。"""
        if path == "/api/reviews/register":
            try:
                body = self._read_json_body()
                doc_path = (body.get("docPath") or body.get("path") or "").strip()
                if not doc_path:
                    self._json_response(400, {"error": "docPath required"})
                    return True
                review = register_document_review(
                    doc_path,
                    wo_id=body.get("woId"),
                    title=body.get("title"),
                    review_id=body.get("reviewId"),
                    deliverable_id=body.get("deliverableId"),
                )
                bind = (review.get("roundWorkflow") or {}).get("docBinding") or {}
                self._json_response(
                    200,
                    {
                        "ok": True,
                        "reviewId": review["reviewId"],
                        "title": review.get("title"),
                        "docVersion": bind.get("version"),
                        "contentHash": bind.get("contentHash"),
                    },
                )
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return True
        if path == "/api/reviews/sync":
            self._json_response(200, sync_all_reviews())
            return True
        if path == "/api/reviews/import-markers":
            try:
                body = self._read_json_body()
                rel = (body.get("docPath") or body.get("path") or "").lstrip("/")
                rid = body.get("reviewId") or ""
                if not rel:
                    self._json_response(400, {"error": "docPath required"})
                    return True
                from review_marker_lib import import_markers_into_review  # noqa: E402

                if not rid:
                    r = sync_document_review(rel)
                    rid = r["reviewId"]
                out = import_markers_into_review(rid, rel)
                self._json_response(200, out)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return True
        if path == "/api/reviews":
            try:
                body = self._read_json_body()
                tt = body.get("targetType", "document")
                tid = body.get("targetId", "")
                if not tid:
                    self._json_response(400, {"error": "targetId required"})
                    return True
                if tt == "contract":
                    r = sync_contract_review(tid)
                elif tt == "document":
                    r = sync_document_review(body.get("targetRef") or tid, title=body.get("title"))
                elif tt == "code":
                    r = sync_code_review(body.get("targetRef") or tid, title=body.get("title"))
                elif tt == "issue":
                    r = sync_issue_review(tid)
                else:
                    r = create_review(
                        target_type=tt,
                        target_id=tid,
                        title=body.get("title") or tid,
                        target_ref=body.get("targetRef"),
                        project_id=body.get("projectId", "vcompany-v1"),
                    )
                self._json_response(200, {"ok": True, "review": r})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return True
        if not path.startswith("/api/reviews/"):
            return False
        parts = path.split("/")
        if len(parts) < 4:
            self._json_response(400, {"error": "bad path"})
            return True
        rid = unquote(parts[3])
        if len(parts) == 5 and parts[4] == "baseline":
            try:
                body = self._read_json_body()
                result = baseline_deliver(
                    rid,
                    by=body.get("by", "human-vp"),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return True
        if len(parts) == 5 and parts[4] == "close":
            try:
                body = self._read_json_body()
                r = close_review(
                    rid,
                    verdict=body.get("verdict", "PASS"),
                    by=body.get("by", "dashboard"),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, {"ok": True, "review": r})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return True
        if len(parts) == 5 and parts[4] == "comments":
            try:
                body = self._read_json_body()
                r = review_add_comment(
                    rid,
                    author=body.get("author", "human-vp"),
                    body=(body.get("body") or "").strip(),
                    severity=body.get("severity", "NOTE"),
                    category=body.get("category", "general"),
                    author_kind=body.get("authorKind", "human"),
                    location=body.get("location"),
                    source="dashboard",
                )
                self._json_response(200, {"ok": True, "review": r})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return True
        if len(parts) == 7 and parts[4] == "comments" and parts[6] == "resolve":
            try:
                cid = unquote(parts[5])
                body = self._read_json_body()
                r = resolve_comment(
                    rid,
                    cid,
                    status=body.get("status", "fixed"),
                    resolved_by=body.get("by", "human-vp"),
                    resolution=(body.get("resolution") or "").strip(),
                )
                self._json_response(200, {"ok": True, "review": r})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return True
        if len(parts) == 6 and parts[4] == "comments" and parts[5] != "resolve":
            cid = unquote(parts[5])
            try:
                body = self._read_json_body()
                if body.get("action") == "delete":
                    r = delete_comment(rid, cid, by=body.get("by", "human-vp"))
                else:
                    r = update_comment(
                        rid,
                        cid,
                        by=body.get("by", "human-vp"),
                        body=body.get("body"),
                        severity=body.get("severity"),
                    )
                self._json_response(200, {"ok": True, "review": r})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return True
        if len(parts) == 5 and parts[4] == "submit-round":
            try:
                body = self._read_json_body()
                r = submit_review_round(
                    rid,
                    by=body.get("by", "human-vp"),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(
                    200,
                    {
                        "ok": True,
                        "review": r,
                        "gateClosed": r.get("gateClosed", True),
                        "pendingSubmitters": r.get("pendingSubmitters", []),
                        "pendingLabels": r.get("pendingLabels", []),
                        "dispatch": r.get("dispatch") or (r.get("rounds") or [{}])[-1].get("dispatch"),
                    },
                )
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return True
        if len(parts) == 5 and parts[4] == "reopen-round":
            try:
                body = self._read_json_body()
                r = reopen_review_round(
                    rid,
                    by=body.get("by", "human-vp"),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, {"ok": True, "review": r})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return True
        return False

    def _maybe_redirect_dashboard_html(self, path: str) -> bool:
        """无 .html 的看板路径 → 301；返回 True 表示已响应。"""
        resolved = self._resolve_static_path(path)
        if resolved and resolved != path:
            qs = urlparse(self.path).query
            dest = resolved + (f"?{qs}" if qs else "")
            self.send_response(301)
            self.send_header("Location", dest)
            self.end_headers()
            return True
        return False

    def do_HEAD(self) -> None:
        path = urlparse(self.path).path
        if self._maybe_redirect_dashboard_html(path):
            return
        resolved = self._resolve_static_path(path)
        if resolved:
            self.path = resolved + (f"?{urlparse(self.path).query}" if urlparse(self.path).query else "")
        super().do_HEAD()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if self._maybe_redirect_dashboard_html(path):
            return
        resolved = self._resolve_static_path(path)
        if resolved:
            path = resolved
            self.path = path + (f"?{urlparse(self.path).query}" if urlparse(self.path).query else "")
        if path == "/api/health":
            payload = {
                "ok": True,
                "service": "vp-dashboard",
                "apiVersion": 2,
                "features": [
                    "president/agents",
                    "president/todos",
                    "president/chat",
                    "president/quad-room",
                    "qa/routines",
                    "issues",
                    "flows",
                    "task-contracts",
                    "work-orders",
                    "reviews",
                ],
            }
            ch_path = DATA / "team-channel-health.json"
            if ch_path.is_file():
                try:
                    payload["channelHealth"] = json.loads(ch_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    pass
            self._json_response(200, payload)
            return
        if path == "/api/health/channels":
            script = VC / "scripts" / "team-channel-health.py"
            if script.is_file():
                r = subprocess.run(
                    [sys.executable, str(script), "--json"],
                    cwd=str(VC),
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                try:
                    payload = json.loads(r.stdout or "{}")
                except json.JSONDecodeError:
                    payload = {"ok": False, "error": (r.stderr or r.stdout or "")[:300]}
                self._json_response(200 if payload.get("ok") else 503, payload)
            else:
                self._json_response(404, {"error": "missing team-channel-health.py"})
            return
        if path == "/api/president/messages":
            from urllib.parse import parse_qs

            qs = parse_qs(urlparse(self.path).query)
            harvest = (qs.get("harvest") or ["0"])[0] in ("1", "true", "yes")
            self._json_response(200, {"events": list_events(limit=100, harvest=harvest)})
            return
        if path == "/api/president/dispatch-status":
            harvest = (urlparse(self.path).query or "").find("harvest=0") < 0
            self._json_response(200, get_president_dispatch_status(harvest=harvest))
            return
        if path == "/api/president/dispatch-prompt":
            from urllib.parse import parse_qs

            qs = parse_qs(urlparse(self.path).query)
            issue_id = (qs.get("issueId") or [""])[0]
            try:
                payload = get_president_dispatch_prompt(issue_id)
            except ValueError as e:
                self._json_response(400, {"ok": False, "error": str(e)})
                return
            if not payload.get("ok"):
                self._json_response(404, payload)
                return
            if (qs.get("format") or [""])[0] == "text":
                body = payload.get("text") or ""
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(body.encode("utf-8"))
                return
            self._json_response(200, payload)
            return
        if path == "/api/president/dispatch-trace":
            from urllib.parse import parse_qs

            qs = parse_qs(urlparse(self.path).query)
            issue_id = (qs.get("issueId") or [""])[0]
            try:
                payload = get_president_dispatch_trace(issue_id)
            except ValueError as e:
                self._json_response(400, {"ok": False, "error": str(e)})
                return
            if not payload.get("ok"):
                self._json_response(404, payload)
                return
            if (qs.get("format") or [""])[0] == "text":
                body = payload.get("text") or ""
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(body.encode("utf-8"))
                return
            self._json_response(200, payload)
            return
        if path == "/api/president/orders":
            self._json_response(200, {"orders": list_orders()})
            return
        if path == "/api/president/agents":
            self._json_response(200, {"agents": list_routable_agents()})
            return
        if path == "/api/president/commands":
            self._json_response(200, {"commands": list_president_commands()})
            return
        if path == "/api/president/todos":
            payload = list_todos()
            self._json_response(200, payload)
            return
        if path == "/api/president/vp-health":
            snap_path = DATA / "president-vp-health.json"
            if not snap_path.is_file():
                try:
                    from operational_health_lib import (  # noqa: E402
                        check_vp_brain_health,
                        write_president_vp_health_snapshot,
                    )

                    write_president_vp_health_snapshot(check_vp_brain_health())
                except Exception as e:
                    self._json_response(503, {"ok": False, "error": str(e)})
                    return
            try:
                payload = json.loads(snap_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = {"ok": False, "error": "invalid president-vp-health.json"}
            self._json_response(200, payload)
            return
        if path == "/api/president/quad-room":
            from urllib.parse import parse_qs

            qs = parse_qs(urlparse(self.path).query)
            include_candidates = (qs.get("candidates") or ["1"])[0] not in ("0", "false", "no")
            self._json_response(200, get_meeting_room(include_candidates=include_candidates))
            return
        if path == "/api/president/meeting-candidates":
            self._json_response(
                200,
                {
                    "candidates": list_meeting_candidates(refresh_registry=True),
                    "defaultAttendees": ["ag-chenfangsi", "ag-chenfangzhu"],
                    "woId": "WO-MGMT-TR1-QUAD-SYNC",
                },
            )
            return
        if path == "/api/team":
            data = load_team()
            self._json_response(
                200,
                {
                    "members": data.get("members", []),
                    "updatedAt": data.get("updatedAt"),
                    "catalog": load_roles(),
                },
            )
            return
        if path == "/api/team-standards":
            reg_path = VC / "data/team-standards-registry.json"
            pr_path = VC / "data/prompt-baseline/ag-task-prompts-v1.json"
            reg = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.is_file() else {}
            prompts = json.loads(pr_path.read_text(encoding="utf-8")) if pr_path.is_file() else {}
            by_id = {p["id"]: p for p in prompts.get("prompts") or []}
            team = load_team()
            members = []
            charters = {c["orgRole"]: c for c in reg.get("roleCharters") or []}
            for m in team.get("members") or []:
                if m.get("memberType") != "ag":
                    continue
                role = m.get("orgRole") or ""
                ch = charters.get(role) or {}
                pids = ch.get("promptIds") or []
                members.append(
                    {
                        **m,
                        "roleCharter": ch.get("charter"),
                        "promptIds": pids,
                        "prompts": [by_id[pid] for pid in pids if pid in by_id],
                    }
                )
            self._json_response(
                200,
                {
                    "registry": reg,
                    "promptCatalog": prompts,
                    "members": members,
                    "updatedAt": reg.get("updatedAt"),
                },
            )
            return
        if path == "/api/issues":
            self._json_response(
                200,
                {"issues": list_issues(), "state": issue_load_state()},
            )
            return
        if path == "/api/work-orders":
            from urllib.parse import parse_qs

            qs = parse_qs(urlparse(self.path).query)
            pid = (qs.get("project") or [None])[0]
            self._json_response(200, {"workOrders": list_work_orders(pid)})
            return
        if path.startswith("/api/work-orders/"):
            wo_id = unquote(path.split("/")[3])
            try:
                self._json_response(200, load_work_order(wo_id))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path == "/api/reviews/ag-contributions":
            self._json_response(200, compute_ag_contribution_stats())
            return
        if path == "/api/reviews":
            from urllib.parse import parse_qs

            qs = parse_qs(urlparse(self.path).query)
            rows = list_reviews(
                project_id=(qs.get("project") or [None])[0],
                target_type=(qs.get("type") or [None])[0],
                status=(qs.get("status") or [None])[0],
            )
            self._json_response(200, {"reviews": rows})
            return
        if path.startswith("/api/reviews/"):
            parts = path.split("/")
            if len(parts) < 4:
                self._json_response(400, {"error": "bad path"})
                return
            rid = unquote(parts[3])
            if len(parts) == 5 and parts[4] in ("quality", "defects", "process-audit"):
                try:
                    if parts[4] == "quality":
                        self._json_response(200, quality_assessment(rid))
                    elif parts[4] == "process-audit":
                        review = load_review(rid)
                        self._json_response(200, process_audit_checklist(_ensure_round_workflow(review)))
                    else:
                        self._json_response(200, defect_analysis(rid))
                except ValueError as e:
                    self._json_response(404, {"error": str(e)})
                return
            if len(parts) == 4:
                try:
                    self._json_response(200, refresh_review_doc_binding(rid))
                except ValueError as e:
                    self._json_response(404, {"error": str(e)})
                return
        if path == "/api/scheduling-input":
            from urllib.parse import parse_qs

            qs = parse_qs(urlparse(self.path).query)
            pid = (qs.get("project") or ["vcompany-v1"])[0]
            if (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes"):
                try:
                    self._json_response(200, refresh_scheduling_input(pid))
                except Exception as e:
                    self._json_response(500, {"error": str(e)})
            else:
                try:
                    snap = load_scheduling_input()
                    if not snap:
                        snap = refresh_scheduling_input(pid)
                    self._json_response(200, snap)
                except Exception as e:
                    self._json_response(500, {"error": str(e)})
            return
        if path.startswith("/api/projects/") and path.endswith("/compiled"):
            pid = path.split("/")[3]
            try:
                from dag_compile_lib import compile_project_plan  # noqa: E402

                self._json_response(200, compile_project_plan(pid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path.startswith("/api/projects/") and path.endswith("/bundles"):
            pid = path.split("/")[3]
            try:
                from node_compile_lib import compile_node_bundles  # noqa: E402

                self._json_response(200, compile_node_bundles(pid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path.startswith("/api/projects/") and path.endswith("/dag"):
            from urllib.parse import parse_qs

            pid = path.split("/")[3]
            qs = parse_qs(urlparse(self.path).query)
            try:
                self._json_response(200, project_dag_view(pid, converge=parse_dag_converge_query(qs)))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path.startswith("/api/projects/") and path.endswith("/requirements"):
            pid = path.split("/")[3]
            try:
                self._json_response(200, requirements_view(pid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path.startswith("/api/projects/") and path.endswith("/overview"):
            pid = path.split("/")[3]
            try:
                self._json_response(200, project_health_overview(pid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path.startswith("/api/projects/"):
            pid = path.split("/")[3]
            try:
                self._json_response(200, project_rollup(pid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path == "/api/task-contracts":
            self._json_response(200, {"contracts": list_contracts()})
            return
        if path.startswith("/api/task-contracts/"):
            parts = path.split("/")
            if len(parts) == 4 and parts[3]:
                try:
                    c = load_contract(parts[3])
                    self._json_response(200, contract_summary(c))
                except ValueError as e:
                    self._json_response(404, {"error": str(e)})
                return
        if path.startswith("/api/workflows/"):
            wf_id = unquote(path.split("/")[3] or "")
            wf_path = DATA / "workflows" / f"{wf_id}.json"
            if wf_path.is_file():
                self._json_response(200, json.loads(wf_path.read_text(encoding="utf-8")))
            else:
                self._json_response(404, {"error": f"unknown workflow: {wf_id}"})
            return
        if path == "/api/flows":
            runs = {}
            for f in list_flows():
                fid = f["flowId"]
                rp = run_path(fid)
                if rp.is_file():
                    runs[fid] = flow_load_json(rp)
            self._json_response(200, {"flows": list_flows(), "runs": runs})
            return
        if path == "/api/qa/routines":
            status_path = DATA / "qa-routine-status.json"
            if status_path.is_file():
                payload = json.loads(status_path.read_text(encoding="utf-8"))
                self._json_response(200, payload)
            else:
                self._json_response(404, {"error": "run qa-routine-sync.py first"})
            return
        if path == "/api/neuromorphic/ipd-qa/status":
            from neuro_president_approve_lib import approval_status

            self._json_response(200, approval_status())
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if self._handle_reviews_post(path):
            return
        if path == "/api/heartbeat/ping":
            try:
                body = self._read_json_body()
                result = _handle_heartbeat_ping(body)
                self._json_response(200 if result.get("ok") else 400, result)
            except Exception as e:
                self._json_response(500, {"ok": False, "error": str(e)})
            return
        if path == "/api/qa/routines/refresh":
            sync = VC / "scripts" / "qa-routine-sync.py"
            if not sync.is_file():
                self._json_response(404, {"error": "missing qa-routine-sync.py"})
                return
            r = subprocess.run(
                [sys.executable, str(sync)],
                cwd=str(VC),
                capture_output=True,
                text=True,
                timeout=300,
            )
            status_path = DATA / "qa-routine-status.json"
            if status_path.is_file():
                payload = json.loads(status_path.read_text(encoding="utf-8"))
                payload["refreshExitCode"] = r.returncode
                payload["refreshLog"] = (r.stdout or r.stderr or "").strip()[-400:]
                self._json_response(200 if r.returncode == 0 else 207, payload)
            else:
                self._json_response(500, {"error": "sync failed", "log": r.stderr})
            return
        if path == "/api/issues/tick":
            summary = issue_tick(force=True)
            self._json_response(200, {"ok": True, "summary": summary})
            return
        if path.startswith("/api/task-contracts/") and path.endswith("/gate"):
            cid = path.split("/")[3]
            try:
                self._json_response(200, contract_run_gate(cid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path.startswith("/api/task-contracts/") and path.endswith("/transition"):
            cid = path.split("/")[3]
            try:
                body = self._read_json_body()
                result = transition_phase(
                    cid,
                    target=body.get("target", ""),
                    by=body.get("by", "dashboard"),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return
        if path.startswith("/api/task-contracts/") and path.endswith("/review"):
            cid = path.split("/")[3]
            try:
                body = self._read_json_body()
                c = add_review_note(
                    cid,
                    layer=body.get("layer", "or"),
                    text=(body.get("text") or "").strip(),
                    author=body.get("author", "dashboard"),
                    severity=body.get("severity", "NOTE"),
                )
                self._json_response(200, {"ok": True, "contract": contract_summary(c)})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return
        if path.startswith("/api/task-contracts/") and path.endswith("/signoff"):
            cid = path.split("/")[3]
            try:
                body = self._read_json_body()
                raw = signoff_review(
                    cid,
                    track=body.get("track", ""),
                    action=body.get("action", ""),
                    by=body.get("by", "dashboard"),
                    note=(body.get("note") or "").strip(),
                )
                saved = raw.get("contract") if isinstance(raw, dict) and "contract" in raw else raw
                payload = {"ok": True, "contract": contract_summary(saved)}
                if isinstance(raw, dict) and raw.get("notify"):
                    payload["notify"] = raw["notify"]
                self._json_response(200, payload)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return
        if path.startswith("/api/flows/") and path.endswith("/start"):
            try:
                flow_id = path.split("/")[3]
                flow = flow_load_json(flow_path(flow_id))
                if not flow:
                    raise ValueError(f"unknown flow: {flow_id}")
                run = init_run(flow)
                flow_save(run_path(flow_id), run)
                out = tick_flow(flow_id)
                self._json_response(200, {"ok": True, "run": run, "tick": out})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return
        if path.startswith("/api/flows/") and path.endswith("/tick"):
            try:
                flow_id = path.split("/")[3]
                out = tick_flow(flow_id)
                self._json_response(200, out)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return
        if path.startswith("/api/issues/") and path.endswith("/close"):
            try:
                issue_id = path.split("/")[3]
                from issue_flow import issue_registry_path, load_config, load_json, save_json_atomic  # noqa: E402

                cfg = load_config()
                ip = issue_registry_path(issue_id, cfg)
                row = load_json(ip)
                if not row:
                    raise ValueError(f"unknown issue: {issue_id}")
                row["status"] = "closed"
                row.setdefault("history", []).append(
                    {"ts": __import__("datetime").datetime.now().astimezone().isoformat(), "action": "close", "by": "dashboard"}
                )
                save_json_atomic(ip, row)
                self._json_response(200, {"ok": True, "issue": row})
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return
        if path == "/api/president/chat":
            try:
                body = self._read_json_body()
                text = (body.get("text") or "").strip()
                as_order = bool(body.get("asOrder"))
                result = president_submit(
                    text,
                    as_order=as_order,
                    title=body.get("title"),
                    target_member_id=body.get("targetMemberId"),
                    dispatch_backend=body.get("dispatchBackend"),
                    dispatch_model=body.get("dispatchModel"),
                )
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return
        if path == "/api/president/vp-reply":
            try:
                body = self._read_json_body()
                order_id = (body.get("orderId") or body.get("order_id") or "").strip()
                reply = (body.get("reply") or body.get("text") or "").strip()
                result = president_vp_post_reply(order_id, reply, source=str(body.get("source") or "ide"))
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return
        if path == "/api/president/quad-room":
            try:
                body = self._read_json_body()
                text = (body.get("text") or "").strip()
                attendees = body.get("attendees")
                if attendees is not None and not isinstance(attendees, list):
                    attendees = None
                respondents = body.get("respondents")
                if respondents is not None and not isinstance(respondents, list):
                    respondents = None
                hdrs = {k: v for k, v in self.headers.items()}
                sent_by = resolve_sent_by_from_request(body, hdrs)
                result = president_broadcast(
                    text,
                    attendees=attendees,
                    sent_by=sent_by,
                    respondents=respondents,
                )
                self._json_response(200, result)
            except ValueError as e:
                err = str(e)
                code = 400
                if err == "no_ready_attendees":
                    code = 409
                elif err == "respondent_not_seated":
                    code = 400
                    err = "respondent_not_seated: @ 到的 AG 须先勾选入席"
                self._json_response(code, {"ok": False, "error": err})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return
        if path == "/api/president/m0-mark-ok":
            try:
                body = self._read_json_body()
                result = president_mark_m0_ok(
                    body.get("memberId") or "",
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"ok": False, "error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"ok": False, "error": "invalid json"})
            return
        if path.startswith("/api/president/todos/") and path.endswith("/approve"):
            try:
                todo_id = unquote(path.split("/")[4])
                body = self._read_json_body()
                result = approve_todo(
                    todo_id,
                    note=(body.get("note") or "").strip(),
                    action=body.get("action") or "approve",
                )
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return
        if path.startswith("/api/president/todos/") and path.endswith("/reply"):
            try:
                todo_id = unquote(path.split("/")[4])
                body = self._read_json_body()
                result = reply_todo(todo_id, (body.get("text") or "").strip())
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            return
        if path != "/api/team":
            self.send_error(404)
            return
        try:
            body = self._read_json_body()
            action = body.get("action", "add")
            sync = body.get("syncRoster", True)

            if action == "add":
                m = add_member(
                    display_name=body["displayName"],
                    member_type=body["memberType"],
                    org_role=body["orgRole"],
                    member_id=body.get("memberId"),
                    openclaw_agent_id=body.get("openclawAgentId"),
                    department=body.get("department", "AG池"),
                    channel=body.get("channel"),
                    work_role_label=body.get("workRoleLabel"),
                    notes=body.get("notes", ""),
                    sync_roster=sync,
                )
                self._json_response(200, {"ok": True, "memberId": m["memberId"], "member": m})
                return

            if action == "update":
                mid = body["memberId"]
                fields = {
                    k: body[k]
                    for k in (
                        "displayName",
                        "orgRole",
                        "department",
                        "channel",
                        "workRoleLabel",
                        "notes",
                        "status",
                    )
                    if k in body
                }
                m = update_member(mid, fields) if fields else find_member(load_team(), mid)
                if not m:
                    raise ValueError(f"无此成员: {mid}")
                if sync and m.get("openclawAgentId"):
                    from vcompany_team_lib import sync_member_to_tb_roster

                    sync_member_to_tb_roster(m)
                self._json_response(200, {"ok": True, "memberId": mid, "member": m})
                return

            if action == "remove":
                ok = remove_member(body["memberId"], sync_roster=sync, hard=body.get("hard", False))
                self._json_response(200 if ok else 404, {"ok": ok, "memberId": body["memberId"]})
                return

            self._json_response(400, {"error": f"unknown action: {action}"})
        except (ValueError, KeyError) as e:
            self._json_response(400, {"error": str(e)})
        except json.JSONDecodeError:
            self._json_response(400, {"error": "invalid json"})


def main() -> None:
    p = argparse.ArgumentParser(description="Serve vcompany dashboard over HTTP")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--bind", default="127.0.0.1")
    args = p.parse_args()
    profile = load_deploy_profile()
    dash_bind = ((profile.get("services") or {}).get("dashboard") or {}).get("bind")
    if dash_bind and ":" in dash_bind:
        bind_host, bind_port = dash_bind.rsplit(":", 1)
        if not p.parse_known_args()[0].bind or args.bind == "127.0.0.1":
            args.bind = bind_host
        if args.port == DEFAULT_PORT:
            try:
                args.port = int(bind_port)
            except ValueError:
                pass
    handler = partial(DashboardHandler, directory=str(VC))
    httpd = ThreadingHTTPServer((args.bind, args.port), handler)
    print(f"dataRoot   {_BOOT.get('dataRoot')} (profile={_BOOT.get('profileId') or 'default'})")
    print(f"dashboard  http://{args.bind}:{args.port}/dashboard/president-burndown.html")
    print(f"qa routines http://{args.bind}:{args.port}/dashboard/qa-routines.html")
    print(f"console    http://{args.bind}:{args.port}/dashboard/president-console.html")
    print(f"team admin http://{args.bind}:{args.port}/dashboard/team-admin.html")
    print(f"contracts  http://{args.bind}:{args.port}/dashboard/task-contracts.html")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
