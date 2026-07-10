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
from urllib.parse import parse_qs, unquote, urlparse

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import bootstrap_deploy_env, data_root, load_deploy_profile, vcompany_root  # noqa: E402

_BOOT = bootstrap_deploy_env()
VC = vcompany_root()
DATA = data_root()
DEFAULT_PORT = 18766

from president_channel_dispatch import list_routable_agents  # noqa: E402
from president_console_lib import (  # noqa: E402
    list_events,
    list_orders,
    president_submit,
)
from president_todos_lib import approve_todo, list_todos, reply_todo  # noqa: E402
from review_lib import (  # noqa: E402
    add_comment,
    baseline_deliver,
    close_review,
    compute_ag_contribution_stats,
    list_reviews,
    load_review,
    quality_assessment,
    refresh_review_doc_binding,
    register_document_review,
    reopen_review_round,
    resolve_comment,
    submit_review_round,
    sync_all_reviews,
)
from vcompany_team_lib import (  # noqa: E402
    add_member,
    find_member,
    load_roles,
    load_team,
    remove_member,
    update_member,
)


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

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            self._json_response(
                200,
                {
                    "ok": True,
                    "service": "vp-dashboard",
                    "apiVersion": 2,
                    "features": [
                        "president/agents",
                        "president/todos",
                        "president/chat",
                        "qa/routines",
                        "reviews",
                    ],
                },
            )
            return
        if path == "/api/president/messages":
            self._json_response(200, {"events": list_events(limit=100)})
            return
        if path == "/api/president/orders":
            self._json_response(200, {"orders": list_orders()})
            return
        if path == "/api/president/agents":
            self._json_response(200, {"agents": list_routable_agents()})
            return
        if path == "/api/president/todos":
            payload = list_todos()
            self._json_response(200, payload)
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
        if path == "/api/qa/routines":
            status_path = DATA / "qa-routine-status.json"
            if status_path.is_file():
                payload = json.loads(status_path.read_text(encoding="utf-8"))
                self._json_response(200, payload)
            else:
                self._json_response(404, {"error": "run qa-routine-sync.py first"})
            return
        if path == "/api/reviews":
            qs = parse_qs(urlparse(self.path).query)
            rows = list_reviews(
                project_id=(qs.get("project") or [None])[0],
                target_type=(qs.get("type") or [None])[0],
                status=(qs.get("status") or [None])[0],
            )
            self._json_response(200, {"reviews": rows})
            return
        if path.startswith("/api/reviews/") and path.count("/") == 3:
            rid = unquote(path.split("/")[3])
            if rid == "ag-contributions":
                self._json_response(200, compute_ag_contribution_stats())
                return
            try:
                self._json_response(200, refresh_review_doc_binding(rid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        if path.startswith("/api/reviews/") and path.endswith("/quality") and path.count("/") == 4:
            rid = unquote(path.split("/")[3])
            try:
                self._json_response(200, quality_assessment(rid))
            except ValueError as e:
                self._json_response(404, {"error": str(e)})
            return
        super().do_GET()

    def _handle_review_post(self, path: str, body: dict) -> None:
        parts = [p for p in path.split("/") if p]
        # /api/reviews/{id}/...
        if len(parts) < 3 or parts[0] != "api" or parts[1] != "reviews":
            self.send_error(404)
            return
        rid = unquote(parts[2])
        action = parts[3] if len(parts) > 3 else ""
        try:
            if action == "comments" and len(parts) == 4:
                loc = body.get("location") or {}
                review = add_comment(
                    rid,
                    author=(body.get("author") or "human-vp").strip(),
                    body=(body.get("body") or "").strip(),
                    severity=(body.get("severity") or "NOTE"),
                    category=(body.get("category") or "general"),
                    author_kind=(body.get("authorKind") or "human"),
                    location=loc if isinstance(loc, dict) else {},
                    source="dashboard",
                )
                self._json_response(200, {"ok": True, "review": review})
                return
            if action == "comments" and len(parts) == 6 and parts[5] == "resolve":
                cid = unquote(parts[4])
                review = resolve_comment(
                    rid,
                    cid,
                    status=(body.get("status") or "fixed"),
                    resolved_by=(body.get("by") or "human-vp").strip(),
                    resolution=(body.get("resolution") or "").strip(),
                )
                self._json_response(200, {"ok": True, "review": review})
                return
            if action == "submit-round":
                review = submit_review_round(
                    rid,
                    by=(body.get("by") or "human-vp").strip(),
                    note=(body.get("note") or "").strip(),
                )
                pending = review.get("pendingSubmitters") or []
                self._json_response(
                    200,
                    {
                        "ok": True,
                        "gateClosed": review.get("gateClosed", False),
                        "pendingSubmitters": pending,
                        "pendingLabels": review.get("pendingLabels") or [],
                        "review": review,
                    },
                )
                return
            if action == "reopen-round":
                review = reopen_review_round(
                    rid,
                    by=(body.get("by") or "human-vp").strip(),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, {"ok": True, "review": review})
                return
            if action == "close":
                review = close_review(
                    rid,
                    verdict=(body.get("verdict") or "PASS"),
                    by=(body.get("by") or "human-vp").strip(),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, {"ok": True, "review": review})
                return
            if action == "baseline":
                review = baseline_deliver(
                    rid,
                    by=(body.get("by") or "human-vp").strip(),
                    note=(body.get("note") or "").strip(),
                )
                self._json_response(200, {"ok": True, "review": review})
                return
        except ValueError as e:
            self._json_response(400, {"error": str(e)})
            return
        self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/api/reviews/") and path.count("/") >= 4:
            try:
                body = self._read_json_body()
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
                return
            self._handle_review_post(path, body)
            return
        if path == "/api/reviews/register":
            try:
                body = self._read_json_body()
                doc_path = (body.get("docPath") or body.get("path") or "").strip()
                if not doc_path:
                    self._json_response(400, {"error": "docPath required"})
                    return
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
            return
        if path == "/api/reviews/sync":
            self._json_response(200, sync_all_reviews())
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
                )
                self._json_response(200, result)
            except ValueError as e:
                self._json_response(400, {"error": str(e)})
            except json.JSONDecodeError:
                self._json_response(400, {"error": "invalid json"})
            return
        if path.startswith("/api/president/todos/") and path.endswith("/approve"):
            try:
                todo_id = path.split("/")[4]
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
                todo_id = path.split("/")[4]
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
    if dash_bind and ":" in str(dash_bind) and args.bind == "127.0.0.1" and args.port == DEFAULT_PORT:
        host, _, port_str = str(dash_bind).rpartition(":")
        if host and port_str.isdigit():
            args.bind, args.port = host, int(port_str)
    handler = partial(DashboardHandler, directory=str(VC))
    httpd = ThreadingHTTPServer((args.bind, args.port), handler)
    print(f"dataRoot   {_BOOT.get('dataRoot')} (profile={_BOOT.get('profileId') or 'default'})")
    print(f"dashboard  http://{args.bind}:{args.port}/dashboard/president-burndown.html")
    print(f"qa routines http://{args.bind}:{args.port}/dashboard/qa-routines.html")
    print(f"console    http://{args.bind}:{args.port}/dashboard/president-console.html")
    print(f"team admin http://{args.bind}:{args.port}/dashboard/team-admin.html")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
